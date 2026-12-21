import base64
import io
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app
from test_core import scene


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.create_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_index_and_status(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("桌面机器人任务解析与安全约束助手", html)
        with urllib.request.urlopen(self.base + "/api/status", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertGreaterEqual(len(data["presets"]), 3)

    def test_analyze_preset_endpoint(self):
        body = json.dumps({"mode": "preset", "preset_id": "desk", "command": "把水杯放到电脑上方"}).encode("utf-8")
        req = urllib.request.Request(self.base + "/api/analyze", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["result"]["status"], "blocked")
            self.assertIn("LIQUID_ELECTRICAL", data["html"])

    def test_analyze_image_with_preprocessing_and_mock_vlm(self):
        img = Image.new("RGB", (2400, 1800), (180, 200, 220))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        mock_task = {"action": "pick", "target_query": "白色水杯", "destination_query": "", "direction": None}
        payload = {
            "mode": "image",
            "image_base64": b64,
            "filename": "big.jpg",
            "command": "拿起白色水杯",
            "max_side": 1200,
            "preprocess": True,
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.base + "/api/analyze", body, {"Content-Type": "application/json"})
        with patch("app.recognize", return_value=(scene(), mock_task)):
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["result"]["source"], "vlm_inference")
        self.assertTrue(data["preprocess"]["applied"])
        self.assertEqual(data["preprocess"]["processed_size"], [1200, 900])

    def test_clarify_endpoint_generates_task_plan(self):
        # 1. uncertainty 预置场景拿起水瓶 -> needs_clarification + pending_liquid 非空 + 建议步骤为空
        req1 = urllib.request.Request(
            self.base + "/api/analyze",
            json.dumps({"mode": "preset", "preset_id": "uncertainty", "command": "拿起水瓶"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req1, timeout=5) as resp:
            d1 = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(d1["result"]["status"], "needs_clarification")
        self.assertEqual(d1["result"]["task_plan"], [])
        self.assertIsNotNone(d1["pending_liquid"])

        # 2. 调用 /api/clarify 确认含液体 -> ready_for_review + 生成建议步骤 + 人工澄清记录
        req2 = urllib.request.Request(
            self.base + "/api/clarify",
            json.dumps({
                "scene": d1["result"]["scene"],
                "command": d1["result"]["command"],
                "object_id": d1["pending_liquid"]["object_id"],
                "contains_liquid": True,
                "use_rules": True,
                "source": "preset_annotation",
                "preset_id": "uncertainty",
            }).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req2, timeout=5) as resp:
            d2 = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(d2["ok"])
        self.assertEqual(d2["result"]["status"], "ready_for_review")
        self.assertGreater(len(d2["result"]["task_plan"]), 0)
        self.assertIsNone(d2["pending_liquid"])
        self.assertIn("人工澄清记录", d2["html"])

    def test_batch_scan_analyze_clarify_and_selective_export(self):
        with tempfile.TemporaryDirectory() as src_dir, tempfile.TemporaryDirectory() as out_dir:
            src = Path(src_dir)
            # 创建 3 张测试图（检验自然排序：img2 在 img10 前）+ 1 个非图片文件应被忽略
            for name in ("img10.jpg", "img2.png", "img1.jpg"):
                img = Image.new("RGB", (400, 300), (160, 180, 200))
                img.save(src / name)
            (src / "notes.txt").write_text("ignore me", encoding="utf-8")

            # 1. 扫描文件夹
            req_scan = urllib.request.Request(
                self.base + "/api/batch/scan",
                json.dumps({"folder": str(src)}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            scan = json.loads(urllib.request.urlopen(req_scan, timeout=5).read().decode("utf-8"))
            self.assertTrue(scan["ok"])
            self.assertEqual([it["filename"] for it in scan["items"]], ["img1.jpg", "img2.png", "img10.jpg"])
            batch_id = scan["batch_id"]

            # 缩略图接口可用
            with urllib.request.urlopen(self.base + scan["items"][0]["thumb_url"], timeout=5) as tr:
                self.assertEqual(tr.status, 200)
                self.assertTrue(tr.read().startswith(b"\xff\xd8\xff"))

            # 2. 按顺序分析前 2 张图：第 1 张液体未知（需澄清），第 2 张放电脑上方（被阻止）
            unknown_scene = scene()
            unknown_scene["objects"][0]["contains_liquid"] = None
            unknown_scene["objects"][0]["fill_level"] = "unknown"
            t1 = {"action": "place", "target_query": "水杯", "destination_query": "电脑", "direction": "left"}
            t2 = {"action": "place", "target_query": "水杯", "destination_query": "电脑", "direction": "above"}

            with patch("app.recognize", side_effect=[(unknown_scene, t1), (scene(), t2)]):
                r1 = json.loads(urllib.request.urlopen(urllib.request.Request(
                    self.base + "/api/batch/analyze-item",
                    json.dumps({"batch_id": batch_id, "item_id": "01", "command": "把水杯放到电脑左边"}).encode("utf-8"),
                    {"Content-Type": "application/json"},
                ), timeout=10).read().decode("utf-8"))
                r2 = json.loads(urllib.request.urlopen(urllib.request.Request(
                    self.base + "/api/batch/analyze-item",
                    json.dumps({"batch_id": batch_id, "item_id": "02", "command": "把水杯放到电脑上方"}).encode("utf-8"),
                    {"Content-Type": "application/json"},
                ), timeout=10).read().decode("utf-8"))

            self.assertEqual(r1["result"]["status"], "needs_clarification")
            self.assertIsNotNone(r1["pending_liquid"])
            self.assertEqual(r2["result"]["status"], "blocked")
            self.assertIsNone(r2["pending_liquid"])

            # 3. 逐个澄清第 1 张图（确认含液体 -> ready_for_review + 生成建议步骤）
            rc = json.loads(urllib.request.urlopen(urllib.request.Request(
                self.base + "/api/batch/clarify-item",
                json.dumps({"batch_id": batch_id, "item_id": "01", "contains_liquid": True}).encode("utf-8"),
                {"Content-Type": "application/json"},
            ), timeout=5).read().decode("utf-8"))
            self.assertEqual(rc["result"]["status"], "ready_for_review")
            self.assertGreater(len(rc["result"]["task_plan"]), 0)
            self.assertIsNone(rc["pending_liquid"])

            # 4. 按需选择导出（仅选 html + summary_csv，不选 json / md）
            exp = json.loads(urllib.request.urlopen(urllib.request.Request(
                self.base + "/api/batch/export",
                json.dumps({
                    "batch_id": batch_id,
                    "output_dir": out_dir,
                    "formats": ["html", "summary_csv"],
                }).encode("utf-8"),
                {"Content-Type": "application/json"},
            ), timeout=5).read().decode("utf-8"))
            self.assertTrue(exp["ok"])
            self.assertEqual(exp["item_count"], 2)
            out_names = sorted(p.name for p in Path(out_dir).iterdir())
            self.assertEqual(out_names, ["01_img1.html", "02_img2.html", "batch_summary.csv"])
            csv_text = (Path(out_dir) / "batch_summary.csv").read_text(encoding="utf-8-sig")
            self.assertIn("ready_for_review", csv_text)
            self.assertIn("blocked", csv_text)


if __name__ == "__main__":
    unittest.main()
