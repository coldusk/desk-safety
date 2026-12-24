"""结构化 3D 世界状态与具身 Agent 工具接口（ACI，纯标准库）。

设计来源：
- RUA World 实时结构化感知服务：用紧凑 3D 实例 JSON 替代慢速逐帧 RGB 图像解析；
- Furret Agent ACI 工具层：提供 instance_map_snapshot、check_motion_safety、
  apply_clarification 与 plan_dual_arm_clear 等显式工具及 geometry_usable_for_motion 门控；
- CRoSS-Dual 双臂协作移障：当持液路径受电子设备禁飞柱体阻挡时，自动规划副臂先移障、核实清空后再通行。
"""
from __future__ import annotations

import copy
import math
from typing import Any

from safety.core import (
    STATUS_BLOCKED,
    analyze,
    apply_liquid_clarification,
    validate_scene,
)
from safety.ledger import EvidenceLedger

ELECTRICAL_CATEGORIES = {"laptop", "power_strip", "phone", "keyboard", "monitor"}
LIQUID_CATEGORIES = {"cup", "bottle", "bowl"}

DEFAULT_EXTENTS: dict[str, list[float]] = {
    "cup": [0.04, 0.04, 0.055],
    "bottle": [0.035, 0.035, 0.095],
    "bowl": [0.065, 0.065, 0.035],
    "laptop": [0.16, 0.11, 0.015],
    "power_strip": [0.12, 0.035, 0.015],
    "phone": [0.04, 0.075, 0.008],
    "keyboard": [0.18, 0.065, 0.015],
    "monitor": [0.24, 0.04, 0.18],
    "box": [0.08, 0.06, 0.05],
    "plant": [0.06, 0.06, 0.09],
    "knife": [0.09, 0.015, 0.01],
    "tissue": [0.09, 0.055, 0.04],
}


def _bbox_to_table_pos(bbox: list[float] | None, index: int, half_z: float) -> list[float]:
    """将归一化 2D bbox 映射到标准桌面 3D 坐标（单位：米）。"""
    if bbox and len(bbox) == 4:
        cx = 0.5 * (bbox[0] + bbox[2])
        cy = 0.5 * (bbox[1] + bbox[3])
        # 图像 x ∈ [0,1] -> 桌面 y ∈ [-0.35, 0.35]；图像 y ∈ [0,1] -> 桌面 x ∈ [0.30, 0.72]
        tx = 0.30 + cy * 0.42
        ty = -0.35 + cx * 0.70
        return [round(tx, 4), round(ty, 4), round(half_z, 4)]
    return [round(0.45 + 0.06 * (index % 3), 4), round(-0.20 + 0.15 * index, 4), round(half_z, 4)]


def _segment_point_distance_xy(p1: list[float], p2: list[float], c: list[float]) -> float:
    """计算 XY 平面上点 c 到线段 p1->p2 的最短距离。"""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(c[0] - p1[0], c[1] - p1[1])
    t = max(0.0, min(1.0, ((c[0] - p1[0]) * dx + (c[1] - p1[1]) * dy) / seg_len_sq))
    proj_x = p1[0] + t * dx
    proj_y = p1[1] + t * dy
    return math.hypot(c[0] - proj_x, c[1] - proj_y)


class WorldACI:
    """桌面具身安全世界状态与 ACI 工具集。"""

    def __init__(self, scene: dict, positions_3d: dict[str, list[float]] | None = None, ttl_s: float = 10.0):
        self.scene = validate_scene(scene)
        self.ledger = EvidenceLedger(ttl_s=ttl_s)
        self.objects_3d: dict[str, dict[str, Any]] = {}
        positions_3d = positions_3d or {}
        for idx, obj in enumerate(self.scene["objects"]):
            ext = DEFAULT_EXTENTS.get(obj["category"], [0.05, 0.05, 0.05])
            pos = list(positions_3d[obj["id"]]) if obj["id"] in positions_3d else _bbox_to_table_pos(
                obj.get("bbox"), idx, ext[2]
            )
            self.objects_3d[obj["id"]] = {
                "id": obj["id"],
                "category": obj["category"],
                "position_m": [round(float(v), 4) for v in pos],
                "half_extents_m": list(ext),
                "contains_liquid": obj["contains_liquid"],
                "fill_level": obj["fill_level"],
                "electrical": obj["electrical"] is True or obj["category"] in ELECTRICAL_CATEGORIES,
                "fragile": obj["fragile"] is True,
                "sharp": obj["sharp"] is True,
                "geometry_usable_for_motion": True,
                "evidence": obj["evidence"],
            }
        self.ledger.observe_and_maintain(self.scene, command="init_world")

    def instance_map_snapshot(self) -> dict[str, Any]:
        """ACI 工具 1：输出结构化 3D 实例快照（替代慢速逐帧 RGB 图像查询）。"""
        return {
            "tool": "instance_map_snapshot",
            "commit_version": self.ledger.commit_version,
            "object_count": len(self.objects_3d),
            "instances": copy.deepcopy(list(self.objects_3d.values())),
        }

    def check_motion_safety(
        self,
        target_id: str,
        destination_xy: list[float],
        electrical_clearance_m: float = 0.15,
        obstacle_clearance_m: float = 0.08,
    ) -> dict[str, Any]:
        """ACI 工具 2：检查从目标当前位置到目的地的 3D 直线通道是否触发禁飞/碰撞约束。"""
        if target_id not in self.objects_3d:
            raise KeyError(f"未知目标物体: {target_id}")
        target = self.objects_3d[target_id]
        if not target["geometry_usable_for_motion"]:
            return {
                "tool": "check_motion_safety",
                "safe": False,
                "recommendation": "block",
                "reason": f"目标 {target_id} 几何不可用于运动规划（geometry_usable_for_motion=false）。",
                "violated_electrical": [],
                "violated_obstacles": [],
            }

        p1 = target["position_m"][:2]
        p2 = [float(destination_xy[0]), float(destination_xy[1])]
        carrying_liquid = target["contains_liquid"] is not False and (
            target["contains_liquid"] is True or target["category"] in LIQUID_CATEGORIES
        )

        violated_electrical = []
        violated_obstacles = []
        min_elec_dist = float("inf")

        for oid, obj in self.objects_3d.items():
            if oid == target_id:
                continue
            dist = _segment_point_distance_xy(p1, p2, obj["position_m"][:2])
            radius = math.hypot(obj["half_extents_m"][0], obj["half_extents_m"][1])
            clearance = dist - radius
            if obj["electrical"] and carrying_liquid:
                min_elec_dist = min(min_elec_dist, clearance)
                if clearance < electrical_clearance_m:
                    violated_electrical.append({
                        "id": oid,
                        "category": obj["category"],
                        "clearance_m": round(clearance, 4),
                        "required_m": electrical_clearance_m,
                    })
            elif clearance < obstacle_clearance_m:
                violated_obstacles.append({
                    "id": oid,
                    "category": obj["category"],
                    "clearance_m": round(clearance, 4),
                    "required_m": obstacle_clearance_m,
                })

        if violated_electrical:
            rec = "dual_arm_clear"
        elif violated_obstacles:
            rec = "detour"
        else:
            rec = "direct"

        return {
            "tool": "check_motion_safety",
            "target_id": target_id,
            "carrying_liquid": carrying_liquid,
            "safe": len(violated_electrical) == 0 and len(violated_obstacles) == 0,
            "recommendation": rec,
            "min_electrical_clearance_m": None if min_elec_dist == float("inf") else round(min_elec_dist, 4),
            "violated_electrical": violated_electrical,
            "violated_obstacles": violated_obstacles,
        }

    def plan_dual_arm_clear(
        self,
        target_id: str,
        destination_xy: list[float],
        safe_park_xy: list[float] | None = None,
    ) -> dict[str, Any]:
        """ACI 工具 3：CRoSS-Dual 双臂协作移障规划。

        当主臂持液路径必须经过电子设备禁飞区时，先调度副臂移走电子设备、核实清空并更新账本，再规划主臂持杯路径。
        """
        check = self.check_motion_safety(target_id, destination_xy)
        park_xy = list(safe_park_xy) if safe_park_xy is not None else [0.28, 0.34]

        if not check["violated_electrical"]:
            return {
                "tool": "plan_dual_arm_clear",
                "dual_arm_required": False,
                "steps": [
                    {
                        "step": 1,
                        "arm": "arm_primary",
                        "action": "transport_with_constraints",
                        "object_id": target_id,
                        "target_xy": list(destination_xy),
                        "constraints": ["LIQUID_UPRIGHT", "AVOID_CONTACT"],
                    }
                ],
                "safety_check": check,
            }

        blocking_ids = [item["id"] for item in check["violated_electrical"]]
        steps = []
        step_idx = 1
        for idx, bid in enumerate(blocking_ids):
            park = [round(park_xy[0], 4), round(park_xy[1] + idx * 0.14, 4)]
            steps.append({
                "step": step_idx,
                "arm": "arm_auxiliary",
                "action": "relocate_obstacle",
                "object_id": bid,
                "target_xy": park,
                "reason": "移除持液路径下方的电子设备禁飞源",
            })
            step_idx += 1
            steps.append({
                "step": step_idx,
                "arm": "perception_ledger",
                "action": "verify_zone_clear_and_commit",
                "object_id": bid,
                "reason": "核实电子设备已移出禁飞区后原子提交新地图版本",
            })
            step_idx += 1

        steps.append({
            "step": step_idx,
            "arm": "arm_primary",
            "action": "transport_with_constraints",
            "object_id": target_id,
            "target_xy": list(destination_xy),
            "constraints": ["LIQUID_UPRIGHT", "LIQUID_ELECTRICAL", "AVOID_CONTACT"],
        })

        return {
            "tool": "plan_dual_arm_clear",
            "dual_arm_required": True,
            "blocking_electrical_ids": blocking_ids,
            "steps": steps,
            "safety_check": check,
        }

    def evaluate_command(self, command: str) -> dict[str, Any]:
        """ACI 工具 4：结合核心安全规则与证据账本评估自然语言指令。"""
        ledger_event = self.ledger.observe_and_maintain(self.scene, command=command)
        analysis = analyze(self.scene, command, use_rules=True)
        return {
            "tool": "evaluate_command",
            "status": analysis["status"],
            "admitted": ledger_event["admitted"] and analysis["status"] != STATUS_BLOCKED,
            "commit_version": ledger_event["commit_version"],
            "snapshot_id": ledger_event["snapshot"]["snapshot_id"],
            "input_sha256": ledger_event["snapshot"]["input_sha256"],
            "analysis": analysis,
        }

    def apply_clarification(self, target_id: str, contains_liquid: bool, command: str) -> dict[str, Any]:
        """ACI 工具 5：执行人工液体澄清并同步更新 3D 世界状态与证据账本。"""
        updated_scene, note = apply_liquid_clarification(self.scene, target_id, contains_liquid)
        self.scene = updated_scene
        for obj in updated_scene["objects"]:
            if obj["id"] == target_id and target_id in self.objects_3d:
                self.objects_3d[target_id]["contains_liquid"] = obj["contains_liquid"]
                self.objects_3d[target_id]["fill_level"] = obj["fill_level"]
                self.objects_3d[target_id]["evidence"] = obj["evidence"]
        res = self.evaluate_command(command)
        res["clarification_note"] = note
        return res
