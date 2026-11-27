"""在 MA 原生运行环境验证地址过期重取上限；仅使用合成响应。"""
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

try:
    HAS_MA = importlib.util.find_spec('music_assistant.mass') is not None
except ModuleNotFoundError:
    HAS_MA = False


@unittest.skipUnless(HAS_MA, 'requires the deployed MA runtime image')
class NeteaseStreamRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def test_expired_url_refreshed_once_and_second_failure_is_not_replayed(self):
        from music_assistant.providers.netease_bridge import NeteaseBridge
        from music_assistant_models.errors import AudioError
        class Response:
            def __init__(self, status):
                self.status = status
                self.content = self
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            async def iter_chunked(self, size):
                yield b'synthetic-audio'
        for statuses, expected in [([403, 200], [b'synthetic-audio']), ([403, 403], None)]:
            calls = []
            def get(url, **kwargs):
                calls.append(url)
                return Response(statuses.pop(0))
            provider = object.__new__(NeteaseBridge)
            provider.mass = SimpleNamespace(http_session=SimpleNamespace(get=get))
            provider.request = AsyncMock(return_value={'url': 'https://synthetic.test/fresh'})
            details = SimpleNamespace(item_id='1', data={'url': 'https://synthetic.test/expired'})
            if expected:
                self.assertEqual([chunk async for chunk in provider.get_audio_stream(details)], expected)
            else:
                with self.assertRaises(AudioError):
                    _ = [chunk async for chunk in provider.get_audio_stream(details)]
            self.assertEqual(len(calls), 2)
            provider.request.assert_awaited_once_with('/resolve/1')

@unittest.skipUnless(HAS_MA, 'requires the MA runtime image')
class NeteaseLibraryRuntimeTest(unittest.IsolatedAsyncioTestCase):
    def provider(self):
        from music_assistant.providers.netease_bridge import NeteaseBridge
        provider = object.__new__(NeteaseBridge)
        provider.config = SimpleNamespace(instance_id='netease_bridge_test')
        provider.manifest = SimpleNamespace(domain='netease_bridge')
        provider.mass = SimpleNamespace(register_api_command=lambda name, handler: lambda: None)
        return provider

    async def test_native_models_browse_pagination_and_library_privacy(self):
        from music_assistant_models.enums import MediaType
        p = self.provider()
        async def request(path, **params):
            if path == '/search':
                return {'results': [{'id': '1', 'title': '合成歌曲', 'artists': [{'id': '2', 'name': '合成歌手'}], 'album': {}}]}
            if path == '/playlists/10':
                if params.get('limit') == 0:
                    return {'id': '10', 'name': '合成歌单'}
                return {'tracks': [{'id': '1', 'title': '合成歌曲', 'playable': False, 'artists': []}],
                        'offset': 100, 'limit': 100, 'more': True, 'next_offset': 200}
            return {'items': [{'id': '10', 'name': '合成歌单', 'creator': '合成用户', 'scope': 'created', 'cookie': 'SECRET'}],
                    'offset': 0, 'more': True, 'next_offset': 100}
        p.request = AsyncMock(side_effect=request)
        result = await p.search('合成', [MediaType.TRACK, MediaType.PLAYLIST])
        self.assertEqual(len(result.tracks), 1)
        self.assertEqual(len(result.playlists), 1)
        self.assertEqual(result.playlists[0].provider, 'netease_bridge_test')
        from music_assistant_models.enums import ProviderFeature
        self.assertNotIn(ProviderFeature.LIBRARY_PLAYLISTS, p.supported_features)
        self.assertFalse(result.playlists[0].favorite)
        rows = await p.browse('netease_bridge_test://playlists/created')
        self.assertEqual(rows[-1].path, 'netease_bridge_test://playlists/created?offset=100')
        data = await p.library('playlist_tracks', playlist_id='10', offset=100, limit=100, ready=True)
        self.assertEqual(data['next_offset'], 200)
        self.assertFalse(data['tracks'][0]['playable'])
        self.assertEqual(data['tracks'][0]['track_id'], 'netease_bridge://track/1')
        p.request.assert_awaited_with('/playlists/10', offset=100, limit=100, ready='1')
        self.assertNotIn('SECRET', str(await p.library('playlists')))

    async def test_native_extension_registers_and_unloads(self):
        p = self.provider()
        registered = {}
        def register(name, handler):
            registered[name] = handler
            return lambda: registered.pop(name)
        p.mass.register_api_command = register
        await p.handle_async_init()
        self.assertIn('netease_bridge/netease_bridge_test/library', registered)
        # 使用 MA 自己的 API 参数解析器，而非只看 Python 方法可调用。
        from music_assistant.helpers.api import APICommandHandler
        handler = APICommandHandler.parse('netease_bridge/netease_bridge_test/library', p.library)
        self.assertIn('action', str(handler))
        await p.unload()
        self.assertEqual(registered, {})

    async def test_login_expired_only_blocks_personal_library(self):
        from music_assistant_models.errors import LoginFailed
        p = self.provider()
        async def request(path, **args):
            if path == '/playlists':
                raise LoginFailed('合成失效')
            return {'items': [{'id': '1', 'name': '公开榜单'}]}
        p.request = AsyncMock(side_effect=request)
        self.assertEqual(await p.library('playlists'), {'error': 'netease_login_expired'})
        self.assertEqual(len((await p.library('toplists'))['items']), 1)

    async def test_native_ma_stops_after_five_consecutive_load_failures(self):
        from music_assistant.controllers.player_queues import PlayerQueuesController
        from music_assistant_models.errors import AudioError, MediaNotFoundError
        from unittest.mock import patch, Mock
        import logging
        controller = object.__new__(PlayerQueuesController)
        queue = SimpleNamespace(resume_pos=0, current_index=0, index_in_buffer=0,
                                flow_mode_stream_log=[], flow_mode=False, next_item_id_enqueued=None, session_id='')
        controller._queues = {'isolated': queue}
        controller._transitioning_players = set()
        controller.logger = logging.getLogger('silent-ma-test')
        callbacks = []
        controller.mass = SimpleNamespace(config=SimpleNamespace(get_player_config_value=AsyncMock(return_value=False)),
                                          call_later=lambda delay, callback, *args, **kwargs: callbacks.append((callback, args)),
                                          players=SimpleNamespace(play_media=AsyncMock()))
        controller.signal_update = Mock()
        controller.get_item = lambda *args: SimpleNamespace(name='合成失败歌曲', uri='synthetic://track/1', available=True, media_item=None)
        controller._get_next_index = lambda queue_id, index, **kwargs: index + 1
        controller._load_item = AsyncMock(side_effect=AudioError('合成取流失败'))
        await controller.play_index('isolated', 0)
        with self.assertRaises(MediaNotFoundError):
            await callbacks[0][0](*callbacks[0][1])
        self.assertEqual(controller._load_item.await_count, 5)
        controller.mass.players.play_media.assert_not_awaited()

    async def test_native_queue_replace_add_next_and_modes(self):
        from music_assistant.controllers.player_queues import PlayerQueuesController
        from music_assistant_models.enums import PlayerState, QueueOption
        from collections import deque
        from unittest.mock import Mock
        p = self.provider()
        controller = object.__new__(PlayerQueuesController)
        queue = SimpleNamespace(enqueued_media_items=[], radio_source=[],
                                state=PlayerState.PLAYING, index_in_buffer=0, current_index=0,
                                shuffle_enabled=False, items=0, current_item=None)
        controller._queue_items = {'isolated': []}
        controller._queues = {'isolated': queue}
        queue.repeat_mode = 'off'
        controller.get = lambda *a: queue
        controller.clear = lambda *a, **k: controller._queue_items.__setitem__('isolated', [])
        controller.get_item = lambda queue_id, index: controller._queue_items[queue_id][index]
        controller.update_items = lambda queue_id, items: controller._queue_items.__setitem__(queue_id, items)
        controller.play_index = AsyncMock()
        controller.signal_update = Mock()
        controller.mass = SimpleNamespace(players=SimpleNamespace(get=lambda *args: SimpleNamespace(announcement_in_progress=False)))
        def song(i):
            return p.parse_track({'id': str(i), 'title': f'合成歌曲{i}', 'artists': [], 'album': {}})
        await controller.play_media('isolated', [song(1), song(2)], option=QueueOption.REPLACE)
        await controller.play_media('isolated', [song(3)], option=QueueOption.ADD)
        await controller.play_media('isolated', [song(4)], option=QueueOption.NEXT)
        self.assertEqual([item.media_item.item_id for item in controller._queue_items['isolated']], ['1', '4', '2', '3'])
        controller.play_index.assert_awaited_once_with('isolated', 0)
        from music_assistant_models.enums import RepeatMode
        controller.set_shuffle('isolated', True)
        self.assertTrue(queue.shuffle_enabled)
        controller.set_shuffle('isolated', False)
        self.assertFalse(queue.shuffle_enabled)
        for mode in (RepeatMode.ONE, RepeatMode.ALL, RepeatMode.OFF):
            controller.set_repeat('isolated', mode)
            self.assertEqual(queue.repeat_mode, mode)

    async def test_bridge_ha_http_native_provider_and_queue_end_to_end(self):
        """真实 JSON/HTTP 边界 + 原生 Provider/队列，唯一播放出口为内存替身。"""
        import os
        import tempfile
        from collections import deque
        from aiohttp import web, ClientSession
        from aiohttp.test_utils import TestServer
        from unittest.mock import Mock, patch
        from music_assistant.controllers.player_queues import PlayerQueuesController
        from music_assistant_models.enums import PlayerState, QueueOption
        from core.services.home_assistant import HomeAssistantClient
        from core.services.music import MusicService, TARGET_ENTITY
        from core.services.native_bridge import NativeBridgeService
        from core.services.operation_records import OperationRecords
        from ha.custom_components.xiaoai_bridge.ma_adapter import MusicAssistantAdapter
        from ha.custom_components.xiaoai_bridge.music_api import XiaoAIBridgeMusicView
        from ha.custom_components.xiaoai_bridge.const import DOMAIN
        p = self.provider()
        async def request(path, **params):
            offset, limit = params.get('offset', 0), params.get('limit', 20)
            if path.startswith('/playlists/'):
                end = min(offset + limit, 205)
                return {'tracks': [{'id': str(i + 1), 'title': f'合成歌曲{i}', 'artists': [], 'album': {},
                                    'playable': i != 2, 'cookie': 'SECRET'} for i in range(offset, end)],
                        'more': end < 205, 'next_offset': end if end < 205 else None}
            return {'items': []}
        p.request = AsyncMock(side_effect=request)
        queue = SimpleNamespace(enqueued_media_items=[], radio_source=[], state=PlayerState.PLAYING,
                                index_in_buffer=0, current_index=0, shuffle_enabled=True, repeat_mode='all')
        native = object.__new__(PlayerQueuesController)
        native._queue_items = {TARGET_ENTITY: []}
        native._queues = {TARGET_ENTITY: queue}
        native.signal_update = Mock()
        native.get = lambda *a: queue
        native.clear = lambda *a, **k: native._queue_items.__setitem__(TARGET_ENTITY, [])
        native.update_items = lambda queue_id, rows: native._queue_items.__setitem__(queue_id, rows)
        native.play_index = AsyncMock()
        native.mass = SimpleNamespace(players=SimpleNamespace(get=lambda *a: SimpleNamespace(announcement_in_progress=False)))
        commands = []
        async def ma_http(req):
            body = await req.json()
            command, args = body['command'], body['args']
            commands.append(command)
            if command == 'music/browse':
                data = [{'provider': 'netease_bridge', 'path': p.instance_id + '://'}]
            elif command.endswith('/library'):
                data = await p.library(**args)
            elif command == 'music/item_by_uri':
                data = p.parse_track({'id': args['uri'].rsplit('/', 1)[-1], 'title': '合成歌曲', 'artists': []}).to_dict()
            elif command == 'player_queues/shuffle':
                native.set_shuffle(TARGET_ENTITY, args['shuffle_enabled'])
                data = None
            elif command == 'player_queues/repeat':
                from music_assistant_models.enums import RepeatMode
                native.set_repeat(TARGET_ENTITY, RepeatMode(args['repeat_mode']))
                data = None
            elif command == 'player_queues/play_media':
                await native.play_media(args['queue_id'], args['media'], option=QueueOption(args['option']))
                data = None
            else:
                raise AssertionError(command)
            return web.json_response(data)
        ma_app = web.Application()
        ma_app.router.add_post('/api', ma_http)
        ma_server = TestServer(ma_app)
        await ma_server.start_server()
        self.addAsyncCleanup(ma_server.close)
        session = ClientSession()
        self.addAsyncCleanup(session.close)
        adapter = MusicAssistantAdapter(session, str(ma_server.make_url('/')).rstrip('/'))
        ha_app = web.Application()
        ha_app['hass'] = SimpleNamespace(data={DOMAIN: {'music_provider': adapter}})
        view = XiaoAIBridgeMusicView()
        async def ha_http(req):
            self.assertEqual(req.headers.get('Authorization'), 'Bearer synthetic-token')
            return await view.post(req, req.match_info['operation'])
        ha_app.router.add_post('/api/xiaoai_bridge/music/{operation}', ha_http)
        ha_server = TestServer(ha_app)
        await ha_server.start_server()
        self.addAsyncCleanup(ha_server.close)
        client = HomeAssistantClient(str(ha_server.make_url('/')).rstrip('/'), 'synthetic-token')
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'MUSIC_ENABLE': '1'}):
            bridge = NativeBridgeService(OperationRecords(directory + '/audit.db'), lambda: None, evidence='mock')
            music = MusicService(bridge, lambda: None, queue_provider=client.music_queue, library_provider=client.music_library)
            outcome = await music.playlist('10', request_id='e2e')
            self.assertEqual((outcome.status, outcome.confirmation), ('accepted', 'accepted_only'))
            self.assertEqual(outcome.response, {'submitted_count': 204, 'skipped_count': 1})
            self.assertEqual([row.media_item.item_id for row in native._queue_items[TARGET_ENTITY]],
                             [str(i) for i in range(1, 206) if i != 3])
            self.assertFalse(queue.shuffle_enabled)
            self.assertEqual(queue.repeat_mode, 'off')
            native.play_index.assert_awaited_once_with(TARGET_ENTITY, 0)
            self.assertEqual(commands.count('player_queues/play_media'), 3)
            self.assertNotIn('SECRET', str(outcome.as_dict()))
