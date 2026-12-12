"""Run the web cabinet: python -m reelpilot.web  ->  http://localhost:8000"""
from __future__ import annotations

import logging
import os

import uvicorn

from reelpilot.engine.director import ClaudeDirector
from reelpilot.engine.hook import ClaudeHookPicker
from reelpilot.engine.transcribe import WhisperTranscriber

from .app import create_app
from .config import Settings, load_env_file
from .coach import ClaudeCoach
from .stock import Pexels, Pixabay
from .storyboard import ClaudeStoryboard
from .profile_audit import ClaudeProfileAuditor
from .moderation import ClaudeModerator
from .review import ClaudeReviewer
from .strategy import ClaudeStrategist
from .instagram import Instagram
from .viral import YouTubeTrends
from .tiktok import TikTok
from .youtube import YouTube


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs may carry tokens
    if loaded := load_env_file():
        logging.info("Ключи из .env: %s", ", ".join(loaded))
    settings = Settings.from_env()
    picker = director = coach = strategist = storyboarder = auditor = reviewer = moderator = None
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        picker, director, coach = ClaudeHookPicker(), ClaudeDirector(), ClaudeCoach()
        strategist, storyboarder, auditor = ClaudeStrategist(), ClaudeStoryboard(), ClaudeProfileAuditor()
        reviewer, moderator = ClaudeReviewer(), ClaudeModerator()
    else:
        logging.warning("ANTHROPIC_API_KEY не задан — без хука и подписи, режиссёр работает в базовом режиме")
    stock = None
    if settings.pixabay_api_key:
        stock = Pixabay(settings.pixabay_api_key, settings.data_dir / "stock")
    elif settings.pexels_api_key:
        stock = Pexels(settings.pexels_api_key, settings.data_dir / "stock")
    else:
        logging.warning("PIXABAY_API_KEY не задан — перебивки из стоков выключены")
    platforms = []
    if settings.google_client_id and settings.google_client_secret:
        platforms.append(YouTube(settings.google_client_id, settings.google_client_secret,
                                 settings.redirect_uri("youtube")))
    else:
        logging.warning("GOOGLE_CLIENT_ID/SECRET не заданы — публикация в YouTube выключена")
    if settings.instagram_app_id and settings.instagram_app_secret:
        platforms.append(Instagram(settings.instagram_app_id, settings.instagram_app_secret,
                                   settings.redirect_uri("instagram"),
                                   api_version=settings.instagram_api_version,
                                   config_id=settings.instagram_config_id))
    else:
        logging.warning("INSTAGRAM_APP_ID/SECRET не заданы — публикация в Instagram выключена")
    tiktok_key = os.environ.get("TIKTOK_CLIENT_KEY")
    tiktok_secret = os.environ.get("TIKTOK_CLIENT_SECRET")
    if tiktok_key and tiktok_secret and settings.public_url.startswith("https://"):
        platforms.append(TikTok(tiktok_key, tiktok_secret, settings.redirect_uri("tiktok"),
                                settings.public_url, os.environ.get("TIKTOK_AUDITED") == "1"))
    app = create_app(settings, WhisperTranscriber(os.environ.get("WHISPER_MODEL", "small")), picker,
                     platforms=platforms, director=director,
                     viral=YouTubeTrends(settings.youtube_api_key) if settings.youtube_api_key else None,
                     coach=coach, strategist=strategist, stock=stock, storyboarder=storyboarder, auditor=auditor,
                     reviewer=reviewer, moderator=moderator)
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)),
                proxy_headers=True,  # real client IP behind Caddy (rate limits, logs)
                forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
                access_log=not any(platform.key == "tiktok" for platform in platforms))


if __name__ == "__main__":
    main()
