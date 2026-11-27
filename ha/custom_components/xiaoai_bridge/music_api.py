"""Optional HA-side seam for Music Assistant search and queue operations.

The custom integration does not log in to a provider.  A host-specific
adapter can register an async callable under ``hass.data[DOMAIN]``; without
one the endpoint returns 503 and the Bridge reports Music Assistant as
unavailable.  This keeps provider credentials inside HA/MA.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from aiohttp import web

from .const import DOMAIN
from .ma_adapter import TRACK_ID

try:  # Imported only inside Home Assistant; contract helpers remain usable in tests.
    from homeassistant.components.http import HomeAssistantView
except ImportError:  # pragma: no cover - exercised only outside HA
    class HomeAssistantView:  # type: ignore[no-redef]
        pass


def register_music_provider(hass, provider) -> None:
    """Register ``provider(operation, payload)`` for the optional endpoint."""
    if not callable(provider):
        raise ValueError("music_provider_must_be_callable")
    hass.data.setdefault(DOMAIN, {})["music_provider"] = provider


def _public_url(value):
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value


def _sanitize(result, *, operation):
    if isinstance(result, dict):
        result = result.get("results", []) if operation == "search" else result
    if operation == "search":
        rows = []
        for item in result if isinstance(result, list) else []:
            if not isinstance(item, dict):
                continue
            row = {key: item[key] for key in ("title", "artist", "album")
                   if isinstance(item.get(key), str) and item[key].strip()}
            track_id = item.get('track_id', '')
            if row.get("title") and isinstance(track_id, str) and TRACK_ID.fullmatch(track_id):
                row['track_id'] = track_id
                rows.append(row)
        return {"results": rows[:20]}
    if operation == 'library' or (operation == 'queue' and isinstance(result, dict) and 'items' in result):
        if not isinstance(result, dict):
            return {'items': []}
        if result.get('error'):
            return {'error': 'netease_login_expired' if result['error'] == 'netease_login_expired' else 'music_library_unavailable'}
        response = {k: result[k] for k in ('offset', 'limit', 'total', 'next_offset')
                    if type(result.get(k)) is int or (k == 'next_offset' and result.get(k) is None)}
        response['more'] = result.get('more') is True
        key = 'tracks' if 'tracks' in result else 'items'
        rows = []
        for item in result.get(key, [])[:100]:
            if not isinstance(item, dict):
                continue
            fields = ('track_id', 'title', 'artist', 'album', 'playable', 'unavailable_reason') if key == 'tracks' else ('playlist_id', 'name', 'owner', 'scope', 'track_count', 'title', 'position', 'track_id')
            row = {k: item[k][:256] if isinstance(item[k], str) else item[k] for k in fields
                   if k in item and type(item[k]) in {str, int, bool}}
            if 'track_id' in row and not TRACK_ID.fullmatch(str(row['track_id'])):
                row.pop('track_id')
            if key == 'tracks' and 'track_id' not in row:
                continue
            rows.append(row)
        response[key] = rows
        return response
    if not isinstance(result, dict):
        return {"status": "unknown", "error": "invalid_music_provider_response"}
    response = {key: result[key] for key in ("status", "accepted", "confirmation", "error", "title", "artist", "album", "elapsed_time", "shuffle_enabled", "repeat_mode") if key in result}
    track_id = result.get('track_id', '')
    if isinstance(track_id, str) and TRACK_ID.fullmatch(track_id):
        response['track_id'] = track_id
    return response


class XiaoAIBridgeMusicView(HomeAssistantView):
    url = "/api/xiaoai_bridge/music/{operation}"
    name = "api:xiaoai_bridge:music"
    requires_auth = True

    async def post(self, request, operation):
        if operation not in {"search", "queue", "library"}:
            raise web.HTTPNotFound()
        try:
            body = await request.json()
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(text="invalid_json")
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="invalid_music_request")
        hass = request.app["hass"]
        provider = hass.data.get(DOMAIN, {}).get("music_provider")
        if provider is None:
            return web.json_response({"error": "music_assistant_unavailable"}, status=503)
        if operation == "search" and (not isinstance(body.get("query"), str) or not body["query"].strip()):
            raise web.HTTPBadRequest(text="music_search_query_invalid")
        if operation == "queue" and body.get("action") not in {"enqueue", "next", "previous", "pause", "resume", "stop", "volume", "status", "items", "shuffle", "repeat"}:
            raise web.HTTPBadRequest(text="music_queue_action_invalid")
        if operation == "library" and body.get("action") not in {"playlists", "playlist_search", "playlist_tracks", "toplists", "toplist_tracks"}:
            raise web.HTTPBadRequest(text="music_library_action_invalid")
        try:
            result = await provider(operation, body)
        except Exception:
            return web.json_response({"error": "music_assistant_unavailable"}, status=503)
        return web.json_response(_sanitize(result, operation=operation))
