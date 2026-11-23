"""Instagram API with Instagram Login: connect a professional account, publish Reels.

Flow: OAuth code -> short-lived token -> 60-day token (refreshed before expiry).
Publishing: create a REELS container with resumable upload, send the file bytes,
wait until Instagram finishes processing, then publish the container.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .platforms import (Connected, PlatformError, PostMeta, Published, Tokens,
                        file_chunks, parse_json)

AUTH_URL = "https://www.instagram.com/oauth/authorize"
TOKEN_URL = "https://api.instagram.com/oauth/access_token"
RUPLOAD_URL = "https://rupload.facebook.com/ig-api-upload"
SCOPES = ("instagram_business_basic", "instagram_business_content_publish")
SERVICE = "Instagram"
MAX_CAPTION = 2200
MAX_HASHTAGS = 30
MAX_MENTIONS = 20


class Instagram:
    key = "instagram"
    label = "Instagram Reels"
    refresh_margin = 7 * 86400.0   # long-lived tokens last 60 days; renew in the last week

    def __init__(self, app_id: str, app_secret: str, redirect_uri: str,
                 http: httpx.Client | None = None, api_version: str = "",
                 poll_interval: float = 5.0, poll_timeout: float = 600.0) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.redirect_uri = redirect_uri
        self.graph = f"https://graph.instagram.com/{api_version}".rstrip("/")
        self.http = http or httpx.Client(timeout=httpx.Timeout(30.0, write=600.0))
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout

    # --- OAuth ---
    def auth_url(self, state: str) -> str:
        return AUTH_URL + "?" + urlencode({
            "client_id": self.app_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": ",".join(SCOPES),
            "enable_fb_login": "0",
            "state": state,
        })

    def connect(self, code: str) -> Connected:
        code = code.removesuffix("#_")
        body = parse_json(self.http.post(TOKEN_URL, data={
            "client_id": self.app_id, "client_secret": self.app_secret,
            "grant_type": "authorization_code", "redirect_uri": self.redirect_uri, "code": code,
        }), SERVICE)
        if isinstance(body.get("data"), list) and body["data"]:
            body = body["data"][0]
        long_lived = parse_json(self.http.get(f"{self.graph}/access_token", params={
            "grant_type": "ig_exchange_token", "client_secret": self.app_secret,
            "access_token": body["access_token"],
        }), SERVICE)
        tokens = self._tokens(long_lived)
        me = parse_json(self.http.get(f"{self.graph}/me", params={
            "fields": "user_id,username,account_type", "access_token": tokens.access_token,
        }), SERVICE)
        if me.get("account_type") == "PERSONAL":
            raise PlatformError("Нужен профессиональный аккаунт Instagram (Автор или Бизнес)")
        return Connected(f"@{me.get('username', 'instagram')}", str(me.get("user_id") or me["id"]), tokens)

    def refresh(self, tokens: Tokens) -> Tokens:
        body = parse_json(self.http.get(f"{self.graph}/refresh_access_token", params={
            "grant_type": "ig_refresh_token", "access_token": tokens.access_token,
        }), SERVICE)
        return self._tokens(body)

    def revoke(self, tokens: Tokens) -> None:
        """Instagram has no token revoke endpoint; the user removes the app in settings."""

    @staticmethod
    def _tokens(body: dict) -> Tokens:
        return Tokens(body["access_token"], None, time.time() + float(body.get("expires_in", 5184000)))

    # --- publishing ---
    def validate(self, meta: PostMeta) -> None:
        caption = meta.description
        if len(caption) > MAX_CAPTION:
            raise ValueError(f"Подпись Instagram: не больше {MAX_CAPTION} символов")
        if len(re.findall(r"#\w", caption)) > MAX_HASHTAGS:
            raise ValueError(f"Instagram разрешает не больше {MAX_HASHTAGS} хэштегов")
        if len(re.findall(r"@\w", caption)) > MAX_MENTIONS:
            raise ValueError(f"Instagram разрешает не больше {MAX_MENTIONS} упоминаний")

    def publish(self, tokens: Tokens, account_id: str | None, path: Path,
                meta: PostMeta) -> Published:
        if not account_id:
            raise PlatformError("Не знаю id аккаунта Instagram — подключите его заново")
        access = tokens.access_token
        container = parse_json(self.http.post(f"{self.graph}/{account_id}/media", data={
            "media_type": "REELS", "upload_type": "resumable", "caption": meta.description,
            "share_to_feed": "true" if meta.share_to_feed else "false", "access_token": access,
        }), SERVICE)
        cid = container["id"]
        upload_uri = container.get("uri") or f"{RUPLOAD_URL}/{cid}"
        parse_json(self.http.post(upload_uri, content=file_chunks(path), headers={
            "Authorization": f"OAuth {access}", "offset": "0",
            "file_size": str(path.stat().st_size), "Content-Type": "application/octet-stream",
        }), SERVICE)
        self._wait_ready(cid, access)
        media = parse_json(self.http.post(f"{self.graph}/{account_id}/media_publish", data={
            "creation_id": cid, "access_token": access,
        }), SERVICE)
        media_id = str(media["id"])
        try:
            link = parse_json(self.http.get(f"{self.graph}/{media_id}", params={
                "fields": "permalink", "access_token": access,
            }), SERVICE).get("permalink")
        except PlatformError:
            link = None  # the post is live; a missing link is not a failure
        return Published(media_id, link or "https://www.instagram.com/")

    def _wait_ready(self, container_id: str, access: str) -> None:
        deadline = time.monotonic() + self.poll_timeout
        while True:
            state = parse_json(self.http.get(f"{self.graph}/{container_id}", params={
                "fields": "status_code,status", "access_token": access,
            }), SERVICE)
            code = state.get("status_code")
            if code in (None, "FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise PlatformError(f"Instagram не принял видео: {state.get('status') or code}")
            if time.monotonic() > deadline:
                raise PlatformError("Instagram слишком долго обрабатывает видео, попробуйте позже")
            time.sleep(self.poll_interval)
