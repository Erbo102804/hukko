"""What a creator's connected Instagram account publishes and how each Reel performs.

Public counts (likes, comments) come with instagram_basic; per-Reel reach, views, saves,
shares and average watch time need instagram_manage_insights and are skipped without it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median

import httpx

from .strategy import clip

MEDIA_FIELDS = "id,caption,media_type,media_product_type,timestamp,like_count,comments_count"
REEL_METRICS = "reach,views,saved,shares,ig_reels_avg_watch_time"


class InstagramUnavailable(Exception):
    pass


def _get(http: httpx.Client, url: str, params: dict) -> dict:
    try:
        resp = http.get(url, params=params)
    except httpx.HTTPError as exc:
        raise InstagramUnavailable("Instagram сейчас не отвечает") from exc
    if resp.status_code >= 400:
        raise InstagramUnavailable("Нет доступа к Instagram — переподключите аккаунт")
    return resp.json()


def _insights(http: httpx.Client, graph: str, media_id: str, token: str) -> dict | None:
    try:
        body = _get(http, f"{graph}/{media_id}/insights", {"metric": REEL_METRICS, "access_token": token})
    except InstagramUnavailable:
        return None
    out = {}
    for m in body.get("data", []):
        values = m.get("values") or [{}]
        out[m["name"]] = values[0].get("value", m.get("total_value", {}).get("value"))
    return out


def fetch_instagram(http: httpx.Client, graph: str, account_id: str, token: str,
                    limit: int = 25, insights_for: int = 12, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    profile = _get(http, f"{graph}/{account_id}", {
        "fields": "username,followers_count,media_count", "access_token": token})
    media = _get(http, f"{graph}/{account_id}/media", {
        "fields": MEDIA_FIELDS, "limit": limit, "access_token": token}).get("data", [])
    posts, with_insights = [], 0
    for m in media:
        reel = m.get("media_product_type") == "REELS"
        post = {
            "type": "reel" if reel else (m.get("media_type") or "").lower(),
            "caption": clip(m.get("caption") or "", 400),
            "likes": int(m.get("like_count") or 0), "comments": int(m.get("comments_count") or 0),
            "days_ago": max(0, (now - datetime.fromisoformat(
                (m.get("timestamp") or now.isoformat()).replace("+0000", "+00:00"))).days),
        }
        if reel and with_insights < insights_for:
            stats = _insights(http, graph, m["id"], token)
            if stats:
                with_insights += 1
                post.update({k: v for k, v in {
                    "views": stats.get("views"), "reach": stats.get("reach"), "saves": stats.get("saved"),
                    "shares": stats.get("shares"),
                    "avg_watch_seconds": round(stats["ig_reels_avg_watch_time"] / 1000, 1)
                    if stats.get("ig_reels_avg_watch_time") else None,
                }.items() if v is not None})
        posts.append(post)
    # score against the account's own median, like YouTube: views when known, else likes
    key = "views" if with_insights >= 3 else "likes"
    base = max(1, median([p.get(key, 0) for p in posts])) if posts else 1
    for p in posts:
        p["vs_median"] = round(p.get(key, 0) / base, 2)
    return {"username": profile.get("username", ""), "followers": int(profile.get("followers_count") or 0),
            "posts": posts, "insights": with_insights > 0, "scored_by": key}
