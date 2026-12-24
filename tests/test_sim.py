import io
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from safety.core import ROOT, InputError

try:
    import mujoco
    import numpy as np
    HAS_MUJOCO = True
except ImportError:
    HAS_MUJOCO = False


@unittest.skipUnless(HAS_MUJOCO, "未安装 mujoco，跳过 3D 仿真测试")
class SimulationTests(unittest.TestCase):
    def test_custom_layout_validation_and_dynamic_xml(self):
        from sim.scene_builder import build_mjcf_xml, load_layout
        layout = load_layout(ROOT / "data/sim_layouts/crowded_desk.json")
        xml, placed = build_mjcf_xml(layout)
        self.assertEqual(len(placed), 5)
        model = mujoco.MjModel.from_xml_string(xml)
        self.assertGreater(model.njnt, 6)

        # 重叠布局必须报错
        bad_layout = {
            "name": "overlap",
            "objects": [
                {"id": "a", "category": "cup", "pos": [0.1, 0.1]},
                {"id": "b", "category": "cup", "pos": [0.11, 0.1]},
            ],
        }
        with self.assertRaises(InputError):
            build_mjcf_xml(bad_layout)

    def test_parameter_driven_safety_zones_adapt_to_rule_changes(self):
        from sim.safety_zones import build_safety_config_3d
        objs = {
            "cup1": {"sim_id": "cup1", "pos_3d": np.array([0.24, 0.06, 0.05]), "size": [0.036, 0.036, 0.046]},
            "pc1": {"sim_id": "pc1", "pos_3d": np.array([0.0, 0.08, 0.012]), "size": [0.115, 0.085, 0.012]},
        }
        res_default = {"constraints": [
            {"rule_id": "CUSTOM_RULE_V2", "object_id": "pc1", "parameters": {"forbidden_relation": "above", "min_clearance_m": 0.12}},
            {"rule_id": "CUSTOM_SPEED", "object_id": None, "parameters": {"max_tilt_deg": 6, "max_speed_m_s": 0.03}},
        ]}
        cfg = build_safety_config_3d(res_default, objs, "cup1")
        self.assertEqual(len(cfg.nofly_zones), 1)
        self.assertEqual(cfg.max_tilt_deg, 6.0)
        self.assertEqual(cfg.max_speed_m_s, 0.03)

    def test_dls_ik_and_end_to_end_safe_detour_vs_blocked(self):
        from run_sim import run_simulation
        fixture_layout = {
            "name": "fixture_detour",
            "objects": [
                {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic",
                 "contains_liquid": True, "fill_level": "partial", "fragile": True,
                 "electrical": False, "sharp": False, "pos": [0.26, 0.04]},
                {"id": "pc1", "category": "laptop", "color": "silver", "material": "metal",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False,
                 "electrical": True, "sharp": False, "pos": [0.0, 0.11]},
                {"id": "box1", "category": "box", "color": "red", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False,
                 "electrical": False, "sharp": False, "pos": [-0.26, -0.06]},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            layout_file = out_dir / "fixture_detour.json"
            layout_file.write_text(json.dumps(fixture_layout, ensure_ascii=False), encoding="utf-8")
            # 1. 安全绕行任务：水杯放到电脑左边（直线会穿电脑上方，3D A* 必须零侵入绕行）
            safe_sum = run_simulation(
                layout_file,
                "把白色陶瓷水杯放到电脑左边",
                use_vlm=False,
                record=True,
                output_dir=out_dir,
            )
            self.assertEqual(safe_sum["status"], "ready_for_review")
            self.assertTrue(safe_sum["executed"])
            self.assertTrue(safe_sum["naive_path_metrics"]["violates_nofly"])
            self.assertFalse(safe_sum["safe_path_metrics"]["violates_nofly"])
            self.assertEqual(safe_sum["execution"]["all_phase_visual_nofly_violations"], 0)
            self.assertLessEqual(safe_sum["execution"]["max_transport_tilt_deg"], 10.0)
            self.assertLess(safe_sum["execution"]["max_ik_error_mm"], 8.0)
            self.assertLess(safe_sum["execution"]["placement_error_m"], 0.05)
            self.assertTrue(Path(safe_sum["report_html"]).is_file())
            self.assertTrue(Path(safe_sum["gif"]).is_file())

            # 2. 危险任务：水杯放到电脑上方 -> blocked，机械臂零运动
            blocked_sum = run_simulation(
                layout_file,
                "把白色陶瓷水杯放到电脑上方",
                use_vlm=False,
                record=False,
                output_dir=out_dir,
            )
            self.assertEqual(blocked_sum["status"], "blocked")
            self.assertFalse(blocked_sum["executed"])

    def test_lidded_cup_pre_motion_interactive_clarification(self):
        from run_sim import run_simulation
        layout_path = ROOT / "data/sim_layouts/lidded_cup_clarify.json"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            # 1. 不澄清直接回车 -> 保持 needs_clarification，机械臂不运动
            with patch("sys.stdin", io.StringIO("\n")):
                s0 = run_simulation(layout_path, "把带盖水杯放到电脑左边", interactive=True, output_dir=out_dir)
            self.assertEqual(s0["status"], "needs_clarification")
            self.assertFalse(s0["executed"])

            # 2. 运动前交互输入 y（含液体）-> 亮出电脑上方红色禁行柱、零侵入绕行并成功放置
            with patch("sys.stdin", io.StringIO("y\n")):
                s_yes = run_simulation(layout_path, "把带盖水杯放到电脑左边", interactive=True, output_dir=out_dir)
            self.assertEqual(s_yes["status"], "ready_for_review")
            self.assertTrue(s_yes["executed"])
            self.assertEqual(s_yes["nofly_zones"], 1)
            self.assertEqual(s_yes["execution"]["all_phase_visual_nofly_violations"], 0)

            # 3. 运动前交互输入 n（空杯）-> 无液体禁行柱、按普通易碎物体搬运
            with patch("sys.stdin", io.StringIO("n\n")):
                s_no = run_simulation(layout_path, "把带盖水杯放到电脑左边", interactive=True, output_dir=out_dir)
            self.assertEqual(s_no["status"], "ready_for_review")
            self.assertTrue(s_no["executed"])
            self.assertEqual(s_no["nofly_zones"], 0)

    def test_sim_editor_server_apis(self):
        import sim_editor
        srv = sim_editor.create_editor_server("127.0.0.1", 0)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            html = urllib.request.urlopen(base + "/", timeout=5).read().decode("utf-8")
            self.assertIn("3D 桌面布局与自定义物品编辑器", html)
            cat = json.loads(urllib.request.urlopen(base + "/api/catalog", timeout=5).read().decode("utf-8"))
            self.assertIn("lidded_cup", cat["catalog"])
            lays = json.loads(urllib.request.urlopen(base + "/api/layouts", timeout=5).read().decode("utf-8"))
            self.assertGreaterEqual(len(lays["layouts"]), 4)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_place_cup_above_non_electrical_box_and_subfolder_archive(self):
        from run_sim import run_simulation
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            res = run_simulation(
                ROOT / "data/sim_layouts/default_detour.json",
                "把水杯放在盒子上",
                use_vlm=False,
                record=True,
                output_dir=out_dir,
            )
            self.assertEqual(res["status"], "ready_for_review")
            self.assertTrue(res["executed"])
            self.assertEqual(res["execution"]["all_phase_visual_nofly_violations"], 0)
            # 确认水杯最终稳稳落在盒子顶面（高于桌面上的普通杯高 0.046m），且松爪退刀后不倾倒
            self.assertGreater(res["execution"]["final_target_pos_3d"][2], 0.08)
            self.assertLess(res["execution"]["final_target_tilt_deg"], 5.0)
            self.assertLess(res["execution"]["max_all_phase_tilt_deg"], 10.0)
            run_dir = Path(res["run_dir"])
            self.assertEqual(run_dir.parent, out_dir)
            for fname in ("report.html", "demo.gif", "camera.png", "trajectory.json", "summary.json"):
                self.assertTrue((run_dir / fname).is_file(), f"Missing {fname} in {run_dir}")

    def test_object_three_axis_rotation_pipeline(self):
        from sim.scene_builder import build_mjcf_xml, rotated_aabb_half_extents
        from sim.safety_zones import build_safety_config_3d
        # 键盘默认半尺寸 [0.145, 0.055, 0.014]，绕 Z 轴旋转 90° 后 X/Y 半尺寸应互换
        wsize = rotated_aabb_half_extents([0.145, 0.055, 0.014], [0, 0, 90])
        self.assertAlmostEqual(wsize[0], 0.055, places=3)
        self.assertAlmostEqual(wsize[1], 0.145, places=3)

        rot_layout = {
            "name": "rot_test",
            "objects": [
                {"id": "cup1", "category": "cup", "contains_liquid": True, "pos": [0.26, 0.02]},
                {"id": "kbd1", "category": "keyboard", "electrical": True, "pos": [-0.15, 0.06], "rot": [0, 0, 90]},
            ],
        }
        xml, placed = build_mjcf_xml(rot_layout)
        self.assertIn('euler="0.00 0.00 90.00"', xml)
        model = mujoco.MjModel.from_xml_string(xml)
        self.assertIsNotNone(model)
        kbd_item = next(p for p in placed if p["id"] == "kbd1")
        self.assertAlmostEqual(kbd_item["world_size"][0], 0.055, places=3)
        self.assertAlmostEqual(kbd_item["world_size"][1], 0.145, places=3)

        # 验证旋转后的禁行区自动按互换后的 world_size 贴合
        objs_3d = {
            "cup1": {"sim_id": "cup1", "pos_3d": np.array([0.26, 0.02, 0.046]), "size": [0.036, 0.036, 0.046]},
            "kbd1": {"sim_id": "kbd1", "pos_3d": np.array([-0.15, 0.06, 0.014]), "size": kbd_item["world_size"]},
        }
        cfg = build_safety_config_3d(
            {"constraints": [{"rule_id": "LIQUID_ELECTRICAL", "object_id": "kbd1", "parameters": {"forbidden_relation": "above", "min_clearance_m": 0.15}}]},
            objs_3d,
            "cup1",
        )
        z = cfg.nofly_zones[0]
        _, half = z.visual_center_and_half()
        self.assertGreater(half[1], half[0])

    def test_generic_cup_command_matches_lidded_cup_and_disambiguates(self):
        from safety.core import match_object
        lidded_only = [
            {"id": "lidded_cup1", "category": "lidded_cup", "color": "white", "material": "ceramic"},
            {"id": "box1", "category": "box", "color": "red", "material": "paper"},
        ]
        # 仅含带盖水杯时，泛称“水杯”应匹配到 lidded_cup1
        obj, ids, err = match_object("把水杯", lidded_only)
        self.assertIsNone(err)
        self.assertEqual(obj["id"], "lidded_cup1")

        # 同时含敞口水杯与带盖水杯时：泛称报歧义，特称分别唯一匹配
        both_cups = lidded_only + [
            {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic"},
        ]
        obj_amb, ids_amb, err_amb = match_object("把水杯", both_cups)
        self.assertIsNone(obj_amb)
        self.assertEqual(set(ids_amb), {"cup1", "lidded_cup1"})
        self.assertIn("多个匹配", err_amb)

        obj_lid, _, err_lid = match_object("把带盖水杯", both_cups)
        self.assertIsNone(err_lid)
        self.assertEqual(obj_lid["id"], "lidded_cup1")

        obj_open, _, err_open = match_object("把敞口水杯", both_cups)
        self.assertIsNone(err_open)
        self.assertEqual(obj_open["id"], "cup1")

    def test_sharp_tool_handle_grasp_and_yaw_alignment(self):
        from run_sim import run_simulation
        layout_path = ROOT / "data/sim_layouts/sharp_tool_safety.json"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            # 1. 未确认锋利物安全 -> needs_clarification，机械臂不运动
            s0 = run_simulation(layout_path, "把小刀放到盒子左边", output_dir=out_dir)
            self.assertEqual(s0["status"], "needs_clarification")
            self.assertFalse(s0["executed"])

            # 2. 确认仅抓手柄 -> 自动对齐旋转 35° 小刀的短边偏航角并绕开电脑/手办安全收纳
            s_ok = run_simulation(layout_path, "把小刀放到盒子左边", confirm_sharp="yes", record=True, output_dir=out_dir)
            self.assertEqual(s_ok["status"], "ready_for_review")
            self.assertTrue(s_ok["executed"])
            self.assertIsNotNone(s_ok["execution"]["grasp_yaw_deg"])
            self.assertEqual(s_ok["execution"]["all_phase_visual_nofly_violations"], 0)
            self.assertLess(s_ok["execution"]["placement_error_m"], 0.05)

    def test_multistep_atomic_precheck_and_continuous_execution(self):
        from run_sim import run_simulation
        fixture = {
            "name": "multistep_fixture",
            "objects": [
                {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic",
                 "contains_liquid": True, "fill_level": "partial", "fragile": True, "electrical": False, "pos": [0.26, 0.04]},
                {"id": "pc1", "category": "laptop", "color": "silver", "material": "metal",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": True, "pos": [0.0, 0.14]},
                {"id": "box1", "category": "box", "color": "red", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False, "pos": [-0.24, -0.06]},
                {"id": "tissue1", "category": "tissue", "color": "white", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False,
                 "pos": [0.22, -0.10], "rot": [0, 0, 90]},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            lf = out_dir / "multistep_fixture.json"
            lf.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")

            # 1. 原子级预检：第 2 步放抽纸到小纸盒上（不稳定堆叠）-> 整链 blocked，第 1 步也不执行！
            s_blk = run_simulation(lf, "先把水杯放到电脑左边，再把抽纸放到盒子上", output_dir=out_dir)
            self.assertTrue(s_blk["is_multistep"])
            self.assertEqual(s_blk["status"], "blocked")
            self.assertFalse(s_blk["executed"])

            # 2. 两步均安全（含旋转 90° 抽纸盒偏航角自适应抓取）-> 连续执行两段抓放并生成完整轨迹与 GIF
            s_ok = run_simulation(lf, "先把水杯放到电脑左边，再把抽纸放到电脑前面", record=True, output_dir=out_dir)
            self.assertTrue(s_ok["is_multistep"])
            self.assertEqual(s_ok["status"], "ready_for_review")
            self.assertTrue(s_ok["executed"])
            self.assertEqual(len(s_ok["multistep_summaries"]), 2)
            self.assertEqual(s_ok["execution"]["all_phase_visual_nofly_violations"], 0)
            self.assertTrue(Path(s_ok["gif"]).is_file())


if __name__ == "__main__":
    unittest.main()
