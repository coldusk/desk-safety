"""端到端统一总控流水线（run_pipeline.py）与布局编辑器→双臂仿真桥接集成测试。"""
import unittest
from pathlib import Path

from run_pipeline import ROOT, run_unified_pipeline
from sim.mujoco_cross_sim import load_editor_layout_for_dual_arm


class TestUnifiedPipeline(unittest.TestCase):
    def test_unified_pipeline_generates_manifest_and_portal(self):
        manifest = run_unified_pipeline()
        self.assertGreaterEqual(manifest["rules_count"], 17)
        self.assertEqual(manifest["source_layout"]["name"], "lidded_cup_clarify")
        self.assertEqual(len(manifest["dataflow_lineage"]), 6)
        self.assertEqual(manifest["stage1_semantic_and_ledger"]["initial_clarification"]["status"], "needs_clarification")
        self.assertEqual(manifest["stage1_semantic_and_ledger"]["safe_task"]["status"], "ready_for_review")
        self.assertIn("effective_speed_m_s", manifest["stage3_piper_bridge"]["safe_dispatch"]["safety_envelope"])
        self.assertEqual(manifest["stage1_semantic_and_ledger"]["blocked_task"]["status"], "blocked")
        self.assertTrue(manifest["stage1_semantic_and_ledger"]["blocked_task"]["safe_alternatives"])
        self.assertEqual(manifest["stage1_semantic_and_ledger"]["multistep_task"]["status"], "ready_for_review")
        self.assertTrue(manifest["stage2_aci_and_rax"]["rax_safe_admitted"])
        self.assertFalse(manifest["stage2_aci_and_rax"]["rax_blocked_admitted"])
        self.assertTrue(manifest["stage3_piper_bridge"]["safe_dispatch"]["dispatched"])
        self.assertFalse(manifest["stage3_piper_bridge"]["blocked_dispatch"]["dispatched"])

        portal = ROOT / "results" / "index.html"
        self.assertTrue(portal.is_file())
        html_text = portal.read_text(encoding="utf-8")
        self.assertIn("Desk-Safety", html_text)
        self.assertIn("mujoco_3way_comparison.mp4", html_text)
        self.assertIn("cfm_u_trap_comparison.png", html_text)
        self.assertIn("mini_safe_rax_curve.png", html_text)

        rax = manifest["stage4_benchmarks"]["mini_safe_rax"]
        self.assertEqual(len(rax["rounds"]), 3)
        self.assertEqual(rax["rounds"][0]["harness_stage"], "rejected_unsafe")
        self.assertEqual(rax["rounds"][1]["harness_stage"], "rehearsal")
        self.assertEqual(rax["rounds"][2]["harness_stage"], "sealed")
        self.assertEqual(rax["sealed_skill"]["stage"], "sealed")
        self.assertTrue(rax["post_seal_gate_check"]["safe_command_admitted"])
        self.assertFalse(rax["post_seal_gate_check"]["blocked_command_admitted"])

    def test_sim_editor_layout_bridges_into_dual_arm_simulator(self):
        layout_file = ROOT / "data" / "sim_layouts" / "default_detour.json"
        cfg = load_editor_layout_for_dual_arm(layout_file)
        self.assertEqual(cfg["layout_name"], "default_detour")
        self.assertEqual(len(cfg["cup_xy"]), 2)
        self.assertEqual(len(cfg["elec_xy"]), 2)
        self.assertEqual(len(cfg["goal_xy"]), 2)


if __name__ == "__main__":
    unittest.main()
