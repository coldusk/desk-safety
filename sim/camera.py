"""MuJoCo 虚拟 RGB-D 相机模块：渲染桌面图像、深度图与 2D→3D 针孔反投影。"""
import io
import math

import mujoco
import numpy as np
from PIL import Image


def capture_rgbd(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    cam_name: str = "desk_cam",
    width: int = 960,
    height: int = 720,
) -> tuple[bytes, np.ndarray, np.ndarray, dict]:
    """渲染指定相机的 RGB PNG 字节、RGB numpy 数组、真实米制深度矩阵与相机参数。"""
    mujoco.mj_forward(model, data)
    cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
    if cam_id < 0:
        raise ValueError(f"相机不存在：{cam_name}")

    renderer = mujoco.Renderer(model, height=height, width=width)
    try:
        renderer.update_scene(data, camera=cam_name)
        rgb = renderer.render().copy()
        renderer.enable_depth_rendering()
        renderer.update_scene(data, camera=cam_name)
        depth = renderer.render().copy()
    finally:
        renderer.close()

    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    fovy_deg = float(model.cam_fovy[cam_id])
    fy = 0.5 * height / math.tan(math.radians(fovy_deg) * 0.5)
    cam_params = {
        "cam_name": cam_name,
        "width": width,
        "height": height,
        "fovy_deg": fovy_deg,
        "fx": fy,
        "fy": fy,
        "cx": width * 0.5,
        "cy": height * 0.5,
        "xpos": data.cam_xpos[cam_id].copy(),
        "xmat": data.cam_xmat[cam_id].reshape(3, 3).copy(),
    }
    return buf.getvalue(), rgb, depth, cam_params


def render_rgb_frame(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    renderer: mujoco.Renderer,
    cam_name: str = "overview_cam",
) -> np.ndarray:
    """复用已创建的 Renderer 快速渲染单帧 RGB（用于录制动画 GIF）。"""
    renderer.update_scene(data, camera=cam_name)
    return renderer.render().copy()


def pixel_to_world(u: float, v: float, depth_m: float, cam_params: dict) -> np.ndarray:
    """针孔相机反投影：将像素 (u, v) 与米制深度 depth_m 转为 3D 世界坐标 [x, y, z]。

    MuJoCo 相机坐标系约定：+X 向右，+Y 向上，-Z 为光轴前向。
    """
    fx, fy = cam_params["fx"], cam_params["fy"]
    cx, cy = cam_params["cx"], cam_params["cy"]
    x_cam = (u - cx) / fx * depth_m
    y_cam = -(v - cy) / fy * depth_m
    z_cam = -depth_m
    p_cam = np.array([x_cam, y_cam, z_cam], dtype=float)
    return cam_params["xpos"] + cam_params["xmat"] @ p_cam


def world_to_normalized_bbox(
    center_world: np.ndarray,
    half_extents: list[float],
    cam_params: dict,
) -> list[float] | None:
    """将 3D 物体包围盒投影回相机图像，生成归一化 [x1, y1, x2, y2]（用于离线真值可视化）。"""
    hx, hy, hz = half_extents
    corners = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                corners.append(center_world + np.array([sx * hx, sy * hy, sz * hz]))
    xmat_t = cam_params["xmat"].T
    xpos = cam_params["xpos"]
    fx, fy = cam_params["fx"], cam_params["fy"]
    cx, cy = cam_params["cx"], cam_params["cy"]
    w, h = cam_params["width"], cam_params["height"]
    us, vs = [], []
    for p in corners:
        pc = xmat_t @ (p - xpos)
        if pc[2] >= -0.05:
            continue
        depth = -pc[2]
        u = cx + fx * (pc[0] / depth)
        v = cy - fy * (pc[1] / depth)
        us.append(max(0.0, min(1.0, u / w)))
        vs.append(max(0.0, min(1.0, v / h)))
    if not us:
        return None
    x1, y1, x2, y2 = float(round(min(us), 4)), float(round(min(vs), 4)), float(round(max(us), 4)), float(round(max(vs), 4))
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]
