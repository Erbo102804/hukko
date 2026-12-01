"""Private analytics of the creator's own connected YouTube channel (YouTube Analytics API v2).

Public numbers (views, titles) say what got reach; these say why: how much of each video
people watched, which videos brought subscribers, who the audience is, where views come from.
Needs the yt-analytics.readonly scope granted when the channel was connected.
"""
from __future__ import annotations

from datetime import date, timedelta

import httpx

REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
VIDEO_METRICS = "views,averageViewDuration,averageViewPercentage,subscribersGained,likes,shares,comments"
TRAFFIC = {
    "SHORTS": "лента Shorts", "YT_SEARCH": "поиск YouTube", "SUBSCRIBER": "подписчики",
    "RELATED_VIDEO": "рекомендации рядом с видео", "BROWSE": "главная и рекомендации",
    "EXT_URL": "внешние сайты", "YT_CHANNEL": "страница канала", "NOTIFICATION": "уведомления",
    "PLAYLIST": "плейлисты", "HASHTAGS": "хэштеги", "SOUND_PAGE": "страница звука",
}


class AnalyticsUnavailable(Exception):
    """The token lacks the analytics scope or the API is off: reconnecting the channel fixes it."""


def _rows(resp: httpx.Response) -> list[dict]:
    if resp.status_code in (401, 403):
        raise AnalyticsUnavailable("Нет доступа к аналитике канала — переподключите YouTube")
    if resp.status_code >= 400:
        raise AnalyticsUnavailable(f"YouTube Analytics ответил {resp.status_code}")
    body = resp.json()
    names = [h["name"] for h in body.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in body.get("rows") or []]


def fetch_insights(http: httpx.Client, access_token: str, days: int = 365,
                   today: date | None = None) -> dict:
    """Per-video retention and growth plus who watches and where views come from."""
    end = today or date.today()
    base = {"ids": "channel==MINE", "startDate": (end - timedelta(days=days)).isoformat(),
            "endDate": end.isoformat()}
    headers = {"Authorization": f"Bearer {access_token}"}

    def report(**params) -> list[dict]:
        return _rows(http.get(REPORTS_URL, params={**base, **params}, headers=headers))

    videos = report(dimensions="video", metrics=VIDEO_METRICS, sort="-views", maxResults=50)
    by_video = {r["video"]: {
        "avg_view_percent": round(float(r.get("averageViewPercentage") or 0), 1),
        "avg_view_seconds": int(r.get("averageViewDuration") or 0),
        "subs_gained": int(r.get("subscribersGained") or 0),
        "shares": int(r.get("shares") or 0),
    } for r in videos}
    out = {"videos": by_video, "period_days": days}
    # Audience and traffic are a bonus: a small channel may have no rows, never fail on them.
    try:
        demo = report(dimensions="ageGroup,gender", metrics="viewerPercentage", sort="-viewerPercentage")
        out["audience"] = [f"{r['ageGroup'].replace('age', '')} {'М' if r['gender'] == 'male' else 'Ж' if r['gender'] == 'female' else '?'}: "
                           f"{float(r['viewerPercentage']):.0f}%" for r in demo[:6]]
        sources = report(dimensions="insightTrafficSourceType", metrics="views", sort="-views")
        total = sum(int(r["views"]) for r in sources) or 1
        out["traffic"] = [f"{TRAFFIC.get(r['insightTrafficSourceType'], r['insightTrafficSourceType'].lower())}: "
                          f"{int(r['views']) * 100 // total}%" for r in sources[:5]]
        countries = report(dimensions="country", metrics="views", sort="-views", maxResults=5)
        out["countries"] = [r["country"] for r in countries]
    except (AnalyticsUnavailable, KeyError, ValueError):
        pass
    return out


def merge(channel: dict, insights: dict) -> dict:
    """Attach private numbers to the public list of uploads (matched by video id)."""
    for video in channel["videos"]:
        stats = insights["videos"].get(video.video_id)
        if stats:
            video.avg_view_percent = stats["avg_view_percent"]
            video.avg_view_seconds = stats["avg_view_seconds"]
            video.subs_gained = stats["subs_gained"]
            video.shares = stats["shares"]
    channel["insights"] = {k: insights[k] for k in ("audience", "traffic", "countries") if insights.get(k)}
    channel["analytics"] = True
    return channel
