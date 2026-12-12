import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from reelpilot.engine.models import Word
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.instagram import Instagram
from reelpilot.web.platforms import PostMeta

GRAPH = "https://graph.instagram.com"
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/v23.0/C1"


class FakeMeta:
    """Answers like Instagram Login + Graph content publishing endpoints."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.statuses = ["IN_PROGRESS", "FINISHED"]
        self.account_type = "BUSINESS"

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        url, path = str(r.url), r.url.path
        q = parse_qs(r.url.query.decode())
        if url.startswith("https://api.instagram.com/oauth/access_token"):
            return httpx.Response(200, json={"data": [{"access_token": "short", "user_id": "17841",
                                                       "permissions": "instagram_business_basic"}]})
        if path == "/access_token":
            assert q["access_token"] == ["short"] and q["grant_type"] == ["ig_exchange_token"]
            return httpx.Response(200, json={"access_token": "long-1", "token_type": "bearer",
                                             "expires_in": 5184000})
        if path == "/refresh_access_token":
            return httpx.Response(200, json={"access_token": "long-2", "expires_in": 5184000})
        if path == "/me":
            return httpx.Response(200, json={"user_id": "17841", "username": "creator",
                                             "account_type": self.account_type, "id": "999"})
        if r.method == "POST" and path == "/17841/media":
            return httpx.Response(200, json={"id": "C1", "uri": RUPLOAD})
        if url == RUPLOAD:
            return httpx.Response(200, json={"success": True, "message": "Upload successful"})
        if r.method == "GET" and path == "/C1":
            status = self.statuses.pop(0) if self.statuses else "FINISHED"
            return httpx.Response(200, json={"status_code": status, "status": status, "id": "C1"})
        if r.method == "POST" and path == "/17841/media_publish":
            return httpx.Response(200, json={"id": "M1"})
        if r.method == "GET" and path == "/M1":
            return httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/abc/", "id": "M1"})
        return httpx.Response(400, json={"error": {"message": f"unexpected {r.method} {url}"}})

    def find(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and r.url.path == path]


@pytest.fixture
def meta():
    return FakeMeta()


@pytest.fixture
def ig(meta):
    return Instagram("app", "app-secret", "https://example.com/oauth/instagram/callback",
                     http=httpx.Client(transport=httpx.MockTransport(meta)), poll_interval=0)


@pytest.fixture
def app(tmp_path, ig):
    settings = Settings(data_dir=tmp_path, secret_key="k" * 32)
    return create_app(settings, lambda p, l: ([Word(0, 1, "x")], "ru"), None,
                      start_worker=False, platforms=[ig])


@pytest.fixture
def client(app):
    c = TestClient(app)
    assert c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"}).status_code == 200
    return c


def connect(client) -> str:
    start = client.get("/oauth/instagram/start", follow_redirects=False)
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert "instagram_business_content_publish" in q["scope"][0]
    r = client.get("/oauth/instagram/callback", params={"code": "abc#_", "state": q["state"][0]},
                   follow_redirects=False)
    return r.headers["location"]


def finished_job(app, client) -> str:
    job = client.post("/api/videos", files={"file": ("talk.mp4", b"x", "video/mp4")}).json()
    out = app.state.db.job(job["id"])["output_path"]
    with open(out, "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42" + b"0" * 64)
    app.state.db.update_job(job["id"], status="done", result=json.dumps({"hook": None}))
    return job["id"]


def test_connect_exchanges_for_long_lived_token(app, client, meta):
    assert connect(client) == "/app?instagram=connected"
    assert client.get("/api/accounts").json()["instagram"] == {
        "available": True, "connected": True, "name": "@creator"}
    row = app.state.db.account(1, "instagram")
    assert row["external_id"] == "17841"
    assert row["expires_at"] > time.time() + 50 * 86400
    assert "long-1" not in row["access_token"]
    code = parse_qs(meta.requests[0].content.decode())["code"]
    assert code == ["abc"]  # Instagram appends "#_" to the code


def test_personal_account_is_refused(app, client, meta):
    meta.account_type = "PERSONAL"
    assert connect(client) == "/app?instagram=error"
    assert app.state.db.account(1, "instagram") is None


def test_publish_reel_with_resumable_upload(app, client, meta):
    connect(client)
    job_id = finished_job(app, client)
    r = client.post(f"/api/videos/{job_id}/publish", json={
        "platform": "instagram", "description": "Смотри до конца #reels", "share_to_feed": False})
    assert r.status_code == 202
    app.state.publisher.process(r.json()["id"])

    post = client.get(f"/api/videos/{job_id}").json()["posts"][0]
    assert post["status"] == "published", post["error"]
    assert post["url"] == "https://www.instagram.com/reel/abc/"
    create = parse_qs(meta.find("POST", "/17841/media")[0].content.decode())
    assert create["media_type"] == ["REELS"] and create["upload_type"] == ["resumable"]
    assert create["caption"] == ["Смотри до конца #reels"] and create["share_to_feed"] == ["false"]
    upload = [r for r in meta.requests if str(r.url) == RUPLOAD][0]
    assert upload.headers["Authorization"] == "OAuth long-1"
    assert upload.headers["file_size"] == str(len(upload.content))
    # rupload refuses chunked bodies: the stream must carry its length
    assert upload.headers["Content-Length"] == str(len(upload.content))
    assert "Transfer-Encoding" not in upload.headers
    assert upload.extensions["timeout"]["read"] >= 300  # Meta answers only after taking in the video
    assert len(meta.find("GET", "/C1")) == 2  # waited through IN_PROGRESS
    assert parse_qs(meta.find("POST", "/17841/media_publish")[0].content.decode())["creation_id"] == ["C1"]


def test_processing_error_is_reported(app, client, meta):
    connect(client)
    meta.statuses = ["ERROR"]
    job_id = finished_job(app, client)
    post = client.post(f"/api/videos/{job_id}/publish", json={"platform": "instagram"}).json()
    app.state.publisher.process(post["id"])
    failed = client.get(f"/api/videos/{job_id}").json()["posts"][0]
    assert failed["status"] == "failed" and "не принял видео" in failed["error"]
    assert not meta.find("POST", "/17841/media_publish")


def test_token_refreshed_in_last_week(app, client, meta):
    connect(client)
    db = app.state.db
    row = db.account(1, "instagram")
    db.save_account(1, "instagram", row["name"], row["access_token"], None, time.time() + 3 * 86400)
    job_id = finished_job(app, client)
    post = client.post(f"/api/videos/{job_id}/publish", json={"platform": "instagram"}).json()
    app.state.publisher.process(post["id"])
    upload = [r for r in meta.requests if str(r.url) == RUPLOAD][0]
    assert upload.headers["Authorization"] == "OAuth long-2"
    assert db.account(1, "instagram")["expires_at"] > time.time() + 50 * 86400


def test_caption_limits(ig):
    ig.validate(PostMeta(description="ok #a #b"))
    with pytest.raises(ValueError):
        ig.validate(PostMeta(description="x" * 2201))
    with pytest.raises(ValueError):
        ig.validate(PostMeta(description=" ".join(f"#t{i}" for i in range(31))))


def test_unconfigured_platform_is_unavailable(app, client):
    accounts = client.get("/api/accounts").json()
    assert accounts["youtube"]["available"] is False and accounts["tiktok"]["available"] is False
    assert client.get("/oauth/youtube/start", follow_redirects=False).status_code == 404


def test_rupload_error_message_is_shown():
    from reelpilot.web.platforms import PlatformError, parse_json
    resp = httpx.Response(400, json={"debug_info": {"type": "ParameterValidationError", "message": "Invalid Header"}})
    with pytest.raises(PlatformError, match="Instagram: Invalid Header"):
        parse_json(resp, "Instagram")


def test_expired_meta_token_asks_to_reconnect():
    from reelpilot.web.platforms import PlatformError, parse_json
    resp = httpx.Response(400, json={"error": {"message": "Invalid OAuth access token", "code": 190}})
    with pytest.raises(PlatformError, match="подключите аккаунт заново"):
        parse_json(resp, "Instagram")


def test_unified_login_uses_facebook_dialog_and_system_user_token():
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        q = parse_qs(r.url.query.decode())
        if r.url.path == "/v27.0/oauth/access_token":
            assert q["client_id"] == ["meta-app"] and q["code"] == ["abc"] and q["client_secret"] == ["s"]
            return httpx.Response(200, json={"access_token": "suat", "token_type": "bearer"})
        if r.url.path == "/v27.0/me/assigned_instagram_accounts":
            assert q["access_token"] == ["suat"]
            return httpx.Response(200, json={"data": [{"id": "1784", "username": "erbol"}]})
        return httpx.Response(404, json={})

    ig = Instagram("meta-app", "s", "https://x.test/oauth/instagram/callback", config_id="cfg1",
                   http=httpx.Client(transport=httpx.MockTransport(handler)))
    url = urlparse(ig.auth_url("st"))
    q = parse_qs(url.query)
    assert url.netloc == "www.facebook.com" and url.path == "/dialog/oauth"
    assert q["config_id"] == ["cfg1"] and q["client_id"] == ["meta-app"] and q["state"] == ["st"]
    acc = ig.connect("abc#_")
    assert acc.name == "@erbol" and acc.external_id == "1784" and acc.tokens.access_token == "suat"
    assert acc.tokens.expires_at > time.time() + 5 * 365 * 86400
    assert ig.refresh(acc.tokens) is acc.tokens
    assert ig.graph == "https://graph.facebook.com/v27.0"


def test_unified_login_without_shared_account_explains():
    from reelpilot.web.platforms import PlatformError

    def handler(r):
        if r.url.path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "suat"})
        return httpx.Response(200, json={"data": []})

    ig = Instagram("a", "s", "https://x.test/cb", config_id="c",
                   http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(PlatformError, match="аккаунт Instagram"):
        ig.connect("abc")
