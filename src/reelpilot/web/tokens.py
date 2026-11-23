"""Encrypt social-network tokens at rest (key derived from SECRET_KEY)."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet


class TokenBox:
    def __init__(self, secret_key: str) -> None:
        key = hashlib.sha256(f"reelpilot-tokens:{secret_key}".encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(key))

    def seal(self, value: str | None) -> str | None:
        return self._fernet.encrypt(value.encode()).decode() if value else None

    def open(self, value: str | None) -> str | None:
        return self._fernet.decrypt(value.encode()).decode() if value else None
