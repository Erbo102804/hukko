"""Shared bits for growth views: errors, connected accounts, the creator's finished reels."""
from __future__ import annotations

import json

from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled

from social.registry import platforms
from studio.models import Job, SocialAccount


class Unavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE


class Upstream(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY


def not_configured(message: str):
    raise Http404(message)


def cooldown(message: str):
    raise Throttled(detail=message)


def connected(user, key: str) -> SocialAccount | None:
    acc = SocialAccount.objects.filter(user=user, platform=key).first()
    return acc if acc and acc.external_id and key in platforms() else None


def finished_jobs(user, limit: int = 50) -> list[dict]:
    """The creator's reels as the shared strategy code expects them (rows with JSON text)."""
    rows = Job.objects.filter(user=user, deleted=False, status="done").order_by("-created_at")[:limit]
    return [{"status": j.status, "edit_style": j.edit_style, "result": json.dumps(j.result or {})} for j in rows]
