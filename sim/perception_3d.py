"""感知与 3D 坐标对齐模块：衔接虚拟相机、desk-safety 规则引擎与深度反投影。"""
import base64
import math
import os
import sys

import mujoco
import numpy as np

from safety.core import (
    analyze,
    apply_liquid_clarification,
    apply_sharp_confirmation,
    get_pending_liquid_target,
    get_pending_sharp_target,
)
from safety.provider import recognize
from sim.camera import capture_rgbd, pixel_to_world, world_to_normalized_bbox


def _body_world_pose(model: mujoco.MjModel, data: mujoco.MjData, oid: str) -> np.ndarray | None:
    bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"obj_{oid}")
    if bid < 0:
        return None
    return data.xpos[bid].copy()


def _offline_scene_from_layout(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    placed_objects: list[dict],
    cam_params: dict,
) -> dict:
    """从布局真值生成标准 desk-safety 场景 JSON（含投影归一化 bbox）。"""
    objs = []
    for item in placed_objects:
        raw = dict(item["raw"])
        oid = item["id"]
        pos3d = _body_world_pose(model, data, oid)
        wsize = item.get("world_size") or item["spec"]["size"]
        bbox = world_to_normalized_bbox(pos3d, wsize, cam_params) if pos3d is not None else None
        entry = {
            "id": oid,
            "category": raw.get("category", "box"),
            "color": raw.get("color", "unknown"),
            "material": raw.get("material", "unknown"),
            "contains_liquid": raw.get("contains_liquid"),
            "fill_level": raw.get("fill_level", "unknown"),
            "fragile": raw.get("fragile"),
            "electrical": raw.get("electrical"),
            "sharp": raw.get("sharp"),
            "evidence": raw.get("evidence", "仿真场景真值标注"),
        }
        if bbox is not None:
            entry["bbox"] = bbox
        objs.append(entry)
    return {"objects": objs}


def align_detected_objects_to_3d(
    result: dict,
    depth: np.ndarray,
    cam_params: dict,
    model: mujoco.MjModel,
    data: mujoco.MjData,
    placed_objects: list[dict],
) -> dict[str, dict]:
    """将 desk-safety 识别结果中的每个物体通过深度图反投影对齐到仿真 3D 物体。"""
    sim_bodies = []
    for item in placed_objects:
        oid = item["id"]
        pos = _body_world_pose(model, data, oid)
        if pos is not None:
            sim_bodies.append({
                "sim_id": oid,
                "category": item["raw"].get("category", "box"),
                "pos_3d": pos,
                "size": item.get("world_size") or item["spec"]["size"],
                "local_size": item["spec"]["size"],
                "rot_deg": item.get("rot_deg") or [0.0, 0.0, 0.0],
                "grasp_ratio": item["spec"]["grasp_ratio"],
                "grasp_offset_local": item["spec"].get("grasp_offset_local") or [0.0, 0.0, 0.0],
                "body_name": f"obj_{oid}",
            })

    aligned: dict[str, dict] = {}
    used_sim_ids = set()
    h, w = depth.shape

    for obj in result["scene"]["objects"]:
        det_id = obj["id"]
        det_cat = obj["category"]
        depth_proj = None

        bbox = obj.get("bbox")
        if bbox and len(bbox) == 4:
            u = int(round(((bbox[0] + bbox[2]) * 0.5) * (w - 1)))
            v = int(round(((bbox[1] + bbox[3]) * 0.5) * (h - 1)))
            u = max(0, min(w - 1, u))
            v = max(0, min(h - 1, v))
            # 取中心 5x5 邻域中位数深度，抵抗边缘噪声
            patch = depth[max(0, v - 2):min(h, v + 3), max(0, u - 2):min(w, u + 3)]
            valid = patch[(patch > 0.05) & (patch < 5.0)]
            if valid.size > 0:
                depth_proj = pixel_to_world(float(u), float(v), float(np.median(valid)), cam_params)

        # 优先按同名 ID 精确对齐，其次按同类 + 深度反投影距离最近匹配
        match = next((b for b in sim_bodies if b["sim_id"] == det_id and b["sim_id"] not in used_sim_ids), None)
        if match is None:
            same_cat = [b for b in sim_bodies if b["category"] == det_cat and b["sim_id"] not in used_sim_ids]
            candidates = same_cat or [b for b in sim_bodies if b["sim_id"] not in used_sim_ids]
            if candidates:
                if depth_proj is not None:
                    match = min(candidates, key=lambda b: float(np.linalg.norm(b["pos_3d"][:2] - depth_proj[:2])))
                else:
                    match = candidates[0]

        if match is not None:
            used_sim_ids.add(match["sim_id"])
            err_m = float(np.linalg.norm(match["pos_3d"] - depth_proj)) if depth_proj is not None else 0.0
            aligned[det_id] = {
                "det_id": det_id,
                "sim_id": match["sim_id"],
                "body_name": match["body_name"],
                "category": det_cat,
                "pos_3d": match["pos_3d"].copy(),
                "size": list(match["size"]),
                "local_size": list(match["local_size"]),
                "rot_deg": list(match["rot_deg"]),
                "grasp_ratio": match["grasp_ratio"],
                "grasp_offset_local": list(match["grasp_offset_local"]),
                "depth_proj_3d": depth_proj.tolist() if depth_proj is not None else None,
                "alignment_error_m": round(err_m, 4),
            }
    return aligned


def resolve_pre_motion_confirmations(
    result: dict,
    command: str,
    *,
    task_spec=None,
    use_rules: bool = True,
    source: str = "sim_ground_truth",
    confirm_liquid: str | None = None,
    confirm_sharp: str | None = None,
    interactive: bool = False,
) -> dict:
    """机械臂运动前的人工确认闭环（支持液体未知容器二次澄清 + 锐利物品仅抓手柄安全确认）。"""
    notes: list[str] = list(result.get("human_clarifications") or [])

    pending = get_pending_liquid_target(result)
    confirmed_val = None
    if pending:
        if confirm_liquid in ("yes", "no"):
            confirmed_val = confirm_liquid == "yes"
        elif interactive:
            print(
                "\n============================================================\n"
                "⚠️ [机械臂运动前 · 液体状态二次澄清]\n"
                f"目标物体：{pending['object_id']} ({pending['category']})\n"
                f"视觉依据：{pending['evidence']}\n"
                "由于容器盖着盖子或内部不可见，机械臂在开始运动前需要您确认杯内是否有水：\n"
                "  [y] 含液体（生成防洒竖直约束 + 电子设备上方红色禁行柱，绕行搬运）\n"
                "  [n] 空杯/不含液体（取消液体禁行约束，按普通易碎物体搬运）\n"
                "  [直接回车] 暂不确认（机械臂保持静止，取消运动）\n"
                "============================================================\n"
                "请输入 y / n：",
                file=sys.stderr,
                end="",
                flush=True,
            )
            ans = sys.stdin.readline().strip().lower()
            if ans in ("y", "yes", "是", "1"):
                confirmed_val = True
            elif ans in ("n", "no", "否", "0"):
                confirmed_val = False
    if pending and confirmed_val is not None:
        clarified_scene, note = apply_liquid_clarification(
            result["scene"], pending["object_id"], confirmed_val
        )
        result = analyze(clarified_scene, command, task_spec, use_rules=use_rules, source=source)
        notes.append(note)

    pending_sharp = get_pending_sharp_target(result)
    sharp_ok = None
    if pending_sharp:
        if confirm_sharp in ("yes", "no"):
            sharp_ok = confirm_sharp == "yes"
        elif interactive:
            print(
                "\n============================================================\n"
                "⚠️ [机械臂运动前 · 锐利物品安全确认]\n"
                f"目标物体：{pending_sharp['object_id']} ({pending_sharp['category']})\n"
                f"视觉依据：{pending_sharp['evidence']}\n"
                "检测到锋利边缘！请确认是否启用仅抓手柄端 + 限速 + 电子/易碎品绕行策略：\n"
                "  [y] 确认安全（机械臂将自动对齐手柄端抓取，并绕开电子设备与易碎品）\n"
                "  [n / 直接回车] 取消（机械臂保持静止）\n"
                "============================================================\n"
                "请输入 y / n：",
                file=sys.stderr,
                end="",
                flush=True,
            )
            ans = sys.stdin.readline().strip().lower()
            if ans in ("y", "yes", "是", "1"):
                sharp_ok = True
            elif ans in ("n", "no", "否", "0"):
                sharp_ok = False
    if pending_sharp and sharp_ok is True:
        confirmed_scene, note = apply_sharp_confirmation(
            result["scene"], pending_sharp["object_id"], True
        )
        result = analyze(confirmed_scene, command, task_spec, use_rules=use_rules, source=source)
        notes.append(note)

    if notes:
        result["human_clarifications"] = notes
    if source == "vlm_inference" and os.environ.get("VLM_MODEL"):
        result["model"] = os.environ.get("VLM_MODEL")
    return result


def perceive_and_analyze(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    placed_objects: list[dict],
    command: str,
    *,
    use_vlm: bool = False,
    confirm_liquid: str | None = None,
    confirm_sharp: str | None = None,
    interactive: bool = False,
    use_rules: bool = True,
) -> dict:
    """拍取虚拟相机 RGB-D 图像 → 调用 desk-safety 规则分析 → 运动前二次确认 → 对齐 3D 坐标。"""
    rgb_png, rgb_np, depth, cam_params = capture_rgbd(model, data, cam_name="desk_cam")

    task_spec = None
    if use_vlm:
        data_url = "data:image/png;base64," + base64.b64encode(rgb_png).decode("ascii")
        scene, task_spec = recognize(data_url, command)
        source = "vlm_inference"
    else:
        scene = _offline_scene_from_layout(model, data, placed_objects, cam_params)
        source = "sim_ground_truth"

    result = analyze(scene, command, task_spec, use_rules=use_rules, source=source)
    result = resolve_pre_motion_confirmations(
        result, command, task_spec=task_spec, use_rules=use_rules, source=source,
        confirm_liquid=confirm_liquid, confirm_sharp=confirm_sharp, interactive=interactive,
    )

    objects_3d = align_detected_objects_to_3d(result, depth, cam_params, model, data, placed_objects)
    return {
        "rgb_png": rgb_png,
        "depth": depth,
        "cam_params": cam_params,
        "result": result,
        "objects_3d": objects_3d,
    }
