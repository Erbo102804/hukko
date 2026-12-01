"""What a creator's profile looks like to a new visitor: the text fields, the picture, the grid.

Instagram comes from the connected account (Graph API); YouTube from the public Data API,
so any channel can be audited. Pictures are downloaded and shrunk here, so the auditor sees
exactly what a visitor sees (avatar, last posts / thumbnails, banner).
"""
from __future__ import annotations

import base64
import io
import logging
from datetime import datetime, timezone

import httpx
from PIL import Image

from .instagram_insights import InstagramUnavailable, _get as ig_get
from .strategy import clip
from .viral import YouTubeTrends

IG_PROFILE = "username,name,biography,website,profile_picture_url,followers_count,follows_count,media_count"
IG_MEDIA = "caption,media_type,media_product_type,timestamp,like_count,comments_count,media_url,thumbnail_url"
GRID = 9            # what a visitor sees without scrolling
THUMB_PX = 384      # enough to judge readability and consistency, cheap to send
MAX_IMAGE_BYTES = 8 * 1024 * 1024
# some CDNs (Instagram's among them) refuse library user agents
IMAGE_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
                               "(KHTML, like Gecko) Version/17.0 Safari/605.1.15", "Accept": "image/*"}
log = logging.getLogger("hukko.profile")


class ProfileUnavailable(Exception):
    pass


def shrink(raw: bytes, px: int = THUMB_PX) -> str | None:
    """JPEG bytes -> small base64 JPEG, or None when it is not an image."""
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:  # noqa: BLE001 - any undecodable payload is just skipped
        return None
    img.thumbnail((px, px))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=80)
    return base64.b64encode(out.getvalue()).decode()


def fetch_image(http: httpx.Client, url: str | None, px: int = THUMB_PX) -> str | None:
    if not url or not url.startswith("https://"):
        return None
    try:
        resp = http.get(url, follow_redirects=True, headers=IMAGE_HEADERS)
    except httpx.HTTPError as exc:
        log.warning("image fetch failed: %s", type(exc).__name__)
        return None
    if resp.status_code != 200 or len(resp.content) > MAX_IMAGE_BYTES:
        log.warning("image fetch: HTTP %s, %d bytes", resp.status_code, len(resp.content))
        return None
    return shrink(resp.content, px)


def _no_avatar() -> None:
    log.warning("Instagram returned no profile_picture_url")
    return None


def _days_ago(stamp: str, now: datetime) -> int:
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00").replace("+0000", "+00:00"))
    except ValueError:
        return 0
    return max(0, (now - when).days)


def instagram_profile(http: httpx.Client, graph: str, account_id: str, token: str,
                      now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    try:
        return _instagram(http, graph, account_id, token, now)
    except InstagramUnavailable as exc:
        raise ProfileUnavailable(str(exc)) from exc


def _instagram(http: httpx.Client, graph: str, account_id: str, token: str, now: datetime) -> dict:
    p = ig_get(http, f"{graph}/{account_id}", {"fields": IG_PROFILE, "access_token": token})
    media = ig_get(http, f"{graph}/{account_id}/media",
                   {"fields": IG_MEDIA, "limit": 12, "access_token": token}).get("data", [])
    posts = [{"type": "reel" if m.get("media_product_type") == "REELS" else (m.get("media_type") or "").lower(),
              "caption_start": clip(m.get("caption") or "", 220),
              "likes": int(m.get("like_count") or 0), "comments": int(m.get("comments_count") or 0),
              "days_ago": _days_ago(m.get("timestamp") or "", now)} for m in media]
    grid = [fetch_image(http, m.get("thumbnail_url") or m.get("media_url")) for m in media[:GRID]]
    return {
        "platform": "instagram",
        "fields": {"username": p.get("username", ""), "name": p.get("name", ""),
                   "bio": p.get("biography", ""), "link": p.get("website", ""),
                   "followers": int(p.get("followers_count") or 0), "following": int(p.get("follows_count") or 0),
                   "posts_total": int(p.get("media_count") or 0)},
        "recent": posts,
        "images": {"avatar": fetch_image(http, p.get("profile_picture_url"), 256)
                   if p.get("profile_picture_url") else _no_avatar(),
                   "grid": [g for g in grid if g]},
    }


def youtube_profile(yt: YouTubeTrends, channel_id: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    items = yt._get("channels", part="snippet,statistics,brandingSettings,contentDetails", id=channel_id).get("items")
    if not items:
        raise ProfileUnavailable("Канал не найден")
    ch = items[0]
    snip, stats, brand = ch.get("snippet", {}), ch.get("statistics", {}), ch.get("brandingSettings", {})
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    listed = yt._get("playlistItems", part="contentDetails", playlistId=uploads, maxResults=12).get("items", [])
    ids = [it["contentDetails"]["videoId"] for it in listed]
    videos = yt._get("videos", part="snippet,statistics", id=",".join(ids)).get("items", []) if ids else []
    playlists = yt._get("playlists", part="id", channelId=channel_id, maxResults=1)
    recent, thumbs = [], []
    for v in videos:
        vs = v.get("snippet", {})
        recent.append({"title": vs.get("title", ""), "views": int(v.get("statistics", {}).get("viewCount", 0) or 0),
                       "days_ago": _days_ago(vs.get("publishedAt") or "", now)})
        t = vs.get("thumbnails", {})
        thumbs.append(((t.get("high") or t.get("medium") or t.get("default")) or {}).get("url"))
    banner = (brand.get("image") or {}).get("bannerExternalUrl")
    return {
        "platform": "youtube",
        "fields": {"name": snip.get("title", ""), "handle": snip.get("customUrl", ""),
                   "description": clip(snip.get("description") or "", 1500),
                   "keywords": clip((brand.get("channel") or {}).get("keywords", ""), 300),
                   "has_trailer": bool((brand.get("channel") or {}).get("unsubscribedTrailer")),
                   "has_banner": bool(banner), "country": snip.get("country", ""),
                   "subscribers": int(stats.get("subscriberCount", 0) or 0),
                   "videos_total": int(stats.get("videoCount", 0) or 0),
                   "playlists": int((playlists.get("pageInfo") or {}).get("totalResults", 0) or 0)},
        "recent": recent,
        "images": {"avatar": fetch_image(yt.http, ((snip.get("thumbnails") or {}).get("high") or {}).get("url"), 256),
                   "banner": fetch_image(yt.http, f"{banner}=w1060" if banner else None, 768),
                   "grid": [g for g in (fetch_image(yt.http, u) for u in thumbs[:GRID]) if g]},
    }
