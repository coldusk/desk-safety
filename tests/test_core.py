import copy
import unittest

from safety.core import (
    InputError,
    analyze,
    apply_liquid_clarification,
    get_pending_liquid_target,
    match_object,
    parse_task,
    validate_scene,
)
from safety.provider import decode_model_json


def scene():
    return {"objects": [
        {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic", "contains_liquid": True, "fill_level": "full", "fragile": True, "electrical": False},
        {"id": "pc1", "category": "laptop", "color": "silver", "material": "metal", "electrical": True},
    ]}


class CoreTests(unittest.TestCase):
    def test_cup_to_laptop(self):
        result = analyze(scene(), "把白色陶瓷水杯放到电脑左边")
        self.assertEqual(result["task"]["action"], "place")
        self.assertEqual(result["task"]["target_id"], "cup1")
        self.assertEqual(result["task"]["destination_id"], "pc1")
        self.assertEqual(result["task"]["direction"], "left")
        self.assertEqual(result["status"], "ready_for_review")
        self.assertFalse(result["executable"])
        self.assertTrue({"LIQUID_UPRIGHT", "FRAGILE_GENTLE", "LIQUID_ELECTRICAL"} <= {c["rule_id"] for c in result["constraints"]})

    def test_ambiguous_target(self):
        data = scene()
        other = copy.deepcopy(data["objects"][0])
        other["id"] = "cup2"
        data["objects"].append(other)
        result = analyze(data, "拿起水杯")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertIsNone(result["task"]["target_id"])

    def test_color_mismatch_does_not_fall_back(self):
        result = analyze(scene(), "拿起红色水杯")
        self.assertIsNone(result["task"]["target_id"])

    def test_model_cannot_drop_original_color_requirement(self):
        spec = {"action": "pick", "target_query": "水杯", "destination_query": "", "direction": None}
        result = analyze(scene(), "拿起红色水杯", task_spec=spec)
        self.assertIsNone(result["task"]["target_id"])

    def test_dangerous_destination_blocked(self):
        result = analyze(scene(), "把水杯放到电脑上面")
        self.assertEqual(result["status"], "blocked")

    def test_unknown_liquid_not_assumed_empty(self):
        data = scene()
        data["objects"][0].pop("contains_liquid")
        data["objects"][0]["fill_level"] = "unknown"
        result = analyze(data, "拿起水杯")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertIn("LIQUID_UPRIGHT", [c["rule_id"] for c in result["constraints"]])

    def test_conflicting_attributes_rejected(self):
        data = scene()
        data["objects"][0]["fill_level"] = "empty"
        with self.assertRaises(InputError):
            validate_scene(data)

    def test_duplicate_ids_rejected(self):
        data = scene()
        data["objects"][1]["id"] = "cup1"
        with self.assertRaises(InputError):
            validate_scene(data)

    def test_place_needs_destination(self):
        self.assertEqual(analyze(scene(), "放下水杯")["status"], "needs_clarification")

    def test_place_without_destination_gives_clear_messages(self):
        result = analyze(scene(), "放下水杯")
        self.assertEqual(result["status"], "needs_clarification")
        text = " ".join(result["clarifications"])
        self.assertIn("目的地", text)
        self.assertIn("方向", text)

    def test_place_and_direction_synonyms(self):
        result = analyze(scene(), "把水杯搁到电脑上边")
        self.assertEqual(result["task"]["action"], "place")
        self.assertEqual(result["task"]["target_id"], "cup1")
        self.assertEqual(result["task"]["destination_id"], "pc1")
        self.assertEqual(result["task"]["direction"], "above")

    def test_match_object_messages(self):
        objects = scene()["objects"]
        self.assertIn("多个物体类别", match_object("水杯电脑", objects)[2])
        self.assertIn("没有可识别的物体类别", match_object("蛋糕", objects)[2])

    def test_negative_and_multiple_tasks_not_executed(self):
        for command in ["不要拿起水杯", "拿起水杯然后触碰电脑", "移动水杯", "拿起水杯和电脑"]:
            with self.subTest(command=command):
                self.assertEqual(analyze(scene(), command)["status"], "needs_clarification")

    def test_same_target_destination(self):
        self.assertEqual(analyze(scene(), "把水杯放到水杯左边")["status"], "needs_clarification")

    def test_fenced_json_and_invalid_model_output(self):
        self.assertEqual(decode_model_json('```json\n{"ok": true}\n```'), {"ok": True})
        for raw in ['Here is {"ok":true}', '[]', '{bad json}']:
            with self.assertRaises(InputError):
                decode_model_json(raw)

    def test_invalid_boolean_and_bbox(self):
        for field, value in [("fragile", "false"), ("bbox", [0.5, 0, 0.2, 1])]:
            data = scene()
            data["objects"][0][field] = value
            with self.assertRaises(InputError):
                validate_scene(data)

    def test_extended_aliases_and_electrical_devices(self):
        ext_scene = {"objects": [
            {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic",
             "contains_liquid": True, "fill_level": "partial", "fragile": True,
             "electrical": False, "sharp": False, "evidence": "咖啡杯"},
            {"id": "kb1", "category": "keyboard", "color": "gray", "material": "plastic",
             "contains_liquid": False, "fill_level": "empty", "fragile": False,
             "electrical": True, "sharp": False, "evidence": "机械键盘"},
            {"id": "plant1", "category": "plant", "color": "green", "material": "unknown",
             "contains_liquid": False, "fill_level": "empty", "fragile": False,
             "electrical": False, "sharp": False, "evidence": "绿植"},
        ]}
        blocked = analyze(ext_scene, "把咖啡杯放到键盘上方")
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("LIQUID_ELECTRICAL", {c["rule_id"] for c in blocked["constraints"]})
        ok = analyze(ext_scene, "把咖啡杯放到绿植右边")
        self.assertEqual(ok["status"], "ready_for_review")
        self.assertEqual(ok["task"]["destination_id"], "plant1")
        touch_kb = analyze(ext_scene, "触碰键盘")
        self.assertEqual(touch_kb["status"], "blocked")
        self.assertIn("ELECTRICAL_TOUCH", {c["rule_id"] for c in touch_kb["constraints"]})

    def test_liquid_clarification_flow_and_safety_boundary(self):
        data = scene()
        data["objects"][0]["contains_liquid"] = None
        data["objects"][0]["fill_level"] = "unknown"
        initial = analyze(data, "把水杯放到电脑左边")
        self.assertEqual(initial["status"], "needs_clarification")
        self.assertEqual(initial["task_plan"], [])
        pending = get_pending_liquid_target(initial)
        self.assertIsNotNone(pending)
        self.assertEqual(pending["object_id"], "cup1")

        # 确认含液体：保留防洒约束、转为 ready_for_review 且生成建议步骤
        s_yes, note_yes = apply_liquid_clarification(initial["scene"], "cup1", True)
        res_yes = analyze(s_yes, "把水杯放到电脑左边")
        self.assertEqual(res_yes["status"], "ready_for_review")
        self.assertGreater(len(res_yes["task_plan"]), 0)
        self.assertIn("LIQUID_UPRIGHT", {c["rule_id"] for c in res_yes["constraints"]})
        self.assertIn("含液体", note_yes)

        # 确认含液体但目的地为电脑上方：仍必须保持 blocked（不可绕过安全规则）
        res_above = analyze(s_yes, "把水杯放到电脑上方")
        self.assertEqual(res_above["status"], "blocked")
        self.assertEqual(res_above["task_plan"], [])

        # 确认空容器：移除液体约束并生成建议步骤
        s_no, note_no = apply_liquid_clarification(initial["scene"], "cup1", False)
        res_no = analyze(s_no, "把水杯放到电脑左边")
        self.assertEqual(res_no["status"], "ready_for_review")
        self.assertGreater(len(res_no["task_plan"]), 0)
        self.assertNotIn("LIQUID_UPRIGHT", {c["rule_id"] for c in res_no["constraints"]})
        self.assertIn("空容器", note_no)

    def test_short_direction_suffix_on_box_and_laptop(self):
        data = scene()
        data["objects"].append({
            "id": "box1", "category": "box", "color": "red", "material": "paper",
            "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False,
        })
        ok = analyze(data, "把水杯放在盒子上")
        self.assertEqual(ok["status"], "ready_for_review")
        self.assertEqual(ok["task"]["destination_id"], "box1")
        self.assertEqual(ok["task"]["direction"], "above")
        blk = analyze(data, "把水杯放在电脑上")
        self.assertEqual(blk["status"], "blocked")

    def test_stack_on_fragile_and_unstable_support_blocked(self):
        from safety.core import analyze_sequence, apply_sharp_confirmation, get_pending_sharp_target, split_multistep_command
        data = {
            "objects": [
                {"id": "cup1", "category": "cup", "color": "white", "material": "ceramic",
                 "contains_liquid": True, "fill_level": "partial", "fragile": True, "electrical": False},
                {"id": "fig1", "category": "anime_figure", "color": "white", "material": "unknown",
                 "contains_liquid": False, "fill_level": "empty", "fragile": True, "electrical": False},
                {"id": "tissue1", "category": "tissue", "color": "white", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False},
                {"id": "box1", "category": "box", "color": "red", "material": "paper",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False},
                {"id": "knife1", "category": "knife", "color": "silver", "material": "metal",
                 "contains_liquid": False, "fill_level": "empty", "fragile": False, "electrical": False, "sharp": True},
            ]
        }
        # 1. 水杯放到易碎手办上 -> STACK_ON_FRAGILE + STACK_UNSTABLE_SUPPORT 拦截
        r_frag = analyze(data, "把水杯放到手办上")
        self.assertEqual(r_frag["status"], "blocked")
        rids = {c["rule_id"] for c in r_frag["constraints"]}
        self.assertIn("STACK_ON_FRAGILE", rids)
        self.assertIn("STACK_UNSTABLE_SUPPORT", rids)

        # 2. 抽纸放到小纸盒上（非易碎但底面超出承托面）-> STACK_UNSTABLE_SUPPORT 拦截
        r_uns = analyze(data, "把抽纸放到盒子上")
        self.assertEqual(r_uns["status"], "blocked")
        self.assertIn("STACK_UNSTABLE_SUPPORT", {c["rule_id"] for c in r_uns["constraints"]})

        # 3. 锋利物人工确认闭环
        r_sharp0 = analyze(data, "把小刀放到盒子左边")
        self.assertEqual(r_sharp0["status"], "needs_clarification")
        self.assertIsNotNone(get_pending_sharp_target(r_sharp0))
        s_conf, note = apply_sharp_confirmation(r_sharp0["scene"], "knife1", True)
        self.assertIn("手柄", note)
        r_sharp1 = analyze(s_conf, "把小刀放到盒子左边")
        self.assertEqual(r_sharp1["status"], "ready_for_review")
        self.assertTrue({"SHARP_HANDLE_GRASP", "SHARP_CLEARANCE"} <= {c["rule_id"] for c in r_sharp1["constraints"]})
        # 即使确认了手柄抓取，把小刀放易碎手办上方仍必须被 blocked
        r_sharp_blk = analyze(s_conf, "把小刀放到手办上")
        self.assertEqual(r_sharp_blk["status"], "blocked")

        # 4. 多步拆解与原子级安全预检（第 2 步危险则整链 blocked）
        parts = split_multistep_command("先把水杯放到盒子上，再把抽纸放到盒子上")
        self.assertEqual(len(parts), 2)
        seq = analyze_sequence(data, "先把水杯放到盒子上，再把抽纸放到盒子上")
        self.assertTrue(seq["is_multistep"])
        self.assertEqual(seq["status"], "blocked")
        self.assertEqual(len(seq["steps"]), 2)

    def test_diagonal_compound_directions(self):
        self.assertEqual(parse_task("把小刀放在手办的右后方")["direction"], "behind_right")
        self.assertEqual(parse_task("把水杯放到电脑左前方")["direction"], "front_left")
        self.assertEqual(parse_task("把水杯放到电脑右前")["direction"], "front_right")
        self.assertEqual(parse_task("把水杯放到电脑左后侧")["direction"], "behind_left")


if __name__ == "__main__":
    unittest.main()
