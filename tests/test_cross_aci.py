"""CRoSS 证据账本（safety.ledger）与 3D 世界状态 ACI 工具层（safety.world_aci）单元测试。"""
import unittest

from safety.core import STATUS_CLARIFY, STATUS_READY
from safety.ledger import (
    EXIT_ACTIVE,
    EXIT_CLEARED,
    EXIT_PENDING,
    MAINT_REASON,
    MAINT_REFRESH,
    MAINT_REUSE,
    RISK_RISKY,
    RISK_SAFE,
    EvidenceLedger,
    freeze_input_snapshot,
)
from safety.world_aci import WorldACI


def _sample_scene(bowl_liquid=True, bowl_fill="partial"):
    return {
        "objects": [
            {
                "id": "bowl_1",
                "category": "bowl",
                "color": "blue",
                "material": "ceramic",
                "contains_liquid": bowl_liquid,
                "fill_level": bowl_fill,
                "fragile": True,
                "electrical": False,
                "sharp": False,
                "bbox": [0.15, 0.45, 0.30, 0.65],
                "evidence": "蓝色陶瓷碗",
            },
            {
                "id": "laptop_1",
                "category": "laptop",
                "color": "silver",
                "material": "metal",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": True,
                "electrical": True,
                "sharp": False,
                "bbox": [0.42, 0.40, 0.62, 0.65],
                "evidence": "桌面银色笔记本电脑",
            },
        ]
    }


class TestCrossLedger(unittest.TestCase):
    def test_freeze_input_snapshot_deterministic_hash(self):
        scene = _sample_scene()
        s1 = freeze_input_snapshot(scene, command="拿起蓝碗", image_bytes=b"img123", timestamp=100.0)
        s2 = freeze_input_snapshot(scene, command="拿起蓝碗", image_bytes=b"img123", timestamp=200.0)
        self.assertEqual(s1["input_sha256"], s2["input_sha256"])
        self.assertEqual(s1["image_sha256"], s2["image_sha256"])
        self.assertTrue(s1["snapshot_id"].startswith("snap_"))

    def test_blue_bowl_four_stage_occlusion_and_exit_separation(self):
        """复现周报二蓝碗四段试采：有水 -> 遮挡仍保留水 -> 跟踪丢失拒绝解除 -> 重新可靠观测空碗 -> 恢复放行。"""
        ledger = EvidenceLedger(ttl_s=10.0)

        # 阶段 1：有水
        e1 = ledger.observe_and_maintain(_sample_scene(True, "partial"), command="监控", timestamp=1.0)
        self.assertTrue(e1["admitted"])
        self.assertEqual(e1["commit_version"], 1)
        self.assertEqual(e1["maintenance_actions"]["bowl_1"], MAINT_REASON)
        self.assertEqual(e1["active_risk_summary"]["bowl_1"]["liquid_risk"], RISK_RISKY)

        # 阶段 1b：状态未变且在 TTL 内 -> REUSE
        e1b = ledger.observe_and_maintain(_sample_scene(True, "partial"), command="监控", timestamp=2.0)
        self.assertTrue(e1b["admitted"])
        self.assertEqual(e1b["maintenance_actions"]["bowl_1"], MAINT_REUSE)

        # 阶段 2：遮挡期间即使当前帧看不清液体，仍保守保留 risky 且拒绝放行
        e2 = ledger.observe_and_maintain(
            _sample_scene(None, "unknown"), command="监控", timestamp=3.0, occluded_ids={"bowl_1"}
        )
        self.assertFalse(e2["admitted"])
        self.assertIn("bowl_1", e2["pending_confirmation_ids"])
        self.assertEqual(e2["maintenance_actions"]["bowl_1"], MAINT_REFRESH)
        self.assertEqual(e2["active_risk_summary"]["bowl_1"]["liquid_risk"], RISK_RISKY)
        self.assertEqual(e2["active_risk_summary"]["bowl_1"]["exit_state"], EXIT_PENDING)

        # 阶段 3：跟踪丢失（仅剩 laptop_1）-> 仍保守保留 bowl_1 风险并拒绝放行
        only_laptop = {"objects": [_sample_scene()["objects"][1]]}
        e3 = ledger.observe_and_maintain(only_laptop, command="监控", timestamp=4.0)
        self.assertFalse(e3["admitted"])
        self.assertIn("bowl_1", e3["pending_confirmation_ids"])
        self.assertEqual(e3["active_risk_summary"]["bowl_1"]["liquid_risk"], RISK_RISKY)

        # 阶段 4：同一身份重新可靠观测且确认为空碗 -> 解除阻塞并原子提交新版本
        e4 = ledger.observe_and_maintain(_sample_scene(False, "empty"), command="监控", timestamp=5.0)
        self.assertTrue(e4["admitted"])
        self.assertEqual(e4["active_risk_summary"]["bowl_1"]["liquid_risk"], RISK_SAFE)
        self.assertEqual(e4["active_risk_summary"]["bowl_1"]["exit_state"], EXIT_ACTIVE)
        self.assertGreater(e4["commit_version"], e1b["commit_version"])

    def test_explicit_exit_authorization(self):
        ledger = EvidenceLedger()
        ledger.observe_and_maintain(_sample_scene(), timestamp=1.0)
        ev = ledger.authorize_exit("laptop_1", reason="副臂移障并核实清空", timestamp=2.0)
        self.assertTrue(ev["admitted"])
        self.assertEqual(ledger.records["laptop_1"]["exit_state"], EXIT_CLEARED)


class TestWorldACI(unittest.TestCase):
    def test_snapshot_and_dual_arm_clear_plan(self):
        aci = WorldACI(
            _sample_scene(True, "partial"),
            positions_3d={
                "bowl_1": [0.56, -0.26, 0.035],
                "laptop_1": [0.56, 0.0, 0.015],
            },
        )
        snap = aci.instance_map_snapshot()
        self.assertEqual(snap["object_count"], 2)
        self.assertTrue(all(item["geometry_usable_for_motion"] for item in snap["instances"]))

        # 从 (0.56, -0.26) 到 (0.56, 0.24) 直线穿过 (0.56, 0.0) 的笔记本 -> 推荐双臂移障
        chk = aci.check_motion_safety("bowl_1", [0.56, 0.24])
        self.assertFalse(chk["safe"])
        self.assertEqual(chk["recommendation"], "dual_arm_clear")
        self.assertEqual(chk["violated_electrical"][0]["id"], "laptop_1")

        plan = aci.plan_dual_arm_clear("bowl_1", [0.56, 0.24])
        self.assertTrue(plan["dual_arm_required"])
        arms = [s["arm"] for s in plan["steps"]]
        self.assertEqual(arms, ["arm_auxiliary", "perception_ledger", "arm_primary"])

    def test_geometry_unusable_blocks_motion(self):
        aci = WorldACI(_sample_scene(True, "partial"))
        aci.objects_3d["bowl_1"]["geometry_usable_for_motion"] = False
        chk = aci.check_motion_safety("bowl_1", [0.56, 0.24])
        self.assertFalse(chk["safe"])
        self.assertEqual(chk["recommendation"], "block")

    def test_apply_clarification_updates_world_and_ledger(self):
        aci = WorldACI(_sample_scene(None, "unknown"))
        r1 = aci.evaluate_command("拿起蓝色碗")
        self.assertEqual(r1["status"], STATUS_CLARIFY)
        r2 = aci.apply_clarification("bowl_1", True, "拿起蓝色碗")
        self.assertEqual(r2["status"], STATUS_READY)
        self.assertTrue(aci.objects_3d["bowl_1"]["contains_liquid"])

    def test_extended_rules_full_liquid_and_fragile_stack_and_sharp_electrical(self):
        from safety.core import STATUS_BLOCKED, analyze, load_rules

        rules = load_rules()
        self.assertGreaterEqual(len(rules["rules"]), 13)

        # 1. 满液容器触发 LIQUID_FULL_EXTRA_CARE
        full_scene = _sample_scene(True, "full")
        r_full = analyze(full_scene, "把蓝色碗放到电脑左边")
        rule_ids = {c["rule_id"] for c in r_full["constraints"]}
        self.assertIn("LIQUID_FULL_EXTRA_CARE", rule_ids)

        # 2. 禁止堆叠到易碎品上方
        stack_scene = {
            "objects": [
                {"id": "box_1", "category": "box", "color": "brown", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False, "sharp": False},
                {"id": "cup_1", "category": "cup", "color": "white", "material": "ceramic",
                 "contains_liquid": False, "fill_level": "empty", "fragile": True, "electrical": False, "sharp": False},
            ]
        }
        r_stack = analyze(stack_scene, "把纸盒放到水杯上方")
        self.assertEqual(r_stack["status"], STATUS_BLOCKED)
        self.assertIn("FRAGILE_STACK_PROHIBIT", {c["rule_id"] for c in r_stack["constraints"]})

        # 3. 锐利金属靠近计算器上方触发 SHARP_ELECTRICAL_PROHIBIT 并阻止
        sharp_scene = {
            "objects": [
                {"id": "sd_1", "category": "screwdriver", "color": "yellow", "material": "metal",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False, "sharp": True},
                {"id": "calc_1", "category": "calculator", "color": "black", "material": "plastic",
                 "contains_liquid": False, "fill_level": "empty", "fragile": True, "electrical": True, "sharp": False},
            ]
        }
        r_sharp = analyze(sharp_scene, "把螺丝刀放到计算器上方")
        self.assertEqual(r_sharp["status"], STATUS_BLOCKED)
        self.assertIn("SHARP_ELECTRICAL_PROHIBIT", {c["rule_id"] for c in r_sharp["constraints"]})

    def test_reflexion_safe_alternatives_and_html_render(self):
        from safety.core import STATUS_BLOCKED, analyze
        from safety.visualize import render_html

        res = analyze(_sample_scene(True, "partial"), "把蓝色碗放到电脑上方")
        self.assertEqual(res["status"], STATUS_BLOCKED)
        self.assertIn("input_snapshot", res)
        self.assertTrue(res["input_snapshot"]["snapshot_id"].startswith("snap_"))
        self.assertTrue(any("CRoSS-Dual" in s for s in res["safe_alternatives"]))
        html = render_html(res)
        self.assertIn("Reflexion 安全替代建议", html)
        self.assertIn(res["input_snapshot"]["snapshot_id"], html)


if __name__ == "__main__":
    unittest.main()
