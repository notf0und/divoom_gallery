"""Sensor platform for Divoom Gallery — shows current animation info."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            DivoomGalleryCurrentSensor(coordinator, entry),
            DivoomGalleryStatusSensor(coordinator, entry),
        ]
    )


class DivoomGalleryCurrentSensor(SensorEntity):
    """Shows the name/ID of the currently displayed gallery item."""

    _attr_icon = "mdi:image-play"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_current"
        self._attr_name = "Divoom Gallery Current"

    @property
    def native_value(self) -> str | None:
        return self._coordinator.current_gallery_name

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "gallery_id": self._coordinator.current_gallery_id,
            "last_push": self._coordinator.last_push_time,
        }

    @property
    def should_poll(self) -> bool:
        return True

    async def async_update(self) -> None:
        pass  # coordinator updates state directly


class DivoomGalleryStatusSensor(SensorEntity):
    """Shows the coordinator status (idle / pushing / fetch_failed / etc.)."""

    _attr_icon = "mdi:cloud-download"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_name = "Divoom Gallery Status"

    @property
    def native_value(self) -> str:
        return self._coordinator.status

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "hot_last_run": self._coordinator.hot_last_run,
            **(self._coordinator.hot_last_result or {}),
        }

    @property
    def should_poll(self) -> bool:
        return True

    async def async_update(self) -> None:
        pass
