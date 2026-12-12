"""Verify passwords hashed by the FastAPI site (scrypt$salt$digest, imported as rpscrypt$salt$digest).

Django re-hashes them with its default hasher on the next successful sign-in.
"""
from __future__ import annotations

import hashlib
import hmac

from django.contrib.auth.hashers import BasePasswordHasher


class LegacyScryptHasher(BasePasswordHasher):
    algorithm = "rpscrypt"

    def encode(self, password: str, salt: str) -> str:
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return f"{self.algorithm}${salt}${digest.hex()}"

    def salt(self) -> str:
        return super().salt().encode().hex()[:32]

    def decode(self, encoded: str) -> dict:
        algorithm, salt, digest = encoded.split("$", 2)
        assert algorithm == self.algorithm
        return {"algorithm": algorithm, "salt": salt, "hash": digest}

    def verify(self, password: str, encoded: str) -> bool:
        decoded = self.decode(encoded)
        return hmac.compare_digest(self.encode(password, decoded["salt"]), encoded)

    def safe_summary(self, encoded: str) -> dict:
        return {"algorithm": self.algorithm}

    def must_update(self, encoded: str) -> bool:
        return True
