"""MA 2.6 网易云音乐源；队列、流服务和播放器继续使用 MA 原生实现。"""

from typing import AsyncGenerator
from urllib.parse import urlsplit, parse_qs, urlencode

import aiohttp
from music_assistant.models.music_provider import MusicProvider
from music_assistant_models.config_entries import ConfigEntry
from music_assistant_models.enums import ConfigEntryType, ContentType, MediaType, ProviderFeature, StreamType
from music_assistant_models.errors import MediaNotFoundError, LoginFailed, AudioError
from music_assistant_models.media_items import Artist, Album, AudioFormat, BrowseFolder, Playlist, ProviderMapping, SearchResults, Track
from music_assistant_models.streamdetails import StreamDetails


async def setup(mass, manifest, config):
    provider = NeteaseBridge(mass, manifest, config)
    # 个人登录过期不阻止公开搜索和榜单；个人库查询单独报告登录失效。
    await provider.request('/status')
    return provider


async def get_config_entries(mass, instance_id=None, action=None, values=None):
    return (
        ConfigEntry(key='api_url', type=ConfigEntryType.STRING, label='网易云 API 地址',
                    default_value='http://netease-cloud-music-api:3000', required=True),
        ConfigEntry(key='adapter_token', type=ConfigEntryType.SECURE_STRING,
                    label='服务器适配密钥（自动配置）', required=True),
    )


class NeteaseBridge(MusicProvider):
    async def handle_async_init(self):
        # MA 原生扩展接口，复用同一 Provider 的分页/权限语义，无独立代理服务。
        self._unregister_library = self.mass.register_api_command(
            f'netease_bridge/{self.instance_id}/library', self.library)

    async def unload(self, is_removed=False):
        if unregister := getattr(self, '_unregister_library', None):
            unregister()
            self._unregister_library = None

    async def library(self, action: str, scope: str = 'all', query: str = '',
                      playlist_id: str = '', offset: int = 0, limit: int = 20,
                      ready: bool = False) -> dict:
        paths = {'playlists': '/playlists', 'playlist_search': '/playlists/search',
                 'toplists': '/toplists'}
        params = {'offset': offset, 'limit': limit}
        if action == 'playlists':
            params['scope'] = scope
        elif action == 'playlist_search':
            params['query'] = query
        elif action in {'playlist_tracks', 'toplist_tracks'}:
            paths[action] = ('/playlists/' if action == 'playlist_tracks' else '/toplists/') + self._playlist_id(playlist_id)
            params['ready'] = '1' if ready else '0'
        if action not in paths:
            raise ValueError('music_library_action_invalid')
        try:
            data = await self.request(paths[action], **params)
        except LoginFailed:
            return {'error': 'netease_login_expired'}
        result = {k: data[k] for k in ('offset', 'limit', 'total', 'more', 'next_offset') if k in data}
        if 'items' in data:
            result['items'] = [{'playlist_id': str(row['id']), 'name': row['name'],
                                'owner': row.get('creator', ''), 'scope': row.get('scope'),
                                'track_count': row.get('track_count', 0)} for row in data['items']]
        if 'tracks' in data:
            result['tracks'] = [{'track_id': f"netease_bridge://track/{row['id']}", 'title': row['title'],
                                 'artist': '、'.join(a['name'] for a in row.get('artists', [])),
                                 'album': (row.get('album') or {}).get('name', ''),
                                 **{k: row[k] for k in ('playable', 'unavailable_reason') if k in row}}
                                for row in data['tracks']]
        return result

    @property
    def supported_features(self):
        # MA 的 streaming library sync 会强制 favorite=True；个人歌单只做浏览，不自动复制收藏。
        return {ProviderFeature.BROWSE, ProviderFeature.SEARCH}

    @property
    def is_streaming_provider(self):
        return True

    async def request(self, path, **params):
        base = str(self.config.get_value('api_url')).rstrip('/')
        parsed = urlsplit(base)
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise LoginFailed('网易云 API 地址无效')
        try:
            async with self.mass.http_session.get(
                base + '/bridge/music' + path, params=params, allow_redirects=False,
                headers={'Authorization': 'Bearer ' + str(self.config.get_value('adapter_token'))},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                if response.status == 401:
                    raise LoginFailed('网易云登录或适配密钥失效，请检查登录状态')
                if response.status == 503:
                    raise AudioError('网易云服务暂不可用')
                if response.status != 200:
                    raise MediaNotFoundError('歌曲不存在或当前账号没有完整播放权限')
                return await response.json()
        except (aiohttp.ClientError, TimeoutError):
            raise AudioError('网易云 API 无法连接') from None

    def parse_track(self, row):
        mapping = {ProviderMapping(item_id=row['id'], provider_domain=self.domain,
                                   provider_instance=self.instance_id, available=row.get('playable', True))}
        track = Track(item_id=row['id'], provider=self.instance_id, name=row['title'],
                      provider_mappings=mapping, duration=row.get('duration', 0))
        track.artists = [Artist(item_id=a['id'], provider=self.instance_id, name=a['name'],
                                provider_mappings=set()) for a in row.get('artists', [])]
        album = row.get('album') or {}
        if album.get('id'):
            track.album = Album(item_id=album['id'], provider=self.instance_id, name=album['name'],
                                provider_mappings=set())
        return track

    async def search(self, search_query, media_types, limit=5):
        tracks, playlists = [], []
        if MediaType.TRACK in media_types:
            data = await self.request('/search', query=search_query)
            tracks = [self.parse_track(row) for row in data.get('results', [])[:min(limit, 20)]]
        if MediaType.PLAYLIST in media_types:
            data = await self.request('/playlists/search', query=search_query, limit=min(limit, 20), offset=0)
            playlists = [self.parse_playlist(row) for row in data.get('items', [])]
        return SearchResults(tracks=tracks, playlists=playlists)

    @staticmethod
    def _playlist_id(value):
        value = str(value)
        if value.startswith(('playlist:', 'toplist:')):
            value = value.split(':', 1)[1]
        if not value.isascii() or not value.isdigit() or value.startswith('0') or not 1 <= len(value) <= 20:
            raise MediaNotFoundError('歌单标识无效')
        return value

    def parse_playlist(self, row):
        playlist_id = str(row['id'])
        return Playlist(
            item_id=playlist_id,
            provider=self.instance_id,
            name=str(row.get('name') or playlist_id),
            owner=str(row.get('creator') or ''),
            is_editable=False,
            favorite=False,
            provider_mappings={ProviderMapping(item_id=playlist_id, provider_domain=self.domain,
                                                provider_instance=self.instance_id)},
        )

    async def get_library_playlists(self) -> AsyncGenerator[Playlist, None]:
        offset = 0
        seen = set()
        while True:
            data = await self.request('/playlists', scope='all', limit=100, offset=offset)
            rows = data.get('items', [])
            for row in rows:
                if str(row['id']) not in seen:
                    seen.add(str(row['id']))
                    yield self.parse_playlist(row)
            if not data.get('more') or not rows:
                break
            next_offset = data.get('next_offset')
            if type(next_offset) is not int or next_offset <= offset:
                raise MediaNotFoundError('歌单分页无进展')
            offset = next_offset

    async def get_playlist(self, prov_playlist_id):
        playlist_id = self._playlist_id(prov_playlist_id)
        data = await self.request('/playlists/' + playlist_id, limit=0, offset=0)
        if not data.get('id'):
            raise MediaNotFoundError('歌单不存在')
        return self.parse_playlist(data)

    async def get_playlist_tracks(self, prov_playlist_id: str, page: int = 0) -> list[Track]:
        playlist_id = self._playlist_id(prov_playlist_id)
        if type(page) is not int or page < 0:
            raise ValueError('playlist_page_invalid')
        data = await self.request('/playlists/' + playlist_id, limit=100, offset=page * 100)
        return [self.parse_track(row) for row in data.get('tracks', [])]

    async def browse(self, path):
        prefix = self.instance_id + '://'
        route, _, query = path.partition('?')
        params = parse_qs(query)
        try:
            offset = int(params.get('offset', ['0'])[0])
        except ValueError:
            raise MediaNotFoundError('分页无效') from None
        if not 0 <= offset <= 100000:
            raise MediaNotFoundError('分页无效')
        if route in {prefix, prefix + 'playlists'}:
            return [BrowseFolder(item_id=scope, provider=self.instance_id, name=name, path=prefix + 'playlists/' + scope)
                    for scope, name in [('created', '我创建的歌单'), ('collected', '我收藏的歌单'),
                                        ('liked', '我喜欢的音乐')]] + [BrowseFolder(
                        item_id='toplists', provider=self.instance_id, name='网易云榜单', path=prefix + 'toplists')]
        if route == prefix + 'toplists':
            data = await self.request('/toplists', limit=100, offset=offset)
            rows = [self.parse_playlist(row) for row in data.get('items', [])]
        elif route.startswith(prefix + 'playlists/'):
            scope = route.removeprefix(prefix + 'playlists/')
            if scope not in {'all', 'created', 'collected', 'liked'}:
                return []
            data = await self.request('/playlists', scope=scope, limit=100, offset=offset)
            rows = [self.parse_playlist(row) for row in data.get('items', [])]
        else:
            kind, _, value = route.removeprefix(prefix).partition('/')
            if kind not in {'playlist', 'toplist'}:
                return []
            data = await self.request(('/playlists/' if kind == 'playlist' else '/toplists/') + self._playlist_id(value),
                                      limit=100, offset=offset)
            rows = [self.parse_track(row) for row in data.get('tracks', [])]
        if data.get('more') and type(data.get('next_offset')) is int:
            rows.append(BrowseFolder(item_id='next', provider=self.instance_id, name='下一页',
                                     path=route + '?' + urlencode({'offset': data['next_offset']})))
        return rows

    async def get_track(self, prov_track_id):
        if not str(prov_track_id).isdigit():
            raise MediaNotFoundError('歌曲标识无效')
        return self.parse_track(await self.request('/track/' + str(prov_track_id)))

    async def get_album(self, prov_album_id):
        if not str(prov_album_id).isdigit():
            raise MediaNotFoundError('专辑标识无效')
        row = await self.request('/album/' + str(prov_album_id))
        album = Album(item_id=row['id'], provider=self.instance_id, name=row['name'],
                      provider_mappings={ProviderMapping(item_id=row['id'], provider_domain=self.domain,
                                                        provider_instance=self.instance_id)})
        album.artists = [Artist(item_id=a['id'], provider=self.instance_id, name=a['name'],
                                provider_mappings=set()) for a in row.get('artists', [])]
        return album

    async def get_artist(self, prov_artist_id):
        if not str(prov_artist_id).isdigit():
            raise MediaNotFoundError('歌手标识无效')
        row = await self.request('/artist/' + str(prov_artist_id))
        return Artist(item_id=row['id'], provider=self.instance_id, name=row['name'],
                      provider_mappings={ProviderMapping(item_id=row['id'], provider_domain=self.domain,
                                                        provider_instance=self.instance_id)})

    async def get_stream_details(self, item_id, media_type=MediaType.TRACK):
        if not str(item_id).isdigit():
            raise MediaNotFoundError('歌曲标识无效')
        data = await self.request('/resolve/' + str(item_id))
        parsed = urlsplit(data['url'])
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
            raise MediaNotFoundError('歌曲播放地址无效')
        return StreamDetails(provider=self.instance_id, item_id=item_id,
                             audio_format=AudioFormat(content_type=ContentType.UNKNOWN),
                             media_type=MediaType.TRACK, stream_type=StreamType.CUSTOM,
                             data={'url': data['url']}, allow_seek=True, can_seek=False)

    async def get_audio_stream(self, streamdetails, seek_position=0):
        """URL 失效只刷新一次；已经发出音频后发生错误不从头重放。"""
        url = streamdetails.data['url']
        for attempt in range(2):
            async with self.mass.http_session.get(url, timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=30)) as response:
                if response.status in {401, 403, 404, 410} and attempt == 0:
                    url = (await self.request('/resolve/' + streamdetails.item_id))['url']
                    continue
                if response.status != 200:
                    raise AudioError('网易云音频地址不可用，未重放')
                async for chunk in response.content.iter_chunked(65536):
                    yield chunk
                return
