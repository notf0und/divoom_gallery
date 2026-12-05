"""Daily "Hot" animation update, the same exchange the Divoom app runs on connect.

Reverse-engineered from the Android app (HotUpdateHandle, CmdManager, v1.b) and
verified on a Ditoo (16x16) on 2026-12-03 (Hot set 1093 -> 1167, 23 files):

  HTTP  POST /Hot/GetHotFiles32 {DeviceType: 1 (16x16)}
        -> VendorList[{VendorId, FileList[{FileId, Version, Sha1}]}]
        Each file is downloaded from f.divoom-gz.com and sent byte for byte
        (the app only re-encodes for 128x128+ devices).

  app -> 0x9B  [n] + n * [vendor u32][newest version u32]   (hot file list)
  app -> 0x97  [01]                                         (ask for the hot version;
                                                             without this the Ditoo stays silent)
  dev -> 0xF7  [vendor u32][version u32]                    (wants this version; >newest = up to date)
  app -> 0x9D  [vendor u32][size u32][byte sum u32][version u32]
                                                            (the file with that version, or the
                                                             oldest newer one)
  dev -> 0x9D  [00][start block u16]                        (ready; non-zero = rejected)
  app -> 0x9E  [block u16][256 bytes, zero padded]          (blocks start..end, ~20 ms apart)
  dev -> 0x9E  [00][block u16]                              (retransmit that block)
  dev -> 0x9E  [01|02]                                      (file done -> next 0xF7)
  dev -> 0x9F                                               (device paused the transfer)

All integers little-endian. Device messages: 01 len(2) 04 cmd 55 data.. sum(2) 02,
total length = len + 4. They reach Home Assistant as `esphome.divoom_rx`
events (hex) fired by the ESPHome bridge (divoom.yaml on_command).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

_LOGGER = logging.getLogger(__name__)

CMD_HOT_LIST = 0x9B
CMD_GET_FILE_VERSION = 0x97
CMD_HOT_FILE_INFO = 0x9D
CMD_HOT_FILE_DATA = 0x9E
CMD_HOT_PAUSE = 0x9F
CMD_REQUEST_FILE = 0xF7

BLOCK = 256
DEFAULT_BLOCK_DELAY_MS = 25  # gap between 0x9E blocks; the app uses 20 ms
REPLY_TIMEOUT = 20.0  # silence from the device = finished (or gone)


def build_message(cmd: int, args: bytes) -> bytes:
    """Frame a command: 01 [len u16] [cmd] [args] [sum u16] 02, len = len(args) + 3.

    No 0x01/0x02/0x03 escaping: the Ditoo does not use it.
    """
    body = struct.pack("<H", len(args) + 3) + bytes([cmd]) + bytes(args)
    return b"\x01" + body + struct.pack("<H", sum(body) & 0xFFFF) + b"\x02"


@dataclass
class HotResult:
    ok: bool = False
    status: str = "not_started"
    device_version_before: int | None = None
    device_version_after: int | None = None
    files_sent: int = 0
    blocks_sent: int = 0
    retransmits: int = 0
    newest: dict[int, int] = field(default_factory=dict)


def fetch_hot_files(client, cache_dir: str, device_type: int = 1) -> dict[tuple[int, int], str]:
    """Blocking: list today's Hot files and download missing ones (SHA1 checked).

    Returns {(vendor, version): path}. Files no longer listed are removed.
    """
    os.makedirs(cache_dir, exist_ok=True)
    resp = client.post(
        "/Hot/GetHotFiles32",
        client.auth_payload({"DeviceType": device_type, "IsTest": False, "Type": 0}),
    )
    if resp.get("ReturnCode") not in (0, None) or "VendorList" not in resp:
        raise RuntimeError(f"Hot list request failed: {resp.get('ReturnMessage') or resp}")

    files: dict[tuple[int, int], str] = {}
    keep: set[str] = set()
    for vendor in resp["VendorList"]:
        for item in vendor.get("FileList") or []:
            sha1 = str(item["Sha1"]).lower()
            path = os.path.join(cache_dir, sha1)
            keep.add(sha1)
            if not os.path.exists(path):
                raw = client.download_file(item["FileId"])
                if raw is None or hashlib.sha1(raw).hexdigest() != sha1:
                    raise RuntimeError(f"Hot file {item['FileId']} failed to download or verify")
                with open(path + ".part", "wb") as fh:
                    fh.write(raw)
                os.replace(path + ".part", path)
            files[(int(vendor["VendorId"]), int(item["Version"]))] = path
    for name in os.listdir(cache_dir):
        if name not in keep:
            try:
                os.remove(os.path.join(cache_dir, name))
            except OSError:
                pass
    return files


class HotSync:
    """Runs one Hot update against the device. Feed device bytes with on_rx()."""

    def __init__(
        self,
        files: dict[tuple[int, int], bytes],
        send: Callable[[bytes], Awaitable[None]],
        block_delay_ms: int = DEFAULT_BLOCK_DELAY_MS,
    ) -> None:
        self._files = files
        self._send_raw = send
        self._block_delay = block_delay_ms / 1000
        self._rx: asyncio.Queue[bytes] = asyncio.Queue()
        self._buf = bytearray()
        self._cur: tuple[int, int] | None = None
        self._sender: asyncio.Task | None = None
        self.result = HotResult()
        for vendor, version in files:
            self.result.newest[vendor] = max(version, self.result.newest.get(vendor, 0))

    def on_rx(self, data: bytes) -> None:
        """Bytes received from the device (may be partial or several messages)."""
        self._buf.extend(data)
        while True:
            start = self._buf.find(b"\x01")
            if start < 0:
                self._buf.clear()
                return
            del self._buf[:start]
            if len(self._buf) < 3:
                return
            total = (self._buf[1] | self._buf[2] << 8) + 4
            if len(self._buf) < total:
                return
            msg = bytes(self._buf[:total])
            del self._buf[:total]
            if len(msg) >= 9 and msg[-1] == 0x02:
                self._rx.put_nowait(msg)

    async def _send(self, cmd: int, args: bytes) -> None:
        await self._send_raw(build_message(cmd, args))

    def _block(self, index: int) -> bytes:
        data = self._files[self._cur]
        return struct.pack("<H", index) + data[index * BLOCK:(index + 1) * BLOCK].ljust(BLOCK, b"\0")

    async def _stream(self, start: int, count: int) -> None:
        for index in range(start, count):
            await self._send(CMD_HOT_FILE_DATA, self._block(index))
            self.result.blocks_sent += 1
            await asyncio.sleep(self._block_delay)

    def _stop_sender(self) -> None:
        if self._sender:
            self._sender.cancel()
            self._sender = None

    async def run(self) -> HotResult:
        res = self.result
        if not self._files:
            res.status = "no_files"
            return res
        lst = bytes([len(res.newest)]) + b"".join(
            struct.pack("<II", vendor, version) for vendor, version in sorted(res.newest.items())
        )
        await self._send(CMD_HOT_LIST, lst)
        await asyncio.sleep(1)
        await self._send(CMD_GET_FILE_VERSION, b"\x01")
        res.status = "no_reply"
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(self._rx.get(), REPLY_TIMEOUT)
                except asyncio.TimeoutError:
                    if res.status == "transferring":
                        res.status = "timeout"
                    return res
                cmd, payload = msg[4], msg[6:-3]

                if cmd == CMD_REQUEST_FILE and len(payload) >= 8:
                    vendor, version = struct.unpack_from("<II", payload)
                    if res.device_version_before is None:
                        res.device_version_before = version - 1
                    res.device_version_after = version - 1
                    newest = res.newest.get(vendor, 0)
                    candidates = sorted(k for k in self._files if k[0] == vendor and k[1] >= version)
                    if version > newest or not candidates:
                        res.ok, res.status = True, "up_to_date"
                        return res
                    if self._cur == (candidates[0][0], candidates[0][1]) and self._sender:
                        continue  # the device sometimes repeats a request
                    self._stop_sender()
                    self._cur = candidates[0]
                    data = self._files[self._cur]
                    res.status = "transferring"
                    await self._send(
                        CMD_HOT_FILE_INFO,
                        struct.pack("<IIII", vendor, len(data), sum(data) & 0xFFFFFFFF, self._cur[1]),
                    )
                    _LOGGER.debug("Hot sync: device wants %s, sending version %s (%d bytes)",
                                  version, self._cur[1], len(data))

                elif cmd == CMD_HOT_FILE_INFO and self._cur:
                    if payload[:1] != b"\x00" or len(payload) < 3:
                        continue  # rejected a duplicate info; it asks again
                    start = payload[1] | payload[2] << 8
                    count = math.ceil(len(self._files[self._cur]) / BLOCK)
                    self._stop_sender()
                    self._sender = asyncio.create_task(self._stream(start, count))

                elif cmd == CMD_HOT_FILE_DATA and self._cur and payload:
                    if payload[0] == 0 and len(payload) >= 3:
                        res.retransmits += 1
                        await self._send(CMD_HOT_FILE_DATA, self._block(payload[1] | payload[2] << 8))
                    else:
                        self._stop_sender()
                        res.files_sent += 1
                        res.device_version_after = self._cur[1]

                elif cmd == CMD_HOT_PAUSE:
                    res.status = "paused_by_device"
                    return res
        finally:
            self._stop_sender()
