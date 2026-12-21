import json
import tempfile
import unittest
from pathlib import Path

from safety.core import analyze
from safety.visualize import render_html, write_html
from test_core import scene


class VisualizeTests(unittest.TestCase):
    def test_html_contains_key_sections(self):
        result = analyze(scene(), "把白色陶瓷水杯放到电脑左边")
        html_text = render_html(result)
        self.assertIn("<!DOCTYPE html>", html_text)
        self.assertIn("桌面操作任务规范", html_text)
        self.assertIn("场景与物体识别", html_text)
        self.assertIn("任务解析", html_text)
        self.assertIn("安全约束", html_text)
        self.assertIn("LIQUID_UPRIGHT", html_text)
        self.assertIn("FRAGILE_GENTLE", html_text)
        self.assertIn("cup1", html_text)
        self.assertIn("pc1", html_text)

    def test_html_escapes_user_text(self):
        result = analyze(scene(), "把白色陶瓷水杯放到电脑左边")
        result["command"] = '<script>alert("x")</script>'
        html_text = render_html(result)
        self.assertNotIn("<script>alert", html_text)
        self.assertIn("&lt;script&gt;", html_text)

    def test_html_embeds_scene_image_when_provided(self):
        result = analyze(scene(), "拿起水杯")
        png = b"\x89PNG\r\n\x1a\n" + b"fake-image-bytes"
        html_text = render_html(result, scene_image_bytes=png)
        self.assertIn("data:image/png;base64,", html_text)
        self.assertIn("sceneimg", html_text)

    def test_write_html_to_file(self):
        result = analyze(scene(), "拿起水杯")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "task.html"
            write_html(result, path)
            self.assertTrue(path.exists())
            self.assertIn("安全约束", path.read_text(encoding="utf-8"))

    def test_html_highlights_target_destination_and_object_table(self):
        result = analyze(scene(), "把白色陶瓷水杯放到电脑左边")
        result["model"] = "qwen2.5vl:7b"
        png = b"\x89PNG\r\n\x1a\n" + b"fake-image-bytes"
        html_text = render_html(result, scene_image_bytes=png)
        self.assertIn("ov-target", html_text)
        self.assertIn("ov-dest", html_text)
        self.assertIn("objtable", html_text)
        self.assertIn("qwen2.5vl:7b", html_text)


if __name__ == "__main__":
    unittest.main()
