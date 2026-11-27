from homeassistant import config_entries
from homeassistant.core import callback
import voluptuous as vol

from .const import CONF_BRIDGE_URL, CONF_ENTITY_ID, CONF_TOKEN, CONF_MA_URL, DEFAULT_ENTITY_ID, DOMAIN
from .ma_adapter import service_url


class XiaoAIBridgeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                user_input[CONF_BRIDGE_URL] = service_url(user_input[CONF_BRIDGE_URL])
                user_input[CONF_MA_URL] = service_url(user_input[CONF_MA_URL])
                if user_input[CONF_ENTITY_ID] != DEFAULT_ENTITY_ID or not user_input[CONF_TOKEN].strip():
                    raise ValueError('invalid_config')
            except (ValueError, TypeError):
                errors['base'] = 'invalid_config'
            else:
                await self.async_set_unique_id(DEFAULT_ENTITY_ID)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=DEFAULT_ENTITY_ID, data=user_input)
        schema = vol.Schema({
            vol.Required(CONF_BRIDGE_URL, default="http://xiaoai-ai:9092"): str,
            vol.Required(CONF_TOKEN): str,
            vol.Required(CONF_ENTITY_ID, default=DEFAULT_ENTITY_ID): str,
            vol.Required(CONF_MA_URL, default='http://192.168.1.2:8095'): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


@callback
def async_get_options_flow(config_entry):
    return None
