"""Runs the daily Divoom Hot update through the ESPHome Bluetooth bridge."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    CACHE_DIR,
    CONF_EMAIL,
    CONF_ESPHOME_DEVICE,
    CONF_PASSWORD,
    CONF_START_TIME,
    DEFAULT_ESPHOME_DEVICE,
    DEFAULT_START_TIME,
    DEVICE_RX_EVENT,
    ESPHOME_SERVICE_SUFFIX,
    HOT_DEVICE_TYPE_16,
    SIGNAL_UPDATED,
)
from .divoom_api import DivoomClient
from .hot_sync import DEFAULT_BLOCK_DELAY_MS, HotSync, fetch_hot_files

_LOGGER = logging.getLogger(__name__)


class DivoomGalleryCoordinator:
    """Schedules the Hot sync and relays device replies to it."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._api: DivoomClient | None = None
        self._lock = asyncio.Lock()
        self._hot: HotSync | None = None
        self._unsubs: list = []
        self.status: str = "idle"
        self.last_run: datetime | None = None
        self.last_result: dict[str, Any] | None = None
        self.device_version: int | None = None
        # Last sync that actually sent blocks (the retransmit history sensor)
        self.last_transfer: dict[str, Any] | None = None

    def _opt(self, key: str, default: Any) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

    @property
    def esphome_service(self) -> str:
        return f"{self._opt(CONF_ESPHOME_DEVICE, DEFAULT_ESPHOME_DEVICE)}_{ESPHOME_SERVICE_SUFFIX}"

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def async_setup(self) -> None:
        self._unsubs.append(self.hass.bus.async_listen(DEVICE_RX_EVENT, self._on_device_rx))
        self._schedule()

    async def async_teardown(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    def _schedule(self) -> None:
        try:
            hour, minute = (int(x) for x in str(self._opt(CONF_START_TIME, DEFAULT_START_TIME)).split(":")[:2])
        except ValueError:
            hour, minute = 3, 0
        _LOGGER.info("Divoom Gallery: daily Hot sync at %02d:%02d", hour, minute)

        @callback
        def _on_time(_now: datetime) -> None:
            self.hass.async_create_task(self.async_sync_hot())

        self._unsubs.append(async_track_time_change(self.hass, _on_time, hour=hour, minute=minute, second=0))

    @callback
    def _on_device_rx(self, event: Event) -> None:
        """Bytes the device sent, forwarded by the ESPHome bridge as hex."""
        if self._hot is None:
            return
        try:
            self._hot.on_rx(bytes.fromhex(event.data.get("hex", "")))
        except ValueError:
            pass

    def _set_status(self, status: str) -> None:
        self.status = status
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    # ── Hot sync ──────────────────────────────────────────────────────────────

    async def _async_login(self) -> bool:
        client = DivoomClient(self.entry.data[CONF_EMAIL], self.entry.data[CONF_PASSWORD])
        if not await self.hass.async_add_executor_job(client.login):
            return False
        self._api = client
        return True

    async def async_sync_hot(self, block_delay_ms: int | None = None) -> dict[str, Any]:
        """Update the device's Hot animations (shown in its clock loop when "Hot" is on).

        block_delay_ms: gap between data blocks (default DEFAULT_BLOCK_DELAY_MS), for tests.
        """
        if self._lock.locked():
            _LOGGER.warning("Divoom Gallery: a Hot sync is already running")
            return {"status": "busy"}
        async with self._lock:
            delay = int(block_delay_ms or DEFAULT_BLOCK_DELAY_MS)
            result = await self._async_sync_hot(delay)
            self.last_run = dt_util.now()
            if result.get("blocks_sent"):
                self.last_transfer = {
                    "time": self.last_run.isoformat(),
                    "retransmit_percent": result["retransmit_percent"],
                    **{k: result[k] for k in (
                        "block_delay_ms", "blocks_sent", "retransmits", "files_sent",
                        "device_version_before", "device_version_after", "status",
                    )},
                }
            self.last_result = result
            if result.get("device_version_after") is not None:
                self.device_version = result["device_version_after"]
            ok = result["status"] == "up_to_date"
            _LOGGER.log(logging.INFO if ok else logging.WARNING, "Divoom Gallery: Hot sync %s", result)
            self._set_status(result["status"])
            return result

    async def _async_sync_hot(self, block_delay_ms: int) -> dict[str, Any]:
        self._set_status("syncing")
        if self._api is None and not await self._async_login():
            return {"status": "login_failed"}
        try:
            paths = await self.hass.async_add_executor_job(
                fetch_hot_files, self._api, self.hass.config.path(CACHE_DIR), HOT_DEVICE_TYPE_16
            )

            def _read() -> dict[tuple[int, int], bytes]:
                out = {}
                for key, path in paths.items():
                    with open(path, "rb") as fh:
                        out[key] = fh.read()
                return out

            files = await self.hass.async_add_executor_job(_read)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("Divoom Gallery: Hot list/download failed: %s", exc)
            self._api = None  # the token may have expired: log in again next time
            return {"status": "fetch_failed"}

        async def _send(packet: bytes) -> None:
            await self.hass.services.async_call(
                "esphome", self.esphome_service, {"hex_data": packet.hex().upper()}, blocking=True
            )

        self._hot = HotSync(files, _send, block_delay_ms)
        try:
            res = await self._hot.run()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("Divoom Gallery: Hot sync failed: %s", exc)
            return {"status": "failed"}
        finally:
            self._hot = None

        if res.status == "no_reply":
            _LOGGER.warning(
                "Divoom Gallery: the device did not answer. Is it connected to the ESPHome bridge, and is "
                "'Allow the device to make Home Assistant service calls' enabled for that ESPHome device?"
            )
        return {
            "status": res.status,
            "device_version_before": res.device_version_before,
            "device_version_after": res.device_version_after,
            "server_newest": max(res.newest.values()) if res.newest else None,
            "files_sent": res.files_sent,
            "blocks_sent": res.blocks_sent,
            "retransmits": res.retransmits,
            "retransmit_percent": round(100 * res.retransmits / res.blocks_sent, 1) if res.blocks_sent else None,
            "block_delay_ms": block_delay_ms,
        }
