"""MuJoCo 虚拟深度相机（RGB-D）3D 物体定位与尺寸估计模块。

模拟真实深度相机（如 RealSense D435）的完整感知管线，**不读取任何仿真场景真值坐标**：
1. 从 `vlm_overhead_cam` 渲染 RGB 与公制深度图（depth，单位：米）；
2. 根据相机内参（fovy / 分辨率）与外参（cam_xpos / cam_xmat）做针孔反投影，得到世界系 3D 点云；
3. 利用 VLM 返回的 2D 归一化框 `bbox = [x1, y1, x2, y2]` 裁剪物体前景点云（剔除桌面与地面）；
4. 用稳健分位数（p5–p95）估计每个物体的 3D 中心坐标 `(x, y, z)` 与包络尺寸 `(lx, ly, h)`。
"""
from __future__ import annotations

import math
from typing import Any

import mujoco
import numpy as np


def render_rgbd(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    cam_name: str = "vlm_overhead_cam",
    width: int = 640,
    height: int = 480,
) -> tuple[np.ndarray, np.ndarray]:
    """渲染指定相机的 RGB 图像与公制深度图（单位：米）。"""
    renderer = mujoco.Renderer(model, height=height, width=width)
    try:
        renderer.update_scene(data, camera=cam_name)
        rgb = renderer.render().copy()
        renderer.enable_depth_rendering()
        renderer.update_scene(data, camera=cam_name)
        depth = renderer.render().copy().astype(np.float64)
        renderer.disable_depth_rendering()
        return rgb, depth
    finally:
        renderer.close()


def _camera_params(model: mujoco.MjModel, data: mujoco.MjData, cam_name: str, width: int, height: int):
    cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
    if cam_id < 0:
        raise ValueError(f"找不到相机：{cam_name}")
    fovy_deg = float(model.cam_fovy[cam_id])
    fy = (height * 0.5) / math.tan(math.radians(fovy_deg) * 0.5)
    fx = fy
    cx = width * 0.5
    cy = height * 0.5
    cam_pos = data.cam_xpos[cam_id].copy()
    cam_mat = data.cam_xmat[cam_id].reshape(3, 3).copy()
    return fx, fy, cx, cy, cam_pos, cam_mat


def _estimate_pca_yaw(fg: np.ndarray) -> tuple[float, float]:
    """用 foreground 点的 XY 协方差 PCA 估计物体长轴朝向 (rad) 与各向异性比值 (λ1/λ2)。"""
    if fg.shape[0] < 16:
        return 0.0, 1.0
    xy = fg[:, :2]
    centered = xy - xy.mean(axis=0, keepdims=True)
    cov = np.cov(centered.T)
    if not np.all(np.isfinite(cov)):
        return 0.0, 1.0
    eigvals, eigvecs = np.linalg.eigh(cov)
    idx_desc = np.argsort(eigvals)[::-1]
    l1, l2 = float(max(eigvals[idx_desc[0]], 1e-9)), float(max(eigvals[idx_desc[1]], 1e-9))
    ratio = l1 / l2
    major = eigvecs[:, idx_desc[0]]
    yaw = math.atan2(float(major[1]), float(major[0]))
    # 折叠到 [-pi/2, pi/2]
    while yaw > math.pi * 0.5:
        yaw -= math.pi
    while yaw < -math.pi * 0.5:
        yaw += math.pi
    return yaw, ratio


def backproject_depth_to_world(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    depth: np.ndarray,
    cam_name: str,
    stride: int = 2,
) -> np.ndarray:
    """将单张公制深度图反投影为世界坐标系 3D 点云 (N, 3)。"""
    height, width = depth.shape[:2]
    fx, fy, cx, cy, cam_pos, cam_mat = _camera_params(model, data, cam_name, width, height)
    sub_d = depth[::stride, ::stride]
    vs, us = np.indices(sub_d.shape)
    us = us.astype(np.float64) * stride
    vs = vs.astype(np.float64) * stride
    valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
    x_cam = (us[valid] - cx) * sub_d[valid] / fx
    y_cam = (cy - vs[valid]) * sub_d[valid] / fy
    z_cam = -sub_d[valid]
    pts_cam = np.stack([x_cam, y_cam, z_cam], axis=1)
    return pts_cam @ cam_mat.T + cam_pos


def refine_estimates_with_fused_cloud(
    estimates: list[dict[str, Any]],
    fused_pts: np.ndarray,
    desk_top_z: float,
    margin: float = 0.025,
) -> list[dict[str, Any]]:
    """用双视角融合点云精修每个物体的 3D 中心、尺寸与 PCA 抓取偏航角。"""
    refined: list[dict[str, Any]] = []
    for e in estimates:
        cx, cy = float(e["est_xy"][0]), float(e["est_xy"][1])
        hx = float(e["est_size_xyz"][0]) * 0.5 + margin
        hy = float(e["est_size_xyz"][1]) * 0.5 + margin
        hz = float(e["est_size_xyz"][2])
        cat = (e.get("category") or "").lower()
        z_min_tol = 0.004 if cat in ("power_strip", "knife") else 0.008

        mask = (
            (fused_pts[:, 0] >= cx - hx)
            & (fused_pts[:, 0] <= cx + hx)
            & (fused_pts[:, 1] >= cy - hy)
            & (fused_pts[:, 1] <= cy + hy)
            & (fused_pts[:, 2] > desk_top_z + z_min_tol)
            & (fused_pts[:, 2] < desk_top_z + max(0.30, hz + 0.08))
        )
        fg = fused_pts[mask]
        out = dict(e)
        if fg.shape[0] >= 24:
            p05 = np.percentile(fg, 5, axis=0)
            p95 = np.percentile(fg, 95, axis=0)
            center_xy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
            size_x = max(0.02, float(p95[0] - p05[0]))
            size_y = max(0.02, float(p95[1] - p05[1]))
            height_z = max(0.015, float(p95[2] - desk_top_z))
            major_yaw, ratio = _estimate_pca_yaw(fg)
            # 近似圆形（如水杯）保持 yaw=0 避免随机旋转；细长物体对齐短边夹取
            grasp_yaw = major_yaw if ratio >= 1.35 else 0.0
            out["est_xy"] = [round(center_xy[0], 4), round(center_xy[1], 4)]
            out["est_pos_3d"] = [round(center_xy[0], 4), round(center_xy[1], 4), round(desk_top_z + height_z * 0.5, 4)]
            out["est_size_xyz"] = [round(size_x, 4), round(size_y, 4), round(height_z, 4)]
            out["est_grasp_z"] = round(desk_top_z + max(0.011, height_z * 0.50), 4)
            # 锐利刀具手柄端定位：沿 PCA 主轴把点云分成两半，选平均高度更高的那一端（木柄比刀刃厚得多，纯深度几何判断）
            if cat == "knife" and ratio >= 1.8:
                major = np.array([math.cos(major_yaw), math.sin(major_yaw)])
                proj = (fg[:, :2] - np.array(center_xy)) @ major
                neg_pts = fg[proj < 0]
                pos_pts = fg[proj >= 0]
                if neg_pts.shape[0] >= 12 and pos_pts.shape[0] >= 12:
                    handle_pts = neg_pts if neg_pts[:, 2].mean() >= pos_pts[:, 2].mean() else pos_pts
                    h_xy = np.median(handle_pts[:, :2], axis=0)
                    h_top = float(np.percentile(handle_pts[:, 2], 95))
                    out["est_xy"] = [round(float(h_xy[0]), 4), round(float(h_xy[1]), 4)]
                    # 保证指尖橡胶垫下沿离桌面保留安全余量（防止指尖撞桌卡死无法闭合）
                    out["est_grasp_z"] = round(desk_top_z + max(0.021, (h_top - desk_top_z) * 0.78), 4)
                    out["handle_detected"] = True
            out["est_yaw_deg"] = round(math.degrees(grasp_yaw), 1)
            out["pca_ratio"] = round(ratio, 2)
            out["num_points"] = int(fg.shape[0])
            out["fusion_views"] = 2
        else:
            out["est_yaw_deg"] = 0.0
            out["pca_ratio"] = 1.0
            out["fusion_views"] = 1
        refined.append(out)
    return refined


def estimate_table_plane_z(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    depth: np.ndarray,
    cam_name: str = "vlm_overhead_cam",
    z_range: tuple[float, float] = (-0.25, 0.25),
) -> float:
    """直接从深度相机点云拟合/投票估计桌面平面高度 z（不读取 DESK_TOP_Z 真值）。"""
    height, width = depth.shape[:2]
    fx, fy, cx, cy, cam_pos, cam_mat = _camera_params(model, data, cam_name, width, height)

    # 下采样提速（4x4 步长）
    sub_d = depth[::4, ::4]
    vs, us = np.indices(sub_d.shape)
    us = us * 4.0
    vs = vs * 4.0
    valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
    x_cam = (us[valid] - cx) * sub_d[valid] / fx
    y_cam = (cy - vs[valid]) * sub_d[valid] / fy
    z_cam = -sub_d[valid]
    pts_cam = np.stack([x_cam, y_cam, z_cam], axis=1)
    pts_world = pts_cam @ cam_mat.T + cam_pos

    zs = pts_world[:, 2]
    mask = (zs >= z_range[0]) & (zs <= z_range[1])
    zs = zs[mask]
    if zs.size < 50:
        raise ValueError("深度相机未检测到足够桌面点云以估计桌面高度。")
    hist, edges = np.histogram(zs, bins=100, range=z_range)
    peak = int(np.argmax(hist))
    lo, hi = edges[peak], edges[peak + 1]
    inliers = zs[(zs >= lo) & (zs <= hi)]
    return round(float(np.median(inliers)), 4)


def estimate_objects_3d_from_rgbd(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    depth: np.ndarray,
    objects: list[dict[str, Any]],
    cam_name: str = "vlm_overhead_cam",
    desk_top_z: float = 0.0,
) -> list[dict[str, Any]]:
    """利用 RGB-D 深度图 + 2D bbox 反投影估计每个物体的 3D 位置与物理尺寸（零真值读取）。"""
    height, width = depth.shape[:2]
    fx, fy, cx, cy, cam_pos, cam_mat = _camera_params(model, data, cam_name, width, height)

    estimates: list[dict[str, Any]] = []
    for obj in objects:
        bbox = obj.get("bbox")
        if not (isinstance(bbox, list) and len(bbox) == 4):
            continue
        x1, y1, x2, y2 = (float(v) for v in bbox)
        u1 = max(0, min(width - 1, int(round(x1 * width))))
        u2 = max(u1 + 1, min(width, int(round(x2 * width))))
        v1 = max(0, min(height - 1, int(round(y1 * height))))
        v2 = max(v1 + 1, min(height, int(round(y2 * height))))

        # 略微内缩 6% 避免框边混入过多桌面背景
        du = max(0, int((u2 - u1) * 0.06))
        dv = max(0, int((v2 - v1) * 0.06))
        if u2 - u1 - 2 * du >= 4 and v2 - v1 - 2 * dv >= 4:
            u1, u2, v1, v2 = u1 + du, u2 - du, v1 + dv, v2 - dv

        sub_d = depth[v1:v2, u1:u2]
        valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
        if not np.any(valid):
            continue

        vs, us = np.nonzero(valid)
        us = us.astype(np.float64) + u1
        vs = vs.astype(np.float64) + v1
        ds = sub_d[valid]

        # MuJoCo 相机局部坐标：+X 右，+Y 上，-Z 前
        x_cam = (us - cx) * ds / fx
        y_cam = (cy - vs) * ds / fy
        z_cam = -ds
        pts_cam = np.stack([x_cam, y_cam, z_cam], axis=1)
        pts_world = pts_cam @ cam_mat.T + cam_pos

        # 过滤掉桌面（z <= desk_top_z + tol）与高于合理范围的机械臂/杂点
        cat = (obj.get("category") or "").lower()
        z_min_tol = 0.004 if cat in ("power_strip", "knife") else 0.009
        fg_mask = (pts_world[:, 2] > desk_top_z + z_min_tol) & (pts_world[:, 2] < desk_top_z + 0.38)
        fg = pts_world[fg_mask]
        if fg.shape[0] < 12:
            # 极薄物体兜底：稍微放宽桌面阈值
            fg_mask = (pts_world[:, 2] > desk_top_z + 0.002) & (pts_world[:, 2] < desk_top_z + 0.38)
            fg = pts_world[fg_mask]
        if fg.shape[0] < 8:
            continue

        p05 = np.percentile(fg, 5, axis=0)
        p95 = np.percentile(fg, 95, axis=0)
        center_xy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
        size_x = max(0.02, float(p95[0] - p05[0]))
        size_y = max(0.02, float(p95[1] - p05[1]))
        height_z = max(0.015, float(p95[2] - desk_top_z))

        # 抓取高度完全由深度点云实测高度推导（兼容薄物体如刀具木柄，不硬编码高度）
        grasp_z = desk_top_z + max(0.011, height_z * 0.50)
        estimates.append(
            {
                "id": obj["id"],
                "category": obj.get("category", "unknown"),
                "bbox_2d": [round(float(v), 4) for v in bbox],
                "est_pos_3d": [round(center_xy[0], 4), round(center_xy[1], 4), round(desk_top_z + height_z * 0.5, 4)],
                "est_xy": [round(center_xy[0], 4), round(center_xy[1], 4)],
                "est_size_xyz": [round(size_x, 4), round(size_y, 4), round(height_z, 4)],
                "est_grasp_z": round(grasp_z, 4),
                "num_points": int(fg.shape[0]),
            }
        )
    return estimates


def detect_clusters_from_depth_only(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    depth: np.ndarray,
    cam_name: str = "vlm_overhead_cam",
    desk_top_z: float = 0.0,
    desk_x_range: tuple[float, float] = (0.18, 0.82),
    desk_y_range: tuple[float, float] = (-0.50, 0.50),
    min_pixels: int = 80,
) -> list[dict[str, Any]]:
    """纯深度图连通域分割：不依赖任何真值或 2D bbox，直接从桌面点云提取所有物体簇的位置与尺寸。"""
    from scipy import ndimage

    height, width = depth.shape[:2]
    fx, fy, cx, cy, cam_pos, cam_mat = _camera_params(model, data, cam_name, width, height)

    vs, us = np.indices((height, width))
    valid = np.isfinite(depth) & (depth > 0.08) & (depth < 3.0)
    x_cam = (us - cx) * depth / fx
    y_cam = (cy - vs) * depth / fy
    z_cam = -depth
    pts_cam = np.stack([x_cam, y_cam, z_cam], axis=-1)
    pts_world = pts_cam @ cam_mat.T + cam_pos

    fg_mask = (
        valid
        & (pts_world[..., 0] >= desk_x_range[0])
        & (pts_world[..., 0] <= desk_x_range[1])
        & (pts_world[..., 1] >= desk_y_range[0])
        & (pts_world[..., 1] <= desk_y_range[1])
        & (pts_world[..., 2] > desk_top_z + 0.008)
        & (pts_world[..., 2] < desk_top_z + 0.30)
    )
    labeled, n_labels = ndimage.label(fg_mask)
    clusters: list[dict[str, Any]] = []
    for idx in range(1, n_labels + 1):
        mask = labeled == idx
        n_pix = int(np.count_nonzero(mask))
        if n_pix < min_pixels:
            continue
        fg = pts_world[mask]
        c_vs, c_us = np.nonzero(mask)
        p05 = np.percentile(fg, 5, axis=0)
        p95 = np.percentile(fg, 95, axis=0)
        center_xy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
        size_x = max(0.02, float(p95[0] - p05[0]))
        size_y = max(0.02, float(p95[1] - p05[1]))
        height_z = max(0.015, float(p95[2] - desk_top_z))
        bbox_2d = [
            round(float(c_us.min()) / width, 4),
            round(float(c_vs.min()) / height, 4),
            round(float(c_us.max()) / width, 4),
            round(float(c_vs.max()) / height, 4),
        ]
        clusters.append(
            {
                "id": f"cluster_{idx}",
                "category": "unknown",
                "bbox_2d": bbox_2d,
                "est_pos_3d": [round(center_xy[0], 4), round(center_xy[1], 4), round(desk_top_z + height_z * 0.5, 4)],
                "est_xy": [round(center_xy[0], 4), round(center_xy[1], 4)],
                "est_size_xyz": [round(size_x, 4), round(size_y, 4), round(height_z, 4)],
                "est_grasp_z": round(desk_top_z + max(0.011, height_z * 0.50), 4),
                "num_points": n_pix,
            }
        )
    return clusters


def project_world_bbox_to_2d(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    center_xyz: list[float],
    half_extents: tuple[float, float, float],
    cam_name: str = "vlm_overhead_cam",
    width: int = 640,
    height: int = 480,
) -> list[float]:
    """仅用于无 VLM 离线演示模式下模拟 2D 检测框输入，以便独立测试深度反投影管线。"""
    fx, fy, cx, cy, cam_pos, cam_mat = _camera_params(model, data, cam_name, width, height)
    hx, hy, hz = half_extents
    corners = np.array([
        [center_xyz[0] + sx * hx, center_xyz[1] + sy * hy, center_xyz[2] + sz * hz]
        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
    ])
    pts_cam = (corners - cam_pos) @ cam_mat
    zs = -pts_cam[:, 2]
    us = cx + pts_cam[:, 0] * fx / np.maximum(zs, 1e-3)
    vs = cy - pts_cam[:, 1] * fy / np.maximum(zs, 1e-3)
    x1 = max(0.0, min(1.0, float(np.min(us)) / width))
    x2 = max(0.0, min(1.0, float(np.max(us)) / width))
    y1 = max(0.0, min(1.0, float(np.min(vs)) / height))
    y2 = max(0.0, min(1.0, float(np.max(vs)) / height))
    return [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)]
