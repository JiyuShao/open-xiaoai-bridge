"""HA 到原生 Music Assistant JSON API 的窄接口，不存网易云凭据或播放 URL。"""

import asyncio
import math
import re
import uuid
from urllib.parse import urlsplit

import aiohttp

from .const import DEFAULT_ENTITY_ID
from .contract import media_url

TRACK_ID = re.compile(r'^netease_bridge://track/[1-9][0-9]{0,19}$')
PLAYLIST_ID = re.compile(r'^netease_bridge://playlist/[1-9][0-9]{0,19}$')


def service_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'', '/'}):
        raise ValueError('invalid_music_assistant_url')
    _ = parsed.port
    return value.rstrip('/')


class MusicAssistantAdapter:
    def __init__(self, session, base_url):
        self.session = session
        self.base_url = service_url(base_url)
        self._generation = 0
        self._submission_lock = asyncio.Lock()

    async def command(self, command, **args):
        try:
            async with self.session.post(
                self.base_url + '/api',
                json={'message_id': uuid.uuid4().hex, 'command': command, 'args': args},
                timeout=aiohttp.ClientTimeout(total=25), allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise ValueError('music_assistant_unavailable')
                return await response.json()
        except (aiohttp.ClientError, TimeoutError):
            raise ValueError('music_assistant_unavailable') from None

    async def __call__(self, operation, payload):
        if operation == 'search':
            data = await self.command('music/search', search_query=payload['query'], media_types=['track'], limit=20)
            rows = []
            for row in data.get('tracks', []):
                uri = self._canonical_track(row)
                if not uri:
                    continue
                rows.append({'track_id': uri, 'title': row['name'],
                             'artist': '、'.join(a.get('name', '') for a in row.get('artists', [])),
                             'album': (row.get('album') or {}).get('name', '')})
            return {'results': rows[:20]}

        if operation == 'library':
            root = await self.command('music/browse', path='root')
            folders = root if isinstance(root, list) else []
            candidates = [item for item in folders if isinstance(item, dict)
                          and item.get('provider') == 'netease_bridge']
            if len(candidates) != 1:
                raise ValueError('netease_provider_unavailable_or_ambiguous')
            instance = str(candidates[0].get('path', '')).removesuffix('://')
            if not re.fullmatch(r'[A-Za-z0-9_-]+', instance):
                raise ValueError('netease_provider_invalid')
            args = {key: payload[key] for key in
                    ('action', 'scope', 'query', 'playlist_id', 'offset', 'limit', 'ready') if key in payload}
            return await self.command(f'netease_bridge/{instance}/library', **args)

        if payload.get('entity_id', DEFAULT_ENTITY_ID) != DEFAULT_ENTITY_ID:
            raise ValueError('music_target_not_allowed')
        # hass_players 原生 Provider 以 HA entity_id 作为 player/queue ID。
        queue = DEFAULT_ENTITY_ID
        action = payload['action']
        if action == 'status':
            data = await self.command('player_queues/get', queue_id=queue)
            if not isinstance(data, dict):
                return {'status': 'unknown'}
            item = (data.get('current_item') or {}).get('media_item') or {}
            return {'status': data.get('state', 'unknown'), 'track_id': self._canonical_track(item),
                    'title': item.get('name'), 'artist': '、'.join(a.get('name', '') for a in item.get('artists', [])),
                    'elapsed_time': data.get('elapsed_time'),
                    'shuffle_enabled': data.get('shuffle_enabled'),
                    'repeat_mode': data.get('repeat_mode')}
        if action == 'items':
            limit, offset = payload.get('limit', 20), payload.get('offset', 0)
            if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 100000:
                raise ValueError('queue_page_invalid')
            rows = await self.command('player_queues/items', queue_id=queue, limit=limit + 1, offset=offset)
            result = []
            for i, row in enumerate(rows[:limit]):
                item = row.get('media_item') or {}
                uri = self._canonical_track(item) or ''
                result.append({'title': str(item.get('name') or row.get('name') or '')[:256],
                               'position': offset + i + 1,
                               **({'track_id': uri} if TRACK_ID.fullmatch(uri) else {})})
            return {'items': result, 'offset': offset, 'limit': limit,
                    'more': len(rows) > limit, 'next_offset': offset + limit if len(rows) > limit else None}
        self._generation += 1
        generation = self._generation
        media = None
        option = payload.get('enqueue', 'replace')
        if action == 'enqueue':
            media = payload.get('track_ids') or payload.get('track_id') or payload.get('playlist_id') or payload.get('url')
            if not isinstance(media, str):
                if not isinstance(media, list) or not media or any(not TRACK_ID.fullmatch(str(item)) for item in media):
                    raise ValueError('music_track_required')
            elif not TRACK_ID.fullmatch(media) and not PLAYLIST_ID.fullmatch(media):
                media = media_url(media)
            if option not in {'replace', 'play', 'add', 'next'}:
                raise ValueError('music_enqueue_invalid')
            if isinstance(media, list):
                if len(media) > 100:
                    raise ValueError('music_batch_too_large')
                semaphore = asyncio.Semaphore(5)
                async def prepare(uri):
                    async with semaphore:
                        item = await self.command('music/item_by_uri', uri=uri)
                        if not isinstance(item, dict) or item.get('available') is False:
                            raise ValueError('music_preparation_failed')
                        return item
                # 小于 Bridge→HA 的10秒时限。预解析只有读操作；超时后不再提交队列。
                try:
                    async with asyncio.timeout(8):
                        media = await asyncio.gather(*(prepare(uri) for uri in media))
                except TimeoutError:
                    return {'status': 'rejected', 'accepted': False, 'error': 'music_preparation_timeout',
                            'confirmation': 'not_submitted'}
        async with self._submission_lock:
            if generation != self._generation:
                return {'status': 'rejected', 'accepted': False, 'error': 'superseded', 'confirmation': 'not_submitted'}
            if action == 'enqueue':
                if payload.get('reset_modes') and option in {'replace', 'play'}:
                    await self.command('player_queues/shuffle', queue_id=queue, shuffle_enabled=False)
                    await self.command('player_queues/repeat', queue_id=queue, repeat_mode='off')
                await self.command('player_queues/play_media', queue_id=queue, media=media, option=option)
            elif action in {'next', 'previous', 'pause', 'resume', 'stop'}:
                await self.command('player_queues/' + action, queue_id=queue)
            elif action == 'shuffle':
                if type(payload.get('shuffle_enabled')) is not bool:
                    raise ValueError('shuffle_enabled_invalid')
                await self.command('player_queues/shuffle', queue_id=queue, shuffle_enabled=payload['shuffle_enabled'])
            elif action == 'repeat':
                if payload.get('repeat_mode') not in {'off', 'one', 'all'}:
                    raise ValueError('repeat_mode_invalid')
                await self.command('player_queues/repeat', queue_id=queue, repeat_mode=payload['repeat_mode'])
            elif action == 'volume':
                volume = payload.get('volume_level')
                if type(volume) not in {int, float} or not math.isfinite(volume) or not 0 <= volume <= 1:
                    raise ValueError('music_volume_invalid')
                await self.command('players/cmd/volume_set', player_id=queue, volume_level=round(volume * 100))
            else:
                raise ValueError('music_queue_action_invalid')
        # MA 命令受理不等于设备确认，异步 HA 播放回执由 Bridge 单独记录。
        return {'status': 'accepted', 'accepted': True, 'confirmation': 'accepted_only'}

    @staticmethod
    def _canonical_track(item):
        uri = item.get('uri', '')
        if isinstance(uri, str) and TRACK_ID.fullmatch(uri):
            return uri
        for mapping in item.get('provider_mappings') or []:
            item_id = str(mapping.get('item_id', '')) if isinstance(mapping, dict) else ''
            if isinstance(mapping, dict) and mapping.get('provider_domain') == 'netease_bridge' and re.fullmatch(r'[1-9][0-9]{0,19}', item_id):
                return 'netease_bridge://track/' + item_id
        return None
