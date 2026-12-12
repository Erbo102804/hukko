"""The editing tools a Celery worker uses (built once per worker process from the environment).

Same pieces as the FastAPI site: Whisper → Claude director/hook → FFmpeg, plus stock cutaways,
the 18+ check before editing and the review after it. Tests swap them with set_toolkit().
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from django.conf import settings

log = logging.getLogger("hukko.engine")


@dataclass
class Toolkit:
    transcriber: Any
    hook_picker: Any = None
    director: Any = None
    stock: Any = None
    reviewer: Any = None
    moderator: Any = None


_toolkit: Toolkit | None = None


def build() -> Toolkit:
    from reelpilot.engine.transcribe import WhisperTranscriber

    kit = Toolkit(WhisperTranscriber(os.environ.get("WHISPER_MODEL", "small")))
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        from reelpilot.engine.director import ClaudeDirector
        from reelpilot.engine.hook import ClaudeHookPicker
        from reelpilot.web.moderation import ClaudeModerator
        from reelpilot.web.review import ClaudeReviewer

        kit.hook_picker, kit.director = ClaudeHookPicker(), ClaudeDirector()
        kit.reviewer, kit.moderator = ClaudeReviewer(), ClaudeModerator()
    else:
        log.warning("ANTHROPIC_API_KEY не задан — режиссёр в базовом режиме, без проверки 18+")
    if key := os.environ.get("PIXABAY_API_KEY"):
        from reelpilot.web.stock import Pixabay

        kit.stock = Pixabay(key, settings.DATA_DIR / "stock")
    elif key := os.environ.get("PEXELS_API_KEY"):
        from reelpilot.web.stock import Pexels

        kit.stock = Pexels(key, settings.DATA_DIR / "stock")
    return kit


def toolkit() -> Toolkit:
    global _toolkit
    if _toolkit is None:
        _toolkit = build()
    return _toolkit


def set_toolkit(kit: Toolkit | None) -> None:
    global _toolkit
    _toolkit = kit
