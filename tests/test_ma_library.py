"""歌单准备与音量边界；所有 transport 都是内存替身。"""
import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace
from core.services.music import MusicService
from core.services.native_bridge import NativeBridgeService
from core.services.operation_records import OperationRecords
from ha.custom_components.xiaoai_bridge.ma_adapter import MusicAssistantAdapter
from ha.custom_components.xiaoai_bridge.music_api import _sanitize
from core.services.conversation_tools import ConversationTools


class LibraryTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {'MUSIC_ENABLE': '1'})
        env.start()
        self.addCleanup(env.stop)
        self.speaker = SimpleNamespace(get_media_status=AsyncMock(return_value={'status': 'unknown'}))
        self.calls = []
        async def queue(action, payload):
            self.calls.append((action, payload))
            return {'status': 'accepted', 'accepted': True, 'confirmation': 'accepted_only'}
        bridge = NativeBridgeService(OperationRecords(tmp.name + '/records.sqlite3'), lambda: self.speaker)
        self.service = MusicService(bridge, lambda: self.speaker, queue_provider=queue)
        self.library_calls = []
        async def library(action, payload):
            self.library_calls.append((action, payload))
            offset, limit = payload.get('offset', 0), payload.get('limit', 100)
            count = min(limit, max(0, 235 - offset))
            return {'tracks': [{'track_id': f'netease_bridge://track/{i + 1}', 'title': f'歌{i}',
                                'playable': i != 2} for i in range(offset, offset + count)],
                    'more': offset + count < 235, 'next_offset': offset + count if offset + count < 235 else None}
        self.service.library_provider = library

    async def test_long_playlist_prepared_then_batched_and_modes_reset_once(self):
        result = await self.service.playlist('10', request_id='whole')
        self.assertEqual(result.status, 'accepted')
        batches = [p for a, p in self.calls if a == 'enqueue']
        self.assertEqual([len(p['track_ids']) for p in batches], [100, 100, 34])
        self.assertEqual([p['enqueue'] for p in batches], ['replace', 'add', 'add'])
        self.assertEqual([p['reset_modes'] for p in batches], [True, False, False])
        flattened = [t for p in batches for t in p['track_ids']]
        self.assertEqual(flattened, [f'netease_bridge://track/{i}' for i in range(1, 236) if i != 3])
        self.assertEqual(result.response['skipped_count'], 1)
        self.assertTrue(all(payload['ready'] for _, payload in self.library_calls))
        await self.service.playlist('10', request_id='whole')
        self.assertEqual(len(self.calls), 3)

    async def test_next_batches_preserve_order_at_ma_insert_point(self):
        await self.service.playlist('10', enqueue='next', request_id='next-list')
        queue = ['current', 'old']
        for _, payload in self.calls:
            self.assertEqual(payload['enqueue'], 'next')
            queue[1:1] = payload['track_ids']
        self.assertEqual(queue[1:-1], [f'netease_bridge://track/{i}' for i in range(1, 236) if i != 3])

    async def test_late_preparation_failure_keeps_old_queue(self):
        original = self.service.library_provider
        async def failure(action, payload):
            if payload['offset']:
                raise TimeoutError()
            return await original(action, payload)
        self.service.library_provider = failure
        result = await self.service.playlist('10', request_id='prep-fail')
        self.assertEqual((result.status, result.confirmation), ('rejected', 'not_submitted'))
        self.assertEqual(self.calls, [])

    async def test_all_unplayable_keeps_old_queue(self):
        self.service.library_provider = AsyncMock(return_value={'tracks': [
            {'track_id': 'netease_bridge://track/1', 'playable': False}], 'more': False})
        result = await self.service.playlist('10', request_id='empty')
        self.assertEqual(result.status, 'rejected')
        self.assertEqual(self.calls, [])

    async def test_new_control_cancels_pending_replace_and_duplicate_does_not(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow(*args):
            entered.set()
            await release.wait()
            return {'tracks': [{'track_id': 'netease_bridge://track/1', 'playable': True}], 'more': False}
        self.service.library_provider = slow
        pending = asyncio.create_task(self.service.playlist('10', request_id='slow'))
        await entered.wait()
        # 同 ID 重投不触发回调，不取消第一次准备。
        await self.service.playlist('10', request_id='slow')
        await self.service.stop(request_id='latest')
        release.set()
        result = await pending
        self.assertEqual(result.status, 'rejected')
        self.assertEqual([a for a, _ in self.calls], ['stop'])

    async def test_relative_unknown_is_audited_and_never_submitted(self):
        result = await self.service.volume_relative(request_id='relative')
        self.assertEqual((result.status, result.error), ('rejected', 'music_volume_unknown'))
        self.assertEqual(self.calls, [])
        self.speaker.get_media_status.return_value = {'volume_level': .2}
        replay = await self.service.volume_relative(request_id='relative')
        self.assertEqual(replay.status, 'rejected')
        self.assertEqual(self.calls, [])

    async def test_relative_uses_actual_and_readback_matches(self):
        self.speaker.get_media_status = AsyncMock(side_effect=[{'volume_level': .3}, {'volume_level': .35}])
        result = await self.service.volume_relative(request_id='relative-ok')
        self.assertEqual(self.calls[-1][1]['volume_level'], .35)
        self.assertEqual((result.status, result.confirmation), ('completed', 'verified'))
        self.assertEqual(result.response['source'], 'device_readback')

    async def test_absolute_unknown_only_accepted_no_optimistic_cache(self):
        result = await self.service.volume(.2, request_id='absolute')
        self.assertEqual((result.status, result.confirmation), ('accepted', 'accepted_only'))
        self.assertNotIn('volume_level', await self.service.device_status())
        self.speaker.get_media_status.return_value = {'volume_level': .43}
        self.assertEqual((await self.service.device_status())['volume_level'], .43)

    async def test_strict_schema_and_read_queries_do_not_consume_mutation(self):
        for name, args in [('music_status', {'extra': 1}), ('music_shuffle', {'enabled': 'false'}),
                           ('music_repeat', {'mode': 'forever'}), ('music_playlist_play', {})]:
            with self.assertRaises(ValueError):
                await self.service.invoke(name, args, session_key='test', request_id='bad')
        self.service.library_provider = AsyncMock(return_value={'items': []})
        tools = ConversationTools(None, 'test', music=self.service, defer_music=False)
        await tools.invoke('read', 'music_playlists', '{}')
        await tools.invoke('write', 'music_stop', '{}')
        self.assertEqual([a for a, _ in self.calls], ['stop'])

    async def test_library_privacy_and_numbering(self):
        self.service.library_provider = AsyncMock(return_value={'items': [
            {'playlist_id': str(i), 'name': f'单{i}', 'token': 'SECRET', 'url': 'https://secret.test'} for i in range(1, 5)],
            'cookie': 'SECRET', 'more': True, 'next_offset': 6})
        result = await self.service.playlist_search('单', offset=3)
        self.assertEqual([r['number'] for r in result['items']], [4, 5, 6])
        self.assertEqual(len(result['items']), 3)
        self.assertNotIn('SECRET', json.dumps(result))
        safe = _sanitize({'tracks': [{'track_id': 'netease_bridge://track/1', 'title': '歌',
                                     'url': 'SECRET', 'cookie': 'SECRET', 'playable': True}],
                          'more': True, 'next_offset': 100}, operation='library')
        self.assertNotIn('SECRET', json.dumps(safe))
        self.assertEqual(safe['next_offset'], 100)

    async def test_personal_matches_precede_public_and_ambiguity_never_plays(self):
        async def library(action, payload):
            if action == 'playlists':
                return {'items': [{'playlist_id': '1', 'name': '睡前音乐', 'owner': '我'},
                                  {'playlist_id': '2', 'name': '睡前音乐', 'owner': '收藏者'}], 'more': False}
            raise AssertionError('个人命中时不搜索公开库')
        self.service.library_provider = library
        result = await self.service.playlist_find('睡前音乐')
        self.assertEqual(result['status'], 'needs_selection')
        self.assertEqual(result['source'], 'personal')
        self.assertEqual([r['number'] for r in result['items']], [1, 2])
        self.assertEqual(self.calls, [])

    async def test_liked_playlist_alias_uses_liked_scope_instead_of_public_search(self):
        calls = []
        async def library(action, payload):
            calls.append((action, payload))
            if action == 'playlists' and payload.get('scope') == 'liked':
                return {'items': [{'playlist_id': '9', 'name': '我喜欢的音乐', 'scope': 'liked'}], 'more': False}
            if action == 'playlists':
                self.fail('liked alias must not search all personal playlists')
            if action == 'playlist_search':
                self.fail('liked alias must not fall back to public search')
            raise AssertionError(action)
        self.service.library_provider = library
        result = await self.service.playlist_find('我喜欢的歌单')
        self.assertEqual(result['status'], 'unique_match')
        self.assertEqual(result['source'], 'personal')
        self.assertEqual(result['items'][0]['playlist_id'], '9')
        self.assertEqual(calls[0][1]['scope'], 'liked')

    async def test_no_personal_match_falls_back_to_three_public_candidates(self):
        async def library(action, payload):
            if action == 'playlists':
                return {'items': [], 'more': False}
            return {'items': [{'playlist_id': str(i), 'name': f'歌单{i}'} for i in range(1, 5)], 'total': 4}
        self.service.library_provider = library
        result = await self.service.playlist_find('合成')
        self.assertEqual((result['status'], result['source']), ('needs_selection', 'public'))
        self.assertEqual(len(result['items']), 3)
        self.assertEqual(self.calls, [])

    async def test_readonly_definitions_are_unique_and_find_remains_readonly(self):
        self.service.library_provider = AsyncMock(return_value={'items': [], 'more': False})
        tools = ConversationTools(None, 'test', music=self.service,
                                  home=SimpleNamespace(read_only=True, definitions=[]))
        names = [d['function']['name'] for d in tools.definitions]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn('music_playlist_find', names)
        self.assertIn('music_queue', names)
        self.assertNotIn('music_volume_relative', names)
        await tools.invoke('readonly', 'music_playlist_find', '{"query":"合成"}')
        self.assertFalse(tools._mutation_sent)
        with self.assertRaisesRegex(ValueError, 'read_only'):
            await tools.invoke('write', 'music_stop', '{}')
        self.assertEqual(self.calls, [])

    async def test_status_reports_queue_and_device_conflicts_separately(self):
        async def queue(*args):
            return {'status': 'playing', 'title': '队列歌曲', 'volume_level': .9}
        self.service.queue_provider = queue
        self.speaker.get_media_status.return_value = {'status': 'idle', 'volume_level': .23}
        data = await self.service.status_snapshot()
        self.assertEqual(data['queue']['status'], 'playing')
        self.assertEqual(data['device'], {'status': 'idle', 'volume_level': .23})
        self.assertNotIn('volume_level', data['queue'])

    async def test_modes_validate_before_transport_and_duplicate_is_once(self):
        await self.service.shuffle(True, request_id='shuffle')
        await self.service.shuffle(True, request_id='shuffle')
        for mode in ('off', 'one', 'all'):
            await self.service.repeat(mode, request_id='repeat-' + mode)
        self.assertEqual([a for a, _ in self.calls], ['shuffle', 'repeat', 'repeat', 'repeat'])
        with self.assertRaises(ValueError):
            await self.service.shuffle('false', request_id='invalid')

    async def test_queue_read_is_bounded_and_private_fields_removed(self):
        async def queue(*args):
            return {'items': [{'title': '合成歌曲', 'position': 1, 'url': 'SECRET', 'cookie': 'SECRET'}],
                    'more': True, 'next_offset': 20}
        self.service.queue_provider = queue
        data = await self.service.invoke('music_queue', {}, session_key='test', request_id='read')
        self.assertEqual(data['next_offset'], 20)
        self.assertNotIn('SECRET', str(data))


class AdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_native_extension_preserves_pagination_and_ready(self):
        adapter = MusicAssistantAdapter(None, 'http://ma.test')
        response = {'tracks': [], 'more': True, 'next_offset': 200}
        adapter.command = AsyncMock(side_effect=[[{'provider': 'netease_bridge', 'path': 'netease_bridge_x://'}], response])
        result = await adapter('library', {'action': 'playlist_tracks', 'playlist_id': '10',
                                           'offset': 100, 'limit': 100, 'ready': True})
        self.assertEqual(result, response)
        adapter.command.assert_awaited_with('netease_bridge/netease_bridge_x/library', action='playlist_tracks',
                                          playlist_id='10', offset=100, limit=100, ready=True)

    async def test_batch_preparation_failure_never_clears_queue_or_modes(self):
        adapter = MusicAssistantAdapter(None, 'http://ma.test')
        adapter.command = AsyncMock(side_effect=ValueError('failed'))
        with self.assertRaises(ValueError):
            await adapter('queue', {'action': 'enqueue', 'track_ids': ['netease_bridge://track/1'],
                                    'enqueue': 'replace', 'reset_modes': True})
        self.assertEqual([c.args[0] for c in adapter.command.await_args_list], ['music/item_by_uri'])

    async def test_new_adapter_control_supersedes_pending_preparation(self):
        adapter = MusicAssistantAdapter(None, 'http://ma.test')
        entered, release = asyncio.Event(), asyncio.Event()
        commands = []
        async def command(name, **args):
            commands.append(name)
            if name == 'music/item_by_uri':
                entered.set()
                await release.wait()
                return {'name': '合成歌曲'}
            return None
        adapter.command = command
        pending = asyncio.create_task(adapter('queue', {'action': 'enqueue', 'enqueue': 'replace',
                                          'track_ids': ['netease_bridge://track/1'], 'reset_modes': True}))
        await entered.wait()
        await adapter('queue', {'action': 'stop'})
        release.set()
        result = await pending
        self.assertEqual(result['confirmation'], 'not_submitted')
        self.assertEqual(commands, ['music/item_by_uri', 'player_queues/stop'])

    async def test_adapter_preparation_deadline_never_mutates_queue_later(self):
        from unittest.mock import patch
        adapter = MusicAssistantAdapter(None, 'http://ma.test')
        commands = []
        async def command(name, **args):
            commands.append(name)
            await asyncio.Event().wait()
        adapter.command = command
        timeout = asyncio.timeout
        with patch('ha.custom_components.xiaoai_bridge.ma_adapter.asyncio.timeout', side_effect=lambda seconds: timeout(.01)):
            result = await adapter('queue', {'action': 'enqueue', 'track_ids': ['netease_bridge://track/1'],
                                             'enqueue': 'replace', 'reset_modes': True})
        self.assertEqual((result['status'], result['confirmation']), ('rejected', 'not_submitted'))
        self.assertEqual(commands, ['music/item_by_uri'])
