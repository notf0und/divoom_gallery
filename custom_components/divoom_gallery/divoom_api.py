"""Minimal Divoom cloud client: login, JSON requests and file downloads."""
from __future__ import annotations

import hashlib
import logging
from typing import Any

import requests

_LOGGER = logging.getLogger(__name__)

_API_HOST = "app.divoom-gz.com"
_FILE_HOST = "f.divoom-gz.com"
_HEADERS = {"User-Agent": "Aurabox/3.1.10 (iPad; iOS 14.8; Scale/2.00)"}


class DivoomClient:
    """Blocking client (run it in the executor)."""

    def __init__(self, email: str, md5_password: str, timeout: int = 15) -> None:
        self._email = email
        self._md5_password = md5_password
        self._timeout = timeout
        self._token: str | None = None
        self._user_id: int | None = None

    @staticmethod
    def md5_hash(plaintext: str) -> str:
        return hashlib.md5(plaintext.encode()).hexdigest()

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"https://{_API_HOST}{path}"
        resp = requests.post(url, headers=_HEADERS, json=payload, timeout=self._timeout)
        resp.raise_for_status()
        return resp.json()

    def login(self) -> bool:
        try:
            resp = self.post("/UserLogin", {"Email": self._email, "Password": self._md5_password})
            self._user_id = resp["UserId"]
            self._token = resp["Token"]
            return True
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Divoom login failed: %s", exc)
            return False

    def auth_payload(self, extra: dict[str, Any]) -> dict[str, Any]:
        return {"Token": self._token, "UserId": self._user_id, **extra}

    def download_file(self, file_id: str) -> bytes | None:
        """Download a file by its FileId from the Divoom file server."""
        url = f"https://{_FILE_HOST}/{file_id}"
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=self._timeout)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("Divoom download failed for %s: %s", file_id, exc)
            return None
