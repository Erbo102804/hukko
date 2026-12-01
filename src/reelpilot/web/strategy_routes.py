"""Routes for "Мои идеи": analyse what the creator publishes and suggest what to film next.

Connected accounts are used automatically (YouTube channel with private analytics,
Instagram Reels with insights); an unconnected YouTube channel can be found by name.
"""
from __future__ import annotations

import time
from typing import Callable

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from .channel_analytics import AnalyticsUnavailable, merge as merge_insights
from .db import Database
from .instagram_insights import InstagramUnavailable, fetch_instagram
from .platforms import Platform, PlatformError
from .publisher import Publisher
from .strategy import StrategyError, fetch_channel, parse_channel, reelpilot_material
from .viral import NICHES, ViralError, YouTubeTrends

COOLDOWN = 180


class StrategyRequest(BaseModel):
    channel: str = ""
    niche: str = ""
    region: str = "KZ"
    sources: list[str] = []   # empty = everything connected; or a subset of youtube/instagram/reelpilot


def register(app: FastAPI, *, db: Database, viral: YouTubeTrends | None, strategist,
             platforms: dict[str, Platform], publisher: Publisher, current_user: Callable) -> None:

    def connected(user_id: int, key: str) -> dict | None:
        acc = db.account(user_id, key)
        return acc if acc and acc["external_id"] and key in platforms else None

    @app.get("/api/strategy")
    def strategy_state(user: dict = Depends(current_user)):
        latest = db.latest_strategy(user["id"])
        yt, ig = connected(user["id"], "youtube"), connected(user["id"], "instagram")
        return {"available": strategist is not None, "youtube": viral is not None,
                "connected": yt["name"] if yt else None,
                "instagram": ig["name"] if ig else None,
                "reels": len(reelpilot_material(db.jobs_for(user["id"]))),
                "latest": {k: latest[k] for k in ("channel", "niche", "data", "created_at")} if latest else None}

    @app.get("/api/strategy/channels")
    def find_channels(q: str = "", user: dict = Depends(current_user)):
        """Find a YouTube channel by name, so nobody has to know their exact @handle."""
        q = q.strip()[:60]
        if viral is None or len(q) < 2:
            return []
        try:
            found = viral._get("search", part="snippet", type="channel", q=q, maxResults=6).get("items", [])
            ids = [i["snippet"]["channelId"] for i in found]
            info = {c["id"]: c for c in viral._get("channels", part="snippet,statistics",
                                                   id=",".join(ids)).get("items", [])} if ids else {}
        except ViralError as exc:
            raise HTTPException(503, str(exc)) from exc
        out = []
        for cid in ids:
            c = info.get(cid, {})
            snip = c.get("snippet", {})
            out.append({"id": cid, "title": snip.get("title", ""), "handle": snip.get("customUrl", ""),
                        "thumb": (snip.get("thumbnails", {}).get("default") or {}).get("url", ""),
                        "subscribers": int(c.get("statistics", {}).get("subscriberCount", 0) or 0)})
        return out

    @app.post("/api/strategy")
    def strategy_run(body: StrategyRequest, user: dict = Depends(current_user)):
        if strategist is None:
            raise HTTPException(404, "Анализ контента ещё не настроен на сервере")
        latest = db.latest_strategy(user["id"])
        if latest and time.time() - latest["created_at"] < COOLDOWN:
            raise HTTPException(429, "Анализ можно запускать раз в 3 минуты")
        only = set(body.sources) & {"youtube", "instagram", "reelpilot"}
        use = lambda key: not only or key in only  # noqa: E731
        yt = connected(user["id"], "youtube") if use("youtube") else None
        ig = connected(user["id"], "instagram") if use("instagram") else None
        channel = (yt["external_id"] if yt else body.channel.strip()) if use("youtube") else ""
        if channel:
            if viral is None:
                raise HTTPException(400, "Чтение YouTube-канала ещё не настроено на сервере")
            try:
                parse_channel(channel)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        niche = body.niche if body.niche in NICHES else ""
        reels = reelpilot_material(db.jobs_for(user["id"])) if use("reelpilot") else []
        if not reels and not channel and not ig:
            raise HTTPException(400, "Подключите YouTube или Instagram, найдите свой канал или смонтируйте ролик")
        try:
            channel_data = fetch_channel(viral, channel) if channel else None
        except (StrategyError, ViralError) as exc:
            raise HTTPException(400, str(exc)) from exc
        notes = []
        if channel_data and yt:
            try:
                p = platforms["youtube"]
                merge_insights(channel_data, p.insights(publisher.fresh_tokens(p, yt)))
            except (AnalyticsUnavailable, PlatformError, httpx.HTTPError) as exc:
                notes.append(str(exc) if isinstance(exc, AnalyticsUnavailable)
                             else "Аналитика YouTube сейчас недоступна")
        insta = None
        if ig:
            try:
                p = platforms["instagram"]
                insta = fetch_instagram(p.http, p.graph, ig["external_id"],
                                        publisher.fresh_tokens(p, ig).access_token)
            except (InstagramUnavailable, PlatformError) as exc:
                notes.append(str(exc))
        if not reels and not channel_data and not insta:
            raise HTTPException(400, notes[0] if notes else "Нечего анализировать")
        cached = viral.cache.get((niche, body.region, "")) if (viral and niche) else None
        try:
            data = strategist(reels, channel_data, NICHES[niche][0] if niche else "",
                              (cached or {}).get("items"), instagram=insta)
        except StrategyError as exc:
            raise HTTPException(502, str(exc)) from exc
        if channel_data:
            data["channel"] = {"title": channel_data["title"], "subscribers": channel_data["subscribers"],
                               "videos": len(channel_data["videos"]),
                               "analytics": bool(channel_data.get("analytics"))}
        if insta:
            data["instagram"] = {"username": insta["username"], "followers": insta["followers"],
                                 "posts": len(insta["posts"]), "insights": insta["insights"]}
        data["reels"], data["notes"] = len(reels), notes
        db.save_strategy(user["id"], channel, niche, data)
        return {"channel": channel, "niche": niche, "data": data, "created_at": time.time()}
