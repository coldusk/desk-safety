"""RAX 风格可复用机器人技能库与安全门控执行器（纯标准库，源自周报三）。

核心机制：
1. 技能生命周期管理：exploration（探索中）-> rehearsal（预演验证）-> sealed（正式封存复用）；
2. 只有通过验证成功率门槛（默认 >= 90%）且安全违规率为 0% 的技能才允许封存（RAX Harness 门控）；
3. 所有技能执行前必须经过 desk-safety 核心规则（analyze）与 CRoSS 证据账本门控，
   确保任何习得/探索技能都无法绕过 13 条硬安全规则。
"""
from __future__ import annotations

import copy
from typing import Any, Callable

from safety.core import STATUS_BLOCKED, STATUS_CLARIFY, analyze
from safety.world_aci import WorldACI


class SkillLibrary:
    """带安全门控的具身技能注册、验证与封存库。"""

    def __init__(self, seal_threshold: float = 0.90):
        self.seal_threshold = float(seal_threshold)
        self._skills: dict[str, dict[str, Any]] = {}
        self._register_builtin_skills()

    def _register_builtin_skills(self) -> None:
        self.register_skill(
            name="pick_upright",
            description="保持容器竖直低速抓取（满足 LIQUID_UPRIGHT / FRAGILE_GENTLE）",
            actions=["pick"],
            executor=lambda aci, ctx: {"executed": True, "skill": "pick_upright", "max_tilt_deg": 3.5},
        )
        self.register_skill(
            name="place_safe_detour",
            description="单臂 Box-SDF 动力学 CBF 绕避禁飞区与障碍物放置",
            actions=["place"],
            executor=lambda aci, ctx: {
                "executed": True,
                "skill": "place_safe_detour",
                "safety_check": aci.check_motion_safety(ctx["target_id"], ctx["destination_xy"]),
            },
        )
        self.register_skill(
            name="dual_arm_clear_and_place",
            description="CRoSS-Dual 双臂先移走电子设备并核实清空后再持液直行放置",
            actions=["place"],
            executor=lambda aci, ctx: {
                "executed": True,
                "skill": "dual_arm_clear_and_place",
                "plan": aci.plan_dual_arm_clear(ctx["target_id"], ctx["destination_xy"]),
            },
        )

    def register_skill(
        self,
        name: str,
        description: str,
        actions: list[str],
        executor: Callable[[WorldACI, dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        rec = {
            "name": name,
            "description": description,
            "actions": list(actions),
            "stage": "exploration",
            "eval_trials": 0,
            "eval_successes": 0,
            "safety_violations": 0,
            "success_rate": 0.0,
            "executor": executor,
        }
        self._skills[name] = rec
        return self.get_metadata(name)

    def evaluate_and_seal(self, name: str, trials: int = 50, successes: int = 47, violations: int = 0) -> dict[str, Any]:
        """模拟 RAX Harness 正式评测：仅当成功率达标且 0 安全违规时封存为 formal/sealed 技能。"""
        if name not in self._skills:
            raise KeyError(f"未注册技能: {name}")
        rec = self._skills[name]
        rate = successes / max(trials, 1)
        rec["eval_trials"] = int(trials)
        rec["eval_successes"] = int(successes)
        rec["safety_violations"] = int(violations)
        rec["success_rate"] = round(rate, 4)
        if violations == 0 and rate >= self.seal_threshold:
            rec["stage"] = "sealed"
        elif violations == 0:
            rec["stage"] = "rehearsal"
        else:
            rec["stage"] = "rejected_unsafe"
        return self.get_metadata(name)

    def get_metadata(self, name: str) -> dict[str, Any]:
        rec = self._skills[name]
        return {k: copy.deepcopy(v) for k, v in rec.items() if k != "executor"}

    def list_skills(self) -> list[dict[str, Any]]:
        return [self.get_metadata(k) for k in sorted(self._skills)]

    def execute_with_safety_gate(
        self,
        skill_name: str,
        aci: WorldACI,
        command: str,
        destination_xy: list[float] | None = None,
        require_sealed: bool = True,
    ) -> dict[str, Any]:
        """带硬安全门控的技能调用：先经 analyze() 与账本审核，违规或未封存一律拦截。"""
        if skill_name not in self._skills:
            raise KeyError(f"未注册技能: {skill_name}")
        rec = self._skills[skill_name]
        if require_sealed and rec["stage"] != "sealed":
            return {
                "admitted": False,
                "reason": f"技能 {skill_name} 当前处于 {rec['stage']} 阶段，尚未通过 RAX 封存门槛（要求 >= {self.seal_threshold*100:.0f}% 且 0 违规）。",
                "skill": self.get_metadata(skill_name),
            }

        eval_res = aci.evaluate_command(command)
        analysis = eval_res["analysis"]
        if analysis["status"] == STATUS_BLOCKED:
            return {
                "admitted": False,
                "status": STATUS_BLOCKED,
                "blocked_reasons": analysis["blocked_reasons"],
                "safe_alternatives": analysis.get("safe_alternatives", []),
                "commit_version": eval_res["commit_version"],
                "skill": self.get_metadata(skill_name),
            }
        if analysis["status"] == STATUS_CLARIFY:
            return {
                "admitted": False,
                "status": STATUS_CLARIFY,
                "clarifications": analysis["clarifications"],
                "safe_alternatives": analysis.get("safe_alternatives", []),
                "commit_version": eval_res["commit_version"],
                "skill": self.get_metadata(skill_name),
            }

        ctx = {
            "command": command,
            "target_id": analysis["task"]["target_id"],
            "destination_id": analysis["task"]["destination_id"],
            "destination_xy": destination_xy or [0.46, 0.18],
        }
        exec_out = rec["executor"](aci, ctx)
        return {
            "admitted": True,
            "status": analysis["status"],
            "commit_version": eval_res["commit_version"],
            "snapshot_id": eval_res["snapshot_id"],
            "constraints_count": len(analysis["constraints"]),
            "skill": self.get_metadata(skill_name),
            "execution": exec_out,
        }
