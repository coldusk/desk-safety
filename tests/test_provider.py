import base64
import json
import os
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from safety.core import InputError
from safety.provider import ProviderError, decode_image, normalize_vlm_output, recognize
from test_core import scene

PNG = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'test').decode()


class ProviderTests(unittest.TestCase):
    def test_image_rejects_non_image_and_wrong_signature(self):
        for image in ['https://example.com/test.png', 'data:image/png;base64,YWJj', None]:
            with self.assertRaises(InputError):
                decode_image(image)

    def mock_service(self, protocol):
        output = {'scene': scene(), 'task': {'action': 'pick', 'target_query': '白色水杯', 'destination_query': '', 'direction': None}}
        content = json.dumps(output)
        response = {'message': {'content': content}} if protocol == 'ollama' else {'choices': [{'message': {'content': content}}]}
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
        return opener

    def test_both_protocols(self):
        for protocol in ['chat_completions', 'ollama']:
            with self.subTest(protocol=protocol):
                opener = self.mock_service(protocol)
                with patch.dict(os.environ, {'VLM_API_URL': 'http://127.0.0.1:11434/api/chat', 'VLM_MODEL': 'test-model', 'VLM_PROTOCOL': protocol}), patch('urllib.request.build_opener', return_value=opener):
                    result_scene, task = recognize(PNG, '拿起白色水杯')
                    self.assertEqual(task['action'], 'pick')
                    self.assertEqual(len(result_scene['objects']), 2)
                    request = opener.open.call_args.args[0]
                    payload = json.loads(request.data)
                    self.assertFalse(payload['stream'])
                    self.assertEqual(payload['model'], 'test-model')

    def test_network_error_is_not_silent_demo_fallback(self):
        opener = MagicMock()
        opener.open.side_effect = urllib.error.URLError('test')
        with patch.dict(os.environ, {'VLM_API_URL': 'http://127.0.0.1:11434/api/chat', 'VLM_MODEL': 'test'}), patch('urllib.request.build_opener', return_value=opener):
            with self.assertRaises(ProviderError):
                recognize(PNG, '拿起水杯')

    def test_missing_config_and_insecure_remote_endpoint(self):
        for values in [{}, {'VLM_API_URL': 'http://remote.example/v1', 'VLM_MODEL': 'test'}]:
            with patch.dict(os.environ, values, clear=True):
                with self.assertRaises(ProviderError):
                    recognize(PNG, '拿起水杯')

    def test_normalize_pixel_bbox_liquid_string_and_nested_task(self):
        raw = {
            'scene': {
                'objects': [
                    {
                        'id': 'obj1', 'category': 'cup', 'color': 'white', 'material': 'ceramic',
                        'contains_liquid': 'coffee', 'fill_level': 'partial',
                        'fragile': 'true', 'electrical': 'false', 'sharp': 'unknown',
                        'bbox': [100, 200, 300, 600], 'evidence': '白色咖啡杯'
                    }
                ],
                'task': {'action': 'move', 'target_query': '咖啡杯', 'destination_query': '电脑', 'direction': '左边'}
            }
        }
        norm_scene, norm_task = normalize_vlm_output(raw, image_size=(1000, 1000))
        obj = norm_scene['objects'][0]
        self.assertTrue(obj['contains_liquid'])
        self.assertTrue(obj['fragile'])
        self.assertFalse(obj['electrical'])
        self.assertIsNone(obj['sharp'])
        self.assertEqual(obj['bbox'], [0.1, 0.2, 0.3, 0.6])
        self.assertEqual(norm_task['action'], 'place')
        self.assertEqual(norm_task['direction'], 'left')

    def test_ollama_options_and_retry_on_bad_json(self):
        good = json.dumps({'scene': scene(), 'task': {'action': 'pick', 'target_query': '白色水杯', 'destination_query': '', 'direction': None}})
        bad_resp = json.dumps({'message': {'content': 'not valid json'}}).encode()
        good_resp = json.dumps({'message': {'content': good}}).encode()
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.side_effect = [bad_resp, good_resp]
        env = {'VLM_API_URL': 'http://127.0.0.1:11434/api/chat', 'VLM_MODEL': 'qwen2.5vl:7b',
               'VLM_PROTOCOL': 'ollama', 'VLM_RETRIES': '1'}
        with patch.dict(os.environ, env), patch('urllib.request.build_opener', return_value=opener):
            result_scene, task = recognize(PNG, '拿起白色水杯')
            self.assertEqual(task['action'], 'pick')
            self.assertEqual(len(result_scene['objects']), 2)
            self.assertEqual(opener.open.call_count, 2)
            payload = json.loads(opener.open.call_args.args[0].data)
            self.assertEqual(payload['options']['temperature'], 0)
            self.assertEqual(payload['options']['num_ctx'], 8192)



