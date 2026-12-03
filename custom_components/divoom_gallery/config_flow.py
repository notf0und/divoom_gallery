"""Config flow for Divoom Gallery."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)

from .const import (
    CONF_EMAIL,
    CONF_ESPHOME_DEVICE,
    CONF_PASSWORD,
    CONF_START_TIME,
    DEFAULT_ESPHOME_DEVICE,
    DEFAULT_START_TIME,
    DOMAIN,
    ESPHOME_SERVICE_SUFFIX,
)
from .divoom_api import DivoomClient


def _bridges(hass: HomeAssistant) -> list[str]:
    """ESPHome devices exposing the <device>_divoom_send_raw action."""
    suffix = f"_{ESPHOME_SERVICE_SUFFIX}"
    return sorted(
        name[: -len(suffix)]
        for name in hass.services.async_services().get("esphome", {})
        if name.endswith(suffix)
    )


def _settings_schema(hass: HomeAssistant, device: str, start: str) -> vol.Schema:
    bridges = _bridges(hass)
    if device and device not in bridges:
        bridges.append(device)
    return vol.Schema(
        {
            vol.Required(CONF_ESPHOME_DEVICE, default=device or (bridges[0] if bridges else DEFAULT_ESPHOME_DEVICE)):
                SelectSelector(SelectSelectorConfig(options=bridges, mode=SelectSelectorMode.DROPDOWN, custom_value=True)),
            vol.Required(CONF_START_TIME, default=start): TimeSelector(),
        }
    )


class DivoomGalleryConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Account, then the ESPHome bridge and the daily sync time."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            md5_password = DivoomClient.md5_hash(user_input[CONF_PASSWORD])
            client = DivoomClient(email, md5_password)
            if await self.hass.async_add_executor_job(client.login):
                await self.async_set_unique_id(f"{DOMAIN}_{email}")
                self._abort_if_unique_id_configured()
                self._data = {CONF_EMAIL: email, CONF_PASSWORD: md5_password}  # MD5, never plaintext
                return await self.async_step_settings()
            errors["base"] = "invalid_credentials"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL)),
                    vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                }
            ),
            errors=errors,
        )

    async def async_step_settings(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(
                title=f"Divoom Gallery ({self._data[CONF_EMAIL]})", data={**self._data, **user_input}
            )
        errors = {} if _bridges(self.hass) else {"base": "no_esphome_device"}
        return self.async_show_form(
            step_id="settings",
            data_schema=_settings_schema(self.hass, "", DEFAULT_START_TIME),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return DivoomGalleryOptionsFlow()


class DivoomGalleryOptionsFlow(config_entries.OptionsFlow):
    """Change the ESPHome bridge or the daily sync time."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        entry = self.config_entry

        def _get(key: str, default: str) -> str:
            return entry.options.get(key, entry.data.get(key, default))

        return self.async_show_form(
            step_id="init",
            data_schema=_settings_schema(
                self.hass,
                _get(CONF_ESPHOME_DEVICE, DEFAULT_ESPHOME_DEVICE),
                _get(CONF_START_TIME, DEFAULT_START_TIME),
            ),
        )
