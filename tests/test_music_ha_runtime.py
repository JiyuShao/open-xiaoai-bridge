"""在真实 HA 镜像中加载实体并连接回环 HTTP 替身；不加载家庭配置。"""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace


@unittest.skipUnless(importlib.util.find_spec('homeassistant'), 'requires the deployed HA runtime image')
class HomeAssistantRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def test_configuration_flow_creates_fixed_player_and_rejects_other_target(self):
        from homeassistant import auth, config_entries, loader
        from homeassistant.core import HomeAssistant
        from homeassistant.helpers import area_registry, device_registry, entity_registry
        import orjson
        from homeassistant.components.config.config_entries import ConfigManagerFlowResourceView
        from unittest.mock import AsyncMock, patch

        with tempfile.TemporaryDirectory() as directory:
            source = Path(__file__).resolve().parents[1] / 'ha/custom_components/xiaoai_bridge'
            shutil.copytree(source, Path(directory) / 'custom_components/xiaoai_bridge')
            hass = HomeAssistant(directory)
            loader.async_setup(hass)
            hass.config_entries = config_entries.ConfigEntries(hass, {})
            await hass.config_entries.async_initialize()
            await area_registry.async_load(hass)
            device_registry.async_setup(hass)
            await device_registry.async_load(hass)
            await entity_registry.async_load(hass)
            hass.auth = await auth.auth_manager_from_config(hass, [], [])
            try:
                flow = await hass.config_entries.flow.async_init('xiaoai_bridge', context={'source': 'user'})
                self.assertEqual(flow['type'], 'form')
                data = {'bridge_url': 'http://127.0.0.1:9092', 'token': 'synthetic-test-token',
                        'entity_id': 'media_player.some_existing_player',
                        'music_assistant_url': 'http://127.0.0.1:8095'}
                invalid = await hass.config_entries.flow.async_configure(flow['flow_id'], data)
                self.assertEqual(invalid['errors'], {'base': 'invalid_config'})
                data['entity_id'] = 'media_player.xiaoai_bridge_lx06'
                # 配置创建和 REST 序列化使用真实 HA；阻止随后的后台设备连接。
                with patch.object(config_entries.ConfigEntry, 'async_setup', new=AsyncMock(return_value=True)):
                    created = await hass.config_entries.flow.async_configure(flow['flow_id'], data)
                    await hass.async_block_till_done()
                self.assertEqual(created['type'], 'create_entry')
                serialized = ConfigManagerFlowResourceView(hass.config_entries.flow)._prepare_result_json(created)
                serialized = orjson.loads(orjson.dumps(serialized))
                entry = created['result']
                self.assertEqual(serialized['result']['entry_id'], entry.entry_id)
                self.assertEqual(entry.data['entity_id'], 'media_player.xiaoai_bridge_lx06')
                duplicate = await hass.config_entries.flow.async_init('xiaoai_bridge', context={'source': 'user'})
                duplicate = await hass.config_entries.flow.async_configure(duplicate['flow_id'], data)
                self.assertEqual(duplicate['reason'], 'already_configured')
            finally:
                await hass.async_stop()

    async def test_real_entity_loads_and_forwards_without_queue_recursion(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from ha.custom_components.xiaoai_bridge.media_player import XiaoAIBridgePlayer
        from ha.custom_components.xiaoai_bridge.const import DEFAULT_ENTITY_ID
        calls = []
        async def handle(request):
            self.assertEqual(request.headers.get('Authorization'), 'Bearer synthetic-test-token')
            body = await request.json() if request.can_read_body else None
            calls.append((request.method, request.path, body))
            if request.method == 'GET':
                return web.json_response({'data': {'status': 'unknown', 'title': None, 'volume_level': .06}})
            return web.json_response({'success': True, 'operation': {'status': 'accepted'}})
        app = web.Application()
        app.router.add_route('*', '/{path:.*}', handle)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        entry = SimpleNamespace(data={'bridge_url': str(server.make_url('/')).rstrip('/'),
                        'entity_id': DEFAULT_ENTITY_ID, 'token': 'synthetic-test-token'})
        entity = XiaoAIBridgePlayer(entry)
        await entity.async_play_media('music', 'https://example.test/stream.mp3')
        await entity.async_media_pause()
        await entity.async_media_play()
        await entity.async_media_stop()
        await entity.async_set_volume_level(.06)
        await entity.async_media_next_track()
        await entity.async_media_previous_track()
        await entity.async_update()
        self.assertEqual([path for _, path, _ in calls], [
            '/api/music/device/play', '/api/music/device/pause', '/api/music/device/resume',
            '/api/music/device/stop', '/api/music/device/volume', '/api/music/next',
            '/api/music/previous', '/api/music/device/status'])
        self.assertEqual(entity.state, 'idle')
        self.assertEqual(entity.extra_state_attributes, {'xiaoai_media_status': 'unknown'})
        self.assertEqual(entity.media_title, None)
        self.assertEqual(entity.volume_level, .06)

    async def test_poll_clears_old_volume_and_reads_modes_without_bridge_queue_recursion(self):
        from unittest.mock import AsyncMock
        from ha.custom_components.xiaoai_bridge.media_player import XiaoAIBridgePlayer
        from ha.custom_components.xiaoai_bridge.const import DEFAULT_ENTITY_ID, DOMAIN
        entry = SimpleNamespace(data={'bridge_url': 'http://127.0.0.1:1', 'entity_id': DEFAULT_ENTITY_ID, 'token': 'synthetic'})
        entity = XiaoAIBridgePlayer(entry)
        queue = AsyncMock(return_value={'shuffle_enabled': True, 'repeat_mode': 'one'})
        entity.hass = SimpleNamespace(data={DOMAIN: {'music_provider': queue}})
        entity._request = AsyncMock(side_effect=[{'data': {'volume_level': .23, 'status': 'paused'}},
                                                 {'data': {'status': 'unknown'}}, RuntimeError('offline')])
        await entity.async_update()
        self.assertEqual(entity.volume_level, .23)
        self.assertTrue(entity.shuffle)
        self.assertEqual(entity.repeat, 'one')
        await entity.async_update()
        self.assertIsNone(entity.volume_level)
        with self.assertRaises(RuntimeError):
            await entity.async_update()
        self.assertIsNone(entity.volume_level)
        self.assertTrue(all(call.args == ('GET', '/api/music/device/status') for call in entity._request.await_args_list))

    async def test_library_http_view_preserves_safe_metadata_and_pagination(self):
        from aiohttp import web, ClientSession
        from aiohttp.test_utils import TestServer
        from unittest.mock import AsyncMock
        from ha.custom_components.xiaoai_bridge.music_api import XiaoAIBridgeMusicView
        from ha.custom_components.xiaoai_bridge.const import DOMAIN
        provider = AsyncMock(return_value={'tracks': [{'track_id': 'netease_bridge://track/1',
                                                       'title': '合成歌曲', 'playable': True, 'cookie': 'SECRET'}],
                                           'offset': 100, 'more': True, 'next_offset': 200})
        view = XiaoAIBridgeMusicView()
        app = web.Application()
        app['hass'] = SimpleNamespace(data={DOMAIN: {'music_provider': provider}})
        async def post(request):
            return await view.post(request, 'library')
        app.router.add_post('/library', post)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        async with ClientSession() as session:
            async with session.post(server.make_url('/library'), json={'action': 'playlist_tracks',
                                 'playlist_id': '10', 'offset': 100, 'limit': 100, 'ready': True}) as response:
                self.assertEqual(response.status, 200)
                data = await response.json()
        self.assertEqual(data['next_offset'], 200)
        self.assertTrue(data['tracks'][0]['playable'])
        self.assertNotIn('SECRET', str(data))
