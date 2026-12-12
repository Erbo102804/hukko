"""Configured platform clients (YouTube, Instagram, TikTok), built once from the environment.

The clients themselves are shared with the FastAPI site (reelpilot.web.*). Tests use set_platforms().
"""
from __future__ import annotations

import os

from django.conf import settings

from reelpilot.web.platforms import Platform

_platforms: dict[str, Platform] | None = None


def redirect_uri(key: str) -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/oauth/{key}/callback"


def build() -> dict[str, Platform]:
    env = os.environ.get
    out: list[Platform] = []
    if env("GOOGLE_CLIENT_ID") and env("GOOGLE_CLIENT_SECRET"):
        from reelpilot.web.youtube import YouTube

        out.append(YouTube(env("GOOGLE_CLIENT_ID"), env("GOOGLE_CLIENT_SECRET"), redirect_uri("youtube")))
    if env("INSTAGRAM_APP_ID") and env("INSTAGRAM_APP_SECRET"):
        from reelpilot.web.instagram import Instagram

        out.append(Instagram(env("INSTAGRAM_APP_ID"), env("INSTAGRAM_APP_SECRET"), redirect_uri("instagram"),
                             api_version=env("INSTAGRAM_API_VERSION", ""), config_id=env("INSTAGRAM_CONFIG_ID")))
    if env("TIKTOK_CLIENT_KEY") and env("TIKTOK_CLIENT_SECRET") and settings.PUBLIC_URL.startswith("https://"):
        from reelpilot.web.tiktok import TikTok

        out.append(TikTok(env("TIKTOK_CLIENT_KEY"), env("TIKTOK_CLIENT_SECRET"), redirect_uri("tiktok"),
                          settings.PUBLIC_URL, env("TIKTOK_AUDITED") == "1"))
    return {p.key: p for p in out}


def platforms() -> dict[str, Platform]:
    global _platforms
    if _platforms is None:
        _platforms = build()
    return _platforms


def set_platforms(value: dict[str, Platform] | None) -> None:
    global _platforms
    _platforms = value
