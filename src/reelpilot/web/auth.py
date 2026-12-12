"""Passwords (scrypt) and signed session tokens (HMAC) — stdlib only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from datetime import date

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
SESSION_DAYS = 30
MIN_AGE = 18


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise ValueError("Некорректный email")
    return email


def check_password(password: str) -> str:
    if not isinstance(password, str) or not 8 <= len(password) <= 200:
        raise ValueError("Пароль должен быть от 8 до 200 символов")
    return password


def check_birth_date(value: str | None, today: date | None = None) -> str:
    """ISO date of birth of someone at least MIN_AGE years old."""
    try:
        born = date.fromisoformat((value or "").strip())
    except ValueError:
        raise ValueError("Укажите дату рождения") from None
    today = today or date.today()
    if born > today or born.year < today.year - 120:
        raise ValueError("Проверьте дату рождения")
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if age < MIN_AGE:
        raise ValueError(f"Hukko доступен только с {MIN_AGE} лет")
    return born.isoformat()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(candidate.hex(), digest)


def _sign(secret: str, msg: str) -> str:
    mac = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_session(secret: str, user_id: int, now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_DAYS * 86400)
    msg = f"{user_id}.{expires}"
    return f"{msg}.{_sign(secret, msg)}"


def read_session(secret: str, token: str | None, now: float | None = None) -> int | None:
    if not token:
        return None
    try:
        uid, expires, sig = token.split(".")
        if not hmac.compare_digest(sig, _sign(secret, f"{uid}.{expires}")):
            return None
        if int(expires) < (now or time.time()):
            return None
        return int(uid)
    except ValueError:
        return None


def make_state(secret: str, user_id: int, ttl: int = 600) -> str:
    """CSRF-safe OAuth state bound to the logged-in user."""
    msg = f"oauth.{user_id}.{int(time.time()) + ttl}.{secrets.token_hex(8)}"
    return f"{msg}.{_sign(secret, msg)}"


def read_state(secret: str, state: str) -> int | None:
    try:
        kind, uid, expires, nonce, sig = state.split(".")
        msg = f"{kind}.{uid}.{expires}.{nonce}"
        if kind != "oauth" or not hmac.compare_digest(sig, _sign(secret, msg)):
            return None
        return int(uid) if int(expires) >= time.time() else None
    except ValueError:
        return None
