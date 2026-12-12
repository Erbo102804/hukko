"""Age gate (18+), two-factor sign-in (TOTP + backup codes) and the adult-content check of uploads."""
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from conftest import needs_ffmpeg
from reelpilot.web import auth, twofa
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.moderation import REFUSAL, sample_times
from test_web import fake_picker, fake_transcriber


@pytest.fixture
def make_app(tmp_path):
    def build(moderator=None):
        settings = Settings(data_dir=tmp_path, secret_key="k" * 32, webhook_secret="whsec_test")
        return create_app(settings, fake_transcriber, fake_picker, start_worker=False, moderator=moderator)
    return build


def signup(c, born="1990-01-01", email="a@example.com"):
    return c.post("/api/signup", json={"email": email, "password": "secret123", "birth_date": born})


# --- age ---
def test_birth_date_rules():
    today = date(2026, 12, 10)
    assert auth.check_birth_date("2008-12-10", today) == "2008-12-10"      # 18 today
    with pytest.raises(ValueError, match="18"):
        auth.check_birth_date("2008-12-11", today)                         # 18 tomorrow
    for bad in ("", None, "10.12.1990", "2030-01-01", "1800-01-01"):
        with pytest.raises(ValueError):
            auth.check_birth_date(bad, today)


def test_signup_refuses_minors_and_missing_birth_date(make_app):
    c = TestClient(make_app())
    r = signup(c, born=f"{date.today().year - 15}-01-01")
    assert r.status_code == 400 and "18" in r.json()["detail"]
    assert c.post("/api/signup", json={"email": "b@example.com", "password": "secret123"}).status_code == 400
    assert signup(c).status_code == 200
    assert c.app.state.db.user_by_email("a@example.com")["birth_date"] == "1990-01-01"


# --- two-factor ---
def test_totp_matches_rfc6238_vector():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"   # base32 of "12345678901234567890"
    assert twofa.code_at(secret, 59 // 30) == "287082"
    assert twofa.verify(secret, "287082", now=59) == 1
    assert twofa.verify(secret, "287082", last_step=1, now=59) is None     # already used
    assert twofa.verify(secret, "000000", now=59) is None


def test_two_factor_sign_in_flow(make_app):
    app = make_app()
    c = TestClient(app)
    signup(c)
    assert c.get("/api/2fa").json()["enabled"] is False
    setup = c.post("/api/2fa/setup").json()
    assert setup["uri"].startswith("otpauth://totp/Hukko:") and "<svg" in setup["qr"]
    assert c.post("/api/2fa/enable", json={"code": "000000"}).status_code == 400
    step = int(time.time() // 30)
    on = c.post("/api/2fa/enable", json={"code": twofa.code_at(setup["secret"], step)}).json()
    assert on["enabled"] and len(on["backup_codes"]) == twofa.BACKUP_COUNT
    c.post("/api/logout")

    creds = {"email": "a@example.com", "password": "secret123"}
    r = c.post("/api/login", json=creds)
    assert r.status_code == 401 and r.headers["X-Need-2FA"] == "1"
    assert c.get("/api/me").status_code == 401
    # the code that turned 2FA on is spent; the next one works once
    assert c.post("/api/login", json={**creds, "code": twofa.code_at(setup["secret"], step)}).status_code == 401
    nxt = twofa.code_at(setup["secret"], step + 1)
    assert c.post("/api/login", json={**creds, "code": nxt}).status_code == 200
    c.post("/api/logout")
    assert c.post("/api/login", json={**creds, "code": nxt}).status_code == 401
    backup = on["backup_codes"][0]
    assert c.post("/api/login", json={**creds, "code": backup}).status_code == 200
    assert c.get("/api/2fa").json()["backup_left"] == twofa.BACKUP_COUNT - 1
    c.post("/api/logout")
    assert c.post("/api/login", json={**creds, "code": backup}).status_code == 401

    assert c.post("/api/login", json={**creds, "code": on["backup_codes"][1]}).status_code == 200
    assert c.post("/api/2fa/disable", json={"password": "wrong-pass", "code": on["backup_codes"][2]}).status_code == 400
    assert c.post("/api/2fa/disable", json={"password": "secret123", "code": "111111"}).status_code == 400
    assert c.post("/api/2fa/disable", json={"password": "secret123", "code": on["backup_codes"][2]}).json() == {"enabled": False}
    c.post("/api/logout")
    assert c.post("/api/login", json=creds).status_code == 200
    stored = app.state.db.user_by_email("a@example.com")
    assert stored["totp_secret"] is None and stored["totp_on"] == 0


def test_totp_secret_is_stored_encrypted(make_app):
    app = make_app()
    c = TestClient(app)
    signup(c)
    secret = c.post("/api/2fa/setup").json()["secret"]
    assert secret not in (app.state.db.user_by_email("a@example.com")["totp_secret"] or "")


# --- adult content ---
def test_sample_times_spread_over_all_clips():
    picks = sample_times([4.0, 4.0], count=4)
    assert picks == [(0, 1.0), (0, 3.0), (1, 1.0), (1, 3.0)]
    assert sample_times([0.0]) == []


@needs_ffmpeg
def test_adult_upload_is_refused_and_erased(make_app, talking_video):
    seen = []

    def moderator(paths):
        seen.append(paths)
        return "nudity"

    app = make_app(moderator)
    c = TestClient(app)
    signup(c)
    job = c.post("/api/videos", files={"file": ("clip.mp4", talking_video.read_bytes(), "video/mp4")}).json()
    app.state.worker.process(job["id"])
    done = c.get(f"/api/videos/{job['id']}").json()
    assert done["status"] == "failed" and done["error"] == REFUSAL
    assert len(seen) == 1 and not seen[0][0].exists()


@needs_ffmpeg
def test_clean_upload_passes_and_broken_check_does_not_block(make_app, talking_video):
    def broken(paths):
        raise RuntimeError("api down")

    for moderator in (lambda paths: None, broken):
        app = make_app(moderator)
        c = TestClient(app)
        signup(c, email=f"u{id(moderator)}@example.com")
        job = c.post("/api/videos", files={"file": ("clip.mp4", talking_video.read_bytes(), "video/mp4")}).json()
        app.state.worker.process(job["id"])
        assert c.get(f"/api/videos/{job['id']}").json()["status"] == "done"
