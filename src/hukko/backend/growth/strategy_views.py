"""«Мои идеи» (what to film next, from the creator's channels and reels) and «Профиль» (score + fixes)."""
from __future__ import annotations

from datetime import timedelta

import httpx
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import log_event
from reelpilot.web.channel_analytics import AnalyticsUnavailable, merge as merge_insights
from reelpilot.web.instagram_insights import InstagramUnavailable, fetch_instagram
from reelpilot.web.platforms import PlatformError
from reelpilot.web.profile_audit import AuditError
from reelpilot.web.profile_data import ProfileUnavailable, instagram_profile, youtube_profile
from reelpilot.web.strategy import CHANNEL_ID_RE, StrategyError, fetch_channel, parse_channel, reelpilot_material
from reelpilot.web.viral import NICHES, ViralError
from social.registry import platforms
from social.tokens import fresh_tokens
from studio.models import Audit, Strategy

from .common import Unavailable, Upstream, connected, cooldown, finished_jobs, not_configured
from .tools import tools

STRATEGY_COOLDOWN = timedelta(minutes=3)
AUDIT_COOLDOWN = timedelta(minutes=2)


def bad(message: str):
    raise ValidationError({"detail": message})


class StrategyRequest(serializers.Serializer):
    channel = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)
    niche = serializers.CharField(required=False, allow_blank=True, default="", max_length=40)
    region = serializers.CharField(required=False, default="KZ", max_length=4)
    sources = serializers.ListField(child=serializers.CharField(max_length=20), required=False, default=list)


class StrategyView(APIView):
    def get(self, request):
        t, u = tools(), request.user
        latest = Strategy.objects.filter(user=u).order_by("-id").first()
        yt, ig = connected(u, "youtube"), connected(u, "instagram")
        return Response({
            "available": t.strategist is not None, "youtube": t.viral is not None,
            "connected": yt.name if yt else None, "instagram": ig.name if ig else None,
            "reels": len(reelpilot_material(finished_jobs(u))),
            "latest": {"channel": latest.channel, "niche": latest.niche, "data": latest.data,
                       "created_at": latest.created_at} if latest else None})

    def post(self, request):
        t, u = tools(), request.user
        if t.strategist is None:
            not_configured("Анализ контента ещё не настроен на сервере")
        latest = Strategy.objects.filter(user=u).order_by("-id").first()
        if latest and timezone.now() - latest.created_at < STRATEGY_COOLDOWN:
            cooldown("Анализ можно запускать раз в 3 минуты")
        form = StrategyRequest(data=request.data)
        form.is_valid(raise_exception=True)
        body = form.validated_data
        only = set(body["sources"]) & {"youtube", "instagram", "reelpilot"}
        use = lambda key: not only or key in only  # noqa: E731
        yt = connected(u, "youtube") if use("youtube") else None
        ig = connected(u, "instagram") if use("instagram") else None
        channel = (yt.external_id if yt else body["channel"].strip()) if use("youtube") else ""
        if channel:
            if t.viral is None:
                bad("Чтение YouTube-канала ещё не настроено на сервере")
            try:
                parse_channel(channel)
            except ValueError as exc:
                bad(str(exc))
        niche = body["niche"] if body["niche"] in NICHES else ""
        reels = reelpilot_material(finished_jobs(u)) if use("reelpilot") else []
        if not reels and not channel and not ig:
            bad("Подключите YouTube или Instagram, найдите свой канал или смонтируйте ролик")
        try:
            channel_data = fetch_channel(t.viral, channel) if channel else None
        except (StrategyError, ViralError) as exc:
            bad(str(exc))
        notes: list[str] = []
        if channel_data and yt:
            try:
                p = platforms()["youtube"]
                merge_insights(channel_data, p.insights(fresh_tokens(p, yt)))
            except (AnalyticsUnavailable, PlatformError, httpx.HTTPError) as exc:
                notes.append(str(exc) if isinstance(exc, AnalyticsUnavailable) else "Аналитика YouTube сейчас недоступна")
        insta = None
        if ig:
            try:
                p = platforms()["instagram"]
                insta = fetch_instagram(p.http, p.graph, ig.external_id, fresh_tokens(p, ig).access_token)
            except (InstagramUnavailable, PlatformError) as exc:
                notes.append(str(exc))
        if not reels and not channel_data and not insta:
            bad(notes[0] if notes else "Нечего анализировать")
        cached = t.viral.cache.get((niche, body["region"], "")) if (t.viral and niche) else None
        try:
            data = t.strategist(reels, channel_data, NICHES[niche][0] if niche else "",
                                (cached or {}).get("items"), instagram=insta)
        except StrategyError as exc:
            raise Upstream(str(exc)) from exc
        if channel_data:
            data["channel"] = {"title": channel_data["title"], "subscribers": channel_data["subscribers"],
                               "videos": len(channel_data["videos"]), "analytics": bool(channel_data.get("analytics"))}
        if insta:
            data["instagram"] = {"username": insta["username"], "followers": insta["followers"],
                                 "posts": len(insta["posts"]), "insights": insta["insights"]}
        data["reels"], data["notes"] = len(reels), notes
        saved = Strategy.objects.create(user=u, channel=channel, niche=niche, data=data)
        return Response({"channel": channel, "niche": niche, "data": data, "created_at": saved.created_at})


class ChannelSearchView(APIView):
    """Find a YouTube channel by name, so nobody has to know their exact @handle."""

    def get(self, request):
        viral, q = tools().viral, request.query_params.get("q", "").strip()[:60]
        if viral is None or len(q) < 2:
            return Response([])
        try:
            found = viral._get("search", part="snippet", type="channel", q=q, maxResults=6).get("items", [])
            ids = [i["snippet"]["channelId"] for i in found]
            info = {c["id"]: c for c in viral._get("channels", part="snippet,statistics",
                                                   id=",".join(ids)).get("items", [])} if ids else {}
        except ViralError as exc:
            raise Unavailable(str(exc)) from exc
        out = []
        for cid in ids:
            c = info.get(cid, {})
            snip = c.get("snippet", {})
            out.append({"id": cid, "title": snip.get("title", ""), "handle": snip.get("customUrl", ""),
                        "thumb": (snip.get("thumbnails", {}).get("default") or {}).get("url", ""),
                        "subscribers": int(c.get("statistics", {}).get("subscriberCount", 0) or 0)})
        return Response(out)


class ProfileView(APIView):
    def get(self, request):
        t, u = tools(), request.user
        yt, ig = connected(u, "youtube"), connected(u, "instagram")
        latest = {p: Audit.objects.filter(user=u, platform=p).order_by("-id").first() for p in ("instagram", "youtube")}
        return Response({"available": t.auditor is not None, "youtube_search": t.viral is not None,
                         "instagram": ig.name if ig else None, "youtube": yt.name if yt else None,
                         "latest": {p: {"data": a.data, "created_at": a.created_at} for p, a in latest.items() if a}})

    def post(self, request):
        t, u = tools(), request.user
        if t.auditor is None:
            not_configured("Разбор профиля ещё не настроен на сервере")
        platform = request.data.get("platform")
        if platform not in ("instagram", "youtube"):
            bad("Выберите Instagram или YouTube")
        last = Audit.objects.filter(user=u, platform=platform).order_by("-id").first()
        if last and timezone.now() - last.created_at < AUDIT_COOLDOWN:
            cooldown("Разбор можно запускать раз в 2 минуты")
        channel = ""
        try:
            if platform == "instagram":
                ig = connected(u, "instagram")
                if not ig:
                    bad("Сначала подключите Instagram во вкладке «Соцсети»")
                p = platforms()["instagram"]
                profile = instagram_profile(p.http, p.graph, ig.external_id, fresh_tokens(p, ig).access_token)
            else:
                yt = connected(u, "youtube")
                channel = yt.external_id if yt else str(request.data.get("channel", "")).strip()[:100]
                if not CHANNEL_ID_RE.match(channel or ""):
                    bad("Подключите YouTube или найдите свой канал по названию")
                if t.viral is None:
                    bad("Чтение YouTube ещё не настроено на сервере")
                profile = youtube_profile(t.viral, channel)
        except (ProfileUnavailable, ViralError, PlatformError) as exc:
            bad(str(exc))
        try:
            data = t.auditor(profile)
        except AuditError as exc:
            raise Upstream(str(exc)) from exc
        fields = profile["fields"]
        data["account"] = fields.get("username") or fields.get("name", "")
        if platform == "youtube":
            data["channel_id"] = channel
        data["current"] = {k: fields.get(k, "") for k in ("name", "bio", "link", "description") if fields.get(k)}
        saved = Audit.objects.create(user=u, platform=platform, data=data)
        return Response({"data": data, "created_at": saved.created_at})


class ProfileApplyView(APIView):
    """Put a suggested description / keywords on the connected YouTube channel (only YouTube allows it)."""

    def post(self, request):
        u = request.user
        if request.data.get("platform") != "youtube":
            bad("Эта соцсеть не разрешает сервисам менять профиль — скопируйте текст")
        yt = connected(u, "youtube")
        if not yt:
            bad("Подключите YouTube во вкладке «Соцсети», чтобы применять изменения")
        last = Audit.objects.filter(user=u, platform="youtube").order_by("-id").first()
        if not last or last.data.get("channel_id") != yt.external_id:
            bad("Сначала разберите подключённый канал")
        bios = last.data.get("bios") or []
        bio = request.data.get("bio")
        keywords = bool(request.data.get("keywords"))
        if bio is not None and not (isinstance(bio, int) and 0 <= bio < len(bios)):
            bad("Нет такого варианта описания")
        if bio is None and not keywords:
            bad("Нечего применять")
        p = platforms()["youtube"]
        try:
            p.update_channel(fresh_tokens(p, yt), yt.external_id,
                             description=bios[bio] if bio is not None else None,
                             keywords=last.data.get("keywords") if keywords else None)
        except PlatformError as exc:
            bad(str(exc))
        log_event(u, "profile_applied", {"platform": "youtube", "bio": bio, "keywords": keywords})
        return Response({"ok": True})
