"""经过真实 Bridge HTTP 路由验证编排与设备入口分离、鉴权和去重。"""
import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestClient, TestServer

sys.modules.setdefault('open_xiaoai_server', types.SimpleNamespace())
from core.ref import GLOBAL_STATES
from core.services.api_server import APIServer
from core.services.music import MusicService
from core.services.native_bridge import NativeBridgeService
from core.services.operation_records import OperationRecords


class MusicHTTPTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {'MUSIC_ENABLE': '1', 'OPEN_XIAOAI_TOKEN': 'synthetic-only'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.device_calls, self.queue_calls = [], []
        async def play(**kwargs):
            self.device_calls.append(kwargs)
            return True
        async def queue(action, payload):
            self.queue_calls.append((action, payload))
            return {'status': 'accepted', 'accepted': True, 'confirmation': 'accepted_only'}
        speaker = types.SimpleNamespace(play=play)
        bridge = NativeBridgeService(OperationRecords(self.temp.name + '/operations.sqlite3'), lambda: speaker)
        self.music = MusicService(bridge, lambda: speaker, queue_provider=queue)
        app = types.SimpleNamespace(native_bridge=bridge, music_service=self.music, conversation_tools={})
        state = patch.dict(GLOBAL_STATES, {'app': app}, clear=True)
        state.start()
        self.addCleanup(state.stop)
        config = patch('core.services.api_server.ConfigManager.instance', return_value=types.SimpleNamespace(get_app_config=lambda key, default=None: default))
        config.start()
        self.addCleanup(config.stop)
        self.server = APIServer()
        self.client = TestClient(TestServer(self.server.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers = {'Authorization': 'Bearer synthetic-only'}

    async def test_auth_and_high_device_boundaries_and_duplicate(self):
        payload = {'track_id': 'netease_bridge://track/1', 'request_id': 'play-1', 'enqueue': 'add'}
        response = await self.client.post('/api/music/play', json=payload)
        self.assertEqual(response.status, 401)
        for _ in range(2):
            response = await self.client.post('/api/music/play', json=payload, headers=self.headers)
            self.assertEqual(response.status, 200)
        self.assertEqual(len(self.queue_calls), 1)
        self.assertEqual(self.device_calls, [])
        response = await self.client.post('/api/music/device/play', json={'url': 'https://example.test/stream.mp3', 'request_id': 'device-1'}, headers=self.headers)
        self.assertEqual(response.status, 200)
        self.assertEqual(len(self.device_calls), 1)
        self.assertEqual(len(self.queue_calls), 1)

    async def test_standalone_hermes_tool_executes_instead_of_staying_prepared(self):
        response = await self.client.post('/api/tools/music_play', headers=self.headers, json={
            'request_id': 'standalone-1', 'arguments': {'track_id': 'netease_bridge://track/1'}})
        self.assertEqual(response.status, 200)
        body = await response.json()
        self.assertEqual(body['result']['data']['status'], 'accepted')
        self.assertEqual(len(self.queue_calls), 1)
        self.assertEqual(self.device_calls, [])

    async def test_voice_resume_and_skip_wait_for_feedback_then_handoff_once(self):
        from core.services.conversation_tools import ConversationTools
        for action in ('resume', 'next', 'previous'):
            with self.subTest(action=action):
                self.queue_calls.clear()
                key = 'agent:xiaoai-doubao:voice-' + action
                tools = ConversationTools(self.server.native_bridge, key, music=self.music)
                GLOBAL_STATES['app'].conversation_tools[key] = tools
                response = await self.client.post('/api/tools/music_' + action, headers=self.headers, json={
                    'request_id': 'voice-' + action, 'session_key': key, 'arguments': {}})
                self.assertEqual(response.status, 200)
                self.assertEqual((await response.json())['result']['data']['status'], 'prepared')
                self.assertEqual(self.queue_calls, [])
                self.assertTrue(tools.has_deferred_playback)
                self.assertTrue(await tools.finish_feedback(True))
                self.assertFalse(await tools.finish_feedback(True))
                self.assertEqual([call[0] for call in self.queue_calls], [action])

    async def test_cancelled_voice_resume_is_audited_and_never_replayed(self):
        from core.services.conversation_tools import ConversationTools
        tools = ConversationTools(self.server.native_bridge, 'test', music=self.music)
        await tools.invoke('cancel-resume', 'music_resume', '{}')
        self.assertFalse(await tools.finish_feedback(False))
        self.assertEqual(self.queue_calls, [])
        replay = await self.music.resume(request_id='cancel-resume', session_key='test')
        self.assertEqual(replay.error, 'cancelled_before_submit')
        self.assertEqual(self.queue_calls, [])

    async def test_cli_reads_live_volume_without_playback_or_queue_mutation(self):
        reads = []
        async def media_status():
            reads.append(True)
            return {'status': 'unknown', 'volume_level': 0.23}
        self.music.speaker_provider = lambda: types.SimpleNamespace(get_media_status=media_status)
        response = await self.client.get('/api/music/device/status')
        self.assertEqual(response.status, 401)
        self.assertEqual(reads, [])
        tool = Path(__file__).resolve().parents[1] / 'skills/xiaoai-bridge/tools/xiaoai-bridge'
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(tool), 'music_status',
            env={**os.environ, 'OPENXIAOAI_BASE_URL': str(self.client.make_url('/'))},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        self.assertEqual(process.returncode, 0, stderr.decode())
        self.assertEqual(json.loads(stdout)['data'], {'status': 'unknown', 'volume_level': 0.23})
        self.assertEqual(reads, [True])
        self.assertEqual(self.device_calls, [])
        self.assertEqual(self.queue_calls, [])

    async def test_shuffle_repeat_http_arguments_are_forwarded(self):
        for action, args in [('shuffle', {'shuffle_enabled': True}), ('repeat', {'repeat_mode': 'one'})]:
            response = await self.client.post('/api/music/' + action, headers=self.headers,
                                              json={**args, 'request_id': 'http-' + action})
            self.assertEqual(response.status, 200)
            self.assertTrue((await response.json())['success'])
        self.assertEqual(self.queue_calls[0][1]['shuffle_enabled'], True)
        self.assertEqual(self.queue_calls[1][1]['repeat_mode'], 'one')
        self.assertEqual(self.device_calls, [])
