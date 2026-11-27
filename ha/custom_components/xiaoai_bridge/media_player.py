from __future__ import annotations

from datetime import timedelta
import aiohttp
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_BRIDGE_URL, CONF_ENTITY_ID, CONF_TOKEN, DEFAULT_NAME, DOMAIN
from .contract import operation_state, play_payload, request_id

SCAN_INTERVAL = timedelta(seconds=5)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([XiaoAIBridgePlayer(entry)])


class XiaoAIBridgePlayer(MediaPlayerEntity):
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.PLAY_MEDIA
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.SHUFFLE_SET
        | MediaPlayerEntityFeature.REPEAT_SET
    )
    _attr_should_poll = True
    _attr_scan_interval = timedelta(seconds=5)

    def __init__(self, entry: ConfigEntry):
        self._entry = entry
        configured_id = entry.data[CONF_ENTITY_ID]
        self._attr_unique_id = configured_id
        self.entity_id = configured_id
        self._attr_suggested_object_id = configured_id.split(".", 1)[-1]
        self._attr_name = DEFAULT_NAME
        self._attr_media_content_type = "music"
        self._attr_volume_level = None
        self._attr_state = None
        self._attr_media_title = None
        self._attr_media_artist = None

    @property
    def _base_url(self):
        return self._entry.data[CONF_BRIDGE_URL].rstrip("/")

    async def _request(self, method, path, payload=None):
        headers = {"Authorization": f"Bearer {self._entry.data[CONF_TOKEN]}"}
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.request(method, self._base_url + path, json=payload, allow_redirects=False) as response:
                data = await response.json(content_type=None)
                if response.status >= 300:
                    raise RuntimeError(data.get("error", "bridge_http_error"))
                return data

    async def async_update(self) -> None:
        # 设备轮询不能反向查询 MA 队列，否则 HA→Bridge→HA→MA→HA 形成循环。
        self._attr_volume_level = None
        self._attr_media_title = None
        self._attr_media_artist = None
        data = await self._request("GET", "/api/music/device/status")
        snapshot = data.get("data", data)
        status = snapshot.get("device", snapshot) if isinstance(snapshot, dict) else snapshot
        state = status.get("status", "unknown") if isinstance(status, dict) else "unknown"
        # MA treats HA's ``unknown`` state as an unavailable player. Preserve
        # the raw device uncertainty while exposing a reachable idle player.
        if state in {"playing", "paused", "idle"}:
            self._attr_state = state
            self._attr_extra_state_attributes = {}
        else:
            self._attr_state = "idle"
            self._attr_extra_state_attributes = {"xiaoai_media_status": "unknown"}
        if isinstance(status, dict):
            self._attr_media_title = status.get("title")
            self._attr_media_artist = status.get("artist")
            self._attr_volume_level = status.get("volume_level")
        self._attr_shuffle = None
        self._attr_repeat = None
        if self.hass and (provider := self.hass.data.get(DOMAIN, {}).get('music_provider')):
            try:
                # 直接读 MA 的模式，避开 Bridge 的设备轮询回路。
                queue = await provider('queue', {'action': 'status', 'entity_id': self.entity_id})
                self._attr_shuffle = queue.get('shuffle_enabled')
                self._attr_repeat = queue.get('repeat_mode')
            except Exception:
                pass


    async def async_play_media(self, media_type, media_id, **kwargs):
        payload = play_payload(
            media_id,
            media_type,
            enqueue=kwargs.get("enqueue", "replace"),
            title=kwargs.get("media_title"),
            artist=kwargs.get("media_artist"),
            album=kwargs.get("media_album"),
        )
        response = await self._request("POST", "/api/music/device/play", payload)
        if operation_state(response) in {"rejected", "unknown"}:
            raise RuntimeError("music_play_not_confirmed")

    async def async_media_play(self):
        await self._request("POST", "/api/music/device/resume", {"request_id": request_id()})

    async def async_media_pause(self):
        await self._request("POST", "/api/music/device/pause", {"request_id": request_id()})

    async def async_media_stop(self):
        await self._request("POST", "/api/music/device/stop", {"request_id": request_id()})

    async def async_media_next_track(self):
        await self._request("POST", "/api/music/next", {"request_id": request_id()})

    async def async_media_previous_track(self):
        await self._request("POST", "/api/music/previous", {"request_id": request_id()})

    async def async_set_volume_level(self, volume: float):
        if not 0 <= volume <= 1:
            raise ValueError("volume_out_of_range")
        await self._request("POST", "/api/music/device/volume", {
            "request_id": request_id(),
            "volume_level": volume,
        })

    async def async_set_shuffle(self, shuffle: bool):
        await self._request("POST", "/api/music/shuffle", {
            "request_id": request_id(), "shuffle_enabled": bool(shuffle),
        })

    async def async_set_repeat(self, repeat: str):
        if repeat not in {"off", "one", "all"}:
            raise ValueError("repeat_mode_invalid")
        await self._request("POST", "/api/music/repeat", {
            "request_id": request_id(), "repeat_mode": repeat,
        })
