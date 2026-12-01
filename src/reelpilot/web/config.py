"""Runtime settings, read from environment variables (never hardcode secrets)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _secret_key(data_dir: Path) -> str:
    """Use SECRET_KEY from env; in local dev fall back to a key kept in the data dir."""
    if key := os.environ.get("SECRET_KEY"):
        return key
    path = data_dir / ".secret_key"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    secret_key: str
    max_upload_mb: int = 500
    secure_cookies: bool = False
    # Paddle Billing: webhook secret, client-side token (test_… = sandbox) and price id per paid plan
    webhook_secret: str | None = None
    paddle_client_token: str | None = None
    plan_prices: dict[str, str] = field(default_factory=dict)
    # Google OAuth client (YouTube Data API v3); redirect = public_url + /oauth/youtube/callback
    public_url: str = "http://localhost:8000"
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Meta app with "Instagram API with Instagram Login"; redirect = public_url + /oauth/instagram/callback
    instagram_app_id: str | None = None
    instagram_app_secret: str | None = None
    instagram_api_version: str = ""
    # Unified Login (new Meta apps): the Facebook Login for Business configuration id;
    # then INSTAGRAM_APP_ID/SECRET are the Meta app's id and secret
    instagram_config_id: str | None = None
    youtube_api_key: str | None = None   # YouTube Data API key for trend analytics (no OAuth needed)
    pixabay_api_key: str | None = None   # free stock footage for cutaways and storyboards
    pexels_api_key: str | None = None    # alternative stock provider
    operator_name: str = "Hukko"     # who runs the service, shown on legal pages
    support_email: str = ""

    def redirect_uri(self, platform: str) -> str:
        return f"{self.public_url.rstrip('/')}/oauth/{platform}/callback"

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.environ.get("REELPILOT_DATA", Path.home() / ".reelpilot")).resolve()
        prices = {key: pid for key in ("creator", "pro", "creator_year", "pro_year")
                  if (pid := os.environ.get(f"PADDLE_PRICE_{key.upper()}"))}
        return cls(
            data_dir=data_dir,
            secret_key=_secret_key(data_dir),
            max_upload_mb=int(os.environ.get("MAX_UPLOAD_MB", 500)),
            # cookies are HTTPS-only whenever the site is served over HTTPS
            secure_cookies=os.environ.get(
                "SECURE_COOKIES", "1" if os.environ.get("PUBLIC_URL", "").startswith("https://") else "0") == "1",
            webhook_secret=os.environ.get("PADDLE_WEBHOOK_SECRET"),
            paddle_client_token=os.environ.get("PADDLE_CLIENT_TOKEN"),
            plan_prices=prices,
            public_url=os.environ.get("PUBLIC_URL", "http://localhost:8000"),
            google_client_id=os.environ.get("GOOGLE_CLIENT_ID"),
            google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
            instagram_app_id=os.environ.get("INSTAGRAM_APP_ID"),
            instagram_app_secret=os.environ.get("INSTAGRAM_APP_SECRET"),
            instagram_api_version=os.environ.get("INSTAGRAM_API_VERSION", ""),
            instagram_config_id=os.environ.get("INSTAGRAM_CONFIG_ID"),
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY"),
            pixabay_api_key=os.environ.get("PIXABAY_API_KEY"),
            pexels_api_key=os.environ.get("PEXELS_API_KEY"),
            operator_name=os.environ.get("OPERATOR_NAME", "Hukko"),
            support_email=os.environ.get("SUPPORT_EMAIL", ""),
        )


ENV_FILE = Path(__file__).resolve().parents[3] / ".env"   # repo root; git-ignored


def load_env_file(path: Path = ENV_FILE) -> list[str]:
    """Load KEY=VALUE lines into os.environ without overriding what is already set.

    Lets local runs keep API keys in a private file instead of the shell profile.
    Returns the names that were loaded (never the values).
    """
    loaded = []
    if not path.is_file():
        return loaded
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("'\"")
        if key.isidentifier() and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
