"""
Lightweight Divoom API client.

Replaces the 'apixoo' package to avoid its hard dependency on python-lzo,
which cannot be compiled on Python 3.14.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from io import BytesIO
from struct import unpack
from typing import List, Optional, Tuple

import requests
from Crypto.Cipher import AES

_LOGGER = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

_API_HOST = "app.divoom-gz.com"
_FILE_HOST = "f.divoom-gz.com"
_HEADERS = {"User-Agent": "Aurabox/3.1.10 (iPad; iOS 14.8; Scale/2.00)"}

_AES_KEY = b"78hrey23y28ogs89"
_AES_IV = b"1234567890123456"

_FORMAT_ANIM_SINGLE = 9
_FORMAT_ANIM_MULTIPLE = 18
_FORMAT_ANIM_MULTIPLE_64 = 26
_FORMAT_PIC_MULTIPLE = 17


# ── Data objects ──────────────────────────────────────────────────────────────


@dataclass
class GalleryItem:
    gallery_id: int
    file_id: str
    file_name: str
    file_type: int
    category: int
    total_likes: int = 0


@dataclass
class AnimationData:
    """Raw decoded animation ready for the SPP encoder."""
    total_frames: int
    speed_ms: int
    width: int
    height: int
    frames_rgb: List[bytes]   # each is (width * height * 3) bytes of raw RGB


# ── AES helper ────────────────────────────────────────────────────────────────


def _decrypt_aes(data: bytes) -> bytes:
    cipher = AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV)
    return cipher.decrypt(data)


# ── Format 9: ANIM_SINGLE (16×16, AES only) ──────────────────────────────────


def _decode_anim_single(raw: bytes) -> Optional[AnimationData]:
    speed = unpack(">H", raw[2:4])[0]
    encrypted = raw[4:]
    encrypted = encrypted[: len(encrypted) - len(encrypted) % 16]  # AES-CBC needs whole blocks
    decrypted = _decrypt_aes(encrypted)
    total_frames = len(decrypted) // 768
    frames_rgb = [decrypted[i * 768:(i + 1) * 768] for i in range(total_frames)]
    return AnimationData(total_frames, speed, 16, 16, frames_rgb)


# ── Format 26: ANIM_MULTIPLE_64 (64×64, bit-packed, no LZO) ──────────────────


def _get_dot_info(data: bytes, pos: int, pixel_idx: int, bVar9: int) -> int:
    if pos >= len(data):
        return -1
    uVar2 = (bVar9 * pixel_idx) & 7
    uVar4 = (bVar9 * pixel_idx * 65536) >> 0x13
    if bVar9 < 9:
        uVar3 = bVar9 + uVar2
        if uVar3 < 9:
            uVar6 = (data[pos + uVar4] << (8 - uVar3 & 0xFF)) & 0xFF
            uVar6 >>= (uVar2 + (8 - uVar3)) & 0xFF
        else:
            uVar6 = (data[pos + uVar4 + 1] << (0x10 - uVar3 & 0xFF)) & 0xFF
            uVar6 >>= (0x10 - uVar3) & 0xFF
            uVar6 &= 0xFFFF
            uVar6 <<= (8 - uVar2) & 0xFF
            uVar6 |= data[pos + uVar4] >> uVar2
    else:
        raise ValueError("Unsupported bVar9 >= 9")
    return uVar6


def _decode_frame_64(data: bytes) -> bytes:
    output = [0] * 12288
    encrypt_type = data[5]
    if encrypt_type != 0x0C:
        raise ValueError(f"Unsupported encrypt_type 0x{encrypt_type:02x}")
    uVar13 = data[6]
    iVar11 = uVar13 * 3
    if uVar13 == 0:
        bVar9 = 8
        iVar11 = 768
    else:
        bVar9 = 0xFF
        bVar15 = 1
        while True:
            if uVar13 & 1:
                bVar9 = bVar15 if bVar9 != 0xFF else bVar15 - 1
            uVar14 = uVar13 & 0xFFFE
            bVar15 += 1
            uVar13 = uVar14 >> 1
            if uVar14 == 0:
                break
    pos = (iVar11 + 8) & 0xFFFF
    for pixel_idx in range(4096):
        color_index = _get_dot_info(data, pos, pixel_idx & 0xFFFF, bVar9)
        t = pixel_idx * 3
        if color_index == -1:
            output[t] = output[t + 1] = output[t + 2] = 0
        else:
            cp = 8 + color_index * 3
            output[t] = data[cp]
            output[t + 1] = data[cp + 1]
            output[t + 2] = data[cp + 2]
    return bytes(output)


def _decode_anim_multiple_64(fp: BytesIO) -> Optional[AnimationData]:
    total_frames, speed, row_count, column_count = unpack(">BHBB", fp.read(5))
    frames_rgb = []
    for _ in range(total_frames):
        size = unpack(">I", fp.read(4))[0]
        frames_rgb.append(_decode_frame_64(fp.read(size)))
    width = column_count * 16
    height = row_count * 16
    return AnimationData(total_frames, speed, width, height, frames_rgb)


# ── Dispatcher ────────────────────────────────────────────────────────────────


def decode_animation(raw: bytes) -> Optional[AnimationData]:
    """Decode raw file bytes into raw RGB AnimationData."""
    if not raw:
        return None
    fmt = raw[0]
    if fmt == _FORMAT_ANIM_SINGLE:
        return _decode_anim_single(raw)
    elif fmt == _FORMAT_ANIM_MULTIPLE_64:
        return _decode_anim_multiple_64(BytesIO(raw[1:]))
    elif fmt == _FORMAT_ANIM_MULTIPLE:
        _LOGGER.warning("ANIM_MULTIPLE (32×32 LZO) is not supported — skipping")
        return None
    elif fmt == _FORMAT_PIC_MULTIPLE:
        _LOGGER.warning("PIC_MULTIPLE format is not supported — skipping")
        return None
    else:
        _LOGGER.warning("Unknown file format 0x%02x — skipping", fmt)
        return None


# ── API client ────────────────────────────────────────────────────────────────


class DivoomClient:
    def __init__(self, email: str, md5_password: str, timeout: int = 10):
        self._email = email
        self._md5_password = md5_password
        self._timeout = timeout
        self._token: Optional[str] = None
        self._user_id: Optional[int] = None

    @staticmethod
    def md5_hash(plaintext: str) -> str:
        return hashlib.md5(plaintext.encode()).hexdigest()

    def _post(self, path: str, payload: dict) -> dict:
        url = f"https://{_API_HOST}{path}"
        resp = requests.post(url, headers=_HEADERS, json=payload, timeout=self._timeout)
        resp.raise_for_status()
        return resp.json()

    def login(self) -> bool:
        try:
            resp = self._post("/UserLogin", {
                "Email": self._email,
                "Password": self._md5_password,
            })
            self._user_id = resp["UserId"]
            self._token = resp["Token"]
            return True
        except Exception as exc:
            _LOGGER.debug("Divoom login failed: %s", exc)
            return False

    def _auth_payload(self, extra: dict) -> dict:
        return {"Token": self._token, "UserId": self._user_id, **extra}

    def get_category_files(
        self,
        category: int,
        dimension: int,
        page: int = 1,
        per_page: int = 30,
        sort: int = 1,
        file_type: int = 5,
    ) -> List[GalleryItem]:
        start = (page - 1) * per_page + 1
        end = start + per_page - 1
        payload = self._auth_payload({
            "StartNum": start,
            "EndNum": end,
            "Classify": category,
            "FileSize": dimension,
            "FileType": file_type,
            "FileSort": sort,
            "Version": 12,
            "RefreshIndex": 0,
        })
        try:
            resp = self._post("/GetCategoryFileListV2", payload)
            items = []
            for item in resp.get("FileList", []):
                items.append(GalleryItem(
                    gallery_id=item.get("GalleryId", 0),
                    file_id=item.get("FileId", ""),
                    file_name=item.get("FileName", ""),
                    file_type=item.get("FileType", 0),
                    category=item.get("Classify", category),
                    total_likes=item.get("LikeCnt", 0),
                ))
            return items
        except Exception as exc:
            _LOGGER.error("get_category_files failed: %s", exc)
            return []

    def download(self, item: GalleryItem) -> Optional[AnimationData]:
        """Download a gallery item and decode it into raw RGB frame data."""
        raw = self._download_raw(item)
        if raw is None:
            return None
        return decode_animation(raw)

    def download_raw(self, item: GalleryItem) -> Optional[bytes]:
        """Download raw gallery file bytes without decoding."""
        return self._download_raw(item)

    def _download_raw(self, item: GalleryItem) -> Optional[bytes]:
        """Download raw file bytes from the Divoom server."""
        return self.download_file(item.file_id)

    def download_file(self, file_id: str) -> Optional[bytes]:
        """Download a file by its FileId from the Divoom file server."""
        url = f"https://{_FILE_HOST}/{file_id}"
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=self._timeout)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:
            _LOGGER.error("download failed for %s: %s", file_id, exc)
            return None
