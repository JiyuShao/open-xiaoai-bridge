"""独立 skill 客户端合同：全部使用内存 HTTP 替身，不连接设备。"""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import patch


loader = importlib.machinery.SourceFileLoader(
    'bridge_skill_cli', str(Path(__file__).resolve().parents[1] / 'skills/xiaoai-bridge/tools/xiaoai-bridge'))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)


class BridgeSkillCLITest(unittest.TestCase):
    def test_runtime_env_literal_values_and_process_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, '.env').write_text(
                'export OPEN_XIAOAI_TOKEN = "literal=a#b" # comment\n'
                "OPENXIAOAI_BASE_URL='http://bridge:9092'\n")
            with patch.dict(os.environ, {'HERMES_HOME': directory}, clear=True):
                self.assertEqual(cli.runtime_value('OPEN_XIAOAI_TOKEN'), 'literal=a#b')
                self.assertEqual(cli.runtime_value('OPENXIAOAI_BASE_URL'), 'http://bridge:9092')
                os.environ['OPEN_XIAOAI_TOKEN'] = 'process-value'
                self.assertEqual(cli.runtime_value('OPEN_XIAOAI_TOKEN'), 'process-value')

    def test_all_non_health_requests_require_token_before_network(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(cli.urllib.request, 'urlopen') as send:
            for path in ('/api/tools', '/api/music/device/status', '/api/xiaoai/command', '/api/xiaoai/operations'):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'OPEN_XIAOAI_TOKEN'):
                    cli.request(path)
            send.assert_not_called()

    def test_health_remains_available_without_credentials(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(cli.urllib.request, 'urlopen') as send:
            send.return_value.__enter__.return_value.read.return_value = b'{"success":true}'
            self.assertTrue(cli.request('/api/health')['success'])
            self.assertNotIn('Authorization', send.call_args.args[0].headers)

    def test_base_url_rejects_embedded_credentials_and_query(self):
        for base in ('http://user:secret@bridge', 'http://bridge?token=secret', 'file:///private'):
            with self.subTest(base=base), patch.dict(os.environ, {
                'OPENXIAOAI_BASE_URL': base, 'OPEN_XIAOAI_TOKEN': 'fake-only'}, clear=True), \
                 patch.object(cli.urllib.request, 'urlopen') as send:
                with self.assertRaisesRegex(ValueError, 'invalid_bridge_base_url'):
                    cli.request('/api/tools')
                send.assert_not_called()

    def test_error_body_and_transport_reason_are_not_exposed(self):
        for error in (
            urllib.error.HTTPError('http://bridge', 503, 'private-secret', {},
                                   io.BytesIO(b'{"error":"private-secret"}')),
            urllib.error.URLError('private-secret'),
        ):
            with patch.dict(os.environ, {'OPEN_XIAOAI_TOKEN': 'fake-only'}, clear=True), \
                 patch.object(cli.urllib.request, 'urlopen', side_effect=error):
                with self.assertRaises(RuntimeError) as caught:
                    cli.request('/api/tools')
                self.assertNotIn('private-secret', str(caught.exception))

    def test_cli_exit_code_follows_nested_operation(self):
        for status, code in (('accepted', 0), ('completed', 0), ('prepared', 0),
                             ('rejected', 2), ('unknown', 2), ('failed', 2)):
            result = {'success': True, 'result': {'data': {'status': status, 'request_id': 'test-only'}}}
            with self.subTest(status=status), patch.object(cli, 'request', return_value=result), \
                 patch('sys.argv', ['bridge', 'tool_call', 'music_pause', '{}', '--request-id', 'test-only']), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(), code)
                self.assertEqual(json.loads(output.getvalue()), result)

    def test_record_context_forwards_expected_day_and_segment(self):
        with patch.object(cli, 'request', return_value={'success': True}) as send, \
             patch('sys.argv', ['bridge', 'record_context', '--day', '2026-11-06', '--segment-id', 'test-only']), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(), 0)
            send.assert_called_once_with('/api/records/context', 'POST',
                                         {'day': '2026-11-06', 'segment_id': 'test-only'})

    def test_library_error_inside_success_envelope_is_failure(self):
        self.assertTrue(cli.operation_failed({
            'success': True, 'result': {'data': {'error': 'netease_login_expired'}}}))

    def test_unknown_observation_is_not_a_failed_operation(self):
        self.assertFalse(cli.operation_failed({'success': True, 'data': {
            'status': 'unknown', 'volume_level': 0.23}}))


if __name__ == '__main__':
    unittest.main()
