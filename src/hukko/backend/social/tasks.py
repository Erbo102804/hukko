"""Celery task: upload a finished reel to one connected account.

TikTok pulls the file from a signed URL and reports progress later, so its task re-schedules
itself every 15 seconds (for up to 2 hours) instead of blocking a worker.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from accounts.models import log_event
from reelpilot.web.auth import _sign
from reelpilot.web.platforms import PlatformError, PostMeta
from reelpilot.web.tiktok import TikTok, TikTokUnavailable
from studio.models import Post, SocialAccount

from .registry import platforms
from .tokens import fresh_tokens

log = logging.getLogger("hukko.publish")
TIKTOK_POLL = 15
TIKTOK_GIVE_UP = timedelta(hours=2)
UNKNOWN = "TikTok не подтвердил результат. Проверьте публикацию в приложении."


class TikTokRejected(PlatformError):
    pass


def _update(post_id: str, **fields) -> None:
    Post.objects.filter(pk=post_id).update(updated_at=timezone.now(), **fields)


def media_query(post_id: str, expires: int) -> str:
    return urlencode({"expires": expires, "sig": _sign(settings.SECRET_KEY, f"tiktok-media.{post_id}.{expires}")})


@shared_task(name="social.publish_post")
def publish_post(post_id: str) -> str:
    post = Post.objects.select_related("job", "user").filter(pk=post_id).first()
    if post is None or post.status not in {"queued", "uploading"}:
        return "skipped"
    _update(post_id, status="uploading", error=None)
    try:
        platform = platforms().get(post.platform)
        if platform is None:
            raise PlatformError("Публикация на эту площадку пока недоступна")
        account = SocialAccount.objects.filter(user=post.user, platform=post.platform).first()
        if account is None:
            raise PlatformError(f"{platform.label}: аккаунт не подключён")
        result = post.job.result or {}
        options = post.options or {}
        meta = PostMeta(title=post.title, description=post.description, privacy=post.privacy,
                        tags=(result.get("hook") or {}).get("hashtags") or [],
                        share_to_feed=bool(options.get("share_to_feed", True)))
        if isinstance(platform, TikTok):
            return tiktok_step(platform, post, account, meta, options, result)
        published = platform.publish(fresh_tokens(platform, account), account.external_id,
                                     Path(post.job.output_path), meta)
    except Exception as exc:  # surface the reason to the user, keep the worker alive
        log.exception("post %s failed", post_id)
        if post.platform == "tiktok" and post.external_id and not isinstance(exc, TikTokRejected):
            _update(post_id, status="unknown", error=UNKNOWN)
            return "unknown"
        _update(post_id, status="failed", error=str(exc)[:500])
        return "failed"
    _update(post_id, status="published", external_id=published.external_id, url=published.url)
    log_event(post.user, "post_published", {"platform": post.platform, "post_id": post_id,
                                            "external_id": published.external_id})
    return "published"


def tiktok_step(platform: TikTok, post: Post, account: SocialAccount, meta: PostMeta,
                options: dict, result: dict) -> str:
    if not options.get("account_id") or options["account_id"] != account.external_id:
        raise PlatformError("Аккаунт TikTok изменился. Проверьте канал и отправьте ролик заново.")
    tokens = fresh_tokens(platform, account)
    publish_id = post.external_id
    if not publish_id:
        if post.status == "uploading":          # an earlier attempt died mid-way: don't post twice
            _update(post.id, status="unknown", error=UNKNOWN)
            return "unknown"
        info = platform.creator(tokens)
        platform.validate_post(info, meta.privacy, options, result.get("output_seconds", 0))
        expires = int(timezone.now().timestamp()) + 3600
        url = f"{platform.public_url}/media/tiktok/{post.id}?{media_query(post.id, expires)}"
        try:
            publish_id = platform.start_post(tokens, meta, options, url)
        except (TikTokUnavailable, KeyError):
            _update(post.id, status="unknown", error=UNKNOWN)
            return "unknown"
        _update(post.id, external_id=publish_id)
    try:
        status = platform.status(tokens, publish_id)
    except PlatformError:
        status = {}
    if status.get("status") == "FAILED":
        raise TikTokRejected(f"TikTok отклонил ролик: {status.get('fail_reason') or 'причина не указана'}")
    if status.get("status") == "PUBLISH_COMPLETE":
        ids = status.get("publicaly_available_post_id") or []
        video_id, username = (str(ids[0]) if ids else ""), options.get("username", "")
        url = None
        if re.fullmatch(r"[0-9]+", video_id) and username:
            url = f"https://www.tiktok.com/@{quote(username, safe='')}/video/{video_id}"
        _update(post.id, status="published", url=url, error=None)
        return "published"
    if timezone.now() - post.created_at >= TIKTOK_GIVE_UP:
        _update(post.id, status="unknown", error=UNKNOWN)
        return "unknown"
    publish_post.apply_async(args=[post.id], countdown=TIKTOK_POLL)
    return "waiting"
