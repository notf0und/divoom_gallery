"""Sensors: Hot sync status and the device's Hot version."""
from __future__ import annotations

from homeassistant.components.sensor import RestoreSensor, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_UPDATED


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DivoomHotStatusSensor(coordinator, entry), DivoomHotVersionSensor(coordinator, entry)])


class _Base(SensorEntity):
    _attr_should_poll = False

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self.async_write_ha_state)
        )


class DivoomHotStatusSensor(_Base):
    """Result of the last Hot sync (idle / syncing / up_to_date / no_reply / ...)."""

    _attr_icon = "mdi:cloud-download"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_name = "Divoom Gallery Status"

    @property
    def native_value(self) -> str:
        return self._coordinator.status

    @property
    def extra_state_attributes(self) -> dict:
        return {"last_run": self._coordinator.last_run, **(self._coordinator.last_result or {})}


class DivoomHotVersionSensor(_Base, RestoreSensor):
    """Hot set version the device holds after the last sync (restored across restarts)."""

    _attr_icon = "mdi:animation-play"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_hot_version"
        self._attr_name = "Divoom Hot Version"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._coordinator.device_version is None and (last := await self.async_get_last_sensor_data()):
            try:
                self._coordinator.device_version = int(last.native_value)
            except (TypeError, ValueError):
                pass

    @property
    def native_value(self) -> int | None:
        return self._coordinator.device_version
