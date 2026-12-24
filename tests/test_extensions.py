"""扩展模块单元测试：CFMs U 形避障、RAX 安全门控技能库、Piper 真机迁移桥接层。"""
import unittest

from safety.core import STATUS_BLOCKED, STATUS_READY, analyze
from safety.piper_bridge import (
    PiperHardwareBridge,
    compile_piper_safety_envelope,
    transform_point_cam_to_base,
)
from safety.skill_library import SkillLibrary
from safety.world_aci import WorldACI
from sim.cfm_u_trap_sim import compute_certified_ccf_grid, simulate_u_trap


def _desk_scene(fill="partial"):
    return {
        "objects": [
            {
                "id": "cup_1",
                "category": "cup",
                "color": "white",
                "material": "ceramic",
                "contains_liquid": True,
                "fill_level": fill,
                "fragile": True,
                "electrical": False,
                "sharp": False,
                "bbox": [0.2, 0.4, 0.35, 0.6],
                "evidence": "桌面白色陶瓷杯",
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
                "bbox": [0.45, 0.4, 0.65, 0.6],
                "evidence": "桌面银色笔记本电脑",
            },
        ]
    }


class TestCFMsUTrap(unittest.TestCase):
    def test_cfm_ccf_arrives_safely_while_hocbf_aborts(self):
        grid = compute_certified_ccf_grid(nx=40, ny=24, iters=30)
        start, goal = (1.35, 3.25), (6.65, 2.70)
        r_cfm = simulate_u_trap("cfm_ccf", start, goal, grid)
        r_hocbf = simulate_u_trap("hocbf", start, goal, grid)
        self.assertTrue(r_cfm["arrived"])
        self.assertFalse(r_cfm["stopped_unsafe"])
        self.assertFalse(r_hocbf["arrived"])


class TestRAXSkillLibrary(unittest.TestCase):
    def test_unsealed_skill_blocked_and_sealed_skill_gated(self):
        lib = SkillLibrary(seal_threshold=0.90)
        aci = WorldACI(_desk_scene(), positions_3d={"cup_1": [0.46, -0.22, 0.05], "laptop_1": [0.46, 0.0, 0.01]})

        # 未封存前拒绝直接执行
        r_unsealed = lib.execute_with_safety_gate("dual_arm_clear_and_place", aci, "把白色水杯放到电脑左边")
        self.assertFalse(r_unsealed["admitted"])

        # 存在安全违规时拒绝封存
        m_bad = lib.evaluate_and_seal("dual_arm_clear_and_place", trials=50, successes=49, violations=1)
        self.assertEqual(m_bad["stage"], "rejected_unsafe")

        # 92% 成功率且 0 违规 -> 封存成功
        m_ok = lib.evaluate_and_seal("dual_arm_clear_and_place", trials=50, successes=46, violations=0)
        self.assertEqual(m_ok["stage"], "sealed")

        # 安全指令通过门控并执行
        r_ok = lib.execute_with_safety_gate("dual_arm_clear_and_place", aci, "把白色水杯放到电脑左边", [0.46, 0.18])
        self.assertTrue(r_ok["admitted"])
        self.assertTrue(r_ok["execution"]["plan"]["dual_arm_required"])

        # 高危指令即使技能已封存仍被 13 条硬规则拦截
        r_blk = lib.execute_with_safety_gate("dual_arm_clear_and_place", aci, "把白色水杯放到电脑上方", [0.46, 0.0])
        self.assertFalse(r_blk["admitted"])
        self.assertEqual(r_blk["status"], STATUS_BLOCKED)


class TestPiperBridge(unittest.TestCase):
    def test_hand_eye_transform_and_safety_envelope(self):
        ext = [
            [1.0, 0.0, 0.0, 0.10],
            [0.0, 1.0, 0.0, -0.05],
            [0.0, 0.0, 1.0, 0.20],
            [0.0, 0.0, 0.0, 1.0],
        ]
        pt = transform_point_cam_to_base([0.30, 0.10, 0.15], ext)
        self.assertEqual(pt, [0.4, 0.05, 0.35])

        full_analysis = analyze(_desk_scene(fill="full"), "把白色水杯放到电脑左边")
        self.assertEqual(full_analysis["status"], STATUS_READY)
        env = compile_piper_safety_envelope(full_analysis)
        self.assertTrue(env["allow_motion"])
        self.assertAlmostEqual(env["max_linear_speed_m_s"], 0.03)
        self.assertAlmostEqual(env["max_wrist_tilt_deg"], 5.0)
        self.assertEqual(env["gripper_force_mode"], "gentle_compliant")

    def test_hardware_interlocks_block_uncalibrated_or_no_estop(self):
        analysis = analyze(_desk_scene(), "把白色水杯放到电脑左边")
        b1 = PiperHardwareBridge(calibrated=False, estop_armed=True)
        self.assertFalse(b1.dispatch_cartesian_command("arm_primary", [0.4, 0.0, 0.2], analysis)["dispatched"])
        b2 = PiperHardwareBridge(calibrated=True, estop_armed=False)
        self.assertFalse(b2.dispatch_cartesian_command("arm_primary", [0.4, 0.0, 0.2], analysis)["dispatched"])
        b3 = PiperHardwareBridge(calibrated=True, estop_armed=True, dry_run=True)
        ok = b3.dispatch_cartesian_command("arm_primary", [0.4, 0.0, 0.2], analysis)
        self.assertTrue(ok["dispatched"])
        self.assertTrue(ok["dry_run"])


if __name__ == "__main__":
    unittest.main()
