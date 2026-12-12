import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import needs_ffmpeg
from reelpilot.engine.models import HookChoice, Word
from reelpilot.web import auth
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings

SECRET = "whsec_test"


def fake_transcriber(path, language):
    return [Word(0.2, 0.7, "Привет"), Word(0.8, 1.3, "всем"), Word(3.8, 4.5, "смотрите")], "ru"


def fake_picker(words, max_seconds):
    return HookChoice(3.8, 4.5, "интрига", "Смотри до конца", ["reels"])


@pytest.fixture
def app(tmp_path):
    settings = Settings(
        data_dir=tmp_path, secret_key="k" * 32, webhook_secret=SECRET,
        paddle_client_token="test_clienttoken",
        plan_prices={"creator": "pri_creator", "creator_year": "pri_creator_y"},
    )
    return create_app(settings, fake_transcriber, fake_picker, start_worker=False)


def client_for(app, email="a@example.com"):
    c = TestClient(app)
    r = c.post("/api/signup", json={"email": email, "password": "secret123", "birth_date": "1990-01-01"})
    assert r.status_code == 200, r.text
    return c


def upload(c, name="clip.mp4", data=b"x", lang=""):
    return c.post("/api/videos", files={"file": (name, data, "video/mp4")}, data={"language": lang})


def signed(body: dict, ts: int | None = None):
    raw = json.dumps(body).encode()
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(SECRET.encode(), f"{ts}:".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"Paddle-Signature": f"ts={ts};h1={sig}", "Content-Type": "application/json"}


def test_signup_login_logout_flow(app):
    c = client_for(app)
    me = c.get("/api/me").json()
    assert me["plan"] == "free" and me["left"] == 3
    assert c.post("/api/signup", json={"email": "A@example.com", "password": "secret123", "birth_date": "1990-01-01"}).status_code == 409
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login", json={"email": "a@example.com", "password": "wrong-pass"}).status_code == 401
    assert c.post("/api/login", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"}).status_code == 200


def test_signup_validates_input(app):
    c = TestClient(app)
    assert c.post("/api/signup", json={"email": "nope", "password": "secret123", "birth_date": "1990-01-01"}).status_code == 400
    assert c.post("/api/signup", json={"email": "b@example.com", "password": "short"}).status_code == 400


def test_tampered_session_is_rejected():
    token = auth.make_session("s", 1)
    uid, exp, sig = token.split(".")
    assert auth.read_session("s", token) == 1
    assert auth.read_session("s", f"2.{exp}.{sig}") is None
    assert auth.read_session("s", token, now=float(exp) + 1) is None


def test_upload_rejects_non_video_and_bad_language(app):
    c = client_for(app)
    assert upload(c, "notes.txt").status_code == 400
    assert upload(c, lang="xx").status_code == 400
    assert c.get("/api/videos").json() == []


def test_free_plan_quota(app):
    c = client_for(app)
    for _ in range(3):
        assert upload(c).status_code == 201
    assert upload(c).status_code == 402


@needs_ffmpeg
def test_upload_process_and_download(app, talking_video):
    c = client_for(app)
    job = upload(c, "my talk.mov", talking_video.read_bytes(), "ru").json()
    assert job["status"] == "queued"
    app.state.worker.process(job["id"])

    done = c.get(f"/api/videos/{job['id']}").json()
    assert done["status"] == "done", done["error"]
    assert done["result"]["hook"]["caption"] == "Смотри до конца"
    assert "output" not in done["result"]
    r = c.get(f"/api/videos/{job['id']}/file?download=1")
    assert r.status_code == 200 and r.content[4:8] == b"ftyp"
    assert "my%20talk_reel.mp4" in r.headers["content-disposition"]

    other = client_for(app, "b@example.com")
    assert other.get(f"/api/videos/{job['id']}").status_code == 404
    assert other.get(f"/api/videos/{job['id']}/file").status_code == 404


def test_failed_edit_is_reported(app):
    c = client_for(app)
    job = upload(c, data=b"not a real video").json()
    app.state.worker.process(job["id"])
    failed = c.get(f"/api/videos/{job['id']}").json()
    assert failed["status"] == "failed" and failed["error"]


def test_checkout_page_opens_paddle_with_user_id(app):
    c = client_for(app)
    assert c.get("/api/me").json()["can_upgrade"] == ["creator"]
    r = c.get("/billing/checkout/creator")
    assert r.status_code == 200 and "cdn.paddle.com/paddle/v2/paddle.js" in r.text
    cfg = json.loads(r.text.split("const cfg = ")[1].split(";\n")[0])
    assert cfg == {"token": "test_clienttoken", "price": "pri_creator", "email": "a@example.com",
                   "user": "1", "env": "sandbox", "success": "http://localhost:8000/app?paid=creator"}
    assert c.get("/billing/checkout/pro").status_code == 404
    assert c.get("/api/me").json()["periods"] == {"creator": ["month", "year"]}
    yearly = c.get("/billing/checkout/creator?period=year")
    assert yearly.status_code == 200 and "$190 в год" in yearly.text and '"price": "pri_creator_y"' in yearly.text
    assert c.get("/billing/checkout/creator?period=week").status_code == 404
    plans = {p["id"]: p for p in c.get("/api/plans").json()}
    assert plans["creator"]["price_year_usd"] == 190 and plans["creator"]["year_discount"] == 17


def test_webhook_requires_valid_fresh_signature(app):
    c = TestClient(app)
    raw, headers = signed({"event_type": "subscription.created"})
    headers["Paddle-Signature"] = headers["Paddle-Signature"].split(";h1=")[0] + ";h1=" + "0" * 64
    assert c.post("/api/billing/webhook", content=raw, headers=headers).status_code == 401
    raw, headers = signed({"event_type": "subscription.created"}, ts=int(time.time()) - 3600)
    assert c.post("/api/billing/webhook", content=raw, headers=headers).status_code == 401


def test_webhook_upgrades_and_downgrades_plan(app):
    c = client_for(app)

    def send(status, price="pri_creator", user="1"):
        body = {"event_type": "subscription.updated",
                "data": {"id": "sub_1", "status": status, "custom_data": {"user_id": user},
                         "items": [{"price": {"id": price}}]}}
        raw, headers = signed(body)
        return c.post("/api/billing/webhook", content=raw, headers=headers).json()["result"]

    assert send("active") == "creator"
    assert c.get("/api/me").json()["limit"] == 30
    assert send("past_due") == "creator"
    assert send("canceled") == "free"
    assert c.get("/api/me").json()["limit"] == 3
    assert send("active", price="pri_creator_y") == "creator"          # yearly price, same plan
    assert send("active", price="pri_unknown") == "free"
    assert send("active", user="99") == "no_user"


@needs_ffmpeg
def test_story_style_survives_queue_and_skips_teaser(app, talking_video):
    c = client_for(app)
    files = {"file": ("talk.mp4", talking_video.read_bytes(), "video/mp4")}
    assert c.post("/api/videos", files=files, data={"edit_style": "invalid"}).status_code == 400
    assert c.get("/api/videos").json() == []
    response = c.post("/api/videos", files=files, data={"edit_style": "story"})
    assert response.status_code == 201
    job = response.json()
    app.state.worker.process(job["id"])
    done = c.get(f"/api/videos/{job['id']}").json()
    assert (done["edit_style"], done["style_name"]) == ("story", "Рассказ")
    assert done["status"] == "done", done["error"]
    assert done["result"]["hook"] is None


def test_legal_pages_fill_contact_and_escape(tmp_path):
    settings = Settings(data_dir=tmp_path, secret_key="k" * 32, public_url="https://reel.example",
                        support_email="help@reel.example", operator_name="ИП <Тест>")
    c = TestClient(create_app(settings, fake_transcriber, start_worker=False))
    for page in ("privacy", "terms", "data-deletion"):
        r = c.get(f"/{page}")
        assert r.status_code == 200 and "help@reel.example" in r.text and "{{" not in r.text
    assert "ИП &lt;Тест&gt;" in c.get("/privacy").text
    assert c.get("/health").json() == {"ok": True}


def test_delete_me_erases_user_and_files(app):
    c = client_for(app)
    job = upload(c).json()
    db = app.state.db
    folder = db.job(job["id"])["output_path"].rsplit("/", 1)[0]
    import os
    assert os.path.isdir(folder)
    assert c.delete("/api/me").json() == {"ok": True}
    assert not os.path.isdir(folder)
    assert db.user_by_email("a@example.com") is None and db.job(job["id"]) is None
    assert c.get("/api/me").status_code == 401


def test_secure_cookies_default_on_https(monkeypatch, tmp_path):
    monkeypatch.setenv("REELPILOT_DATA", str(tmp_path))
    monkeypatch.delenv("SECURE_COOKIES", raising=False)
    monkeypatch.setenv("PUBLIC_URL", "https://reel.example")
    assert Settings.from_env().secure_cookies is True
    monkeypatch.setenv("PUBLIC_URL", "http://localhost:8000")
    assert Settings.from_env().secure_cookies is False


def test_env_file_loads_without_overriding(tmp_path, monkeypatch):
    from reelpilot.web.config import load_env_file
    env = tmp_path / ".env"
    env.write_text("# comment\nRP_TEST_A=one\nexport RP_TEST_B='two'\nRP_TEST_C=keep\nbad line\n")
    monkeypatch.delenv("RP_TEST_A", raising=False)
    monkeypatch.delenv("RP_TEST_B", raising=False)
    monkeypatch.setenv("RP_TEST_C", "shell")
    assert load_env_file(env) == ["RP_TEST_A", "RP_TEST_B"]
    import os
    assert os.environ["RP_TEST_B"] == "two" and os.environ["RP_TEST_C"] == "shell"


def test_scripts_are_revalidated(app):
    c = TestClient(app)
    assert c.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert "cache-control" not in c.get("/static/styles/hormozi.webp").headers


def test_pages_version_their_scripts(app):
    import re as _re
    html = TestClient(app).get("/app").text
    assert _re.search(r'src="/static/app\.js\?v=[0-9a-f]{10}"', html)
    assert _re.search(r'href="/static/style\.css\?v=[0-9a-f]{10}"', html)


def test_upload_in_pieces_then_edit(app, monkeypatch):
    from reelpilot.web import upload_routes
    monkeypatch.setattr(upload_routes, "PIECE", 4)
    c = client_for(app)
    assert c.post("/api/uploads", json={"name": "notes.txt", "size": 5}).status_code == 400
    assert c.post("/api/uploads", json={"name": "a.mov", "size": 10 ** 12}).status_code == 413
    up = c.post("/api/uploads", json={"name": "IMG_1.MOV", "size": 10}).json()
    assert up["piece"] == 4
    put = lambda off, data: c.put(f"/api/uploads/{up['id']}?offset={off}", content=data)  # noqa: E731
    assert put(0, b"abcd").json() == {"offset": 4, "done": False}
    assert put(0, b"abcd").status_code == 409                       # resume from where the server is
    assert put(4, b"efghij").status_code == 413                     # piece too big
    assert put(4, b"efgh").json()["offset"] == 8
    early = c.post("/api/videos", data={"uploads": json.dumps([up["id"]])})
    assert early.status_code == 400                                  # not finished yet
    assert put(8, b"ij").json() == {"offset": 10, "done": True}
    other = client_for(app, "b@example.com")
    assert other.post("/api/videos", data={"uploads": json.dumps([up["id"]])}).status_code == 404
    job = c.post("/api/videos", data={"uploads": json.dumps([up["id"]]), "edit_style": "classic"})
    assert job.status_code == 201 and job.json()["source_name"] == "IMG_1.MOV"
    src = app.state.db.job(job.json()["id"])["input_path"]
    assert open(src, "rb").read() == b"abcdefghij" and src.endswith("source.mov")
    assert c.post("/api/videos", data={"uploads": json.dumps([up["id"]])}).status_code == 404  # used once


def test_reedit_same_upload_for_free(app):
    c = client_for(app)
    job = upload(c).json()
    assert c.post(f"/api/videos/{job['id']}/reedit", json={}).status_code == 409   # still queued
    app.state.db.update_job(job["id"], status="done", result='{"output_seconds": 1}')
    assert c.post(f"/api/videos/{job['id']}/reedit", json={"edit_style": "nope"}).status_code == 400
    r = c.post(f"/api/videos/{job['id']}/reedit", json={"edit_style": "neon"})
    assert r.status_code == 200 and r.json()["status"] == "queued" and r.json()["edit_style"] == "neon"
    assert r.json()["result"] is None
    assert c.get("/api/me").json()["used"] == 1                       # no extra quota spent
    other = client_for(app, "b@example.com")
    assert other.post(f"/api/videos/{job['id']}/reedit", json={}).status_code == 404
