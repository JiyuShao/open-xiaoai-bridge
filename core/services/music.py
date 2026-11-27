"""音乐语义经 HA/MA 编排；设备接口只负责执行 HA 播放器的 HTTP 音频请求。"""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import re
from typing import Any
from urllib.parse import urlsplit

from core.services.native_bridge import OperationOutcome

TARGET_ENTITY = 'media_player.xiaoai_bridge_lx06'
LIKED_PLAYLIST_ALIASES = frozenset({'我喜欢的歌单', '我喜欢的音乐', '我喜欢的歌', '喜欢的歌单', '喜欢的音乐'})
READ_ONLY_MUSIC = frozenset({'music_search', 'music_status', 'music_queue', 'music_playlists',
                             'music_playlist_find', 'music_playlist_search', 'music_playlist_tracks',
                             'music_toplists', 'music_toplist_tracks'})
TRACK_ID = re.compile(r'^netease_bridge://track/[1-9][0-9]{0,19}$')


class MusicService:
    def __init__(self, bridge, speaker_provider, search_provider=None, refresh_provider=None, queue_provider=None,
                 library_provider=None):
        self.bridge = bridge
        self.speaker_provider = speaker_provider
        self.search_provider = search_provider
        self.queue_provider = queue_provider
        self.library_provider = library_provider
        self.enabled = os.environ.get('MUSIC_ENABLE', '0').strip().lower() in {'1', 'true', 'yes', 'on'}
        self._track = {}
        self._suspended = None
        self._playlist_generation = 0
        self._submission_lock = asyncio.Lock()

    @staticmethod
    def _url(value):
        if not isinstance(value, str) or not value.strip() or len(value) > 8192:
            raise ValueError('music_url_required')
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
            raise ValueError('music_media_source_not_supported')
        if parsed.username or parsed.password or any(c in value for c in '\r\n\x00'):
            raise ValueError('music_url_credentials_not_allowed')
        _ = parsed.port
        return value.strip()

    def _require_enabled(self):
        if not self.enabled:
            raise ValueError('music_disabled')

    async def _operation(self, operation, parameters, invoke, **kwargs):
        self._require_enabled()
        return await self.bridge.run_operation(
            operation, operation, parameters, invoke,
            session_key=kwargs.get('session_key', 'agent:xiaoai-doubao:default'),
            request_id=kwargs.get('request_id'), timeout_ms=kwargs.get('timeout_ms', 30000))

    async def _queue(self, action, payload):
        if self.queue_provider is None:
            return OperationOutcome('rejected', False, error='music_queue_unavailable', confirmation='not_submitted')
        try:
            result = await self.queue_provider(action, {'entity_id': TARGET_ENTITY, **payload})
        except ValueError:
            return OperationOutcome('rejected', False, error='music_queue_rejected', confirmation='rejected')
        if not isinstance(result, dict) or result.get('status') not in {'accepted', 'completed', 'rejected', 'unknown'}:
            return OperationOutcome('unknown', None, error='music_queue_unknown')
        # 上游只证明 MA 受理；不得因返回一个 dict 就认为设备完成。
        status = result['status']
        return OperationOutcome(status, result.get('accepted'),
                                {k: result[k] for k in ('title', 'artist', 'album', 'track_id') if k in result},
                                result.get('error'), result.get('confirmation', 'unknown'))

    async def play(self, url=None, *, track_id=None, media_content_type='music', enqueue='replace',
                   title=None, artist=None, album=None, **kwargs):
        self._require_enabled()
        if track_id is not None:
            if not isinstance(track_id, str) or not TRACK_ID.fullmatch(track_id) or url is not None:
                raise ValueError('music_track_invalid')
            media = {'track_id': track_id}
        else:
            media = {'url': self._url(url)}
        if enqueue not in {'replace', 'play', 'add', 'next'}:
            raise ValueError('music_enqueue_invalid')
        metadata = {k: str(v)[:256] for k, v in {'title': title, 'artist': artist, 'album': album}.items() if v}
        fingerprint = hashlib.sha256((track_id or media['url']).encode()).hexdigest()

        async def invoke():
            self._playlist_generation += 1
            async with self._submission_lock:
                result = await self._queue('enqueue', {**media, **metadata, 'enqueue': enqueue})
            if enqueue in {'replace', 'play'} and result.status in {'accepted', 'completed'}:
                self._suspended = None
            return result
        return await self._operation('music_play', {'media_sha256': fingerprint, 'enqueue': enqueue, **metadata}, invoke, **kwargs)

    async def _control(self, action, payload=None, **kwargs):
        async def invoke():
            self._playlist_generation += 1
            async with self._submission_lock:
                result = await self._queue(action, payload or {})
            if action in {'stop', 'next', 'previous'}:
                self._suspended = None
            elif action == 'resume' and result.status in {'accepted', 'completed', 'unknown'}:
                # 显式恢复已交出音箱，退出对话时不能再自动恢复一次。
                self._suspended = None
            return result
        return await self._operation('music_' + action, payload or {}, invoke, **kwargs)

    async def cancel_prepared(self, args, operation='music_play', **kwargs):
        """反馈取消后留下未提交记录，保留同一请求 ID 的去重保护。"""
        if operation in {'music_resume', 'music_next', 'music_previous'}:
            parameters = {}
        elif operation == 'music_playlist_play':
            parameters = {'playlist_id': args['playlist_id'], 'enqueue': args.get('enqueue', 'replace')}
        else:
            track_id = args['track_id']
            parameters = {'media_sha256': hashlib.sha256(track_id.encode()).hexdigest(),
                          'enqueue': args.get('enqueue', 'replace')}
        async def cancelled():
            return OperationOutcome('rejected', False, error='cancelled_before_submit', confirmation='not_submitted')
        return await self._operation(operation, parameters, cancelled, **kwargs)

    async def pause(self, **kwargs):
        return await self._control('pause', **kwargs)

    async def resume(self, **kwargs):
        return await self._control('resume', **kwargs)

    async def stop(self, **kwargs):
        return await self._control('stop', **kwargs)

    async def previous(self, **kwargs):
        return await self._control('previous', **kwargs)

    async def next(self, **kwargs):
        return await self._control('next', **kwargs)

    @staticmethod
    def _volume(value):
        if type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('music_volume_invalid')
        return value

    async def volume(self, volume_level=None, *, delta=None, **kwargs):
        if (volume_level is None) == (delta is None):
            raise ValueError('music_volume_arguments_invalid')
        parameters = {'volume_level': self._volume(volume_level)} if delta is None else {'delta': delta}
        if delta is not None and (type(delta) not in {int, float} or not math.isfinite(delta) or not -1 <= delta <= 1 or delta == 0):
            raise ValueError('music_volume_delta_invalid')
        async def invoke():
            self._playlist_generation += 1
            async with self._submission_lock:
                target = volume_level
                if delta is not None:
                    actual = (await self.device_status()).get('volume_level')
                    if type(actual) not in {int, float} or not math.isfinite(actual) or not 0 <= actual <= 1:
                        return OperationOutcome('rejected', False, error='music_volume_unknown', confirmation='not_submitted')
                    target = min(1, max(0, actual + delta))
                target = round(target * 100) / 100
                result = await self._queue('volume', {'volume_level': target})
                if result.accepted is not True:
                    return result
                # HA 写入完成与物理设备回读分别判断；不缓存设置目标。
                for attempt in range(3):
                    actual = (await self.device_status()).get('volume_level')
                    if type(actual) in {int, float} and math.isfinite(actual) and abs(actual - target) < 0.005:
                        return OperationOutcome('completed', True, {'volume_level': actual, 'source': 'device_readback'}, confirmation='verified')
                    if attempt < 2:
                        await asyncio.sleep(0.1)
                return OperationOutcome('accepted', True, {'target_volume_level': target}, confirmation='accepted_only')
        return await self._operation('music_volume', parameters, invoke, **kwargs)

    async def volume_relative(self, delta=0.05, **kwargs):
        return await self.volume(delta=delta, **kwargs)

    async def shuffle(self, enabled, **kwargs):
        if type(enabled) is not bool:
            raise ValueError('shuffle_enabled_invalid')
        return await self._control('shuffle', {'shuffle_enabled': enabled}, **kwargs)

    async def repeat(self, mode, **kwargs):
        if mode not in {'off', 'one', 'all'}:
            raise ValueError('repeat_mode_invalid')
        return await self._control('repeat', {'repeat_mode': mode}, **kwargs)

    async def playlist(self, playlist_id, *, enqueue='replace', **kwargs):
        if not isinstance(playlist_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', playlist_id):
            raise ValueError('playlist_id_invalid')
        if enqueue not in {'replace', 'play', 'add', 'next'}:
            raise ValueError('music_enqueue_invalid')
        if self.library_provider is None:
            raise ValueError('music_library_unavailable')
        async def invoke():
            generation = self._playlist_generation = self._playlist_generation + 1
            prepared_tracks = []
            offset = 0
            skipped = 0
            while True:
                if generation != self._playlist_generation:
                    return OperationOutcome('rejected', False, error='cancelled_before_submit', confirmation='not_submitted')
                try:
                    page = await self._library('playlist_tracks', {'playlist_id': playlist_id, 'offset': offset, 'limit': 100, 'ready': True})
                except Exception:
                    return OperationOutcome('rejected', False, error='playlist_preparation_failed', confirmation='not_submitted')
                if page.get('error'):
                    return OperationOutcome('rejected', False, error=page['error'], confirmation='not_submitted')
                rows = page.get('tracks', []) if isinstance(page.get('tracks'), list) else []
                prepared_tracks.extend(row.get('track_id') for row in rows
                                       if isinstance(row, dict) and TRACK_ID.fullmatch(str(row.get('track_id', '')))
                                       and row.get('playable') is True)
                skipped += sum(1 for row in rows if row.get('playable') is not True)
                if not page.get('more'):
                    break
                next_offset = page.get('next_offset', offset + len(rows))
                if type(next_offset) is not int or next_offset <= offset:
                    return OperationOutcome('rejected', False, error='playlist_pagination_invalid', confirmation='not_submitted')
                offset = next_offset
            if not prepared_tracks:
                return OperationOutcome('rejected', False, error='playlist_empty_or_unavailable', confirmation='not_submitted')
            # 仅分批提交给 MA；Hermes 和 MA 都不会收到完整长歌单。
            first = True
            submitted = 0
            result = None
            starts = list(range(0, len(prepared_tracks), 100))
            # MA 的 next 每次插在当前歌曲之后，反向提交分批以保持整单顺序。
            if enqueue == 'next':
                starts.reverse()
            for start in starts:
                if generation != self._playlist_generation:
                    return OperationOutcome('accepted' if submitted else 'rejected', bool(submitted), error='cancelled_before_submit', confirmation='accepted_only' if submitted else 'not_submitted',
                                            response={'submitted_count': submitted, 'skipped_count': skipped})
                mode = enqueue if first or enqueue == 'next' else 'add'
                async with self._submission_lock:
                    if generation != self._playlist_generation:
                        return OperationOutcome('rejected' if not submitted else 'accepted', bool(submitted),
                                                response={'submitted_count': submitted}, error='superseded',
                                                confirmation='accepted_only' if submitted else 'not_submitted')
                    result = await self._queue('enqueue', {'track_ids': prepared_tracks[start:start + 100],
                                                           'enqueue': mode, 'reset_modes': first and enqueue in {'replace', 'play'}})
                if result.status not in {'accepted', 'completed'}:
                    if submitted:
                        return OperationOutcome('accepted', True, {'submitted_count': submitted, 'skipped_count': skipped},
                                                error=result.error or 'partial_submission', confirmation='accepted_only')
                    return result
                submitted += len(prepared_tracks[start:start + 100])
                first = False
            if enqueue in {'replace', 'play'}:
                self._suspended = None
            return OperationOutcome(result.status, result.accepted,
                                    {'submitted_count': submitted, 'skipped_count': skipped},
                                    confirmation=result.confirmation)
        return await self._operation('music_playlist_play', {'playlist_id': playlist_id, 'enqueue': enqueue},
                                     invoke, **kwargs)

    async def _library(self, action, payload=None):
        self._require_enabled()
        if self.library_provider is None:
            raise ValueError('music_library_unavailable')
        result = await self.library_provider(action, payload or {})
        if not isinstance(result, dict):
            raise ValueError('music_library_invalid_response')
        result = {k: result[k] for k in ('items', 'tracks', 'offset', 'limit', 'total', 'more', 'next_offset', 'error') if k in result}
        if result.get('error'):
            return {'error': 'netease_login_expired' if result['error'] == 'netease_login_expired' else 'music_library_unavailable'}
        if 'items' in result and isinstance(result['items'], list):
            result['items'] = [{k: item[k] for k in ('playlist_id', 'name', 'owner', 'scope', 'track_count')
                                if k in item and isinstance(item[k], (str, int))}
                               for item in result['items'] if isinstance(item, dict) and item.get('name')]
            limit = (payload or {}).get('limit', 20)
            result['items'] = result['items'][:limit]
            for index, row in enumerate(result['items'], (payload or {}).get('offset', 0) + 1):
                row['number'] = index
        if 'tracks' in result and isinstance(result['tracks'], list):
            result['tracks'] = [{k: item[k] for k in ('track_id', 'title', 'artist', 'album', 'playable', 'unavailable_reason')
                                 if k in item and isinstance(item[k], (str, bool))}
                                for item in result['tracks'] if isinstance(item, dict) and TRACK_ID.fullmatch(str(item.get('track_id', '')))]
            result['tracks'] = result['tracks'][:100]
        for key in ('offset', 'limit', 'total', 'next_offset'):
            if key in result and type(result[key]) is not int and result[key] is not None:
                result.pop(key)
        if 'more' in result:
            result['more'] = bool(result['more'])
        return result

    async def playlists(self, scope='all', limit=20, offset=0):
        if scope not in {'all', 'created', 'collected', 'liked'} or type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError('playlist_query_invalid')
        return await self._library('playlists', {'scope': scope, 'limit': limit, 'offset': offset})

    async def playlist_search(self, query, limit=3, offset=0):
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            raise ValueError('playlist_search_query_invalid')
        if type(limit) is not int or not 1 <= limit <= 3 or type(offset) is not int or offset < 0:
            raise ValueError('playlist_query_invalid')
        return await self._library('playlist_search', {'query': query.strip(), 'limit': limit, 'offset': offset})

    async def playlist_find(self, query):
        """默认个人库优先；返回澄清状态和稳定候选，读取过程不提交播放。"""
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            raise ValueError('playlist_search_query_invalid')
        query = query.strip().casefold()
        if query in LIKED_PLAYLIST_ALIASES:
            # “我喜欢的歌单/音乐”是网易云的特殊个人分类，不是公开歌单名。
            # 直接指定 liked，避免把它交给公开搜索并返回大量无关候选。
            page = await self.playlists(scope='liked', limit=100, offset=0)
            if page.get('error'):
                return page
            matches = page.get('items', [])
            items = [{**row, 'number': i + 1} for i, row in enumerate(matches[:3])]
            return {'status': 'no_match' if not items else 'unique_match' if len(matches) == 1 else 'needs_selection',
                    'source': 'personal', 'items': items, 'total': len(matches)}
        exact, partial = [], []
        seen = set()
        offset = 0
        while True:
            page = await self.playlists(limit=100, offset=offset)
            if page.get('error'):
                return page
            for row in page.get('items', []):
                if row.get('playlist_id') in seen:
                    continue
                seen.add(row.get('playlist_id'))
                name = str(row.get('name', '')).casefold()
                if name == query:
                    exact.append(row)
                elif query in name:
                    partial.append(row)
            if not page.get('more'):
                break
            next_offset = page.get('next_offset')
            if type(next_offset) is not int or not offset < next_offset <= 100000:
                raise ValueError('playlist_pagination_invalid')
            offset = next_offset
        matches = exact or partial
        if matches:
            source = 'personal'
            total = len(matches)
        else:
            page = await self.playlist_search(query)
            if page.get('error'):
                return page
            matches = page.get('items', [])
            total = page.get('total', len(matches))
            source = 'public'
        items = [{**row, 'number': i + 1} for i, row in enumerate(matches[:3])]
        return {'status': 'no_match' if not items else 'unique_match' if total == 1 else 'needs_selection',
                'source': source, 'items': items, 'total': total}

    async def playlist_tracks(self, playlist_id, offset=0, limit=100):
        if not isinstance(playlist_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', playlist_id) or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('playlist_query_invalid')
        return await self._library('playlist_tracks', {'playlist_id': playlist_id, 'offset': offset, 'limit': limit})

    async def toplists(self, offset=0, limit=20):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError('toplist_query_invalid')
        return await self._library('toplists', {'limit': limit, 'offset': offset})

    async def toplist_tracks(self, toplist_id, offset=0, limit=100):
        if not isinstance(toplist_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', toplist_id) or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('toplist_query_invalid')
        return await self._library('toplist_tracks', {'playlist_id': toplist_id, 'offset': offset, 'limit': limit})

    async def queue(self, offset=0, limit=20):
        self._require_enabled()
        if type(offset) is not int or not 0 <= offset <= 100000 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('queue_page_invalid')
        if self.queue_provider is None:
            return {'items': [], 'error': 'music_queue_unavailable'}
        data = await self.queue_provider('items', {'entity_id': TARGET_ENTITY, 'offset': offset, 'limit': limit})
        if not isinstance(data, dict):
            return {'items': [], 'error': 'music_queue_unknown'}
        rows = []
        for item in data.get('items', [])[:limit]:
            if isinstance(item, dict):
                rows.append({k: item[k] for k in ('title', 'position', 'track_id')
                             if type(item.get(k)) in {str, int} and (k != 'track_id' or TRACK_ID.fullmatch(str(item[k])))})
        return {'items': rows, 'offset': offset, 'limit': limit, 'more': data.get('more') is True,
                'next_offset': data.get('next_offset') if type(data.get('next_offset')) is int else None}

    async def status(self):
        self._require_enabled()
        if self.queue_provider is None:
            return {'status': 'unknown'}
        try:
            result = await self.queue_provider('status', {'entity_id': TARGET_ENTITY})
        except Exception:
            return {'status': 'unknown'}
        if not isinstance(result, dict):
            return {'status': 'unknown'}
        return {k: result[k] for k in ('status', 'title', 'artist', 'album', 'track_id', 'elapsed_time', 'shuffle_enabled', 'repeat_mode') if k in result}

    async def status_snapshot(self):
        queue, device = await asyncio.gather(self.status(), self.device_status())
        return {'queue': queue, 'device': device}

    async def device_status(self):
        self._require_enabled()
        speaker = self.speaker_provider()
        if speaker is None or not hasattr(speaker, 'get_media_status'):
            return {'status': 'unknown'}
        try:
            observed = await speaker.get_media_status()
        except Exception:
            return {'status': 'unknown'}
        if not isinstance(observed, dict):
            return {'status': 'unknown'}
        result = {'status': observed.get('status', 'unknown')}
        volume = observed.get('volume_level')
        if type(volume) in {int, float} and math.isfinite(volume) and 0 <= volume <= 1:
            result['volume_level'] = volume
        return result

    async def device_action(self, action, data, **kwargs):
        """仅由 HA 播放器回调调用，不经过 MA 队列，避免编排循环。"""
        self._require_enabled()
        parameters = {}
        if action == 'play':
            url = self._url(data.get('url'))
            parameters['media_sha256'] = hashlib.sha256(url.encode()).hexdigest()
            parameters.update({k: str(data[k])[:256] for k in ('title', 'artist', 'album') if data.get(k)})
        elif action == 'volume':
            parameters['volume_level'] = self._volume(data.get('volume_level'))
        elif action not in {'pause', 'resume', 'stop'}:
            raise ValueError('music_device_action_invalid')

        async def invoke():
            speaker = self.speaker_provider()
            if speaker is None:
                return OperationOutcome('rejected', False, error='speaker_unavailable', confirmation='not_submitted')
            if action == 'play':
                accepted = await speaker.play(url=url, blocking=False)
                if accepted:
                    self._track = {k: v for k, v in parameters.items() if k != 'media_sha256'}
            elif action in {'pause', 'resume'}:
                accepted = await speaker.set_playing(action == 'resume')
            elif action == 'volume':
                accepted = await speaker.set_volume(round(parameters['volume_level'] * 100))
            else:
                accepted = await speaker.stop_media_playback()
            if action == 'volume' and accepted:
                try:
                    observed = await speaker.get_media_status()
                    actual = observed.get('volume_level') if isinstance(observed, dict) else None
                    if type(actual) in {int, float}:
                        confirmation = 'verified' if abs(actual - parameters['volume_level']) <= 0.01 else 'accepted_mismatch'
                    else:
                        confirmation = 'accepted_only'
                except Exception:
                    confirmation = 'accepted_only'
            else:
                confirmation = 'accepted_only' if accepted else 'unknown'
            return OperationOutcome('accepted' if accepted else 'unknown', True if accepted else None,
                                    confirmation=confirmation)
        return await self._operation('music_device_' + action, parameters, invoke, **kwargs)

    async def suspend_for_conversation(self, **kwargs):
        if not self.enabled:
            return {'status': 'disabled'}
        if self._suspended is not None:
            return {'status': 'already_suspended'}
        current = await self.status()
        if current.get('status') != 'playing':
            return {'status': 'not_playing', 'resumed': False}
        result = await self.pause(**kwargs)
        if result.status in {'accepted', 'completed'}:
            self._suspended = current
        return {'status': result.status, 'resumed': self._suspended is not None}

    async def resume_after_conversation(self, **kwargs):
        current, self._suspended = self._suspended, None
        if current is None:
            return {'status': 'not_suspended', 'resumed': False}
        # 先消耗一次性恢复权；失败、超时或退出重复回调均不自动重发。
        result = await self.resume(**kwargs)
        return {'status': result.status, 'resumed': result.status in {'accepted', 'completed'}}

    async def search(self, query, **kwargs):
        self._require_enabled()
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            raise ValueError('music_search_query_invalid')
        if self.search_provider is None:
            raise ValueError('music_assistant_search_unavailable')
        result = await self.search_provider(query.strip())
        if isinstance(result, dict):
            result = result.get('results', [])
        if not isinstance(result, list):
            raise ValueError('music_search_invalid_response')
        rows = []
        for item in result:
            if not isinstance(item, dict) or not isinstance(item.get('track_id'), str) or not TRACK_ID.fullmatch(item['track_id']):
                continue
            row = {k: item[k][:256] for k in ('title', 'artist', 'album', 'track_id') if isinstance(item.get(k), str)}
            if row.get('title'):
                rows.append(row)
        return rows[:20]

    @property
    def definitions(self):
        if not self.enabled:
            return []
        string = {'type': 'string'}
        definitions = [('music_search', '通过 Music Assistant 搜索网易云歌曲；只返回歌曲标识和元数据。', {'query': string}, ['query']),
                       ('music_status', '只读查询 MA 队列和音箱实际媒体状态、音量。', {}, []),
                       ('music_queue', '分页查询 MA 当前队列歌曲。', {'offset': {'type': 'integer'}, 'limit': {'type': 'integer'}}, []),
                       ('music_play', '播放搜索结果的 track_id；replace 立即替换，add/next 仅入队。',
                        {'track_id': string, 'enqueue': {'type': 'string', 'enum': ['replace', 'play', 'add', 'next']}}, ['track_id'])]
        if self.library_provider is not None:
            definitions += [
                ('music_playlists', '读取当前账号歌单；scope 可选 all、created、collected、liked。',
                 {'scope': {'type': 'string', 'enum': ['all', 'created', 'collected', 'liked']}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}, []),
                ('music_playlist_find', '按名称查找歌单：先匹配个人歌单，无匹配再查公开；needs_selection 时询问用户。', {'query': string}, ['query']),
                ('music_playlist_search', '搜索网易云公开歌单；每页最多三个候选。', {'query': string, 'offset': {'type': 'integer'}}, ['query']),
                ('music_playlist_tracks', '分页读取指定歌单歌曲。', {'playlist_id': string, 'offset': {'type': 'integer'}, 'limit': {'type': 'integer'}}, ['playlist_id']),
                ('music_playlist_play', '播放整张歌单；默认替换当前队列。', {'playlist_id': string, 'enqueue': {'type': 'string', 'enum': ['replace', 'play', 'add', 'next']}}, ['playlist_id']),
                ('music_toplists', '分页读取网易云榜单列表。', {'offset': {'type': 'integer'}, 'limit': {'type': 'integer'}}, []),
                ('music_toplist_tracks', '分页读取指定榜单歌曲。', {'toplist_id': string, 'offset': {'type': 'integer'}, 'limit': {'type': 'integer'}}, ['toplist_id']),
            ]
        definitions += [('music_' + name, description, {}, []) for name, description in
                        [('pause', '暂停音乐'), ('resume', '继续音乐'), ('stop', '停止音乐'),
                         ('previous', '上一首'), ('next', '下一首')]]
        definitions += [
            ('music_volume', '设置音乐音量，0 到 1。', {'volume_level': {'type': 'number'}}, ['volume_level']),
            ('music_volume_relative', '按当前实际音量相对调整，默认上下 5 个百分点。', {'delta': {'type': 'number'}}, []),
            ('music_shuffle', '设置当前队列是否随机播放。', {'enabled': {'type': 'boolean'}}, ['enabled']),
            ('music_repeat', '设置当前队列循环模式：off、one 或 all。', {'mode': {'type': 'string', 'enum': ['off', 'one', 'all']}}, ['mode']),
        ]
        return [{'type': 'function', 'function': {'name': name, 'description': description,
                 'parameters': {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False}}}
                for name, description, props, required in definitions]

    async def invoke(self, name, args, *, session_key, request_id):
        if name not in {item['function']['name'] for item in self.definitions} or not isinstance(args, dict):
            raise ValueError('music_tool_not_available')
        definition = next(d['function']['parameters'] for d in self.definitions if d['function']['name'] == name)
        if set(args) - definition['properties'].keys() or set(definition['required']) - args.keys():
            raise ValueError('music_tool_arguments_invalid')
        expected = {'string': str, 'integer': int, 'boolean': bool}
        for key, value in args.items():
            schema = definition['properties'][key]
            kind = schema.get('type')
            if kind in expected and type(value) is not expected[kind]:
                raise ValueError('music_tool_arguments_invalid')
            if kind == 'number' and (type(value) not in {int, float} or not math.isfinite(value)):
                raise ValueError('music_tool_arguments_invalid')
            if 'enum' in schema and value not in schema['enum']:
                raise ValueError('music_tool_arguments_invalid')
        if name == 'music_search':
            if set(args) != {'query'}:
                raise ValueError('music_tool_arguments_invalid')
            return await self.search(args['query'])
        if name == 'music_status':
            return await self.status_snapshot()
        if name == 'music_queue':
            return await self.queue(args.get('offset', 0), args.get('limit', 20))
        if name == 'music_playlists':
            return await self.playlists(args.get('scope', 'all'), args.get('limit', 20), args.get('offset', 0))
        if name == 'music_playlist_find':
            return await self.playlist_find(args['query'])
        if name == 'music_playlist_search':
            return await self.playlist_search(args['query'], offset=args.get('offset', 0))
        if name == 'music_playlist_tracks':
            return await self.playlist_tracks(args['playlist_id'], args.get('offset', 0), args.get('limit', 100))
        if name == 'music_toplists':
            return await self.toplists(args.get('offset', 0), args.get('limit', 20))
        if name == 'music_toplist_tracks':
            return await self.toplist_tracks(args['toplist_id'], args.get('offset', 0), args.get('limit', 100))
        if name == 'music_playlist_play':
            return (await self.playlist(args['playlist_id'], enqueue=args.get('enqueue', 'replace'),
                                         session_key=session_key, request_id=request_id)).as_dict()
        if name == 'music_shuffle':
            return (await self.shuffle(args['enabled'],
                                        session_key=session_key, request_id=request_id)).as_dict()
        if name == 'music_repeat':
            return (await self.repeat(args['mode'],
                                        session_key=session_key, request_id=request_id)).as_dict()
        if name == 'music_volume_relative':
            return (await self.volume_relative(args.get('delta', 0.05),
                                                session_key=session_key, request_id=request_id)).as_dict()
        return (await getattr(self, name.removeprefix('music_'))(**args, session_key=session_key, request_id=request_id)).as_dict()
