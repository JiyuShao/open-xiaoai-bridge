"""用户可见音乐语义：队列隔离、设备执行、隐私、超时与恢复。"""
import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from core.services.music import MusicService
from core.services.native_bridge import NativeBridgeService
from core.services.operation_records import OperationRecords


class FakeSpeaker:
    def __init__(self):
        self.calls = []
        self.observed = {'status': 'unknown'}

    async def play(self, **kwargs):
        self.calls.append(('play', kwargs))
        return True

    async def set_playing(self, playing):
        self.calls.append(('set_playing', playing))
        return True

    async def set_volume(self, volume):
        self.calls.append(('volume', volume))
        return True

    async def stop_media_playback(self):
        self.calls.append(('stop', None))
        return True

    async def get_media_status(self):
        return self.observed


class MusicServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.env = patch.dict(os.environ, {'MUSIC_ENABLE': '1'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.speaker = FakeSpeaker()
        self.bridge = NativeBridgeService(OperationRecords(self.directory.name + '/operations.sqlite3'), lambda: self.speaker)
        self.calls = []
        self.observed = {'status': 'playing', 'track_id': 'netease_bridge://track/1'}

        async def queue(action, payload):
            self.calls.append((action, payload))
            if action == 'status':
                return self.observed
            return {'status': 'accepted', 'accepted': True, 'confirmation': 'accepted_only'}
        self.service = MusicService(self.bridge, lambda: self.speaker, queue_provider=queue)

    async def test_queue_modes_never_play_directly_and_next_is_distinct(self):
        for mode in ('replace', 'play', 'add', 'next'):
            result = await self.service.play(track_id='netease_bridge://track/1', enqueue=mode, request_id=mode)
            self.assertEqual(result.status, 'accepted')
        await self.service.next(request_id='step-next')
        self.assertEqual([action for action, _ in self.calls], ['enqueue'] * 4 + ['next'])
        self.assertEqual([p['enqueue'] for _, p in self.calls[:4]], ['replace', 'play', 'add', 'next'])
        self.assertEqual(self.speaker.calls, [])

    async def test_missing_provider_does_not_fall_back_to_device(self):
        self.service.queue_provider = None
        result = await self.service.play('https://example.test/a.mp3', request_id='missing')
        self.assertEqual(result.status, 'rejected')
        self.assertEqual(self.speaker.calls, [])

    async def test_search_returns_only_opaque_id_and_metadata(self):
        async def search(query):
            return {'results': [
                {'track_id': 'netease_bridge://track/1', 'title': '歌曲', 'cookie': 'synthetic-secret', 'url': 'https://private.test/secret'},
                {'track_id': 'https://private.test/secret', 'title': 'drop'},
            ]}
        self.service.search_provider = search
        result = await self.service.search('歌曲')
        self.assertEqual(result, [{'track_id': 'netease_bridge://track/1', 'title': '歌曲'}])

    async def test_library_and_playlist_tools_use_read_provider_and_bound_results(self):
        async def library(action, payload):
            if action == 'playlists':
                return {'items': [{'playlist_id': str(i), 'name': f'歌单{i}'} for i in range(30)]}
            if action == 'playlist_tracks':
                return {'tracks': [{'track_id': 'netease_bridge://track/1', 'title': '歌曲'}]}
            if action == 'toplists':
                return {'items': [{'playlist_id': '3', 'name': '榜单'}]}
            return {'items': []}
        self.service.library_provider = library
        result = await self.service.invoke('music_playlists', {'scope': 'all'}, session_key='test', request_id='library-1')
        self.assertEqual(len(result['items']), 20)
        tracks = await self.service.invoke('music_playlist_tracks', {'playlist_id': '1'}, session_key='test', request_id='library-2')
        self.assertEqual(tracks['tracks'][0]['track_id'], 'netease_bridge://track/1')
        self.assertIn('music_playlist_play', {d['function']['name'] for d in self.service.definitions})

    async def test_playlist_play_uses_queue_without_direct_speaker(self):
        async def library(action, payload):
            return {'tracks': [{'track_id': 'netease_bridge://track/1', 'playable': True}]}
        self.service.library_provider = library
        result = await self.service.playlist('123', request_id='playlist-play')
        self.assertEqual(result.status, 'accepted')
        self.assertEqual(self.calls[-1][0], 'enqueue')
        self.assertEqual(self.calls[-1][1]['track_ids'], ['netease_bridge://track/1'])
        self.assertEqual(self.speaker.calls, [])

    async def test_empty_playlist_never_replaces_existing_queue(self):
        async def library(action, payload):
            return {'tracks': []}
        self.service.library_provider = library
        result = await self.service.playlist('123', request_id='playlist-empty')
        self.assertEqual(result.status, 'rejected')
        self.assertEqual(self.calls, [])

    async def test_device_transport_has_own_audit_and_never_requeues(self):
        await self.service.device_action('play', {'url': 'https://example.test/a.mp3'}, request_id='device-play')
        for action in ('pause', 'resume', 'stop', 'volume'):
            result = await self.service.device_action(action, {'volume_level': .06}, request_id='device-' + action)
            self.assertEqual(result.status, 'accepted')
        self.assertEqual(len(self.speaker.calls), 5)
        self.assertEqual(self.calls, [])
        record = (await self.bridge.get('device-play')).as_dict()
        self.assertNotIn('https://', json.dumps(record))

    async def test_duplicate_is_once_but_same_id_with_different_url_conflicts(self):
        for _ in range(2):
            await self.service.device_action('play', {'url': 'https://example.test/a.mp3'}, request_id='duplicate')
        with self.assertRaises(ValueError):
            await self.service.device_action('play', {'url': 'https://example.test/b.mp3'}, request_id='duplicate')
        self.assertEqual(len(self.speaker.calls), 1)

    async def test_unknown_queue_result_never_claims_completion(self):
        async def queue(*args):
            return {}
        self.service.queue_provider = queue
        result = await self.service.next(request_id='invalid-result')
        self.assertEqual(result.status, 'unknown')

    async def test_device_status_does_not_reuse_optimistic_state(self):
        await self.service.device_action('play', {'url': 'https://example.test/a.mp3'}, request_id='status-play')
        self.assertEqual((await self.service.device_status())['status'], 'unknown')
        self.speaker.observed = {'status': 'paused'}
        self.assertEqual((await self.service.device_status())['status'], 'paused')

    async def test_resume_once_after_conversation_even_if_unknown(self):
        await self.service.suspend_for_conversation(request_id='suspend')
        await self.service.suspend_for_conversation(request_id='suspend-again')
        async def queue(action, payload):
            self.calls.append((action, payload))
            return {'status': 'unknown'}
        self.service.queue_provider = queue
        await self.service.resume_after_conversation(request_id='resume')
        result = await self.service.resume_after_conversation(request_id='resume-again')
        self.assertEqual(result['status'], 'not_suspended')
        self.assertEqual([a for a, _ in self.calls].count('pause'), 1)
        self.assertEqual([a for a, _ in self.calls].count('resume'), 1)

    async def test_new_play_does_not_resume_old_music_on_exit(self):
        await self.service.suspend_for_conversation()
        await self.service.play(track_id='netease_bridge://track/2')
        result = await self.service.resume_after_conversation()
        self.assertEqual(result['status'], 'not_suspended')

    async def test_explicit_resume_does_not_resume_again_when_conversation_exits(self):
        await self.service.suspend_for_conversation(request_id='suspend-explicit')
        await self.service.resume(request_id='explicit-resume')
        result = await self.service.resume_after_conversation()
        self.assertEqual(result['status'], 'not_suspended')
        self.assertEqual([action for action, _ in self.calls], ['status', 'pause', 'resume'])

    async def test_timeout_and_duplicate_do_not_replay(self):
        async def queue(action, payload):
            self.calls.append((action, payload))
            await asyncio.sleep(.2)
        self.service.queue_provider = queue
        first = await self.service.play(track_id='netease_bridge://track/1', request_id='slow', timeout_ms=100)
        duplicate = await self.service.play(track_id='netease_bridge://track/1', request_id='slow', timeout_ms=100)
        self.assertEqual((first.status, duplicate.status), ('unknown', 'unknown'))
        self.assertEqual(len(self.calls), 1)

    async def test_cancelled_prepared_request_is_audited_and_not_replayed(self):
        args = {'track_id': 'netease_bridge://track/1'}
        cancelled = await self.service.cancel_prepared(args, request_id='cancelled')
        replay = await self.service.play(**args, request_id='cancelled')
        self.assertEqual((cancelled.status, replay.status), ('rejected', 'rejected'))
        self.assertEqual(self.calls, [])

    async def test_disabled_and_invalid_media_do_not_reach_any_transport(self):
        self.service.enabled = False
        with self.assertRaisesRegex(ValueError, 'music_disabled'):
            await self.service.play(track_id='netease_bridge://track/1')
        self.service.enabled = True
        for media in ('media-source://test', 'https://u:p@example.test/a.mp3'):
            with self.assertRaises(ValueError):
                await self.service.play(media)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.speaker.calls, [])
