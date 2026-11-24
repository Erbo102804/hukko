"""Find short videos that are taking off right now in a niche (YouTube Data API v3).

A video counts as "taking off" when it beats its own channel by a wide margin:
views ÷ the channel's average views per video. Small channels with a big hit rank
above big channels with an ordinary video — that is what a creator can copy.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

API = "https://www.googleapis.com/youtube/v3"
TTL = 6 * 3600            # cache per (niche, region): YouTube quota is 10 000 units/day, a search costs 100
WINDOW_HOURS = 72
MAX_SECONDS = 180          # YouTube Shorts are up to 3 minutes

REGIONS = {"KZ": "ru", "KG": "ru", "UZ": "ru", "RU": "ru", "US": "en", "GB": "en"}
NICHES = {
    "business": ("Бизнес", "бизнес|предприниматель|продажи", "business|entrepreneur|sales"),
    "money": ("Деньги и финансы", "деньги|инвестиции|заработок", "money|investing|side hustle"),
    "fitness": ("Фитнес и здоровье", "тренировка|похудение|фитнес", "workout|fitness|weight loss"),
    "beauty": ("Красота", "макияж|уход за кожей|красота", "makeup|skincare|beauty"),
    "food": ("Еда", "рецепт|готовим|еда", "recipe|cooking|food"),
    "education": ("Обучение", "лайфхак|как сделать|советы", "how to|tips|life hack"),
    "tech": ("Технологии и ИИ", "нейросеть|ИИ|технологии", "AI|tech|gadgets"),
    "motivation": ("Мотивация", "мотивация|саморазвитие|дисциплина", "motivation|self improvement|discipline"),
    "humor": ("Юмор", "смешно|юмор|скетч", "funny|comedy|skit"),
    "travel": ("Путешествия", "путешествие|туризм|отдых", "travel|vacation|trip"),
}
CUSTOM_RE = re.compile(r"^[\w\s\-'.,!?+#]{2,60}$")


class ViralError(Exception):
    pass


@dataclass
class Clip:
    id: str
    title: str
    channel: str
    url: str
    thumbnail: str
    description: str
    views: int
    likes: int
    comments: int
    seconds: int
    hours: float                 # since publishing
    channel_avg: int             # channel's average views per video
    ratio: float                 # views ÷ channel_avg
    analysis: dict | None = field(default=None)

    def to_json(self) -> dict:
        return asdict(self)


def iso_seconds(duration: str) -> int:
    """'PT1M5S' -> 65."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def query_for(niche: str, region: str, custom: str = "") -> str:
    if custom:
        custom = custom.strip()
        if not CUSTOM_RE.match(custom):
            raise ValueError("Тема: 2–60 символов, буквы и цифры")
        return f"{custom} #shorts"
    if niche not in NICHES:
        raise ValueError("Неизвестная ниша")
    words = NICHES[niche][1 if REGIONS[region] == "ru" else 2]
    return f"{words} #shorts"


def score(items: list[dict], channels: dict[str, dict], now: datetime) -> list[Clip]:
    clips = []
    for v in items:
        stats, snip = v.get("statistics", {}), v.get("snippet", {})
        seconds = iso_seconds(v.get("contentDetails", {}).get("duration", ""))
        if not 0 < seconds <= MAX_SECONDS:
            continue
        views = int(stats.get("viewCount", 0))
        ch = channels.get(snip.get("channelId", ""), {})
        videos = max(1, int(ch.get("videoCount", 0) or 1))
        avg = max(1000, int(ch.get("viewCount", 0) or 0) // videos)  # floor: tiny channels don't explode the ratio
        published = datetime.fromisoformat(snip.get("publishedAt", now.isoformat()).replace("Z", "+00:00"))
        thumbs = snip.get("thumbnails", {})
        thumb = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
        clips.append(Clip(
            id=v["id"], title=snip.get("title", ""), channel=snip.get("channelTitle", ""),
            url=f"https://www.youtube.com/shorts/{v['id']}", thumbnail=thumb,
            description=(snip.get("description") or "")[:400],
            views=views, likes=int(stats.get("likeCount", 0)), comments=int(stats.get("commentCount", 0)),
            seconds=seconds, hours=round(max(0.5, (now - published).total_seconds() / 3600), 1),
            channel_avg=avg, ratio=round(views / avg, 1),
        ))
    return sorted(clips, key=lambda c: (c.ratio, c.views), reverse=True)


class YouTubeTrends:
    def __init__(self, api_key: str, http: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.http = http or httpx.Client(timeout=15)
        self.cache: dict[tuple, dict] = {}
        self.lock = threading.Lock()

    def _get(self, endpoint: str, **params) -> dict:
        try:
            resp = self.http.get(f"{API}/{endpoint}", params={**params, "key": self.api_key})
        except httpx.HTTPError as exc:
            raise ViralError("YouTube сейчас недоступен, попробуйте позже") from exc
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            reason = ((body.get("error") or {}).get("errors") or [{}])[0].get("reason", "")
            if reason in ("quotaExceeded", "dailyLimitExceeded"):
                raise ViralError("Дневной лимит запросов к YouTube исчерпан, данные обновятся завтра")
            raise ViralError(f"YouTube: {(body.get('error') or {}).get('message') or resp.status_code}")
        return body

    def fetch(self, niche: str, region: str, custom: str = "", now: datetime | None = None) -> list[Clip]:
        now = now or datetime.now(timezone.utc)
        found = self._get(
            "search", part="id", type="video", videoDuration="short", order="viewCount", maxResults=30,
            q=query_for(niche, region, custom), regionCode=region, relevanceLanguage=REGIONS[region],
            publishedAfter=(now - timedelta(hours=WINDOW_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        ids = [it["id"]["videoId"] for it in found.get("items", []) if it.get("id", {}).get("videoId")]
        if not ids:
            return []
        videos = self._get("videos", part="snippet,statistics,contentDetails", id=",".join(ids)).get("items", [])
        channel_ids = sorted({v["snippet"]["channelId"] for v in videos if "snippet" in v})
        channels = {c["id"]: c.get("statistics", {}) for c in
                    self._get("channels", part="statistics", id=",".join(channel_ids)).get("items", [])}
        return score(videos, channels, now)

    def get(self, niche: str, region: str, custom: str = "", analyze=None, top: int = 6) -> dict:
        if region not in REGIONS:
            raise ValueError("Неизвестная страна")
        key = (niche, region, custom.strip().lower())
        with self.lock:
            saved = self.cache.get(key)
            if saved and time.time() - saved["updated"] < TTL:
                return saved
            try:
                clips = self.fetch(niche, region, custom)[:top]
            except ViralError:
                if saved:
                    return {**saved, "stale": True}
                raise
            warning = None
            if analyze and clips:
                try:
                    analyze(clips, REGIONS[region])
                except Exception as exc:  # the list is useful even without the AI breakdown
                    warning = f"Разбор ИИ недоступен: {exc}"
            data = {"updated": time.time(), "stale": False, "items": [c.to_json() for c in clips],
                    "ai": bool(analyze), "warning": warning}
            self.cache[key] = data
            return data
