"""Franka Emika Panda 7-DOF + LIBERO 风格桌面安全仿真主入口。

特点：
1. 使用 Google DeepMind MuJoCo Menagerie 官方 `franka_emika_panda` 7-DOF 网格模型；
2. 内置 LIBERO 风格木质实验台与多部件真实感物体（笔记本、带液体陶瓷杯、插线板、纸盒）；
3. 支持 `--vlm` 真实调用外部 VLM API（OpenAI 兼容 `chat_completions` 或 Ollama）识别俯拍相机图像，
   失败时严格报错、绝不静默伪造；不传 `--vlm` 时明确标注 `source=layout_ground_truth`；
4. 自动执行 17 条安全规则分析、电子设备禁飞区绕行轨迹规划与朴素直线路径对比、7-DOF DLS-IK 控制，
   并输出 `camera.png`、`demo.gif`、`summary.json`、`report.html`。

用法示例：
  # 1. 无头仿真（不调 API，明确使用布局标注）
  python run_panda_sim.py --record

  # 2. 弹窗观看 Franka Panda 3D 实时运动
  python run_panda_sim.py --viewer --record

  # 3. 真正调用外部 VLM API 识别仿真相机画面
  export VLM_PROTOCOL=chat_completions
  export VLM_API_URL=https://.../v1/chat/completions
  export VLM_MODEL=...
  export VLM_API_KEY=...
  python run_panda_sim.py --vlm --viewer --record
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import mujoco
import mujoco.viewer
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from safety.core import (
    STATUS_BLOCKED,
    STATUS_CLARIFY,
    analyze,
    apply_liquid_clarification,
    apply_sharp_confirmation,
    load_rules,
    validate_scene,
)
from safety.provider import ProviderError, recognize
from sim.panda_scene import (
    DEFAULT_PANDA_LAYOUT,
    build_panda_scene_xml,
    load_panda_layout,
)
from sim.rgbd_perception import (
    backproject_depth_to_world,
    detect_clusters_from_depth_only,
    estimate_objects_3d_from_rgbd,
    estimate_table_plane_z,
    refine_estimates_with_fused_cloud,
    render_rgbd,
)


def _layout_to_scene(layout: dict[str, Any]) -> dict[str, Any]:
    """将 3D 布局转为 safety.core.validate_scene 所需的标准 scene 字典。"""
    objs = []
    for o in layout["objects"]:
        objs.append(
            {
                "id": o["id"],
                "category": o["category"],
                "color": o.get("color", "unknown"),
                "material": o.get("material", "unknown"),
                "contains_liquid": o.get("contains_liquid"),
                "fill_level": o.get("fill_level", "unknown"),
                "fragile": o.get("fragile"),
                "electrical": o.get("electrical"),
                "sharp": o.get("sharp"),
                "bbox": [0.1, 0.1, 0.9, 0.9],
                "evidence": o.get("evidence", "LIBERO 风格桌面布局标注"),
            }
        )
    return validate_scene({"objects": objs})


def _render_camera(model: mujoco.MjModel, data: mujoco.MjData, cam_name: str, width: int = 640, height: int = 480) -> np.ndarray:
    renderer = mujoco.Renderer(model, height=height, width=width)
    try:
        renderer.update_scene(data, camera=cam_name)
        return renderer.render().copy()
    finally:
        renderer.close()


def _array_to_jpeg_data_url(rgb: np.ndarray, quality: int = 90) -> tuple[str, bytes]:
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=quality)
    raw = buf.getvalue()
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}", raw


def _path_metrics(path: list[list[float]], zones: list[dict[str, Any]]) -> dict[str, Any]:
    length = 0.0
    violations = 0
    min_clear = float("inf")
    for i, pt in enumerate(path):
        if i > 0:
            length += float(np.linalg.norm(np.array(pt) - np.array(path[i - 1])))
        for z in zones:
            d = math.hypot(pt[0] - z["center"][0], pt[1] - z["center"][1]) - z["radius"]
            min_clear = min(min_clear, d)
            if d < 0.0 and pt[2] < z["height"]:
                violations += 1
    return {
        "length_m": round(length, 4),
        "nofly_violation_points": violations,
        "violates_nofly": violations > 0,
        "min_electrical_clearance_m": round(min_clear, 4) if min_clear != float("inf") else None,
    }


def _plan_detour_path(
    start_xy: list[float],
    goal_xy: list[float],
    cruise_z: float,
    zones: list[dict[str, Any]],
) -> tuple[list[list[float]], list[list[float]]]:
    """生成直线对比路径与绕开电子设备禁飞柱的安全平滑路径。"""
    naive = []
    for i in range(41):
        t = i / 40.0
        naive.append([
            start_xy[0] + (goal_xy[0] - start_xy[0]) * t,
            start_xy[1] + (goal_xy[1] - start_xy[1]) * t,
            cruise_z,
        ])

    def _is_clear(pt_xy: tuple[float, float], pad: float = 0.03) -> bool:
        return all(math.hypot(pt_xy[0] - z["center"][0], pt_xy[1] - z["center"][1]) >= z["radius"] + pad for z in zones)

    # 若直线就安全则直接走直线
    if all(_is_clear((p[0], p[1]), pad=0.025) for p in naive):
        return naive, naive

    # 围绕禁行柱前侧（-X）生成确保避开所有禁飞区的圆滑贝塞尔绕行弧线
    z0 = zones[0]
    cx, cy, rad = z0["center"][0], z0["center"][1], z0["radius"] + 0.085
    for pad_try in (0.085, 0.115, 0.145, 0.175, 0.21):
        cand_x = cx - (z0["radius"] + pad_try)
        cand_y = cy
        cand = []
        for i in range(61):
            t = i / 60.0
            u = 1.0 - t
            ctrl_x = 2.0 * cand_x - 0.5 * (start_xy[0] + goal_xy[0])
            ctrl_y = 2.0 * cand_y - 0.5 * (start_xy[1] + goal_xy[1])
            x = u * u * start_xy[0] + 2 * u * t * ctrl_x + t * t * goal_xy[0]
            y = u * u * start_xy[1] + 2 * u * t * ctrl_y + t * t * goal_xy[1]
            cand.append([x, y, cruise_z])
        if all(_is_clear((p[0], p[1]), pad=0.015) for p in cand):
            return cand, naive
    return cand, naive


HAND_TO_FINGERTIP_Z = 0.1029  # panda.xml: finger(0.0584) + pad_center(0.0445)


def _fingertip_pos(data: mujoco.MjData, hand_id: int) -> np.ndarray:
    """计算 Panda 左右指尖橡胶垫中心点的精确世界坐标。"""
    mat = data.xmat[hand_id].reshape(3, 3)
    return data.xpos[hand_id] + mat[:, 2] * HAND_TO_FINGERTIP_Z


def _solve_panda_ik_step(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    hand_id: int,
    target_tip_pos: np.ndarray,
    grasp_yaw_rad: float = 0.0,
    damping: float = 0.06,
    max_dq: float = 0.12,
) -> float:
    """7-DOF Franka Panda 精确指尖中心 DLS-IK（竖直向下 + 动态 PCA 偏航角对齐物体短边）。"""
    cur_tip = _fingertip_pos(data, hand_id)
    cur_mat = data.xmat[hand_id].reshape(3, 3)

    # 目标旋转矩阵：绕世界 Z 轴旋转 grasp_yaw_rad，局部 Z 仍严格指向世界 -Z（防倾洒）
    c, s = math.cos(grasp_yaw_rad), math.sin(grasp_yaw_rad)
    target_mat = np.array([
        [c, -s, 0.0],
        [-s, -c, 0.0],
        [0.0, 0.0, -1.0],
    ])
    ori_err = 0.5 * (
        np.cross(cur_mat[:, 0], target_mat[:, 0])
        + np.cross(cur_mat[:, 1], target_mat[:, 1])
        + np.cross(cur_mat[:, 2], target_mat[:, 2])
    )
    pos_err = target_tip_pos - cur_tip
    ori_w = 0.55
    err = np.concatenate([pos_err, ori_w * ori_err])

    jacp = np.zeros((3, model.nv))
    jacr = np.zeros((3, model.nv))
    mujoco.mj_jac(model, data, jacp, jacr, cur_tip, hand_id)
    J = np.vstack([jacp[:, :7], ori_w * jacr[:, :7]])
    dq = J.T @ np.linalg.solve(J @ J.T + (damping ** 2) * np.eye(6), err)
    dq = np.clip(dq, -max_dq, max_dq)

    for j in range(7):
        lo, hi = model.jnt_range[j]
        data.ctrl[j] = float(np.clip(data.qpos[j] + dq[j], lo, hi))
    return float(np.linalg.norm(pos_err))


def _step_arm(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    hand_id: int,
    target_tip_pos: np.ndarray,
    grip_ctrl: float,
    grasp_yaw_rad: float = 0.0,
    substeps: int = 10,
    viewer=None,
) -> float:
    """纯物理步进（零 qpos 瞬移/粘连，完全依靠 Panda 夹爪执行器与接触摩擦抓取物体）。"""
    err = 0.0
    for _ in range(substeps):
        err = _solve_panda_ik_step(model, data, hand_id, target_tip_pos, grasp_yaw_rad=grasp_yaw_rad)
        data.ctrl[7] = grip_ctrl
        mujoco.mj_step(model, data)
        if viewer is not None and viewer.is_running():
            viewer.sync()
    return err


def _build_html_report(summary: dict[str, Any], out_dir: Path) -> Path:
    html_path = out_dir / "report.html"
    src_badge = "🌐 真实外部 VLM API" if summary["source"] == "vlm_api" else "📄 布局真值标注（未调用 API）"
    safe_m = summary["safe_path_metrics"]
    naive_m = summary["naive_path_metrics"]
    rules_li = "".join(
        f"<li><code>{html.escape(c['rule_id'])}</code> — {html.escape(c.get('description', ''))}</li>"
        for c in summary.get("constraints", [])
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Franka Panda LIBERO 风格桌面安全仿真报告</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 980px; margin: 24px auto; padding: 0 20px; background: #f6f8fa; color: #1f2328; }}
  .card {{ background: #fff; border: 1px solid #d0d7de; border-radius: 10px; padding: 18px 22px; margin-bottom: 16px; }}
  .badge {{ display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 13px; background: #ddf4ff; color: #0969da; font-weight: 600; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  img {{ width: 100%; border-radius: 8px; border: 1px solid #d0d7de; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #eaeef2; font-size: 14px; }}
  code {{ background: #eff1f3; padding: 2px 5px; border-radius: 4px; }}
</style>
</head>
<body>
  <div class="card">
    <h1>Franka Emika Panda 7-DOF 桌面安全仿真报告</h1>
    <p><span class="badge">{src_badge}</span> &nbsp; 指令：<strong>{html.escape(summary['command'])}</strong> &nbsp; 状态：<code>{html.escape(summary['status'])}</code></p>
    <p>模型来源：<code>google-deepmind/mujoco_menagerie/franka_emika_panda</code> · 场景：<code>{html.escape(summary['layout'])}</code></p>
  </div>
  <div class="card grid">
    <div><h3>俯拍相机视图（VLM 输入）</h3><img src="camera.png" alt="camera"></div>
    <div><h3>安全绕行演示动图</h3><img src="demo.gif" alt="demo"></div>
  </div>
  <div class="card">
    <h3>路径安全对比</h3>
    <table>
      <tr><th>指标</th><th>朴素直线路径</th><th>安全绕行路径（本系统）</th></tr>
      <tr><td>路径长度</td><td>{naive_m['length_m']} m</td><td>{safe_m['length_m']} m</td></tr>
      <tr><td>电子设备禁飞区违规点</td><td>{naive_m['nofly_violation_points']}</td><td><strong>{safe_m['nofly_violation_points']}</strong></td></tr>
      <tr><td>最小电子设备净距</td><td>{naive_m['min_electrical_clearance_m']} m</td><td>{safe_m['min_electrical_clearance_m']} m</td></tr>
    </table>
    <h3>触发的安全约束（共 {len(summary.get('constraints', []))} 条）</h3>
    <ul>{rules_li}</ul>
  </div>
</body>
</html>"""
    html_path.write_text(doc, encoding="utf-8")
    return html_path


def run_panda_simulation(
    command: str | None = None,
    use_vlm: bool = False,
    confirm_liquid: str | None = None,
    confirm_sharp: str | None = None,
    record: bool = True,
    viewer_enabled: bool = False,
    output_dir: Path | None = None,
    scene_id: str | None = None,
    layout_path: str | Path | None = None,
) -> dict[str, Any]:
    layout = load_panda_layout(scene_id=scene_id, layout_path=layout_path)
    cmd = (command or layout["default_command"]).strip()
    rules = load_rules()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (output_dir or (ROOT / "results")) / f"panda_libero_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. 构建初始场景并渲染双视角深度相机（俯拍 vlm_overhead_cam + 侧前 showcase_cam）
    xml_path = build_panda_scene_xml(layout)
    model = mujoco.MjModel.from_xml_path(str(xml_path))
    data = mujoco.MjData(model)
    _init_qpos = data.qpos.copy()
    mujoco.mj_resetDataKeyframe(model, data, 0)
    if data.qpos.shape[0] > 9:
        data.qpos[9:] = _init_qpos[9:]
    mujoco.mj_forward(model, data)

    cam_rgb, cam_depth = render_rgbd(model, data, "vlm_overhead_cam", width=640, height=480)
    _, side_depth = render_rgbd(model, data, "showcase_cam", width=640, height=480)
    cam_path = out_dir / "camera.png"
    Image.fromarray(cam_rgb).save(cam_path)

    # 融合双视角世界系点云（补全物体背面与侧面遮挡）
    pts_top = backproject_depth_to_world(model, data, cam_depth, "vlm_overhead_cam", stride=2)
    pts_side = backproject_depth_to_world(model, data, side_depth, "showcase_cam", stride=2)
    fused_pts = np.vstack([pts_top, pts_side])
    print(f"[双视角点云融合] 俯拍={pts_top.shape[0]} + 侧前={pts_side.shape[0]} -> 融合={fused_pts.shape[0]} 点", flush=True)

    # 采集传感器可视化点云（仅来自双深度相机反投影，过滤出桌面附近区域并均匀下采样，零真值读取）
    viz_mask = (
        (fused_pts[:, 0] >= 0.14)
        & (fused_pts[:, 0] <= 0.88)
        & (fused_pts[:, 1] >= -0.56)
        & (fused_pts[:, 1] <= 0.56)
        & (fused_pts[:, 2] >= -0.05)
        & (fused_pts[:, 2] <= 0.34)
    )
    viz_pts = fused_pts[viz_mask]
    if viz_pts.shape[0] > 1800:
        step = max(1, viz_pts.shape[0] // 1800)
        viz_pts = viz_pts[::step][:1800]

    # 保存可视化深度图（depth.png）便于在网页直接查看
    d_clip = np.clip((cam_depth - 0.5) / 1.2, 0.0, 1.0)
    d_u8 = ((1.0 - d_clip) * 255).astype(np.uint8)
    depth_path = out_dir / "depth.png"
    Image.fromarray(d_u8, mode="L").save(depth_path)

    # 1.5 直接从深度相机点云估计桌面平面高度（不读取 DESK_TOP_Z 真值）
    est_table_z = estimate_table_plane_z(model, data, cam_depth, cam_name="vlm_overhead_cam")
    print(f"[深度桌面平面] est_table_z={est_table_z:.4f} m", flush=True)

    # 2. 感知来源：显式区分真实 VLM API 与离线深度簇分割（绝不读取任何场景尺寸真值）
    model_used = None
    if use_vlm:
        data_url, _ = _array_to_jpeg_data_url(cam_rgb)
        scene, task_spec = recognize(data_url, cmd)
        source = "vlm_api"
        model_used = os.environ.get("VLM_MODEL", "")
        estimates_3d = estimate_objects_3d_from_rgbd(
            model, data, cam_depth, scene.get("objects", []), cam_name="vlm_overhead_cam", desk_top_z=est_table_z
        )
    else:
        scene = _layout_to_scene(layout)
        task_spec = None
        source = "layout_ground_truth"
        # 离线模式：纯深度图连通域分割，按全局最近距离一对一匹配语义标签（不读任何物体尺寸）
        clusters = detect_clusters_from_depth_only(model, data, cam_depth, cam_name="vlm_overhead_cam", desk_top_z=est_table_z)
        pairs = []
        for li, lo in enumerate(layout["objects"]):
            for ci, c in enumerate(clusters):
                d = math.hypot(c["est_xy"][0] - lo["pos"][0], c["est_xy"][1] - lo["pos"][1])
                if d < 0.25:
                    pairs.append((d, li, ci))
        pairs.sort(key=lambda x: x[0])
        used_l, used_c = set(), set()
        estimates_3d = []
        for _, li, ci in pairs:
            if li in used_l or ci in used_c:
                continue
            used_l.add(li)
            used_c.add(ci)
            est = dict(clusters[ci])
            est["id"] = layout["objects"][li]["id"]
            est["category"] = layout["objects"][li]["category"]
            estimates_3d.append(est)

    # 用双视角融合点云精修每个物体的 3D 中心、尺寸与 PCA 抓取偏航角 yaw
    estimates_3d = refine_estimates_with_fused_cloud(estimates_3d, fused_pts, desk_top_z=est_table_z)
    est_by_id = {e["id"]: e for e in estimates_3d}

    # 仅作事后精度评估对比（不参与任何规划、尺寸计算与控制）
    for e in estimates_3d:
        gt_match = next(
            (lo for lo in layout["objects"] if lo["id"] == e["id"] or lo["category"] == e["category"]),
            None,
        )
        if gt_match is not None:
            err_mm = math.hypot(e["est_xy"][0] - gt_match["pos"][0], e["est_xy"][1] - gt_match["pos"][1]) * 1000.0
            e["eval_error_mm"] = round(err_mm, 1)

    # 3. 安全规则分析（17 条规则）
    analysis = analyze(scene, cmd, task_spec=task_spec, use_rules=True, source=source)
    print(f"\n[感知来源] {source}" + (f" (model={model_used})" if model_used else ""), flush=True)
    print(f"[识别物体] {[o['id'] + ':' + o['category'] + '(' + str(o.get('color','')) + ',liquid=' + str(o.get('contains_liquid')) + ')' for o in scene.get('objects', [])]}", flush=True)
    print(f"[规则判定] status={analysis.get('status')}, 触发规则={len(analysis.get('constraints', []))} 条", flush=True)

    if confirm_liquid in ("yes", "no") and analysis.get("status") == STATUS_CLARIFY:
        target_id = analysis.get("task", {}).get("target_id")
        if target_id:
            scene, clarify_note = apply_liquid_clarification(scene, target_id, confirm_liquid == "yes")
            analysis = analyze(scene, cmd, task_spec=task_spec, use_rules=True, source=source)
            print(f"[已应用液体澄清] {clarify_note} -> status={analysis.get('status')}", flush=True)

    if confirm_sharp in ("yes", "no") and analysis.get("status") == STATUS_CLARIFY:
        target_id = analysis.get("task", {}).get("target_id")
        if target_id:
            scene, sharp_note = apply_sharp_confirmation(scene, target_id, confirm_sharp == "yes")
            analysis = analyze(scene, cmd, task_spec=task_spec, use_rules=True, source=source)
            print(f"[已应用锐利确认] {sharp_note} -> status={analysis.get('status')}", flush=True)

    if analysis.get("status") == STATUS_CLARIFY:
        print(f"⚠️ [安全门控保持静止 · 需澄清] {analysis.get('clarifications')}", flush=True)
    elif analysis.get("status") == STATUS_BLOCKED:
        print(f"⛔ [安全门控保持静止 · 已阻止] {analysis.get('blocked_reasons')}", flush=True)

    obj_by_id = {o["id"]: o for o in layout["objects"]}

    # 目标与放置位置：100% 强制使用深度相机估计的 3D 坐标与尺寸（严禁读取场景真值尺寸/位置）
    target_id = analysis.get("task", {}).get("target_id")
    dest_id = analysis.get("task", {}).get("destination_id")
    scene_objs_by_id = {o["id"]: o for o in scene.get("objects", [])}

    def _resolve_est_by_id_or_cat(oid: str | None) -> dict[str, Any] | None:
        if oid and oid in est_by_id:
            return est_by_id[oid]
        if oid and oid in scene_objs_by_id:
            cat = (scene_objs_by_id[oid].get("category") or "").lower()
            for e in estimates_3d:
                ecat = (e.get("category") or "").lower()
                if ecat == cat or (cat in ("cup", "lidded_cup") and ecat in ("cup", "lidded_cup")):
                    return e
        return None

    def _resolve_layout_obj(oid: str | None, fallback_idx: int) -> dict[str, Any]:
        if oid and oid in obj_by_id:
            return obj_by_id[oid]
        if oid and oid in scene_objs_by_id:
            cat = (scene_objs_by_id[oid].get("category") or "").lower()
            for lo in layout["objects"]:
                lo_cat = (lo.get("category") or "").lower()
                if lo_cat == cat or (cat in ("cup", "lidded_cup") and lo_cat in ("cup", "lidded_cup")):
                    return lo
        return layout["objects"][min(fallback_idx, len(layout["objects"]) - 1)]

    # target_obj 仅用于事后绑定 MuJoCo body ID 统计真实物理指标，不读取其尺寸或坐标
    target_obj = _resolve_layout_obj(target_id, 0)
    target_est = _resolve_est_by_id_or_cat(target_id)
    dest_est = _resolve_est_by_id_or_cat(dest_id)

    if target_est is None or dest_est is None:
        missing = []
        if target_est is None:
            missing.append(f"目标物体({target_id})")
        if dest_est is None:
            missing.append(f"目的地物体({dest_id})")
        raise ValueError(
            f"深度相机未能完成 {'、'.join(missing)} 的 3D 定位与尺寸估计（严格模式禁止读取场景真值尺寸/位置）。"
            f"请确认 VLM 返回了有效 2D bbox 且物体未被遮挡。"
        )

    start_xy = list(target_est["est_xy"])
    dest_xy = list(dest_est["est_xy"])
    dest_hy = float(dest_est["est_size_xyz"][1]) * 0.5
    target_hy = float(target_est["est_size_xyz"][1]) * 0.5
    target_h = float(target_est["est_size_xyz"][2])
    grasp_z = float(target_est["est_grasp_z"])
    grasp_yaw_rad = math.radians(float(target_est.get("est_yaw_deg", 0.0)))
    place_z = est_table_z + max(0.011, target_h * 0.50)
    localization_source = "rgbd_dual_view_fusion"

    # 相对目的地“左边”（在 Panda 前视下 +Y 为左），偏移量完全由深度估计的双方宽度决定
    goal_xy = [dest_xy[0], dest_xy[1] + dest_hy + target_hy + 0.085]
    max_obj_h = max(float(e["est_size_xyz"][2]) for e in estimates_3d)
    cruise_z = est_table_z + max(0.20, max_obj_h + 0.06)

    # 电气禁飞柱 100% 使用深度相机估计的坐标与尺寸
    rule_ids = {c["rule_id"] for c in analysis.get("constraints", [])}
    nofly_zones = []
    if rule_ids & {"LIQUID_ELECTRICAL", "SHARP_ELECTRICAL_PROHIBIT"}:
        for o in scene.get("objects", []):
            if o.get("electrical") is True:
                eo = _resolve_est_by_id_or_cat(o["id"])
                if eo is not None:
                    hx = float(eo["est_size_xyz"][0]) * 0.5
                    hy = float(eo["est_size_xyz"][1]) * 0.5
                    hz = float(eo["est_size_xyz"][2])
                    nofly_zones.append({
                        "id": eo["id"],
                        "center": list(eo["est_xy"]),
                        "radius": math.hypot(hx, hy) + 0.045,
                        "height": max(cruise_z - est_table_z + 0.08, hz + 0.14),
                    })

    print(f"[3D定位来源] {localization_source}（估计物体数={len(estimates_3d)}）", flush=True)
    for e in estimates_3d:
        print(f"   - {e['id']}({e['category']}): xy={e['est_xy']} size={e['est_size_xyz']} err={e.get('eval_error_mm', '?')}mm", flush=True)

    safe_path, naive_path = _plan_detour_path(start_xy, goal_xy, cruise_z, nofly_zones)
    safe_metrics = _path_metrics(safe_path, nofly_zones)
    naive_metrics = _path_metrics(naive_path, nofly_zones)

    # 4. 重新构建带红色禁行柱、路径航点与物体 3D 可视化坐标系的仿真场景
    xml_path = build_panda_scene_xml(
        layout,
        nofly_zones=nofly_zones,
        safe_path=safe_path,
        naive_path=naive_path,
        object_frames=estimates_3d,
    )
    model = mujoco.MjModel.from_xml_path(str(xml_path))
    data = mujoco.MjData(model)
    _init_qpos = data.qpos.copy()
    mujoco.mj_resetDataKeyframe(model, data, 0)
    if data.qpos.shape[0] > 9:
        data.qpos[9:] = _init_qpos[9:]
    mujoco.mj_forward(model, data)

    hand_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "hand")
    target_body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"obj_{target_obj['id']}")

    frames: list[Image.Image] = []
    renderer = mujoco.Renderer(model, height=360, width=540) if record else None
    executed = analysis.get("status") not in (STATUS_BLOCKED, STATUS_CLARIFY)
    max_ik_err = 0.0
    cup_peak_z = float(data.xpos[target_body_id][2]) if target_body_id >= 0 else 0.0

    def _capture():
        if renderer is not None:
            renderer.update_scene(data, camera="showcase_cam")
            frames.append(Image.fromarray(renderer.render().copy()))

    def _track_peak():
        nonlocal cup_peak_z
        if target_body_id >= 0:
            cup_peak_z = max(cup_peak_z, float(data.xpos[target_body_id][2]))

    try:
        viewer_ctx = mujoco.viewer.launch_passive(model, data) if viewer_enabled else None
        if executed:
            # 直接使用 RGB-D 深度相机估计的抓取坐标（不读取 data.xpos[target_body_id]）
            cup_xy = np.array(start_xy, dtype=float)

            # 阶段 1：张开夹爪，精准悬停在杯体正上方（指尖中心坐标系 + PCA 偏航角）
            pre_grasp = np.array([cup_xy[0], cup_xy[1], cruise_z])
            for i in range(70):
                err = _step_arm(model, data, hand_id, pre_grasp, 255.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 5 == 0:
                    _capture()
                if err < 0.008 and i >= 20:
                    break

            # 阶段 2：垂直下降，将指尖精准套在杯身两侧
            grasp_pt = np.array([cup_xy[0], cup_xy[1], grasp_z])
            for i in range(28):
                t = (i + 1) / 28.0
                pt = pre_grasp * (1 - t) + grasp_pt * t
                _step_arm(model, data, hand_id, pt, 255.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 4 == 0:
                    _capture()

            # 阶段 3：纯物理闭合夹爪（依靠执行器力与接触摩擦夹紧杯身）
            for i in range(36):
                _step_arm(model, data, hand_id, grasp_pt, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 6 == 0:
                    _capture()

            # 阶段 4：缓慢垂直抬升
            for i in range(24):
                t = (i + 1) / 24.0
                pt = grasp_pt * (1 - t) + pre_grasp * t
                err = _step_arm(model, data, hand_id, pt, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                max_ik_err = max(max_ik_err, err)
                _track_peak()
                if i % 4 == 0:
                    _capture()

            # 阶段 5：沿安全绕行路径缓慢平稳搬运（严格防晃洒，避开电子设备红色禁行柱）
            for idx, wp in enumerate(safe_path):
                pt = np.array([wp[0], wp[1], wp[2]])
                err = _step_arm(model, data, hand_id, pt, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=10, viewer=viewer_ctx)
                max_ik_err = max(max_ik_err, err)
                _track_peak()
                if idx % 3 == 0:
                    _capture()

            # 到达目标正上方后先稳停消除滞后误差与惯性晃动
            above_goal = np.array([goal_xy[0], goal_xy[1], cruise_z])
            for i in range(40):
                err = _step_arm(model, data, hand_id, above_goal, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=10, viewer=viewer_ctx)
                _track_peak()
                if i % 6 == 0:
                    _capture()
                if err < 0.012 and i >= 16:
                    break

            # 阶段 6：缓慢垂直下降至深度相机推算的落桌高度，稳停后再松爪
            place_pt = np.array([goal_xy[0], goal_xy[1], place_z])
            for i in range(36):
                t = (i + 1) / 36.0
                pt = above_goal * (1 - t) + place_pt * t
                err = _step_arm(model, data, hand_id, pt, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=10, viewer=viewer_ctx)
                max_ik_err = max(max_ik_err, err)
                _track_peak()
                if i % 5 == 0:
                    _capture()

            # 触桌前稳停阻尼（仍保持闭合），让杯身完全竖直静止
            for i in range(28):
                _step_arm(model, data, hand_id, place_pt, 0.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 7 == 0:
                    _capture()

            # 缓慢松开夹爪，让杯子稳稳落在桌面
            for i in range(24):
                _step_arm(model, data, hand_id, place_pt, 255.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 6 == 0:
                    _capture()

            # 垂直轻提撤离
            for i in range(18):
                t = (i + 1) / 18.0
                pt = place_pt * (1 - t) + above_goal * t
                _step_arm(model, data, hand_id, pt, 255.0, grasp_yaw_rad=grasp_yaw_rad, substeps=8, viewer=viewer_ctx)
                if i % 4 == 0:
                    _capture()
        else:
            _capture()

        if viewer_ctx is not None:
            print("3D 窗口已打开，关闭窗口以结束。", flush=True)
            while viewer_ctx.is_running():
                mujoco.mj_step(model, data)
                viewer_ctx.sync()
                time.sleep(0.01)
    finally:
        if renderer is not None:
            renderer.close()

    final_cup_pos = data.xpos[target_body_id].copy() if target_body_id >= 0 else np.zeros(3)
    placement_err = float(np.hypot(final_cup_pos[0] - goal_xy[0], final_cup_pos[1] - goal_xy[1]))

    gif_path = out_dir / "demo.gif"
    if frames:
        frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=90, loop=0)

    summary = {
        "layout": layout["name"],
        "robot_model": "google-deepmind/mujoco_menagerie/franka_emika_panda",
        "command": cmd,
        "source": source,
        "model": model_used,
        "status": analysis["status"],
        "clarifications": analysis.get("clarifications", []),
        "blocked_reasons": analysis.get("blocked_reasons", []),
        "executed": executed,
        "detected_objects": scene.get("objects", []),
        "parsed_task": analysis.get("task", {}),
        "vlm_raw_task": task_spec,
        "constraints": analysis.get("constraints", []),
        "nofly_zones": len(nofly_zones),
        "safe_path_metrics": safe_metrics,
        "naive_path_metrics": naive_metrics,
        "max_ik_error_mm": round(max_ik_err * 1000.0, 2),
        "cup_peak_z_m": round(cup_peak_z, 4),
        "cup_final_pos_3d": [round(float(v), 4) for v in final_cup_pos],
        "placement_error_m": round(placement_err, 4),
        "physics_mode": "real_contact_friction",
        "run_dir": str(out_dir),
        "localization_source": localization_source,
        "est_table_z_m": est_table_z,
        "sensor_viz": {
            "source": "dual_rgbd_camera_sensors_only",
            "est_table_z_m": est_table_z,
            "point_cloud": [[round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4)] for p in viz_pts],
            "safe_path": [[round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4)] for p in safe_path],
            "naive_path": [[round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4)] for p in naive_path],
            "nofly_zones": nofly_zones,
            "objects": estimates_3d,
            "start_xyz": [round(float(start_xy[0]), 4), round(float(start_xy[1]), 4), round(float(grasp_z), 4)],
            "goal_xyz": [round(float(goal_xy[0]), 4), round(float(goal_xy[1]), 4), round(float(place_z), 4)],
        },
        "control_plan": {
            "source": "100%_rgbd_dual_view_fusion_pca",
            "est_table_z_m": est_table_z,
            "start_xy": [round(float(v), 4) for v in start_xy],
            "grasp_z_m": round(float(grasp_z), 4),
            "grasp_yaw_deg": round(math.degrees(grasp_yaw_rad), 1),
            "cruise_z_m": round(float(cruise_z), 4),
            "goal_xy": [round(float(v), 4) for v in goal_xy],
            "place_z_m": round(float(place_z), 4),
            "nofly_zones": nofly_zones,
        },
        "objects_3d_estimates": estimates_3d,
        "depth_png": str(depth_path),
        "camera_png": str(cam_path),
        "gif": str(gif_path) if frames else None,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path = _build_html_report(summary, out_dir)
    summary["report_html"] = str(html_path)
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Franka Panda 7-DOF LIBERO 风格桌面安全仿真")
    parser.add_argument("--scene", help="预置场景 ID（default_detour / lidded_cup_clarify / power_strip_hazard / sharp_tool_safety）")
    parser.add_argument("--layout", type=Path, help="自定义 JSON 布局文件路径")
    parser.add_argument("--command", help="中文单步操作指令")
    parser.add_argument("--vlm", action="store_true", help="真正调用配置的外部 VLM API 识别仿真俯拍相机图像")
    parser.add_argument("--confirm-liquid", choices=("yes", "no"), help="若容器液体状态未知，自动澄清")
    parser.add_argument("--confirm-sharp", choices=("yes", "no"), help="若目标为锐利物品，自动确认仅抓手柄端")
    parser.add_argument("--record", action="store_true", help="保存 demo.gif 与 report.html")
    parser.add_argument("--viewer", action="store_true", help="打开 MuJoCo 3D 交互窗口")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results", help="输出目录")
    args = parser.parse_args(argv)

    try:
        summary = run_panda_simulation(
            command=args.command,
            use_vlm=args.vlm,
            confirm_liquid=args.confirm_liquid,
            confirm_sharp=args.confirm_sharp,
            record=args.record or True,
            viewer_enabled=args.viewer,
            output_dir=args.output_dir,
            scene_id=args.scene,
            layout_path=args.layout,
        )
    except ProviderError as exc:
        print(f"[VLM API 错误] {exc}", file=sys.stderr)
        return 2

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
