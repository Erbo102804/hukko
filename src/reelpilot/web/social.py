"""Routes: connect social accounts (OAuth) and publish finished reels."""
from __future__ import annotations

import json
import time
from pathlib import Path
import uuid
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from . import auth
from .db import Database
from .platforms import Platform, PlatformError, PostMeta, Tokens
from .publisher import Publisher
from .tiktok import INTERACTIONS, TikTok
from .tokens import TokenBox

ALL_PLATFORMS = ("youtube", "instagram", "tiktok")


class PublishRequest(BaseModel):
    platform: str
    title: str = ""
    description: str = ""
    privacy: str = "public"
    share_to_feed: bool = True
    tiktok_consent: bool = False
    comment: bool = False
    duet: bool = False
    stitch: bool = False
    brand_content_toggle: bool = False
    brand_organic_toggle: bool = False


def post_view(post: dict) -> dict:
    return {k: post[k] for k in ("id", "platform", "status", "title", "privacy", "url", "error")}


def register(app: FastAPI, *, secret_key: str, db: Database, box: TokenBox,
             publisher: Publisher, platforms: dict[str, Platform],
             current_user: Callable, own_job: Callable) -> None:

    def platform_or_404(key: str) -> Platform:
        if key not in platforms:
            raise HTTPException(404, "Эта площадка ещё не настроена на сервере")
        return platforms[key]

    @app.get("/api/accounts")
    def accounts(user: dict = Depends(current_user)):
        connected = {a["platform"]: a["name"] for a in db.accounts_for(user["id"])}
        return {key: {"available": key in platforms, "connected": key in connected,
                      "name": connected.get(key)} for key in ALL_PLATFORMS}

    @app.get("/oauth/{key}/start", include_in_schema=False)
    def oauth_start(key: str, user: dict = Depends(current_user)):
        platform = platform_or_404(key)
        state = auth.make_state(secret_key, user["id"])
        return RedirectResponse(platform.auth_url(state), 303)

    @app.get("/oauth/{key}/callback", include_in_schema=False)
    def oauth_callback(key: str, code: str = "", state: str = "", error: str = "",
                       user: dict = Depends(current_user)):
        platform = platform_or_404(key)
        if auth.read_state(secret_key, state) != user["id"]:
            raise HTTPException(400, "Ссылка подключения устарела, попробуйте ещё раз")
        if error or not code:
            return RedirectResponse(f"/app?{key}=denied", 303)
        try:
            acc = platform.connect(code)
        except (PlatformError, KeyError) as exc:
            db.log_event(user["id"], "account_connect_failed", {"platform": key, "error": str(exc)})
            return RedirectResponse(f"/app?{key}=error", 303)
        t = acc.tokens
        db.save_account(user["id"], key, acc.name, box.seal(t.access_token),
                        box.seal(t.refresh_token), t.expires_at, acc.external_id)
        db.log_event(user["id"], "account_connected", {"platform": key, "name": acc.name})
        return RedirectResponse(f"/app?{key}=connected", 303)

    @app.delete("/api/accounts/{key}")
    def disconnect(key: str, user: dict = Depends(current_user)):
        acc = db.account(user["id"], key)
        if acc and key in platforms:
            platforms[key].revoke(Tokens(box.open(acc["access_token"]),
                                         box.open(acc["refresh_token"]), acc["expires_at"] or 0))
        db.delete_account(user["id"], key)
        db.log_event(user["id"], "account_disconnected", {"platform": key})
        return {"ok": True}

    @app.get("/api/accounts/tiktok/creator")
    def tiktok_creator(user: dict = Depends(current_user)):
        platform = platform_or_404("tiktok")
        account = db.account(user["id"], "tiktok")
        if not account:
            raise HTTPException(409, "Подключите TikTok")
        try:
            return platform.creator(publisher.fresh_tokens(platform, account))
        except PlatformError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/media/tiktok/{post_id}", include_in_schema=False)
    def tiktok_video(post_id: str, expires: int, sig: str):
        if expires < time.time() or not auth.hmac.compare_digest(
            sig, auth._sign(secret_key, f"tiktok-media.{post_id}.{expires}")
        ):
            raise HTTPException(404)
        post = db.post(post_id)
        if not post or post["platform"] != "tiktok" or post["status"] not in {"uploading", "unknown"}:
            raise HTTPException(404)
        job = db.job(post["job_id"])
        return FileResponse(Path(job["output_path"]), media_type="video/mp4",
                            headers={"Cache-Control": "private, no-store"})

    @app.post("/api/videos/{job_id}/publish", status_code=202)
    def publish(job_id: str, body: PublishRequest, user: dict = Depends(current_user)):
        job = own_job(job_id, user)
        if job["status"] != "done":
            raise HTTPException(409, "Ролик ещё не готов")
        platform = platforms.get(body.platform)
        if platform is None:
            raise HTTPException(400, "Публикация на эту площадку пока недоступна")
        account = db.account(user["id"], platform.key)
        if account is None:
            raise HTTPException(409, f"Сначала подключите {platform.label}")
        meta = PostMeta(title=body.title.strip(), description=body.description.strip(),
                        privacy=body.privacy, share_to_feed=body.share_to_feed)
        options = {"share_to_feed": meta.share_to_feed}
        try:
            platform.validate(meta)
            if isinstance(platform, TikTok):
                if not body.tiktok_consent:
                    raise ValueError("Подтвердите отправку видео и условия TikTok")
                options.update({k: getattr(body, k) for k in (
                    *INTERACTIONS, "brand_content_toggle", "brand_organic_toggle",
                )})
                options["account_id"] = account["external_id"]
                info = platform.creator(publisher.fresh_tokens(platform, account))
                options["username"] = info["username"]
                seconds = json.loads(job["result"] or "{}").get("output_seconds", 0)
                platform.validate_post(info, meta.privacy, options, seconds)
        except (ValueError, PlatformError) as exc:
            raise HTTPException(400, str(exc))
        post_id = uuid.uuid4().hex
        created = db.create_post({"id": post_id, "job_id": job["id"], "user_id": user["id"],
                        "platform": platform.key, "title": meta.title, "description": meta.description,
                        "privacy": meta.privacy,
                        "options": json.dumps(options)})
        if not created:
            raise HTTPException(409, f"Этот ролик уже отправлен в {platform.label}")
        publisher.submit(post_id)
        return post_view(db.post(post_id))
