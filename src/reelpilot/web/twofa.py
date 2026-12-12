"""Two-factor sign-in with an authenticator app (TOTP, RFC 6238) plus one-time backup codes.

The secret is stored encrypted (TokenBox); backup codes are stored as SHA-256 hashes and
each works once. A code already used for a sign-in is refused again (replay protection).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import secrets
import struct
import time
from typing import Callable
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from . import auth

ISSUER = "Hukko"
STEP = 30
DIGITS = 6
BACKUP_COUNT = 8


# --- TOTP ---
def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10 ** DIGITS).zfill(DIGITS)


def verify(secret: str, code: str, last_step: int = 0, now: float | None = None) -> int | None:
    """The time step the code belongs to (±1 step of clock drift), or None. Steps <= last_step are spent."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != DIGITS:
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for step in (current - 1, current, current + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, email: str) -> str:
    label = quote(f"{ISSUER}:{email}", safe=":@")
    return f"otpauth://totp/{label}?secret={secret}&issuer={ISSUER}&digits={DIGITS}&period={STEP}"


def qr_svg(text: str) -> str:
    import segno

    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="svg", scale=5, border=2, xmldecl=False, svgns=True)
    return out.getvalue().decode()


# --- backup codes ---
def _hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def new_backup_codes() -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to store)."""
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(BACKUP_COUNT)]
    return codes, [_hash(c) for c in codes]


def use_backup_code(stored: list[str], code: str) -> list[str] | None:
    """Remaining hashes if the code matched one, else None."""
    h = _hash(code or "")
    for i, s in enumerate(stored):
        if hmac.compare_digest(s, h):
            return stored[:i] + stored[i + 1:]
    return None


# --- sign-in check ---
def check_login(db, box, user: dict, code: str | None) -> None:
    """Raises 401 unless 2FA is off or `code` (app code or backup code) is valid."""
    if not user.get("totp_on"):
        return
    if not code:
        raise HTTPException(401, "Введите код из приложения-аутентификатора", headers={"X-Need-2FA": "1"})
    step = verify(box.open(user["totp_secret"]) or "", code, user.get("totp_last") or 0)
    if step is not None:
        db.execute("UPDATE users SET totp_last = ? WHERE id = ?", (step, user["id"]))
        return
    left = use_backup_code(json.loads(user.get("backup_codes") or "[]"), code)
    if left is not None:
        db.execute("UPDATE users SET backup_codes = ? WHERE id = ?", (json.dumps(left), user["id"]))
        db.log_event(user["id"], "2fa_backup_used", {"left": len(left)})
        return
    raise HTTPException(401, "Неверный код", headers={"X-Need-2FA": "1"})


class CodeBody(BaseModel):
    code: str


class DisableBody(BaseModel):
    password: str
    code: str


def register(app: FastAPI, *, db, box, current_user: Callable, limiter) -> None:

    @app.get("/api/2fa")
    def status(user: dict = Depends(current_user)):
        return {"enabled": bool(user.get("totp_on")),
                "backup_left": len(json.loads(user.get("backup_codes") or "[]")) if user.get("totp_on") else 0}

    @app.post("/api/2fa/setup")
    def setup(user: dict = Depends(current_user)):
        if user.get("totp_on"):
            raise HTTPException(409, "Двухфакторный вход уже включён")
        secret = new_secret()
        db.execute("UPDATE users SET totp_secret = ? WHERE id = ?", (box.seal(secret), user["id"]))
        uri = otpauth_uri(secret, user["email"])
        return {"secret": secret, "uri": uri, "qr": qr_svg(uri)}

    @app.post("/api/2fa/enable")
    def enable(body: CodeBody, user: dict = Depends(current_user)):
        limiter.check(f"2fa:{user['id']}")
        if user.get("totp_on"):
            raise HTTPException(409, "Двухфакторный вход уже включён")
        secret = box.open(user.get("totp_secret")) if user.get("totp_secret") else None
        step = verify(secret, body.code) if secret else None
        if step is None:
            raise HTTPException(400, "Код не подошёл. Проверьте время на телефоне и введите новый код")
        codes, hashes = new_backup_codes()
        db.execute("UPDATE users SET totp_on = 1, totp_last = ?, backup_codes = ? WHERE id = ?",
                   (step, json.dumps(hashes), user["id"]))
        db.log_event(user["id"], "2fa_enabled", {})
        return {"enabled": True, "backup_codes": codes}

    @app.post("/api/2fa/disable")
    def disable(body: DisableBody, user: dict = Depends(current_user)):
        limiter.check(f"2fa:{user['id']}")
        if not user.get("totp_on"):
            return {"enabled": False}
        if not auth.verify_password(body.password, user["pw_hash"]):
            raise HTTPException(400, "Неверный пароль")
        try:
            check_login(db, box, user, body.code)
        except HTTPException:
            raise HTTPException(400, "Неверный код") from None
        db.execute("UPDATE users SET totp_on = 0, totp_secret = NULL, totp_last = 0, backup_codes = '[]'"
                   " WHERE id = ?", (user["id"],))
        db.log_event(user["id"], "2fa_disabled", {})
        return {"enabled": False}
