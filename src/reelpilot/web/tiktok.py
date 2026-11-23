"""TikTok Login Kit and Direct Post for server-rendered videos."""
import time
from urllib.parse import urlencode

import httpx

from .platforms import Connected, PlatformError, Tokens, parse_json

API = "https://open.tiktokapis.com/v2/"
PRIVACY = {
    "PUBLIC_TO_EVERYONE": "Все", "MUTUAL_FOLLOW_FRIENDS": "Друзья",
    "FOLLOWER_OF_CREATOR": "Подписчики", "SELF_ONLY": "Только я",
}
INTERACTIONS = ("comment", "duet", "stitch")


class TikTokUnavailable(PlatformError):
    pass


class TikTok:
    key = "tiktok"
    label = "TikTok"
    refresh_margin = 120

    def __init__(self, key, secret, redirect, public_url, audited=False):
        self.client_key = key
        self.secret = secret
        self.redirect = redirect
        self.public_url = public_url.rstrip("/")
        self.audited = audited

    def auth_url(self, state):
        return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode({
            "client_key": self.client_key, "scope": "video.publish",
            "response_type": "code", "redirect_uri": self.redirect, "state": state,
        })

    def request(self, endpoint, *, token=None, form=None, data=None):
        try:
            response = httpx.post(API + endpoint, data=form, json=data,
                                  headers={"Authorization": f"Bearer {token}"} if token else {},
                                  timeout=20)
        except httpx.RequestError:
            raise TikTokUnavailable("TikTok временно недоступен") from None
        if response.status_code >= 500:
            raise TikTokUnavailable("TikTok временно недоступен")
        body = parse_json(response, self.label, allow_empty=endpoint == "oauth/revoke/")
        error = body.get("error")
        if isinstance(error, dict) and error.get("code") != "ok":
            raise PlatformError(f"TikTok: {error.get('message') or error.get('code')}")
        if isinstance(error, str):
            raise PlatformError(f"TikTok: {error}")
        return body.get("data", body)

    def token_response(self, **form):
        return self.request("oauth/token/", form={
            "client_key": self.client_key, "client_secret": self.secret, **form,
        })

    @staticmethod
    def tokens(body):
        return Tokens(body["access_token"], body.get("refresh_token"),
                      time.time() + int(body["expires_in"]))

    def connect(self, code):
        result = self.token_response(grant_type="authorization_code", code=code,
                                     redirect_uri=self.redirect)
        tokens = self.tokens(result)
        info = self.creator(tokens)
        return Connected(info["name"], result["open_id"], tokens)

    def refresh(self, tokens):
        if not tokens.refresh_token:
            raise PlatformError("Подключите TikTok заново")
        return self.tokens(self.token_response(grant_type="refresh_token",
                                               refresh_token=tokens.refresh_token))

    def revoke(self, tokens):
        self.request("oauth/revoke/", form={"client_key": self.client_key,
                                           "client_secret": self.secret,
                                           "token": tokens.access_token})

    def creator(self, tokens):
        info = self.request("post/publish/creator_info/query/", token=tokens.access_token, data={})
        return {
            "name": info.get("creator_nickname") or info.get("creator_username") or self.label,
            "username": info.get("creator_username", ""),
            "privacy": {k: PRIVACY[k] for k in info.get("privacy_level_options", [])
                        if k in PRIVACY and (self.audited or k == "SELF_ONLY")},
            "max_seconds": info.get("max_video_post_duration_sec", 0),
            "disabled": [k for k in INTERACTIONS if info.get(f"{k}_disabled", True)],
        }

    def validate(self, meta):
        if meta.privacy not in PRIVACY:
            raise ValueError("Выберите видимость TikTok")
        if len(meta.description.encode("utf-16-le")) // 2 > 2200:
            raise ValueError("Подпись TikTok слишком длинная")

    def validate_post(self, info, privacy, options, seconds):
        if privacy not in info["privacy"]:
            raise ValueError("Выберите доступный вариант видимости TikTok")
        if not 0 < seconds <= info["max_seconds"]:
            raise ValueError(f"TikTok допускает ролики до {info['max_seconds']} с для этого аккаунта")
        if any(options.get(k) for k in info["disabled"]):
            raise ValueError("Одна из выбранных функций TikTok отключена в аккаунте")
        if options.get("brand_content_toggle") and privacy not in {
            "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS",
        }:
            raise ValueError("Для платного партнёрства выберите открытый доступ или друзей")

    def start_post(self, tokens, meta, options, url):
        info = {"title": meta.description, "privacy_level": meta.privacy}
        info.update({f"disable_{k}": not options.get(k) for k in INTERACTIONS})
        info.update({k: bool(options.get(k)) for k in ("brand_content_toggle", "brand_organic_toggle")})
        return self.request("post/publish/video/init/", token=tokens.access_token, data={
            "post_info": info, "source_info": {"source": "PULL_FROM_URL", "video_url": url},
        })["publish_id"]

    def status(self, tokens, publish_id):
        return self.request("post/publish/status/fetch/", token=tokens.access_token,
                            data={"publish_id": publish_id})
