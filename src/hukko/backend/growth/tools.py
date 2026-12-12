"""AI and data helpers for growth features, built once from the environment (shared with the FastAPI site).

Tests replace them with set_tools().
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from django.conf import settings


@dataclass
class Tools:
    strategist: Any = None      # ClaudeStrategist: what to film next
    auditor: Any = None         # ClaudeProfileAuditor: profile score and fixes
    storyboarder: Any = None    # ClaudeStoryboard: idea → shot list
    coach: Any = None           # ClaudeCoach: why viral clips work
    viral: Any = None           # YouTubeTrends: YouTube Data API
    trends: Any = None          # Trends: regional search trends
    stock: Any = None           # Pixabay / Pexels previews


_tools: Tools | None = None


def build() -> Tools:
    from reelpilot.web.trends import Trends

    t = Tools(trends=Trends())
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        from reelpilot.web.coach import ClaudeCoach
        from reelpilot.web.profile_audit import ClaudeProfileAuditor
        from reelpilot.web.storyboard import ClaudeStoryboard
        from reelpilot.web.strategy import ClaudeStrategist

        t.strategist, t.auditor = ClaudeStrategist(), ClaudeProfileAuditor()
        t.storyboarder, t.coach = ClaudeStoryboard(), ClaudeCoach()
    if key := os.environ.get("YOUTUBE_API_KEY"):
        from reelpilot.web.viral import YouTubeTrends

        t.viral = YouTubeTrends(key)
    if key := os.environ.get("PIXABAY_API_KEY"):
        from reelpilot.web.stock import Pixabay

        t.stock = Pixabay(key, settings.DATA_DIR / "stock")
    elif key := os.environ.get("PEXELS_API_KEY"):
        from reelpilot.web.stock import Pexels

        t.stock = Pexels(key, settings.DATA_DIR / "stock")
    return t


def tools() -> Tools:
    global _tools
    if _tools is None:
        _tools = build()
    return _tools


def set_tools(value: Tools | None) -> None:
    global _tools
    _tools = value
