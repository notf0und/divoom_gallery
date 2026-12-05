"""Sensors: Hot sync status and the device's Hot version."""
from __future__ import annotations

from homeassistant.components.sensor import RestoreSensor, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_UPDATED


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        DivoomHotStatusSensor(coordinator, entry),
        DivoomHotVersionSensor(coordinator, entry),
        DivoomHotRetransmitSensor(coordinator, entry),
    ])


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


class DivoomHotRetransmitSensor(_Base, RestoreSensor):
    """Retransmitted blocks (% of blocks sent) in the last sync that transferred data.

    Only changes when a sync actually sends blocks, so the recorder history and
    long-term statistics form a per-transfer record; the attributes say how
    (block_delay_ms, blocks, files, versions).
    """

    _attr_icon = "mdi:swap-horizontal-bold"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_hot_retransmits"
        self._attr_name = "Divoom Hot Retransmits"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._coordinator.last_transfer is None and (last := await self.async_get_last_state()):
            try:
                self._coordinator.last_transfer = {
                    **{k: v for k, v in last.attributes.items() if k not in ("unit_of_measurement", "friendly_name", "icon", "state_class")},
                    "retransmit_percent": float(last.state),
                }
            except (TypeError, ValueError):
                pass

    @property
    def native_value(self) -> float | None:
        return (self._coordinator.last_transfer or {}).get("retransmit_percent")

    @property
    def extra_state_attributes(self) -> dict:
        return {k: v for k, v in (self._coordinator.last_transfer or {}).items() if k != "retransmit_percent"}
