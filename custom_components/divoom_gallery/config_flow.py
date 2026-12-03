"""Config flow for Divoom Gallery integration."""
from __future__ import annotations

import hashlib
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TimeSelector,
    TimeSelectorConfig,
)

from .const import (
    DOMAIN,
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_DEVICE_TYPE,
    CONF_ESPHOME_DEVICE,
    CONF_CATEGORY,
    CONF_GIFS_PER_DAY,
    CONF_START_TIME,
    DEFAULT_GIFS_PER_DAY,
    DEFAULT_START_TIME,
    DEFAULT_CATEGORY,
    DEFAULT_DEVICE_TYPE,
    GALLERY_CATEGORIES,
    DEVICE_TYPE_INFO,
)

_LOGGER = logging.getLogger(__name__)


def _md5(password: str) -> str:
    return hashlib.md5(password.encode()).hexdigest()


async def _validate_credentials(hass, email: str, md5_password: str) -> str | None:
    """Try logging in to Divoom server. Returns None on success, error key on failure."""
    def _login():
        try:
            from .divoom_api import DivoomClient  # noqa: PLC0415
            client = DivoomClient(email, md5_password)
            return client.login()
        except Exception:  # noqa: BLE001
            return False

    result = await hass.async_add_executor_job(_login)
    if result is True:
        return None
    return "invalid_credentials"


class DivoomGalleryConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the Divoom Gallery config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    # ── Step 1: credentials ───────────────────────────────────────────────────

    async def async_step_user(self, user_input: dict | None = None):
        """First step: Divoom account email + password with live validation."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            md5_password = _md5(user_input[CONF_PASSWORD])

            error = await _validate_credentials(self.hass, email, md5_password)
            if error:
                errors["base"] = error
            else:
                self._data[CONF_EMAIL] = email
                self._data[CONF_PASSWORD] = md5_password  # store MD5, never plaintext
                return await self.async_step_device()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.EMAIL)
                    ),
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "note": "Your Divoom app account credentials are used to access the gallery server."
            },
        )

    # ── Step 2: device type + ESPHome device ─────────────────────────────────

    async def async_step_device(self, user_input: dict | None = None):
        """Second step: pick Divoom device type and ESPHome device."""
        errors: dict[str, str] = {}

        # Discover available ESPHome devices with divoom_send_raw service
        esphome_devices = {}
        for service_domain, services in self.hass.services.async_services().items():
            if service_domain != "esphome":
                continue
            for service_name in services:
                if service_name.endswith("_divoom_send_raw"):
                    device = service_name[: -len("_divoom_send_raw")]
                    esphome_devices[device] = f"{device} ({service_name})"

        if not esphome_devices:
            errors["base"] = "no_esphome_device"

        if user_input is not None:
            self._data[CONF_DEVICE_TYPE] = user_input[CONF_DEVICE_TYPE]
            self._data[CONF_ESPHOME_DEVICE] = user_input[CONF_ESPHOME_DEVICE]
            return await self.async_step_schedule()

        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_TYPE, default=DEFAULT_DEVICE_TYPE): SelectSelector(
                        SelectSelectorConfig(
                            options=list(DEVICE_TYPE_INFO.keys()),
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_DEVICE_TYPE,
                        )
                    ),
                    vol.Required(CONF_ESPHOME_DEVICE): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": k, "label": v}
                                for k, v in esphome_devices.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    # ── Step 3: schedule + category ───────────────────────────────────────────

    async def async_step_schedule(self, user_input: dict | None = None):
        """Third step: gallery category, gifs per day, start time."""
        if user_input is not None:
            self._data[CONF_CATEGORY] = user_input[CONF_CATEGORY]
            self._data[CONF_GIFS_PER_DAY] = int(user_input[CONF_GIFS_PER_DAY])
            self._data[CONF_START_TIME] = user_input[CONF_START_TIME]

            await self.async_set_unique_id(f"{DOMAIN}_{self._data[CONF_EMAIL]}")
            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title=f"Divoom Gallery ({self._data[CONF_EMAIL]})",
                data=self._data,
            )

        return self.async_show_form(
            step_id="schedule",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CATEGORY, default=DEFAULT_CATEGORY): SelectSelector(
                        SelectSelectorConfig(
                            options=list(GALLERY_CATEGORIES.keys()),
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_CATEGORY,
                        )
                    ),
                    vol.Required(CONF_GIFS_PER_DAY, default=DEFAULT_GIFS_PER_DAY): NumberSelector(
                        NumberSelectorConfig(
                            min=1,
                            max=96,
                            step=1,
                            mode=NumberSelectorMode.SLIDER,
                        )
                    ),
                    vol.Required(CONF_START_TIME, default=DEFAULT_START_TIME): TimeSelector(
                        TimeSelectorConfig()
                    ),
                }
            ),
        )

    # ── Options flow ──────────────────────────────────────────────────────────

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return DivoomGalleryOptionsFlow(config_entry)


class DivoomGalleryOptionsFlow(config_entries.OptionsFlow):
    """Allow reconfiguring category, schedule, and device type after setup."""

    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input: dict | None = None):
        """Show options form."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        data = self._entry.data
        options = self._entry.options

        def _get(key, default):
            return options.get(key, data.get(key, default))

        # Discover available ESPHome devices with divoom_send_raw service
        esphome_devices = [
            {"value": k, "label": f"{k} ({service_name})"}
            for service_domain, services in self.hass.services.async_services().items()
            if service_domain == "esphome"
            for service_name in services
            if service_name.endswith("_divoom_send_raw")
            for k in [service_name[: -len("_divoom_send_raw")]]
        ]

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_TYPE, default=_get(CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE)): SelectSelector(
                        SelectSelectorConfig(
                            options=list(DEVICE_TYPE_INFO.keys()),
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_DEVICE_TYPE,
                        )
                    ),
                    vol.Required(CONF_CATEGORY, default=_get(CONF_CATEGORY, DEFAULT_CATEGORY)): SelectSelector(
                        SelectSelectorConfig(
                            options=list(GALLERY_CATEGORIES.keys()),
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_CATEGORY,
                        )
                    ),
                    vol.Required(CONF_GIFS_PER_DAY, default=_get(CONF_GIFS_PER_DAY, DEFAULT_GIFS_PER_DAY)): NumberSelector(
                        NumberSelectorConfig(
                            min=1,
                            max=96,
                            step=1,
                            mode=NumberSelectorMode.SLIDER,
                        )
                    ),
                    vol.Required(CONF_START_TIME, default=_get(CONF_START_TIME, DEFAULT_START_TIME)): TimeSelector(
                        TimeSelectorConfig()
                    ),
                    vol.Required(CONF_ESPHOME_DEVICE, default=_get(CONF_ESPHOME_DEVICE, "")): SelectSelector(
                        SelectSelectorConfig(
                            options=esphome_devices,
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                }
            ),
        )
