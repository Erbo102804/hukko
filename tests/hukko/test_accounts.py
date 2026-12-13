import hashlib
import time

import pytest

from accounts.models import Event, User
from reelpilot.web import twofa

pytestmark = pytest.mark.django_db


def signup(api, **over):
    body = {"email": "New@Mail.com", "password": "password123", "birth_date": "1995-05-05", **over}
    return api.post("/api/auth/signup", body, format="json")


def test_signup_returns_jwt_and_normalized_email(api):
    res = signup(api)
    assert res.status_code == 201
    assert res.data["access"] and res.data["refresh"]
    assert res.data["user"]["email"] == "new@mail.com"
    assert Event.objects.filter(kind="signup").exists()


def test_minor_cannot_sign_up(api):
    res = signup(api, birth_date="2015-01-01")
    assert res.status_code == 400
    assert "18" in res.data["detail"]
    assert not User.objects.exists()


def test_duplicate_email_and_bad_password(api, user):
    assert signup(api, email="a@b.co").status_code == 400
    assert signup(api, password="short").status_code == 400


def test_login_and_me(api, user):
    bad = api.post("/api/auth/login", {"email": "a@b.co", "password": "nope-nope"}, format="json")
    assert bad.status_code == 401
    res = api.post("/api/auth/login", {"email": "A@B.co", "password": "password123"}, format="json")
    assert res.status_code == 200
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
    me = api.get("/api/me").data
    assert me["email"] == "a@b.co" and me["plan"] == "free" and me["left"] == 3


def test_me_needs_token(api):
    assert api.get("/api/me").status_code == 401


def test_refresh_token(api, user):
    tokens = api.post("/api/auth/login", {"email": "a@b.co", "password": "password123"}, format="json").data
    res = api.post("/api/auth/refresh", {"refresh": tokens["refresh"]}, format="json")
    assert res.status_code == 200 and res.data["access"]


def test_legacy_password_from_fastapi_site_works_and_is_upgraded(api, django_user_model):
    salt = b"0123456789abcdef"
    digest = hashlib.scrypt(b"oldpassword1", salt=salt, n=2**14, r=8, p=1)
    u = django_user_model.objects.create(email="old@b.co", password=f"rpscrypt${salt.hex()}${digest.hex()}")
    res = api.post("/api/auth/login", {"email": "old@b.co", "password": "oldpassword1"}, format="json")
    assert res.status_code == 200
    u.refresh_from_db()
    assert u.password.startswith("pbkdf2_sha256$")


def test_two_factor_full_flow(authed, api, user):
    setup = authed.post("/api/2fa/setup").data
    secret = setup["secret"]
    assert setup["qr"].startswith("<svg")
    user.refresh_from_db()
    assert secret not in (user.totp_secret or "")          # stored encrypted
    step = int(time.time() // 30)
    assert authed.post("/api/2fa/enable", {"code": "000000"}, format="json").status_code == 400
    res = authed.post("/api/2fa/enable", {"code": twofa.code_at(secret, step)}, format="json")
    assert res.status_code == 200 and len(res.data["backup_codes"]) == 8
    backup = res.data["backup_codes"][0]

    from django.core.cache import cache

    cache.clear()
    api.credentials()
    creds = {"email": "a@b.co", "password": "password123"}
    need = api.post("/api/auth/login", creds, format="json")
    assert need.status_code == 401 and need.data["need_2fa"] is True
    replay = api.post("/api/auth/login", {**creds, "code": twofa.code_at(secret, step)}, format="json")
    assert replay.status_code == 401                         # the enabling code is spent
    ok = api.post("/api/auth/login", {**creds, "code": twofa.code_at(secret, step + 1)}, format="json")
    assert ok.status_code == 200
    assert api.post("/api/auth/login", {**creds, "code": backup}, format="json").status_code == 200
    assert api.post("/api/auth/login", {**creds, "code": backup}, format="json").status_code == 401

    api.credentials(HTTP_AUTHORIZATION=f"Bearer {ok.data['access']}")
    assert api.get("/api/2fa").data == {"enabled": True, "backup_left": 7}
    off = api.post("/api/2fa/disable", {"password": "password123", "code": res.data["backup_codes"][1]},
                   format="json")
    assert off.status_code == 200 and off.data == {"enabled": False}


def test_delete_account(authed, user):
    assert authed.delete("/api/me").status_code == 200
    assert not User.objects.filter(pk=user.pk).exists()


def test_login_is_rate_limited(api, user):
    codes = [api.post("/api/auth/login", {"email": "a@b.co", "password": "wrong-pass"}, format="json").status_code
             for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_health(api):
    assert api.get("/health").json() == {"ok": True}


def test_rate_limit_is_per_visitor_behind_cloudflare(api, user):
    bad = {"email": "a@b.co", "password": "wrong-pass"}
    for _ in range(10):
        api.post("/api/auth/login", bad, format="json", HTTP_CF_CONNECTING_IP="1.1.1.1")
    assert api.post("/api/auth/login", bad, format="json", HTTP_CF_CONNECTING_IP="1.1.1.1").status_code == 429
    assert api.post("/api/auth/login", bad, format="json", HTTP_CF_CONNECTING_IP="2.2.2.2").status_code == 401
