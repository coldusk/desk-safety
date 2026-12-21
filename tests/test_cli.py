import base64
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from main import main
from safety.provider import ProviderError
from test_core import scene


class CliTests(unittest.TestCase):
    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_preset_json_and_report(self):
        with tempfile.TemporaryDirectory() as folder:
            output, report = Path(folder)/'nested/task.json', Path(folder)/'task.md'
            code, out, err = self.run_cli(['--preset', 'desk', '--command', '把水杯放到电脑左边', '--output', str(output), '--report', str(report)])
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(json.loads(out), json.loads(output.read_text(encoding='utf-8')))
            self.assertIn('LIQUID_UPRIGHT', report.read_text(encoding='utf-8'))

    def test_html_output_and_preset_image_overlay(self):
        with tempfile.TemporaryDirectory() as folder:
            html_path = Path(folder)/'task.html'
            code, out, err = self.run_cli(['--preset', 'desk', '--command', '把水杯放到电脑左边', '--html', str(html_path)])
            self.assertEqual((code, err), (0, ''))
            self.assertTrue(html_path.exists())
            content = html_path.read_text(encoding='utf-8')
            self.assertIn('<!DOCTYPE html>', content)
            self.assertIn('data:image/png;base64,', content)  # 合成场景图自动叠加

    def test_html_must_not_share_path_with_output(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'same.json'
            code, _, _ = self.run_cli(['--preset', 'desk', '--command', '拿起水杯', '--output', str(path), '--html', str(path)])
            self.assertEqual(code, 1)

    def test_scene_image_requires_scene(self):
        with tempfile.TemporaryDirectory() as folder:
            img = Path(folder)/'x.jpg'
            img.write_bytes(b'\xff\xd8\xff' + b'test')
            code, out, err = self.run_cli(['--preset', 'desk', '--command', '拿起水杯', '--scene-image', str(img)])
            self.assertEqual(code, 1)
            self.assertIn('--scene-image', err)

    def test_scene_image_overlays_photo(self):
        base = Path(__file__).resolve().parents[1]/'data/photos'
        scene_file, image_file = base/'scene_desk1.json', base/'photo_desk1.jpg'
        if not (scene_file.exists() and image_file.exists()):
            self.skipTest('照片样例不存在')
        with tempfile.TemporaryDirectory() as folder:
            html_path = Path(folder)/'photo.html'
            code, out, err = self.run_cli(['--scene', str(scene_file), '--scene-image', str(image_file),
                                           '--command', '把水杯放到电脑左边', '--html', str(html_path)])
            self.assertEqual((code, err), (0, ''))
            content = html_path.read_text(encoding='utf-8')
            self.assertIn('data:image/jpeg;base64,', content)
            self.assertEqual(json.loads(out)['scene']['objects'][0]['id'], 'laptop1')

    def test_scene_image_rejects_non_image_content(self):
        with tempfile.TemporaryDirectory() as folder:
            scene_path = Path(folder)/'scene.json'
            scene_path.write_text(json.dumps(scene()), encoding='utf-8')
            fake = Path(folder)/'fake.jpg'
            fake.write_bytes(b'not an image')
            html_path = Path(folder)/'out.html'
            code, out, err = self.run_cli(['--scene', str(scene_path), '--scene-image', str(fake),
                                           '--command', '拿起水杯', '--html', str(html_path)])
            self.assertEqual(code, 1)
            self.assertIn('不符', err)

    def test_manual_scene_and_disabled_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'scene.json'
            path.write_text(json.dumps(scene()), encoding='utf-8-sig')
            code, out, err = self.run_cli(['--scene', str(path), '--command', '拿起水杯', '--no-rules'])
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(json.loads(out)['source'], 'manual_annotation')
            self.assertEqual(json.loads(out)['constraints'], [])

    def test_invalid_inputs_do_not_produce_result(self):
        cases = [[], ['--preset', 'missing', '--command', '拿起水杯'], ['--preset', 'desk'],
                 ['--scene', 'missing.json', '--command', '拿起水杯'], ['--list-scenes', '--command', 'test']]
        for args in cases:
            with self.subTest(args=args):
                code, out, err = self.run_cli(args)
                self.assertEqual(code, 1)
                self.assertEqual(out, '')
                self.assertIn('错误', err)

    def test_refuses_to_overwrite_input_or_mix_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'scene.json'
            original = json.dumps(scene())
            path.write_text(original, encoding='utf-8')
            code, _, _ = self.run_cli(['--scene', str(path), '--command', '拿起水杯', '--output', str(path)])
            self.assertEqual(code, 1)
            self.assertEqual(path.read_text(encoding='utf-8'), original)
            code, _, _ = self.run_cli(['--preset', 'desk', '--command', '拿起水杯', '--output', str(path), '--report', str(path)])
            self.assertEqual(code, 1)

    def test_vlm_image_flow_with_mock_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'test.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'test')
            task = {'action': 'pick', 'target_query': '水杯', 'destination_query': '', 'direction': None}
            with patch('main.recognize', return_value=(scene(), task)) as provider:
                code, out, err = self.run_cli(['--image', str(path), '--command', '拿起水杯'])
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(json.loads(out)['source'], 'vlm_inference')
            self.assertEqual(base64.b64decode(provider.call_args.args[0].split(',')[1]), path.read_bytes())
            with patch('main.recognize', side_effect=ProviderError('模拟连接失败')):
                code, out, err = self.run_cli(['--image', str(path), '--command', '拿起水杯'])
            self.assertEqual(code, 1)
            self.assertEqual(out, '')
            self.assertIn('模拟连接失败', err)

    def test_process_entrypoint_and_utf8_output(self):
        entry = Path(__file__).resolve().parents[1]/'main.py'
        result = subprocess.run([sys.executable, str(entry), '--preset', 'desk', '--command', '把水杯放到电脑上方'], capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'blocked')
        self.assertEqual(len(json.loads(self.run_cli(['--list-scenes'])[1])), 3)

    def test_confirm_liquid_and_interactive_clarification(self):
        # uncertainty 场景中的水瓶液体状态未知：默认 needs_clarification 且无建议步骤
        code0, out0, _ = self.run_cli(['--preset', 'uncertainty', '--command', '拿起水瓶'])
        self.assertEqual(code0, 0)
        d0 = json.loads(out0)
        self.assertEqual(d0['status'], 'needs_clarification')
        self.assertEqual(d0['task_plan'], [])

        # --confirm-liquid yes：保留 LIQUID_UPRIGHT、转为 ready_for_review 并生成建议步骤
        code1, out1, _ = self.run_cli(['--preset', 'uncertainty', '--command', '拿起水瓶', '--confirm-liquid', 'yes'])
        self.assertEqual(code1, 0)
        d1 = json.loads(out1)
        self.assertEqual(d1['status'], 'ready_for_review')
        self.assertGreater(len(d1['task_plan']), 0)
        self.assertIn('LIQUID_UPRIGHT', {c['rule_id'] for c in d1['constraints']})
        self.assertTrue(d1.get('human_clarifications'))

        # --interactive 模拟用户输入 n（空容器）
        with patch('sys.stdin', io.StringIO('n\n')):
            code2, out2, _ = self.run_cli(['--preset', 'uncertainty', '--command', '拿起水瓶', '--interactive'])
        self.assertEqual(code2, 0)
        d2 = json.loads(out2)
        self.assertEqual(d2['status'], 'ready_for_review')
        self.assertGreater(len(d2['task_plan']), 0)
        self.assertNotIn('LIQUID_UPRIGHT', {c['rule_id'] for c in d2['constraints']})
