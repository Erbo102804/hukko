import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from reelpilot.engine.models import Word
from reelpilot.web import auth
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.youtube import YouTube, clean_tags

UPLOAD_SESSION = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=xyz"


class FakeGoogle:
    """Records requests and answers like Google's OAuth + YouTube endpoints."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.fail_upload = False
        self.token_n = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            self.token_n += 1
            form = parse_qs(request.content.decode())
            body = {"access_token": f"access-{self.token_n}", "expires_in": 3600}
            if form["grant_type"] == ["authorization_code"]:
                body["refresh_token"] = "refresh-1"
            return httpx.Response(200, json=body)
        if url.startswith("https://oauth2.googleapis.com/revoke"):
            return httpx.Response(200)
        if url.startswith("https://www.googleapis.com/youtube/v3/channels"):
            return httpx.Response(200, json={"items": [{"snippet": {"title": "Мой канал"}}]})
        if request.method == "POST" and url.startswith("https://www.googleapis.com/upload/"):
            if self.fail_upload:
                return httpx.Response(403, json={"error": {"message": "quotaExceeded"}})
            return httpx.Response(200, headers={"Location": UPLOAD_SESSION})
        if request.method == "PUT" and url == UPLOAD_SESSION:
            return httpx.Response(200, json={"id": "abc123"})
        return httpx.Response(404, json={"error": {"message": f"unexpected {url}"}})

    def find(self, method: str, prefix: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and str(r.url).startswith(prefix)]


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def app(tmp_path, google):
    settings = Settings(data_dir=tmp_path, secret_key="k" * 32)
    yt = YouTube("cid", "csecret", "http://testserver/oauth/youtube/callback",
                 http=httpx.Client(transport=httpx.MockTransport(google)))
    transcriber = lambda path, lang: ([Word(0, 1, "x")], "ru")
    return create_app(settings, transcriber, None, start_worker=False, platforms=[yt])


@pytest.fixture
def client(app):
    c = TestClient(app)
    assert c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"}).status_code == 200
    return c


def finished_job(app, client) -> str:
    job = client.post("/api/videos", files={"file": ("talk.mp4", b"x", "video/mp4")}).json()
    db = app.state.db
    out = db.job(job["id"])["output_path"]
    with open(out, "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42" + b"0" * 100)
    hook = {"start": 0, "end": 1, "reason": "", "caption": "Хук", "hashtags": ["reels", "деньги"]}
    db.update_job(job["id"], status="done", result=json.dumps({"hook": hook, "source_seconds": 1,
                                                              "output_seconds": 1, "cuts": 0}))
    return job["id"]


def connect(client) -> None:
    start = client.get("/oauth/youtube/start", follow_redirects=False)
    assert start.status_code == 303
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert q["access_type"] == ["offline"] and "youtube.upload" in q["scope"][0]
    r = client.get("/oauth/youtube/callback", params={"code": "c0de", "state": q["state"][0]},
                   follow_redirects=False)
    assert r.headers["location"] == "/app?youtube=connected"


def test_connect_stores_encrypted_tokens(app, client):
    assert client.get("/api/accounts").json()["youtube"]["connected"] is False
    connect(client)
    yt = client.get("/api/accounts").json()["youtube"]
    assert yt == {"available": True, "connected": True, "name": "Мой канал"}
    row = app.state.db.account(1, "youtube")
    assert "access-1" not in row["access_token"] and "refresh-1" not in row["refresh_token"]


def test_callback_rejects_foreign_or_forged_state(app, client):
    forged = auth.make_state("another-secret", 1)
    assert client.get("/oauth/youtube/callback", params={"code": "c", "state": forged}).status_code == 400
    other_users_state = auth.make_state("k" * 32, 99)
    assert client.get("/oauth/youtube/callback", params={"code": "c", "state": other_users_state}).status_code == 400
    assert app.state.db.account(1, "youtube") is None


def test_publish_uploads_short_with_metadata(app, client, google):
    connect(client)
    job_id = finished_job(app, client)
    post = client.post(f"/api/videos/{job_id}/publish", json={
        "platform": "youtube", "title": "Как заработать <$1000>", "description": "Подпись",
        "privacy": "unlisted"}).json()
    assert post["status"] == "queued"
    app.state.publisher.process(post["id"])

    job = client.get(f"/api/videos/{job_id}").json()
    assert job["posts"][0]["status"] == "published"
    assert job["posts"][0]["url"] == "https://youtube.com/shorts/abc123"
    init = google.find("POST", "https://www.googleapis.com/upload/")[0]
    meta = json.loads(init.content)
    assert init.headers["Authorization"] == "Bearer access-1"
    assert meta["status"]["privacyStatus"] == "unlisted"
    assert "<" not in meta["snippet"]["title"]
    assert meta["snippet"]["tags"] == ["reels", "деньги"]
    assert "#Shorts" in meta["snippet"]["description"]
    assert google.find("PUT", UPLOAD_SESSION)[0].content.startswith(b"\x00\x00\x00\x18ftyp")
    # second publish of the same reel is refused
    again = client.post(f"/api/videos/{job_id}/publish", json={"platform": "youtube", "title": "x"})
    assert again.status_code == 409


def test_expired_token_is_refreshed(app, client, google):
    connect(client)
    db = app.state.db
    row = db.account(1, "youtube")
    db.save_account(1, "youtube", row["name"], row["access_token"], None, time.time() - 10)
    job_id = finished_job(app, client)
    post = client.post(f"/api/videos/{job_id}/publish", json={"platform": "youtube", "title": "t"}).json()
    app.state.publisher.process(post["id"])
    init = google.find("POST", "https://www.googleapis.com/upload/")[0]
    assert init.headers["Authorization"] == "Bearer access-2"
    assert db.account(1, "youtube")["expires_at"] > time.time()


def test_upload_error_is_shown_and_retry_allowed(app, client, google):
    connect(client)
    google.fail_upload = True
    job_id = finished_job(app, client)
    post = client.post(f"/api/videos/{job_id}/publish", json={"platform": "youtube", "title": "t"}).json()
    app.state.publisher.process(post["id"])
    failed = client.get(f"/api/videos/{job_id}").json()["posts"][0]
    assert failed["status"] == "failed" and "quotaExceeded" in failed["error"]
    google.fail_upload = False
    assert client.post(f"/api/videos/{job_id}/publish", json={"platform": "youtube", "title": "t"}).status_code == 202


def test_publish_guards(app, client):
    job_id = finished_job(app, client)
    body = {"platform": "youtube", "title": "t"}
    assert client.post(f"/api/videos/{job_id}/publish", json=body).status_code == 409  # not connected
    connect(client)
    assert client.post(f"/api/videos/{job_id}/publish", json={**body, "platform": "tiktok"}).status_code == 400
    assert client.post(f"/api/videos/{job_id}/publish", json={**body, "title": " "}).status_code == 400
    assert client.post(f"/api/videos/{job_id}/publish", json={**body, "privacy": "secret"}).status_code == 400
    pending = client.post("/api/videos", files={"file": ("b.mp4", b"x", "video/mp4")}).json()
    assert client.post(f"/api/videos/{pending['id']}/publish", json=body).status_code == 409


def test_disconnect_revokes_and_forgets(app, client, google):
    connect(client)
    assert client.delete("/api/accounts/youtube").json() == {"ok": True}
    assert google.find("POST", "https://oauth2.googleapis.com/revoke")
    assert client.get("/api/accounts").json()["youtube"]["connected"] is False


def test_clean_tags_respects_budget():
    assert clean_tags(["#a", "b<c>", ""]) == ["a", "b‹c›"]
    assert sum(len(t) + 1 for t in clean_tags(["x" * 50] * 20)) <= 450
