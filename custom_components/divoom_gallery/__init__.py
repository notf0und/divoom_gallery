"""Divoom Gallery integration — fetches animations from Divoom server and pushes them to your device via ESPHome."""
from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .coordinator import DivoomGalleryCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Divoom Gallery from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    coordinator = DivoomGalleryCoordinator(hass, entry)
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await coordinator.async_setup()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # ── Services ──────────────────────────────────────────────────────────────

    async def handle_push_next(call: ServiceCall) -> None:
        """Service: push the next pre-fetched GIF immediately."""
        await coordinator.async_push_next()

    async def handle_fetch_batch(call: ServiceCall) -> None:
        """Service: re-fetch a fresh batch of GIFs from the server."""
        await coordinator.async_fetch_batch()

    async def handle_push_by_id(call: ServiceCall) -> None:
        """Service: push a specific Divoom gallery item by its gallery ID."""
        gallery_id = call.data["gallery_id"]
        await coordinator.async_push_by_id(int(gallery_id))

    async def handle_sync_hot(call: ServiceCall) -> ServiceResponse:
        """Service: update the device's Hot animations now."""
        return await coordinator.async_sync_hot()

    hass.services.async_register(
        DOMAIN, "sync_hot", handle_sync_hot, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "push_next_gif", handle_push_next)
    hass.services.async_register(DOMAIN, "fetch_new_batch", handle_fetch_batch)
    hass.services.async_register(
        DOMAIN,
        "push_gif_by_id",
        handle_push_by_id,
        schema=vol.Schema({vol.Required("gallery_id"): vol.Coerce(int)}),
    )

    # Restart schedule when options change
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Called when the user updates options — restart the schedule."""
    coordinator: DivoomGalleryCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.restart_schedule()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: DivoomGalleryCoordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
    if coordinator:
        await coordinator.async_teardown()

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
