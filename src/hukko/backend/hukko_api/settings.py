"""Django settings for the Hukko API. Secrets come from the environment or the git-ignored .env."""
from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

BASE_DIR = Path(__file__).resolve().parents[1]          # src/hukko/backend
SRC = BASE_DIR.parents[1]                                 # src/ (reelpilot engine lives here)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from reelpilot.web.config import _secret_key, load_env_file  # noqa: E402

load_env_file()
DATA_DIR = Path(os.environ.get("REELPILOT_DATA", Path.home() / ".reelpilot")).resolve()

# Same key as the FastAPI site: encrypted social tokens and 2FA secrets keep working.
SECRET_KEY = _secret_key(DATA_DIR)
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://localhost:8000")   # OAuth callbacks, TikTok media links
FRONTEND_URL = os.environ.get("FRONTEND_URL", PUBLIC_URL)            # where the Next.js app is served
ALLOWED_HOSTS = [h for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,hukko.app").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "rest_framework",
    "accounts",
    "studio",
    "social",
    "growth",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "hukko_api.urls"
WSGI_APPLICATION = "hukko_api.wsgi.application"
AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "ru"


def _database(url: str | None) -> dict:
    """postgres://user:pass@host:port/name → Django config; no URL → local SQLite for development."""
    if not url:
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "hukko-dev.sqlite3"}
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql"):
        raise ValueError("DATABASE_URL must start with postgres://")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": parts.path.lstrip("/"),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": 60,
    }


if os.environ.get("REQUIRE_POSTGRES") == "1" and not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL не задан: python scripts/set_secret.py DATABASE_URL")
DATABASES = {"default": _database(os.environ.get("DATABASE_URL"))}

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "accounts.hashers.LegacyScryptHasher",   # passwords from the FastAPI site, upgraded on next sign-in
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_CLASSES": ["accounts.throttling.VisitorScopedThrottle"],
    "DEFAULT_THROTTLE_RATES": {"auth": "10/min", "upload": "30/hour", "storyboard": "20/hour"},
    "EXCEPTION_HANDLER": "accounts.errors.handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = None          # job state lives in Postgres, not in Celery results
CELERY_TASK_ACKS_LATE = True          # a job interrupted by a restart is redelivered
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_ALWAYS_EAGER = os.environ.get("CELERY_EAGER", "0") == "1"

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

MEDIA_ROOT = DATA_DIR / "uploads"     # same layout as the FastAPI site: <user>/<job>/…, <user>/incoming (S3 later)
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", 500))
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
