"""通过隔离 HTTP 服务验证豆包文件合成协议与凭据边界，不连接音箱。"""

import asyncio
import base64
import json
import sys
import types
import unittest

from aiohttp import web
from aiohttp.test_utils import TestServer

sys.modules.setdefault("open_xiaoai_server", types.SimpleNamespace())

from core.services.tts.doubao import DoubaoTTS
from scripts.generate_tts import fetch_encoded_audio


class DoubaoHTTPTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.body = '\n'.join((
            json.dumps({"code": 0, "data": base64.b64encode(b"audio-data").decode()}),
            json.dumps({"code": 20000000}),
        ))

        async def handle(request):
            self.calls.append((request.path, dict(request.headers), await request.json()))
            return web.Response(status=self.status, text=self.body, headers={"Location": "/unexpected"})

        app = web.Application()
        app.router.add_post("/{tail:.*}", handle)
        self.server = TestServer(app, host="127.0.0.1")
        await self.server.start_server()
        self.tts = DoubaoTTS(api_key="test-only-secret", api_url=str(self.server.make_url("/synthesize")))

    async def asyncTearDown(self):
        await self.server.close()

    async def fetch(self):
        return await asyncio.to_thread(fetch_encoded_audio, self.tts, "测试", "mp3", 1.2, None, 24000)

    async def test_stream_is_collected_with_api_key_and_official_payload(self):
        self.assertEqual(b"audio-data", await self.fetch())
        path, headers, body = self.calls[0]
        self.assertEqual("/synthesize", path)
        self.assertEqual("test-only-secret", headers["X-Api-Key"])
        self.assertIn("X-Api-Request-Id", headers)
        self.assertNotIn("X-Api-App-Id", headers)
        self.assertNotIn("X-Api-Access-Key", headers)
        self.assertEqual(20, body["req_params"]["audio_params"]["speech_rate"])

    async def test_http_error_body_cannot_leak_credentials(self):
        self.status = 401
        self.body = "provider echoed test-only-secret"
        with self.assertRaises(RuntimeError) as result:
            await self.fetch()
        self.assertIn("401", str(result.exception))
        self.assertNotIn("test-only-secret", str(result.exception))

    async def test_protocol_error_message_cannot_leak_credentials(self):
        self.body = json.dumps({"code": 45000010, "message": "provider echoed test-only-secret"})
        with self.assertRaises(RuntimeError) as result:
            await self.fetch()
        self.assertIn("45000010", str(result.exception))
        self.assertNotIn("test-only-secret", str(result.exception))

    async def test_redirect_is_rejected_without_forwarding_api_key(self):
        self.status = 307
        with self.assertRaises(RuntimeError):
            await self.fetch()
        self.assertEqual(["/synthesize"], [call[0] for call in self.calls])
