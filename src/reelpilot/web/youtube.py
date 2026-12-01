"""YouTube Data API v3: OAuth (offline access) and resumable Shorts upload."""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .platforms import (Connected, PlatformError, PostMeta, Published, Tokens,
                        file_chunks, parse_json)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",   # retention for "Мои идеи"
    "https://www.googleapis.com/auth/youtube",                # "Профиль": apply description and keywords
)
PRIVACY = {"public", "unlisted", "private"}
SERVICE = "YouTube"


def clean_text(text: str, limit: int) -> str:
    """YouTube rejects < and > in titles/descriptions."""
    return text.replace("<", "‹").replace(">", "›").strip()[:limit]


def clean_tags(tags: list[str], budget: int = 450) -> list[str]:
    out, used = [], 0
    for tag in tags:
        tag = clean_text(tag.lstrip("#"), 60)
        if tag and used + len(tag) + 1 <= budget:
            out.append(tag)
            used += len(tag) + 1
    return out


class YouTube:
    key = "youtube"
    label = "YouTube Shorts"
    refresh_margin = 60.0

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str,
                 http: httpx.Client | None = None) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.http = http or httpx.Client(timeout=httpx.Timeout(30.0, write=600.0))

    # --- OAuth ---
    def auth_url(self, state: str) -> str:
        return AUTH_URL + "?" + urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",   # we need a refresh token to post later
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        })

    def _token_request(self, data: dict) -> Tokens:
        resp = self.http.post(TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self.client_secret, **data})
        body = parse_json(resp, SERVICE)
        return Tokens(body["access_token"], body.get("refresh_token"),
                      time.time() + float(body.get("expires_in", 3600)))

    def connect(self, code: str) -> Connected:
        tokens = self._token_request({"code": code, "grant_type": "authorization_code",
                                      "redirect_uri": self.redirect_uri})
        resp = self.http.get(CHANNELS_URL, params={"part": "snippet", "mine": "true"},
                             headers=self._auth(tokens.access_token))
        items = parse_json(resp, SERVICE).get("items") or []
        if not items:
            raise PlatformError("У этого аккаунта Google нет YouTube-канала")
        return Connected(items[0]["snippet"]["title"], items[0].get("id"), tokens)

    def refresh(self, tokens: Tokens) -> Tokens:
        if not tokens.refresh_token:
            raise PlatformError("Доступ к YouTube истёк — подключите канал заново")
        new = self._token_request({"refresh_token": tokens.refresh_token,
                                   "grant_type": "refresh_token"})
        return Tokens(new.access_token, new.refresh_token or tokens.refresh_token, new.expires_at)

    def revoke(self, tokens: Tokens) -> None:
        try:
            self.http.post(REVOKE_URL, data={"token": tokens.refresh_token or tokens.access_token})
        except httpx.HTTPError:
            pass  # disconnecting locally matters more than the revoke call

    def insights(self, tokens: Tokens) -> dict:
        from .channel_analytics import fetch_insights
        return fetch_insights(self.http, tokens.access_token)

    # --- channel profile ("Профиль" → «Применить») ---
    def update_channel(self, tokens: Tokens, channel_id: str, description: str | None = None,
                       keywords: list[str] | None = None) -> None:
        """Replace the channel description and/or keywords, keeping every other branding setting."""
        auth = self._auth(tokens.access_token)
        resp = self.http.get(CHANNELS_URL, params={"part": "brandingSettings", "id": channel_id}, headers=auth)
        items = parse_json(resp, SERVICE).get("items") or []
        if not items:
            raise PlatformError("YouTube не нашёл канал")
        branding = items[0].get("brandingSettings") or {}
        channel = dict(branding.get("channel") or {})
        if description is not None:
            channel["description"] = clean_text(description, 1000)
        if keywords is not None:
            # space-separated; multi-word keywords go in quotes
            words = [k.replace('"', "").strip() for k in keywords if k.strip()]
            channel["keywords"] = " ".join(f'"{w}"' if " " in w else w for w in words)[:500]
        resp = self.http.put(CHANNELS_URL, params={"part": "brandingSettings"}, headers=auth,
                             json={"id": channel_id, "brandingSettings": {**branding, "channel": channel}})
        if resp.status_code == 403:
            raise PlatformError("Нет права менять канал — отключите и заново подключите YouTube во вкладке «Соцсети»")
        parse_json(resp, SERVICE)

    # --- publishing ---
    def validate(self, meta: PostMeta) -> None:
        if not 1 <= len(meta.title.strip()) <= 100:
            raise ValueError("Название: от 1 до 100 символов")
        if len(meta.description) > 4500:
            raise ValueError("Описание слишком длинное")
        if meta.privacy not in PRIVACY:
            raise ValueError("Доступ: public, unlisted или private")

    def publish(self, tokens: Tokens, account_id: str | None, path: Path,
                meta: PostMeta) -> Published:
        """Resumable upload of a vertical short."""
        description = meta.description
        if "#shorts" not in (meta.title + description).lower():
            description = f"{description}\n\n#Shorts".strip()
        body = {
            "snippet": {
                "title": clean_text(meta.title, 100),
                "description": clean_text(description, 4900),
                "tags": clean_tags(meta.tags),
                "categoryId": "22",  # People & Blogs
            },
            "status": {"privacyStatus": meta.privacy, "selfDeclaredMadeForKids": False},
        }
        size = path.stat().st_size
        start = self.http.post(
            UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
            headers={**self._auth(tokens.access_token), "X-Upload-Content-Type": "video/mp4",
                     "X-Upload-Content-Length": str(size)},
            json=body,
        )
        parse_json(start, SERVICE, allow_empty=True)
        session = start.headers.get("Location")
        if not session:
            raise PlatformError("YouTube не выдал адрес для загрузки")
        resp = self.http.put(session, content=file_chunks(path),
                             headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
        video_id = parse_json(resp, SERVICE).get("id")
        if not video_id:
            raise PlatformError("YouTube не вернул id видео")
        return Published(video_id, f"https://youtube.com/shorts/{video_id}")

    @staticmethod
    def _auth(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}
