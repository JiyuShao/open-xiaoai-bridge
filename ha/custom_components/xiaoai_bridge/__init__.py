"""Home Assistant integration for the opt-in xiaoai-bridge media player."""

from .const import DOMAIN, CONF_MA_URL

try:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
except ImportError:  # Keep pure contract helpers importable outside HA.
    ConfigEntry = object
    HomeAssistant = object


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    try:
        from .music_api import XiaoAIBridgeMusicView
        if hasattr(hass, "http") and not hass.data[DOMAIN].get("music_view_registered"):
            hass.http.register_view(XiaoAIBridgeMusicView)
            hass.data[DOMAIN]["music_view_registered"] = True
    except ImportError:
        # Keep the pure media-player integration loadable in minimal test
        # environments; a real HA install supplies the HTTP view classes.
        pass
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await async_setup(hass, {})
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .ma_adapter import MusicAssistantAdapter
    from .music_api import register_music_provider
    register_music_provider(hass, MusicAssistantAdapter(
        async_get_clientsession(hass), entry.data.get(CONF_MA_URL, 'http://192.168.1.2:8095')))
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = dict(entry.data)
    await hass.config_entries.async_forward_entry_setups(entry, ["media_player"])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, ["media_player"])
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        hass.data[DOMAIN].pop('music_provider', None)
    return unloaded
