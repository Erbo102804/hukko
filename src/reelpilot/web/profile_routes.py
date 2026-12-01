"""Routes for "Профиль": score the connected Instagram / YouTube profile and suggest fixes."""
from __future__ import annotations

import time
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from .db import Database
from .platforms import Platform, PlatformError
from .profile_audit import AuditError
from .profile_data import ProfileUnavailable, instagram_profile, youtube_profile
from .publisher import Publisher
from .strategy import CHANNEL_ID_RE
from .viral import ViralError, YouTubeTrends

COOLDOWN = 120


class AuditRequest(BaseModel):
    platform: str
    channel: str = ""   # YouTube channel id picked in search, when YouTube is not connected


class ApplyRequest(BaseModel):
    platform: str
    bio: int | None = None      # index of the description option to put on the channel
    keywords: bool = False      # also replace the channel keywords


def register(app: FastAPI, *, db: Database, viral: YouTubeTrends | None, auditor,
             platforms: dict[str, Platform], publisher: Publisher, current_user: Callable) -> None:

    def connected(user_id: int, key: str) -> dict | None:
        acc = db.account(user_id, key)
        return acc if acc and acc["external_id"] and key in platforms else None

    @app.get("/api/profile")
    def profile_state(user: dict = Depends(current_user)):
        yt, ig = connected(user["id"], "youtube"), connected(user["id"], "instagram")
        latest = {p: db.latest_audit(user["id"], p) for p in ("instagram", "youtube")}
        return {"available": auditor is not None, "youtube_search": viral is not None,
                "instagram": ig["name"] if ig else None, "youtube": yt["name"] if yt else None,
                "latest": {p: {"data": a["data"], "created_at": a["created_at"]} for p, a in latest.items() if a}}

    @app.post("/api/profile")
    def profile_run(body: AuditRequest, user: dict = Depends(current_user)):
        if auditor is None:
            raise HTTPException(404, "Разбор профиля ещё не настроен на сервере")
        if body.platform not in ("instagram", "youtube"):
            raise HTTPException(400, "Выберите Instagram или YouTube")
        last = db.latest_audit(user["id"], body.platform)
        if last and time.time() - last["created_at"] < COOLDOWN:
            raise HTTPException(429, "Разбор можно запускать раз в 2 минуты")
        try:
            if body.platform == "instagram":
                ig = connected(user["id"], "instagram")
                if not ig:
                    raise HTTPException(400, "Сначала подключите Instagram во вкладке «Соцсети»")
                p = platforms["instagram"]
                profile = instagram_profile(p.http, p.graph, ig["external_id"],
                                            publisher.fresh_tokens(p, ig).access_token)
            else:
                yt = connected(user["id"], "youtube")
                channel = yt["external_id"] if yt else body.channel.strip()
                if not CHANNEL_ID_RE.match(channel or ""):
                    raise HTTPException(400, "Подключите YouTube или найдите свой канал по названию")
                if viral is None:
                    raise HTTPException(400, "Чтение YouTube ещё не настроено на сервере")
                profile = youtube_profile(viral, channel)
        except (ProfileUnavailable, ViralError, PlatformError) as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            data = auditor(profile)
        except AuditError as exc:
            raise HTTPException(502, str(exc)) from exc
        data["account"] = profile["fields"].get("username") or profile["fields"].get("name", "")
        if body.platform == "youtube":
            data["channel_id"] = channel
        data["current"] = {k: profile["fields"].get(k, "") for k in ("name", "bio", "link", "description")
                           if profile["fields"].get(k)}
        db.save_audit(user["id"], body.platform, data)
        return {"data": data, "created_at": time.time()}

    @app.post("/api/profile/apply")
    def profile_apply(body: ApplyRequest, user: dict = Depends(current_user)):
        """Put a suggested description / keywords on the connected channel itself.

        Only YouTube allows this through its API; Instagram and TikTok have no endpoint
        for editing a profile, so the cabinet copies the text and opens the app instead.
        """
        if body.platform != "youtube":
            raise HTTPException(400, "Эта соцсеть не разрешает сервисам менять профиль — скопируйте текст")
        yt = connected(user["id"], "youtube")
        if not yt:
            raise HTTPException(400, "Подключите YouTube во вкладке «Соцсети», чтобы применять изменения")
        last = db.latest_audit(user["id"], "youtube")
        if not last or last["data"].get("channel_id") != yt["external_id"]:
            raise HTTPException(400, "Сначала разберите подключённый канал")
        data = last["data"]
        bios = data.get("bios") or []
        if body.bio is not None and not 0 <= body.bio < len(bios):
            raise HTTPException(400, "Нет такого варианта описания")
        if body.bio is None and not body.keywords:
            raise HTTPException(400, "Нечего применять")
        p = platforms["youtube"]
        try:
            p.update_channel(publisher.fresh_tokens(p, yt), yt["external_id"],
                             description=bios[body.bio] if body.bio is not None else None,
                             keywords=data.get("keywords") if body.keywords else None)
        except PlatformError as exc:
            raise HTTPException(400, str(exc)) from exc
        db.log_event(user["id"], "profile_applied", {"platform": "youtube", "bio": body.bio,
                                                     "keywords": body.keywords})
        return {"ok": True}
