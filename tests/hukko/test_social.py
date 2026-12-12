import time
from urllib.parse import parse_qs, urlsplit

import pytest

from accounts.models import Event
from reelpilot.web.platforms import Connected, PlatformError, Published, Tokens
from social.registry import set_platforms
from studio.models import Job, Post, SocialAccount

pytestmark = pytest.mark.django_db


class FakeYouTube:
    key, label, refresh_margin = "youtube", "YouTube", 300

    def __init__(self):
        self.published, self.revoked, self.refreshed, self.fail = [], [], 0, None

    def auth_url(self, state):
        return f"https://accounts.example/auth?state={state}"

    def connect(self, code):
        if code == "bad":
            raise PlatformError("denied")
        return Connected("Мой канал", "UC123", Tokens("acc-token", "ref-token", time.time() + 3600))

    def refresh(self, tokens):
        self.refreshed += 1
        return Tokens("new-acc", None, time.time() + 3600)

    def validate(self, meta):
        if len(meta.title) > 100:
            raise ValueError("Название длиннее 100 символов")

    def publish(self, tokens, account_id, path, meta):
        if self.fail:
            raise PlatformError(self.fail)
        self.published.append((tokens.access_token, account_id, path.read_bytes(), meta.title, meta.tags))
        return Published("vid1", "https://youtu.be/vid1")

    def revoke(self, tokens):
        self.revoked.append(tokens.access_token)


@pytest.fixture
def yt():
    p = FakeYouTube()
    set_platforms({"youtube": p})
    yield p
    set_platforms(None)


@pytest.fixture
def connected(authed, api, yt):
    url = authed.post("/api/accounts/youtube/connect").data["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    res = api.get("/oauth/youtube/callback", {"code": "ok", "state": state})
    assert res.status_code == 302 and res["Location"].endswith("/settings?youtube=connected")
    return SocialAccount.objects.get(platform="youtube")


@pytest.fixture
def done_job(user, tmp_path):
    out = tmp_path / "reel.mp4"
    out.write_bytes(b"reel-bytes")
    return Job.objects.create(user=user, status="done", source_name="s", input_path="/i", output_path=str(out),
                              result={"hook": {"hashtags": ["#reels"]}, "output_seconds": 20})


def test_accounts_list(authed, yt):
    data = authed.get("/api/accounts").data
    assert data["youtube"] == {"available": True, "connected": False, "name": None}
    assert data["tiktok"]["available"] is False


def test_oauth_connect_stores_encrypted_tokens(connected, authed):
    assert connected.name == "Мой канал" and connected.external_id == "UC123"
    assert "acc-token" not in connected.access_token
    assert authed.get("/api/accounts").data["youtube"]["connected"] is True
    assert Event.objects.filter(kind="account_connected").exists()


def test_oauth_callback_rejects_forged_state_and_errors(api, authed, yt):
    assert api.get("/oauth/youtube/callback", {"code": "ok", "state": "forged"})["Location"].endswith("=expired")
    url = authed.post("/api/accounts/youtube/connect").data["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    assert api.get("/oauth/youtube/callback", {"code": "bad", "state": state})["Location"].endswith("=error")
    assert api.get("/oauth/youtube/callback", {"error": "access_denied", "state": state})["Location"].endswith("=denied")
    assert not SocialAccount.objects.exists()


def test_publish_flow(connected, authed, done_job, yt, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        res = authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube", "title": "Мой ролик"},
                          format="json")
    assert res.status_code == 202
    post = Post.objects.get(pk=res.data["id"])
    assert post.status == "published" and post.url == "https://youtu.be/vid1"
    assert yt.published == [("acc-token", "UC123", b"reel-bytes", "Мой ролик", ["#reels"])]
    again = authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube"}, format="json")
    assert again.status_code == 409
    assert authed.get(f"/api/videos/{done_job.id}").data["posts"][0]["status"] == "published"


def test_publish_checks(authed, done_job, yt, user):
    assert authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube"},
                       format="json").status_code == 409            # not connected
    assert authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "tiktok"},
                       format="json").status_code == 400            # not configured
    pending = Job.objects.create(user=user, source_name="s", input_path="/i", output_path="/o")
    assert authed.post(f"/api/videos/{pending.id}/publish", {"platform": "youtube"},
                       format="json").status_code == 409


def test_publish_failure_is_reported(connected, authed, done_job, yt, django_capture_on_commit_callbacks):
    yt.fail = "Квота YouTube исчерпана"
    with django_capture_on_commit_callbacks(execute=True):
        res = authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube"}, format="json")
    post = Post.objects.get(pk=res.data["id"])
    assert post.status == "failed" and "Квота" in post.error
    yt.fail = None
    with django_capture_on_commit_callbacks(execute=True):    # a failed post can be sent again
        assert authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube"},
                           format="json").status_code == 202


def test_expired_token_is_refreshed(connected, authed, done_job, yt, django_capture_on_commit_callbacks):
    SocialAccount.objects.filter(pk=connected.pk).update(expires_at=time.time() - 10)
    with django_capture_on_commit_callbacks(execute=True):
        authed.post(f"/api/videos/{done_job.id}/publish", {"platform": "youtube"}, format="json")
    assert yt.refreshed == 1 and yt.published[0][0] == "new-acc"
    connected.refresh_from_db()
    assert connected.refresh_token and connected.expires_at > time.time()   # old refresh token kept


def test_disconnect_revokes(connected, authed, yt):
    assert authed.delete("/api/accounts/youtube").status_code == 200
    assert yt.revoked == ["acc-token"] and not SocialAccount.objects.exists()


def test_tiktok_media_link_must_be_signed(api):
    assert api.get("/media/tiktok/abc", {"expires": int(time.time()) + 60, "sig": "x"}).status_code == 404
