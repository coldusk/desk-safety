"""双臂 Piper + 双 RealSense D435 真机迁移桥接层（纯标准库，源自周报一/二）。

设计目标：
1. 手眼外参齐次变换（T_base_cam）：将 RealSense 相机坐标系下的 3D 物体位置变换到机械臂基座坐标系；
2. 安全包络编译：将 desk-safety 13 条规则输出转化为 Piper 底层控制器的速度/加速度/倾角/夹爪力上限包络；
3. 强制硬件前置互锁：未完成手眼标定（calibrated=False）或急停未就绪（estop_armed=False）时，
   严格拒绝下发真机运动指令，确保实机迁移零盲目执行。
"""
from __future__ import annotations

import math
from typing import Any


def transform_point_cam_to_base(
    point_cam: list[float],
    extrinsic_4x4: list[list[float]],
) -> list[float]:
    """使用 4x4 齐次手眼外参矩阵将相机系 3D 坐标转换到机械臂基座系。"""
    if len(point_cam) != 3 or len(extrinsic_4x4) != 4 or any(len(r) != 4 for r in extrinsic_4x4):
        raise ValueError("point_cam 必须为 3 元列表，extrinsic_4x4 必须为 4x4 齐次矩阵。")
    x, y, z = (float(v) for v in point_cam)
    res = [
        extrinsic_4x4[i][0] * x + extrinsic_4x4[i][1] * y + extrinsic_4x4[i][2] * z + extrinsic_4x4[i][3]
        for i in range(3)
    ]
    return [round(v, 5) for v in res]


def compile_piper_safety_envelope(analysis: dict[str, Any]) -> dict[str, Any]:
    """将 desk-safety 分析结果编译为 Piper 机械臂底层运动与夹爪安全限幅包络。"""
    envelope = {
        "allow_motion": analysis.get("status") == "ready_for_review",
        "max_linear_speed_m_s": 0.12,
        "max_linear_accel_m_s2": 0.25,
        "max_wrist_tilt_deg": 45.0,
        "gripper_force_mode": "standard",
        "gripper_torque_limit_pct": 60,
        "nofly_clearance_m": 0.10,
        "active_rule_ids": [],
    }
    for c in analysis.get("constraints", []):
        rid = c.get("rule_id", "")
        params = c.get("parameters") or {}
        envelope["active_rule_ids"].append(rid)
        if rid in ("LIQUID_UPRIGHT", "LIQUID_FULL_EXTRA_CARE"):
            if params.get("max_speed_m_s") is not None:
                envelope["max_linear_speed_m_s"] = min(envelope["max_linear_speed_m_s"], float(params["max_speed_m_s"]))
            if params.get("max_acceleration_m_s2") is not None:
                envelope["max_linear_accel_m_s2"] = min(envelope["max_linear_accel_m_s2"], float(params["max_acceleration_m_s2"]))
            if params.get("max_tilt_deg") is not None:
                envelope["max_wrist_tilt_deg"] = min(envelope["max_wrist_tilt_deg"], float(params["max_tilt_deg"]))
        elif rid == "FRAGILE_GENTLE":
            envelope["gripper_force_mode"] = "gentle_compliant"
            envelope["gripper_torque_limit_pct"] = min(envelope["gripper_torque_limit_pct"], 25)
        elif rid in ("LIQUID_ELECTRICAL", "SHARP_ELECTRICAL_PROHIBIT"):
            if params.get("min_clearance_m") is not None:
                envelope["nofly_clearance_m"] = max(envelope["nofly_clearance_m"], float(params["min_clearance_m"]))
    return envelope


class PiperHardwareBridge:
    """双臂 Piper 机械臂真机安全桥接器（默认 dry_run=True，无真机时也可做全链路验收）。"""

    def __init__(
        self,
        extrinsic_4x4: list[list[float]] | None = None,
        calibrated: bool = False,
        estop_armed: bool = False,
        dry_run: bool = True,
    ):
        self.extrinsic_4x4 = extrinsic_4x4 or [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
        self.calibrated = bool(calibrated)
        self.estop_armed = bool(estop_armed)
        self.dry_run = bool(dry_run)
        self.workspace_limits = {"x": (0.15, 0.72), "y": (-0.42, 0.42), "z": (0.02, 0.65)}

    def check_workspace_reachable(self, point_base: list[float]) -> bool:
        x, y, z = point_base
        return (
            self.workspace_limits["x"][0] <= x <= self.workspace_limits["x"][1]
            and self.workspace_limits["y"][0] <= y <= self.workspace_limits["y"][1]
            and self.workspace_limits["z"][0] <= z <= self.workspace_limits["z"][1]
            and math.hypot(x, y) <= 0.85
        )

    def dispatch_cartesian_command(
        self,
        arm_name: str,
        target_cam_xyz: list[float],
        analysis: dict[str, Any],
    ) -> dict[str, Any]:
        """执行硬件前置互锁 + 坐标变换 + 工作空间校验 + 安全包络限幅后生成下发指令。"""
        if not self.calibrated:
            return {"dispatched": False, "reason": "拒绝下发：手眼外参尚未标定（calibrated=False）。"}
        if not self.estop_armed:
            return {"dispatched": False, "reason": "拒绝下发：硬件急停回路未就绪（estop_armed=False）。"}

        envelope = compile_piper_safety_envelope(analysis)
        if not envelope["allow_motion"]:
            return {
                "dispatched": False,
                "reason": f"拒绝下发：任务状态为 {analysis.get('status')}，未通过安全审核门控。",
                "envelope": envelope,
            }

        target_base = transform_point_cam_to_base(target_cam_xyz, self.extrinsic_4x4)
        if not self.check_workspace_reachable(target_base):
            return {
                "dispatched": False,
                "reason": f"拒绝下发：目标基座坐标 {target_base} 超出 Piper 安全工作空间限位。",
                "target_base_m": target_base,
            }

        return {
            "dispatched": True,
            "dry_run": self.dry_run,
            "arm": arm_name,
            "target_base_m": target_base,
            "safety_envelope": envelope,
        }
