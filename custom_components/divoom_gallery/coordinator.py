"""DataUpdateCoordinator for Divoom Gallery."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import random
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    CACHE_DIR,
    CONF_CATEGORY,
    CONF_DEVICE_TYPE,
    CONF_EMAIL,
    CONF_ESPHOME_DEVICE,
    CONF_GIFS_PER_DAY,
    CONF_PASSWORD,
    CONF_START_TIME,
    DEFAULT_ESPHOME_DEVICE,
    DEFAULT_GIFS_PER_DAY,
    DEFAULT_START_TIME,
    DEVICE_TYPE_INFO,
    ESPHOME_SERVICE_SUFFIX,
    GALLERY_CATEGORIES,
)
from .divoom_api import DivoomClient, decode_animation
from .gif_encoder import build_animation_messages, packets_to_hex_strings
from .hot_sync import HotSync, fetch_hot_files

_LOGGER = logging.getLogger(__name__)

# How many GIFs to fetch per batch from the server (rotate through these daily)
BATCH_SIZE = 30


class DivoomGalleryCoordinator:
    """Manages fetching, scheduling and pushing Divoom gallery animations."""

    def __init__(self, hass: HomeAssistant, config_entry) -> None:
        self.hass = hass
        self.entry = config_entry
        self._api = None
        self._batch: list[Any] = []        # list of GalleryInfo
        self._batch_index: int = 0
        self._unsub_start = None
        self.current_gallery_id: int | None = None
        self.current_gallery_name: str | None = None
        self.last_push_time: datetime | None = None
        self.status: str = "idle"
        # One transfer at a time: interleaved 0x49 chunks from two pushes
        # would corrupt both animations.
        self._push_lock = asyncio.Lock()
        self._hot: HotSync | None = None
        self._unsub_rx = None
        self.hot_last_run: datetime | None = None
        self.hot_last_result: dict | None = None

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def _email(self) -> str:
        return self.entry.data[CONF_EMAIL]

    @property
    def _md5_password(self) -> str:
        pw = self.entry.data[CONF_PASSWORD]
        # Already stored as MD5 hex from config flow validation
        return pw

    @property
    def _category_int(self) -> int:
        cat = self.entry.options.get(CONF_CATEGORY, self.entry.data.get(CONF_CATEGORY, "recommend"))
        return GALLERY_CATEGORIES.get(cat, 18)

    @property
    def _gifs_per_day(self) -> int:
        return int(self.entry.options.get(CONF_GIFS_PER_DAY, self.entry.data.get(CONF_GIFS_PER_DAY, DEFAULT_GIFS_PER_DAY)))

    @property
    def _start_time_str(self) -> str:
        return self.entry.options.get(CONF_START_TIME, self.entry.data.get(CONF_START_TIME, DEFAULT_START_TIME))

    @property
    def _device_type(self) -> str:
        return self.entry.options.get(CONF_DEVICE_TYPE, self.entry.data.get(CONF_DEVICE_TYPE, "ditoo"))

    @property
    def _dimension(self) -> int:
        info = DEVICE_TYPE_INFO.get(self._device_type, (16, 16, 1))
        return info[2]  # apixoo GalleryDimension int

    @property
    def _push_interval_seconds(self) -> int:
        gifs = max(1, self._gifs_per_day)
        return max(60, 86400 // gifs)

    @property
    def _esphome_device(self) -> str:
        return self.entry.options.get(CONF_ESPHOME_DEVICE, self.entry.data.get(CONF_ESPHOME_DEVICE, DEFAULT_ESPHOME_DEVICE))

    @property
    def _esphome_service(self) -> str:
        return f"{self._esphome_device}_{ESPHOME_SERVICE_SUFFIX}"

    @property
    def _cache_path(self) -> str:
        return self.hass.config.path(CACHE_DIR)

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def async_setup(self) -> None:
        """Initialize the API client, listen to the device and schedule the daily sync."""
        _LOGGER.info("Divoom Gallery: cache dir %s", self._cache_path)
        await self.hass.async_add_executor_job(os.makedirs, self._cache_path, 0o755, True)
        await self._async_init_api()
        self._unsub_rx = self.hass.bus.async_listen("esphome.divoom_rx", self._on_device_rx)
        self._schedule_start()

    async def async_teardown(self) -> None:
        """Cancel all scheduled callbacks and listeners."""
        for name in ("_unsub_start", "_unsub_rx"):
            unsub = getattr(self, name)
            if unsub:
                unsub()
                setattr(self, name, None)

    @callback
    def _on_device_rx(self, event: Event) -> None:
        """Bytes the Ditoo sent, forwarded by the ESPHome bridge as hex."""
        if self._hot is None:
            return
        try:
            self._hot.on_rx(bytes.fromhex(event.data.get("hex", "")))
        except ValueError:
            pass

    # ── API ───────────────────────────────────────────────────────────────────

    async def _async_init_api(self) -> bool:
        """Create and log in to Divoom API client (runs in executor — blocking I/O)."""
        def _init():
            try:
                client = DivoomClient(self._email, self._md5_password)
                if not client.login():
                    return None
                return client
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: login failed: %s", exc)
                return None

        api = await self.hass.async_add_executor_job(_init)
        if api is None:
            self.status = "login_failed"
            return False
        self._api = api
        self.status = "idle"
        return True

    async def async_fetch_batch(self) -> bool:
        """Fetch a fresh batch of gallery items from the Divoom server. Clears cache."""
        def _clear_cache():
            for f in os.listdir(self._cache_path):
                try:
                    os.remove(os.path.join(self._cache_path, f))
                except OSError:
                    pass

        await self.hass.async_add_executor_job(_clear_cache)

        if self._api is None:
            ok = await self._async_init_api()
            if not ok:
                return False

        category = self._category_int
        dimension = self._dimension

        def _fetch():
            try:
                files = self._api.get_category_files(
                    category,
                    dimension=dimension,
                    page=1,
                    per_page=BATCH_SIZE,
                )
                return files or []
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: fetch failed: %s", exc)
                return []

        files = await self.hass.async_add_executor_job(_fetch)
        if not files:
            self.status = "fetch_failed"
            return False

        random.shuffle(files)
        self._batch = files
        self._batch_index = 0
        self.status = "ready"
        _LOGGER.info("Divoom Gallery: fetched %d items (category=%d dim=%d)", len(files), category, dimension)
        return True

    # ── Push ──────────────────────────────────────────────────────────────────

    async def async_push_next(self) -> bool:
        """Push the next GIF from the batch to the Divoom device via ESPHome."""
        if self._push_lock.locked():
            _LOGGER.debug("Divoom Gallery: push already in progress, skipping")
            return False
        async with self._push_lock:
            return await self._async_push_next_locked()

    async def _async_push_next_locked(self) -> bool:
        if not self._batch:
            ok = await self.async_fetch_batch()
            if not ok:
                return False

        if self._batch_index >= len(self._batch):
            # Cycle back — fetch a fresh batch for next day
            ok = await self.async_fetch_batch()
            if not ok:
                return False

        gallery_info = self._batch[self._batch_index]
        self._batch_index += 1

        success = await self._async_push_gallery_item(gallery_info)
        if success:
            self.current_gallery_id = gallery_info.gallery_id
            self.current_gallery_name = gallery_info.file_name or str(gallery_info.gallery_id)
            self.last_push_time = dt_util.now()
        return success

    async def async_push_by_id(self, gallery_id: int) -> bool:
        """Push a specific gallery item by ID."""
        _LOGGER.warning(
            "push_by_id requires a gallery listing lookup — not supported in divoom_api; "
            "use push_next_gif service instead."
        )
        return False

    async def _async_push_gallery_item(self, gallery_info) -> bool:
        """Download, decode and push one gallery item to the ESP32."""
        self.status = "pushing"

        def _download_and_encode():
            try:
                # Try cache first
                cache_file = os.path.join(self._cache_path, str(gallery_info.gallery_id))
                if os.path.exists(cache_file):
                    with open(cache_file, "rb") as f:
                        raw = f.read()
                else:
                    raw = self._api.download_raw(gallery_info)
                    if raw is None:
                        return None
                    _LOGGER.info("Divoom Gallery: caching %d bytes to %s", len(raw), cache_file)
                    with open(cache_file, "wb") as f:
                        f.write(raw)

                anim = decode_animation(raw)
                if anim is None:
                    return None
                if anim.width != 16 or anim.height != 16:
                    _LOGGER.warning("Divoom Gallery: %s is %dx%d, only 16x16 is supported",
                                    gallery_info.gallery_id, anim.width, anim.height)
                    return None
                return packets_to_hex_strings(build_animation_messages(anim.frames_rgb, anim.speed_ms))
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: encode failed for %s: %s", gallery_info.gallery_id, exc)
                return None

        hex_packets = await self.hass.async_add_executor_job(_download_and_encode)
        if not hex_packets:
            self.status = "encode_failed"
            return False

        _LOGGER.info(
            "Divoom Gallery: pushing gallery_id=%s (%d packets) via ESPHome",
            gallery_info.gallery_id,
            len(hex_packets),
        )

        # Call ESPHome api.services: esphome.<device>_divoom_send_raw
        for hex_data in hex_packets:
            try:
                await self.hass.services.async_call(
                    "esphome",
                    self._esphome_service,
                    {"hex_data": hex_data},
                    blocking=True,
                )
                await asyncio.sleep(0.05)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: push failed: %s", exc)
                self.status = "push_failed"
                return False

        self.status = "ready"
        return True

    # ── Hot sync ──────────────────────────────────────────────────────────────

    async def async_sync_hot(self) -> dict:
        """Update the device's Hot animations (shown in its clock loop when "Hot" is on)."""
        if self._push_lock.locked():
            _LOGGER.warning("Divoom Gallery: a transfer is already running, Hot sync skipped")
            return {"status": "busy"}
        async with self._push_lock:
            self.status = "hot_sync"
            if self._api is None and not await self._async_init_api():
                return {"status": "login_failed"}
            hot_dir = os.path.join(self._cache_path, "hot")
            try:
                paths = await self.hass.async_add_executor_job(fetch_hot_files, self._api, hot_dir, 1)

                def _read():
                    out = {}
                    for key, path in paths.items():
                        with open(path, "rb") as fh:
                            out[key] = fh.read()
                    return out

                files = await self.hass.async_add_executor_job(_read)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: Hot list/download failed: %s", exc)
                self._api = None  # token may have expired: log in again next time
                self.status = "hot_fetch_failed"
                return {"status": "hot_fetch_failed"}

            async def _send(packet: bytes) -> None:
                await self.hass.services.async_call(
                    "esphome", self._esphome_service, {"hex_data": packet.hex().upper()}, blocking=True
                )

            self._hot = HotSync(files, _send)
            try:
                res = await self._hot.run()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.error("Divoom Gallery: Hot sync failed: %s", exc)
                self.status = "hot_sync_failed"
                return {"status": "hot_sync_failed"}
            finally:
                self._hot = None

            self.hot_last_run = dt_util.now()
            self.hot_last_result = {
                "status": res.status,
                "device_version_before": res.device_version_before,
                "device_version_after": res.device_version_after,
                "server_newest": max(res.newest.values()) if res.newest else None,
                "files_sent": res.files_sent,
                "blocks_sent": res.blocks_sent,
                "retransmits": res.retransmits,
            }
            self.status = "hot_up_to_date" if res.ok else f"hot_{res.status}"
            level = logging.INFO if res.ok else logging.WARNING
            _LOGGER.log(level, "Divoom Gallery: Hot sync %s", self.hot_last_result)
            if res.status == "no_reply":
                _LOGGER.warning(
                    "Divoom Gallery: the Ditoo did not answer. Is it connected to the ESPHome bridge, "
                    "and is 'Allow the device to make Home Assistant service calls' enabled for it?"
                )
            return self.hot_last_result

    # ── Scheduling ────────────────────────────────────────────────────────────

    def _schedule_start(self) -> None:
        """Run the Hot sync every day at start_time."""
        try:
            h, m = (int(x) for x in self._start_time_str.split(":")[:2])
        except (ValueError, AttributeError):
            h, m = 7, 0
        _LOGGER.info("Divoom Gallery: daily Hot sync at %02d:%02d", h, m)

        @callback
        def _on_time(_now):
            self.hass.async_create_task(self.async_sync_hot())

        self._unsub_start = async_track_time_change(self.hass, _on_time, hour=h, minute=m, second=0)

    def restart_schedule(self) -> None:
        """Restart schedule after options update."""
        if self._unsub_start:
            self._unsub_start()
            self._unsub_start = None
        self._schedule_start()
