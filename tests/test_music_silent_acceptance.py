"""以 HTTP 替身验证实际 MA 命令；只绑定本机回环接口，不访问家庭设备。"""
import unittest
from aiohttp import web
from aiohttp.test_utils import TestServer
from aiohttp import ClientSession
from unittest.mock import AsyncMock
from ha.custom_components.xiaoai_bridge.ma_adapter import MusicAssistantAdapter
from core.services.conversation_tools import ConversationTools
from core.services.music import MusicService


class SilentMusicAcceptanceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        async def handle(request):
            body = await request.json()
            self.calls.append(body)
            if body['command'] == 'music/search':
                return web.json_response({'tracks': [{'uri': 'netease_bridge://track/1', 'name': '歌曲', 'artists': [], 'album': None},
                                                    {'uri': 'other://track/2', 'name': '不混入其他音源'}]})
            return web.json_response(None)
        app = web.Application()
        app.router.add_post('/api', handle)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.session = ClientSession()
        self.addAsyncCleanup(self.session.close)
        self.adapter = MusicAssistantAdapter(self.session, str(server.make_url('/')).rstrip('/'))

    async def test_search_returns_opaque_id_not_playback_url(self):
        result = await self.adapter('search', {'query': '歌曲'})
        self.assertEqual(result['results'][0]['track_id'], 'netease_bridge://track/1')
        self.assertEqual(len(result['results']), 1)
        self.assertNotIn('url', str(result))

    async def test_add_and_next_only_submit_queue_modes_not_play_command(self):
        for mode in ('add', 'next', 'replace'):
            result = await self.adapter('queue', {'action': 'enqueue', 'track_id': 'netease_bridge://track/1', 'enqueue': mode})
            self.assertEqual(result['status'], 'accepted')
        self.assertEqual([c['args']['option'] for c in self.calls], ['add', 'next', 'replace'])
        self.assertTrue(all(c['command'] == 'player_queues/play_media' for c in self.calls))
        self.assertTrue(all(c['args']['queue_id'] == 'media_player.xiaoai_bridge_lx06' for c in self.calls))

    async def test_wrong_target_is_rejected_before_http(self):
        with self.assertRaises(ValueError):
            await self.adapter('queue', {'action': 'stop', 'entity_id': 'media_player.other'})
        self.assertEqual(self.calls, [])

    async def test_deferred_music_is_submitted_after_feedback_only(self):
        class Music:
            calls = []
            async def invoke(self, *args, **kwargs):
                self.calls.append((args, kwargs))
                return {'status': 'accepted'}
            async def cancel_prepared(self, *args, **kwargs):
                pass
        music = Music()
        tools = ConversationTools(None, 'test', music=music)
        result = await tools.invoke('call-1', 'music_play', '{"track_id":"netease_bridge://track/1"}')
        self.assertEqual(result['data']['status'], 'prepared')
        self.assertEqual(music.calls, [])
        self.assertTrue(await tools.finish_feedback(True))
        self.assertFalse(await tools.finish_feedback(True))
        self.assertEqual(len(music.calls), 1)
        cancelled = ConversationTools(None, 'test', music=music)
        await cancelled.invoke('call-2', 'music_play', '{"track_id":"netease_bridge://track/2"}')
        self.assertFalse(await cancelled.finish_feedback(False))
        self.assertEqual(len(music.calls), 1)

    async def test_queue_modes_and_playlist_library_are_bounded(self):
        adapter = MusicAssistantAdapter(AsyncMock(), 'http://ma.test')
        adapter.command = AsyncMock(side_effect=[
            {'status': 'accepted'},
            {'status': 'accepted'},
            [{'path': 'netease_bridge://', 'provider': 'netease_bridge'}],
            {'items': [{'playlist_id': '1', 'name': '歌单'}]},
            [{'path': 'netease_bridge://', 'provider': 'netease_bridge'}],
            {'tracks': [{'track_id': 'netease_bridge://track/1', 'title': '歌曲'}]},
        ])
        await adapter('queue', {'action': 'shuffle', 'shuffle_enabled': True})
        await adapter('queue', {'action': 'repeat', 'repeat_mode': 'all'})
        playlists = await adapter('library', {'action': 'playlists', 'scope': 'created'})
        self.assertEqual(playlists['items'][0]['playlist_id'], '1')
        tracks = await adapter('library', {'action': 'playlist_tracks', 'playlist_id': '1'})
        self.assertEqual(tracks['tracks'][0]['track_id'], 'netease_bridge://track/1')
        commands = [call.args[0] for call in adapter.command.await_args_list]
        self.assertEqual(commands[:2], ['player_queues/shuffle', 'player_queues/repeat'])
