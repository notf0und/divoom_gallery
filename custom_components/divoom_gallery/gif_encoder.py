"""
Builds Divoom Bluetooth (SPP) packets that show an animation on a 16x16 device.

The previous version sent the decrypted RGB frames *raw* under command 0x1B
(SPP_APP_EQ_GIF, the music-equalizer animation slot) followed by 0x19
(SPP_DEVICE_UPDATE_GIF). The device does not parse raw RGB there: it wrote
garbage into its EQ animation storage and froze. Ditoo/Pixoo/Timebox Evo expect
palette-encoded frames sent with:

  0x49 SPP_SET_MUL_BOX_COLOR  (animation, chunked)   - this module
  0x44 SPP_SET_BOX_COLOR      (single image)

Message:   01 [len_lo len_hi] [cmd] [args...] [sum_lo sum_hi] 02
           len = len(args) + 3, sum = sum(len, cmd, args) & 0xFFFF
           (no 0x01/0x02/0x03 escaping on Ditoo)

Frame:     AA [flen_lo flen_hi] [time_lo time_hi] [0x00] [ncolors]
           [palette RGB * ncolors] [pixel indices, LSB-first bit packed]
           flen = whole frame length incl. the AA header;
           ncolors 256 is written as 0.

Animation: all frames concatenated, split in 200-byte chunks, each sent as
           0x49 [total_lo total_hi] [chunk_index] [chunk...]

Same format as hass-divoom (custom_components/divoom/devices/divoom.py), which
is known to work on this Ditoo.
"""

from __future__ import annotations

import logging
import math
import struct

_LOGGER = logging.getLogger(__name__)

CMD_SET_IMAGE = 0x44
CMD_SET_ANIMATION = 0x49

CHUNK_SIZE = 200
MAX_FRAMES = 60
SIDE = 16
FRAME_BYTES = SIDE * SIDE * 3


def build_message(cmd: int, args: bytes) -> bytes:
    """Frame a command: 01 len cmd args checksum 02."""
    body = struct.pack("<H", len(args) + 3) + bytes([cmd]) + bytes(args)
    return b"\x01" + body + struct.pack("<H", sum(body) & 0xFFFF) + b"\x02"


def _encode_frame(rgb: bytes, time_ms: int) -> bytes:
    """Palette-encode one 16x16 RGB frame into an 0xAA frame."""
    palette: dict[bytes, int] = {}
    indices = []
    for i in range(0, FRAME_BYTES, 3):
        color = bytes(rgb[i:i + 3])
        idx = palette.get(color)
        if idx is None:
            idx = palette[color] = len(palette)
        indices.append(idx)

    ncolors = len(palette)
    bits = max(1, math.ceil(math.log2(ncolors))) if ncolors > 1 else 1
    packed = bytearray()
    acc = nbits = 0
    for idx in indices:
        acc |= idx << nbits
        nbits += bits
        while nbits >= 8:
            packed.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
    if nbits:
        packed.append(acc & 0xFF)

    body = (
        struct.pack("<H", max(0, min(0xFFFF, time_ms)))
        + b"\x00"
        + bytes([ncolors & 0xFF])  # 256 colours -> 0
        + b"".join(palette)        # dicts keep insertion order = index order
        + bytes(packed)
    )
    return b"\xAA" + struct.pack("<H", len(body) + 3) + body


def build_animation_messages(frames_rgb: list[bytes], speed_ms: int) -> list[bytes]:
    """Return the list of complete 0x49 messages for an animation.

    Keeps at most MAX_FRAMES (evenly picked, each kept frame lasting as long as
    the frames it replaces) and at most 256 chunks / 64 KiB in total, the limits
    of the 1-byte chunk index and 2-byte size fields.
    """
    frames = [bytes(f) for f in frames_rgb if len(f) == FRAME_BYTES]
    if not frames:
        raise ValueError("no 16x16 frames to send")
    speed_ms = speed_ms or 100

    count = len(frames)
    keep = min(count, MAX_FRAMES)
    while True:
        picks = [i * count // keep for i in range(keep)]
        bounds = picks + [count]
        data = b"".join(
            _encode_frame(frames[s], speed_ms * (e - s)) for s, e in zip(bounds, bounds[1:])
        )
        if (len(data) < 0x10000 and math.ceil(len(data) / CHUNK_SIZE) <= 256) or keep == 1:
            break
        keep -= 1
    if keep < count:
        _LOGGER.info("Divoom Gallery: animation has %d frames, keeping %d", count, keep)

    if keep == 1:
        # A single frame is an image (no frame time), not a one-frame animation.
        return [build_message(CMD_SET_IMAGE, b"\x00\x0A\x0A\x04" + _encode_frame(frames[0], 0))]

    total = struct.pack("<H", len(data))
    return [
        build_message(CMD_SET_ANIMATION, total + bytes([n]) + data[off:off + CHUNK_SIZE])
        for n, off in enumerate(range(0, len(data), CHUNK_SIZE))
    ]


def packets_to_hex_strings(packets: list[bytes]) -> list[str]:
    """Convert binary packets to uppercase hex strings for the ESPHome send_raw action."""
    return [pkt.hex().upper() for pkt in packets]
