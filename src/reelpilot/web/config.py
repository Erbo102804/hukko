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
    # Lemon Squeezy: webhook signing secret + checkout link and variant id per paid plan
    webhook_secret: str | None = None
    checkout_urls: dict[str, str] = field(default_factory=dict)
    variant_plans: dict[str, str] = field(default_factory=dict)
    # Google OAuth client (YouTube Data API v3); redirect = public_url + /oauth/youtube/callback
    public_url: str = "http://localhost:8000"
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Meta app with "Instagram API with Instagram Login"; redirect = public_url + /oauth/instagram/callback
    instagram_app_id: str | None = None
    instagram_app_secret: str | None = None
    instagram_api_version: str = ""
    youtube_api_key: str | None = None   # YouTube Data API key for trend analytics (no OAuth needed)
    operator_name: str = "ReelPilot"     # who runs the service, shown on legal pages
    support_email: str = ""

    def redirect_uri(self, platform: str) -> str:
        return f"{self.public_url.rstrip('/')}/oauth/{platform}/callback"

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.environ.get("REELPILOT_DATA", Path.home() / ".reelpilot")).resolve()
        checkout, variants = {}, {}
        for plan in ("creator", "pro"):
            if url := os.environ.get(f"LEMON_CHECKOUT_{plan.upper()}"):
                checkout[plan] = url
            if vid := os.environ.get(f"LEMON_VARIANT_{plan.upper()}"):
                variants[vid] = plan
        return cls(
            data_dir=data_dir,
            secret_key=_secret_key(data_dir),
            max_upload_mb=int(os.environ.get("MAX_UPLOAD_MB", 500)),
            # cookies are HTTPS-only whenever the site is served over HTTPS
            secure_cookies=os.environ.get(
                "SECURE_COOKIES", "1" if os.environ.get("PUBLIC_URL", "").startswith("https://") else "0") == "1",
            webhook_secret=os.environ.get("LEMON_WEBHOOK_SECRET"),
            checkout_urls=checkout,
            variant_plans=variants,
            public_url=os.environ.get("PUBLIC_URL", "http://localhost:8000"),
            google_client_id=os.environ.get("GOOGLE_CLIENT_ID"),
            google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
            instagram_app_id=os.environ.get("INSTAGRAM_APP_ID"),
            instagram_app_secret=os.environ.get("INSTAGRAM_APP_SECRET"),
            instagram_api_version=os.environ.get("INSTAGRAM_API_VERSION", ""),
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY"),
            operator_name=os.environ.get("OPERATOR_NAME", "ReelPilot"),
            support_email=os.environ.get("SUPPORT_EMAIL", ""),
        )
