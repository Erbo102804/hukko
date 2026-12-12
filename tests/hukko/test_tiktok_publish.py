import time

import pytest

from reelpilot.web.platforms import Tokens
from reelpilot.web.tiktok import TikTok
from social.registry import set_platforms
from studio.models import Job, Post, SocialAccount
from accounts.twofactor import box

pytestmark = pytest.mark.django_db


class FakeTikTok(TikTok):
    def __init__(self, final):
        super().__init__("key", "secret", "https://hukko.app/oauth/tiktok/callback", "https://hukko.app")
        self.final, self.started, self.polls = final, [], 0

    def refresh(self, tokens):
        return tokens

    def creator(self, tokens):
        return {"username": "hukko_user", "privacy_options": ["PUBLIC_TO_EVERYONE"], "disabled": [],
                "max_seconds": 600}

    def validate(self, meta):
        pass

    def validate_post(self, info, privacy, options, seconds):
        pass

    def start_post(self, tokens, meta, options, url):
        self.started.append(url)
        return "pub-1"

    def status(self, tokens, publish_id):
        self.polls += 1
        if self.polls < 2:
            return {"status": "PROCESSING_UPLOAD"}
        return self.final


@pytest.fixture
def setup(user, tmp_path):
    out = tmp_path / "reel.mp4"
    out.write_bytes(b"reel")
    b = box()
    SocialAccount.objects.create(user=user, platform="tiktok", name="@hukko_user", external_id="open-1",
                                 access_token=b.seal("t"), refresh_token=b.seal("r"), expires_at=time.time() + 9999)
    return Job.objects.create(user=user, status="done", source_name="s", input_path="/i", output_path=str(out),
                              result={"output_seconds": 20})


def publish(authed, job, capture):
    with capture(execute=True):
        return authed.post(f"/api/videos/{job.id}/publish",
                           {"platform": "tiktok", "privacy": "PUBLIC_TO_EVERYONE", "tiktok_consent": True},
                           format="json")


def test_tiktok_publishes_after_polling(authed, setup, django_capture_on_commit_callbacks, api):
    tt = FakeTikTok({"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [7012345]})
    set_platforms({"tiktok": tt})
    try:
        res = publish(authed, setup, django_capture_on_commit_callbacks)
        assert res.status_code == 202
        post = Post.objects.get(pk=res.data["id"])
        assert post.status == "published" and tt.polls == 2 and len(tt.started) == 1
        assert post.url == "https://www.tiktok.com/@hukko_user/video/7012345"
        assert tt.started[0].startswith(f"https://hukko.app/media/tiktok/{post.id}?expires=")
    finally:
        set_platforms(None)


def test_tiktok_needs_consent_and_reports_rejection(authed, setup, django_capture_on_commit_callbacks):
    tt = FakeTikTok({"status": "FAILED", "fail_reason": "spam_risk"})
    set_platforms({"tiktok": tt})
    try:
        no = authed.post(f"/api/videos/{setup.id}/publish", {"platform": "tiktok"}, format="json")
        assert no.status_code == 400
        res = publish(authed, setup, django_capture_on_commit_callbacks)
        post = Post.objects.get(pk=res.data["id"])
        assert post.status == "failed" and "spam_risk" in post.error
    finally:
        set_platforms(None)


def test_signed_media_link_serves_reel_while_uploading(authed, setup, api, user):
    from social.tasks import media_query

    post = Post.objects.create(job=setup, user=user, platform="tiktok", status="uploading", title="", privacy="x")
    q = media_query(post.id, int(time.time()) + 600)
    res = api.get(f"/media/tiktok/{post.id}?{q}")
    assert res.status_code == 200 and b"".join(res.streaming_content) == b"reel"
    Post.objects.filter(pk=post.pk).update(status="published")
    assert api.get(f"/media/tiktok/{post.id}?{q}").status_code == 404
