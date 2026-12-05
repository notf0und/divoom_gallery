"""Divoom Gallery: keeps a Divoom device's Hot animations up to date, daily."""
from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse

from .const import DOMAIN
from .coordinator import DivoomGalleryCoordinator

PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = DivoomGalleryCoordinator(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await coordinator.async_setup()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_sync_hot(call: ServiceCall) -> ServiceResponse:
        return await coordinator.async_sync_hot(call.data.get("block_delay_ms"))

    hass.services.async_register(
        DOMAIN,
        "sync_hot",
        handle_sync_hot,
        schema=vol.Schema({vol.Optional("block_delay_ms"): vol.All(vol.Coerce(int), vol.Range(min=5, max=500))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator: DivoomGalleryCoordinator | None = hass.data[DOMAIN].pop(entry.entry_id, None)
    if coordinator:
        await coordinator.async_teardown()
    if not hass.data[DOMAIN]:
        hass.services.async_remove(DOMAIN, "sync_hot")
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
