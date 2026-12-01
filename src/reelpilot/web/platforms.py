"""What every social platform client provides, plus shared value types."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

CHUNK = 1024 * 1024


class PlatformError(Exception):
    pass


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: float


@dataclass(frozen=True)
class Connected:
    name: str                 # what the user sees, e.g. channel title or @username
    external_id: str | None   # platform account id needed for publishing
    tokens: Tokens


@dataclass(frozen=True)
class PostMeta:
    title: str = ""
    description: str = ""
    privacy: str = "public"
    tags: list[str] = field(default_factory=list)
    share_to_feed: bool = True


@dataclass(frozen=True)
class Published:
    external_id: str
    url: str


class Platform(Protocol):
    key: str
    label: str
    refresh_margin: float     # refresh tokens this many seconds before they expire

    def auth_url(self, state: str) -> str: ...
    def connect(self, code: str) -> Connected: ...
    def refresh(self, tokens: Tokens) -> Tokens: ...
    def validate(self, meta: PostMeta) -> None: ...  # raises ValueError
    def publish(self, tokens: Tokens, account_id: str | None, path: Path,
                meta: PostMeta) -> Published: ...
    def revoke(self, tokens: Tokens) -> None: ...


def file_chunks(path: Path):
    with path.open("rb") as f:
        while block := f.read(CHUNK):
            yield block


def parse_json(resp: httpx.Response, service: str, allow_empty: bool = False) -> dict:
    """Decode a JSON reply; turn Google/Meta style errors into PlatformError."""
    try:
        body = resp.json()
    except ValueError:
        body = {}
    err_obj = body.get("error") if isinstance(body, dict) else None
    expired = isinstance(err_obj, dict) and err_obj.get("code") == 190  # Meta: invalid/expired token
    if resp.status_code == 401 or (resp.status_code >= 400 and expired):
        raise PlatformError(f"Доступ к {service} недействителен — отключите и подключите аккаунт заново")
    if resp.status_code >= 400:
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            msg = err.get("error_user_msg") or err.get("message") or str(resp.status_code)
        elif isinstance(body, dict) and isinstance(body.get("debug_info"), dict):  # Meta rupload
            msg = body["debug_info"].get("message") or f"HTTP {resp.status_code}"
        else:
            msg = (body.get("error_description") or body.get("error_message") or err
                   or f"HTTP {resp.status_code}") if isinstance(body, dict) else f"HTTP {resp.status_code}"
        raise PlatformError(f"{service}: {msg}")
    if not body and not allow_empty:
        raise PlatformError(f"{service}: пустой ответ")
    return body if isinstance(body, dict) else {"data": body}
