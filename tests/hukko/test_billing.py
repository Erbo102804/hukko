import hashlib
import hmac
import json
import time

import pytest

from accounts.models import Event

pytestmark = pytest.mark.django_db


@pytest.fixture
def paddle(monkeypatch):
    monkeypatch.setenv("PADDLE_CLIENT_TOKEN", "test_abc")
    monkeypatch.setenv("PADDLE_PRICE_CREATOR", "pri_creator")
    monkeypatch.setenv("PADDLE_PRICE_PRO_YEAR", "pri_pro_year")
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "whsec")


def signed(body: bytes, secret="whsec", ts=None):
    ts = str(ts or int(time.time()))
    h1 = hmac.new(secret.encode(), ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={h1}"


def event(user_id, status="active", price="pri_creator"):
    return json.dumps({"event_type": "subscription.updated", "data": {
        "id": "sub_1", "status": status, "custom_data": {"user_id": str(user_id)},
        "items": [{"price": {"id": price}}]}}).encode()


def test_options_and_checkout(authed, paddle, user):
    assert authed.get("/api/billing/options").data == {"can_upgrade": ["creator", "pro"],
                                                       "periods": {"creator": ["month"], "pro": ["year"]}}
    cfg = authed.get("/api/billing/checkout/creator").data
    assert cfg["price"] == "pri_creator" and cfg["environment"] == "sandbox"
    assert cfg["custom_data"] == {"user_id": str(user.pk)} and cfg["plan"]["price_usd"] == 19
    assert authed.get("/api/billing/checkout/pro").status_code == 404       # no monthly pro price


def test_webhook_changes_plan(api, user, paddle):
    body = event(user.pk)
    res = api.generic("POST", "/api/billing/webhook", body, content_type="application/json",
                      HTTP_PADDLE_SIGNATURE=signed(body))
    assert res.status_code == 200 and res.data["result"] == "creator"
    user.refresh_from_db()
    assert user.plan == "creator"
    body = event(user.pk, status="canceled")
    api.generic("POST", "/api/billing/webhook", body, content_type="application/json",
                HTTP_PADDLE_SIGNATURE=signed(body))
    user.refresh_from_db()
    assert user.plan == "free"
    assert Event.objects.filter(kind="plan_changed").count() == 2


def test_webhook_rejects_bad_or_old_signature(api, user, paddle):
    body = event(user.pk)
    for sig in ("ts=1;h1=deadbeef", signed(body, secret="other"), signed(body, ts=int(time.time()) - 3600)):
        res = api.generic("POST", "/api/billing/webhook", body, content_type="application/json",
                          HTTP_PADDLE_SIGNATURE=sig)
        assert res.status_code == 401
    user.refresh_from_db()
    assert user.plan == "free"
