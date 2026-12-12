"""Connect social accounts (OAuth) and publish finished reels.

With JWT the browser can't carry the token through an OAuth redirect, so the frontend asks
POST /api/accounts/<key>/connect for the platform URL; the callback knows the user from the
signed, expiring `state` (same scheme as the FastAPI site).
"""
from __future__ import annotations

import hmac
import time
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, HttpResponseRedirect
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, log_event
from accounts.twofactor import box
from reelpilot.web import auth as signing
from reelpilot.web.platforms import PlatformError, PostMeta
from reelpilot.web.tiktok import INTERACTIONS, TikTok
from studio.models import Post, SocialAccount
from studio.serializers import PostSerializer
from studio.views import Conflict, own_job

from .registry import platforms
from .tasks import publish_post
from .tokens import fresh_tokens, tokens_of

ALL_PLATFORMS = ("youtube", "instagram", "tiktok")
ACTIVE = ("queued", "uploading", "published", "unknown")


def platform_or_404(key: str):
    p = platforms().get(key)
    if p is None:
        raise Http404("Эта площадка ещё не настроена на сервере")
    return p


class AccountsView(APIView):
    def get(self, request):
        connected = dict(SocialAccount.objects.filter(user=request.user).values_list("platform", "name"))
        available = platforms()
        return Response({k: {"available": k in available, "connected": k in connected, "name": connected.get(k)}
                         for k in ALL_PLATFORMS})


class ConnectView(APIView):
    def post(self, request, key: str):
        platform = platform_or_404(key)
        return Response({"url": platform.auth_url(signing.make_state(settings.SECRET_KEY, request.user.pk))})


class OAuthCallbackView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, key: str):
        platform = platform_or_404(key)
        back = f"{settings.FRONTEND_URL.rstrip('/')}/settings?{key}="
        uid = signing.read_state(settings.SECRET_KEY, request.query_params.get("state", ""))
        user = User.objects.filter(pk=uid).first() if uid else None
        if user is None:
            return HttpResponseRedirect(back + "expired")
        code = request.query_params.get("code", "")
        if request.query_params.get("error") or not code:
            return HttpResponseRedirect(back + "denied")
        try:
            acc = platform.connect(code)
        except (PlatformError, KeyError) as exc:
            log_event(user, "account_connect_failed", {"platform": key, "error": str(exc)[:300]})
            return HttpResponseRedirect(back + "error")
        b, t = box(), acc.tokens
        existing = SocialAccount.objects.filter(user=user, platform=key).first()
        SocialAccount.objects.update_or_create(user=user, platform=key, defaults={
            "name": acc.name, "access_token": b.seal(t.access_token),
            "refresh_token": b.seal(t.refresh_token) or (existing.refresh_token if existing else None),
            "expires_at": t.expires_at,
            "external_id": acc.external_id or (existing.external_id if existing else None),
        })
        log_event(user, "account_connected", {"platform": key, "name": acc.name})
        return HttpResponseRedirect(back + "connected")


class DisconnectView(APIView):
    def delete(self, request, key: str):
        acc = SocialAccount.objects.filter(user=request.user, platform=key).first()
        if acc and key in platforms():
            try:
                platforms()[key].revoke(tokens_of(acc))
            except Exception:  # never block disconnecting on a third-party API
                pass
        SocialAccount.objects.filter(user=request.user, platform=key).delete()
        log_event(request.user, "account_disconnected", {"platform": key})
        return Response({"ok": True})


class TikTokCreatorView(APIView):
    def get(self, request):
        platform = platform_or_404("tiktok")
        acc = SocialAccount.objects.filter(user=request.user, platform="tiktok").first()
        if acc is None:
            raise Conflict("Подключите TikTok")
        try:
            return Response(platform.creator(fresh_tokens(platform, acc)))
        except PlatformError as exc:
            raise ValidationError({"detail": str(exc)}) from exc


class TikTokMediaView(APIView):
    """TikTok downloads the reel from here; the link is signed and lives one hour."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, post_id: str):
        try:
            expires = int(request.query_params.get("expires", "0"))
        except ValueError:
            raise Http404 from None
        expected = signing._sign(settings.SECRET_KEY, f"tiktok-media.{post_id}.{expires}")
        if expires < time.time() or not hmac.compare_digest(request.query_params.get("sig", ""), expected):
            raise Http404
        post = Post.objects.select_related("job").filter(pk=post_id, platform="tiktok",
                                                         status__in=["uploading", "unknown"]).first()
        if post is None or not Path(post.job.output_path).is_file():
            raise Http404
        resp = FileResponse(Path(post.job.output_path).open("rb"), content_type="video/mp4")
        resp["Cache-Control"] = "private, no-store"
        return resp


class PublishSerializer(serializers.Serializer):
    platform = serializers.ChoiceField(choices=ALL_PLATFORMS)
    title = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)
    description = serializers.CharField(required=False, allow_blank=True, default="", max_length=5000)
    privacy = serializers.CharField(required=False, default="public", max_length=40)
    share_to_feed = serializers.BooleanField(required=False, default=True)
    tiktok_consent = serializers.BooleanField(required=False, default=False)
    comment = serializers.BooleanField(required=False, default=False)
    duet = serializers.BooleanField(required=False, default=False)
    stitch = serializers.BooleanField(required=False, default=False)
    brand_content_toggle = serializers.BooleanField(required=False, default=False)
    brand_organic_toggle = serializers.BooleanField(required=False, default=False)


class PublishView(APIView):
    def post(self, request, job_id: str):
        job = own_job(request, job_id)
        if job.status != "done":
            raise Conflict("Ролик ещё не готов")
        form = PublishSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        body = form.validated_data
        platform = platforms().get(body["platform"])
        if platform is None:
            raise ValidationError({"detail": "Публикация на эту площадку пока недоступна"})
        account = SocialAccount.objects.filter(user=request.user, platform=platform.key).first()
        if account is None:
            raise Conflict(f"Сначала подключите {platform.label}")
        meta = PostMeta(title=body["title"].strip(), description=body["description"].strip(),
                        privacy=body["privacy"], share_to_feed=body["share_to_feed"])
        options = {"share_to_feed": meta.share_to_feed}
        try:
            platform.validate(meta)
            if isinstance(platform, TikTok):
                if not body["tiktok_consent"]:
                    raise ValueError("Подтвердите отправку видео и условия TikTok")
                options.update({k: body[k] for k in (*INTERACTIONS, "brand_content_toggle", "brand_organic_toggle")})
                options["account_id"] = account.external_id
                info = platform.creator(fresh_tokens(platform, account))
                options["username"] = info["username"]
                platform.validate_post(info, meta.privacy, options, (job.result or {}).get("output_seconds", 0))
        except (ValueError, PlatformError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        try:
            with transaction.atomic():
                busy = Post.objects.select_for_update().filter(job=job, platform=platform.key, status__in=ACTIVE)
                if busy.exists():
                    raise Conflict(f"Этот ролик уже отправлен в {platform.label}")
                post = Post.objects.create(job=job, user=request.user, platform=platform.key, title=meta.title,
                                           description=meta.description, privacy=meta.privacy, options=options)
        except IntegrityError:
            raise Conflict(f"Этот ролик уже отправлен в {platform.label}") from None
        transaction.on_commit(lambda: publish_post.delay(post.id))
        return Response(PostSerializer(post).data, status=status.HTTP_202_ACCEPTED)
