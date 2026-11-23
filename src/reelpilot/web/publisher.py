"""Background uploads of finished reels to connected social accounts."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from .auth import _sign
from .tiktok import TikTok, TikTokUnavailable
from .db import Database
from .jobs import QueueWorker
from .platforms import Platform, PlatformError, PostMeta, Tokens
from .tokens import TokenBox

log = logging.getLogger("reelpilot.publisher")


class TikTokRejected(PlatformError):
    pass


class Publisher(QueueWorker):
    name = "publisher"

    def __init__(self, db: Database, box: TokenBox, platforms: dict[str, Platform], secret_key: str = "") -> None:
        super().__init__()
        self.db = db
        self.box = box
        self.platforms = platforms
        self.secret_key = secret_key

    def pending(self) -> list[str]:
        return [p["id"] for p in self.db.posts_with_status("queued", "uploading")]

    def fresh_tokens(self, platform: Platform, account: dict) -> Tokens:
        tokens = Tokens(self.box.open(account["access_token"]), self.box.open(account["refresh_token"]),
                        account["expires_at"] or 0.0)
        now = time.time()
        if tokens.expires_at > now + platform.refresh_margin:
            return tokens
        try:
            new = platform.refresh(tokens)
        except PlatformError:
            if tokens.expires_at > now + 60:
                return tokens  # refresh failed but the current token still works
            raise
        self.db.save_account(account["user_id"], platform.key, account["name"],
                             self.box.seal(new.access_token), self.box.seal(new.refresh_token),
                             new.expires_at, account["external_id"])
        return new

    def process(self, post_id: str) -> None:
        post = self.db.post(post_id)
        if post is None or post["status"] not in {"queued", "uploading"}:
            return
        self.db.update_post(post_id, status="uploading", error=None)
        try:
            platform = self.platforms.get(post["platform"])
            if platform is None:
                raise PlatformError("Публикация на эту площадку пока недоступна")
            account = self.db.account(post["user_id"], post["platform"])
            if account is None:
                raise PlatformError(f"{platform.label}: аккаунт не подключён")
            job = self.db.job(post["job_id"])
            result = json.loads(job["result"] or "{}")
            options = json.loads(post["options"] or "{}")
            meta = PostMeta(
                title=post["title"], description=post["description"], privacy=post["privacy"],
                tags=(result.get("hook") or {}).get("hashtags") or [],
                share_to_feed=bool(options.get("share_to_feed", True)),
            )
            if isinstance(platform, TikTok):
                self.process_tiktok(platform, post, account, meta, options, result)
                return
            published = platform.publish(self.fresh_tokens(platform, account), account["external_id"],
                                         Path(job["output_path"]), meta)
        except Exception as exc:  # surface the reason to the user, keep the worker alive
            log.exception("post %s failed", post_id)
            if post["platform"] == "tiktok" and post["external_id"] and not isinstance(exc, TikTokRejected):
                self.mark_tiktok_unknown(post_id)
            else:
                self.db.update_post(post_id, status="failed", error=str(exc)[:500])
            return
        self.db.update_post(post_id, status="published", external_id=published.external_id,
                            url=published.url)
        self.db.log_event(post["user_id"], "post_published", {
            "platform": post["platform"], "post_id": post_id, "external_id": published.external_id})

    def process_tiktok(self, platform, post, account, meta, options, result):
        post_id = post["id"]
        if not options.get("account_id") or options["account_id"] != account["external_id"]:
            raise PlatformError("Аккаунт TikTok изменился. Проверьте канал и отправьте ролик заново.")
        tokens = self.fresh_tokens(platform, account)
        publish_id = post["external_id"]
        if not publish_id:
            if post["status"] == "uploading":
                self.mark_tiktok_unknown(post_id)
                return
            info = platform.creator(tokens)
            platform.validate_post(info, meta.privacy, options, result.get("output_seconds", 0))
            expires = int(time.time()) + 3600
            query = urlencode({"expires": expires, "sig": _sign(
                self.secret_key, f"tiktok-media.{post_id}.{expires}",
            )})
            try:
                publish_id = platform.start_post(
                    tokens, meta, options, f"{platform.public_url}/media/tiktok/{post_id}?{query}",
                )
            except (TikTokUnavailable, KeyError):
                self.mark_tiktok_unknown(post_id)
                return
            self.db.update_post(post_id, external_id=publish_id)

        try:
            status = platform.status(tokens, publish_id)
        except PlatformError:
            status = {}
        if status.get("status") == "FAILED":
            reason = status.get("fail_reason") or "причина не указана"
            raise TikTokRejected(f"TikTok отклонил ролик: {reason}")
        if status.get("status") == "PUBLISH_COMPLETE":
            ids = status.get("publicaly_available_post_id") or []
            video_id = str(ids[0]) if ids else ""
            username = options.get("username", "")
            url = None
            if re.fullmatch(r"[0-9]+", video_id) and username:
                url = f"https://www.tiktok.com/@{quote(username, safe='')}/video/{video_id}"
            self.db.update_post(post_id, status="published", url=url, error=None)
            return

        if time.time() - post["created_at"] >= 7200:
            self.mark_tiktok_unknown(post_id)
            return
        timer = threading.Timer(15, self.submit, args=(post_id,))
        timer.daemon = True
        timer.start()

    def mark_tiktok_unknown(self, post_id):
        self.db.update_post(post_id, status="unknown",
                            error="TikTok не подтвердил результат. Проверьте публикацию в приложении.")
