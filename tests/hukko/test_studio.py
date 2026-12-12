from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.models import Event
from studio import tasks
from studio.engine import Toolkit, set_toolkit
from studio.models import Job

pytestmark = pytest.mark.django_db


class FakeResult:
    def to_json(self):
        return {"duration": 12.5, "output": "/secret/path.mp4", "hook": "Смотри"}


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    calls = []

    def edit_video(src, out, options, **kw):
        calls.append(src)
        out.write_bytes(b"reel")
        return FakeResult()

    monkeypatch.setattr(tasks, "edit_video", edit_video)
    set_toolkit(Toolkit(transcriber=object()))
    yield calls
    set_toolkit(None)


def video(name="take.mp4"):
    return SimpleUploadedFile(name, b"fake video bytes", content_type="video/mp4")


def upload(api, capture, **form):
    with capture(execute=True):
        return api.post("/api/videos", {"file": video(), "edit_style": "classic", **form}, format="multipart")


def test_upload_queues_and_edits(authed, django_capture_on_commit_callbacks, fake_engine):
    res = upload(authed, django_capture_on_commit_callbacks)
    assert res.status_code == 201
    job = authed.get(f"/api/videos/{res.data['id']}").data
    assert job["status"] == "done"
    assert job["result"]["hook"] == "Смотри" and "output" not in job["result"]
    assert len(fake_engine) == 1
    assert authed.get("/api/me").data["used"] == 1
    file = authed.get(f"/api/videos/{res.data['id']}/file")
    assert file.status_code == 200 and b"".join(file.streaming_content) == b"reel"


def test_upload_validation(authed):
    assert authed.post("/api/videos", {}, format="multipart").status_code == 400
    bad = authed.post("/api/videos", {"file": video("x.exe")}, format="multipart")
    assert bad.status_code == 400 and "Формат" in bad.data["detail"]
    style = authed.post("/api/videos", {"file": video(), "edit_style": "nope"}, format="multipart")
    assert style.status_code == 400


def test_quota(authed, user, django_capture_on_commit_callbacks):
    for _ in range(3):
        assert upload(authed, django_capture_on_commit_callbacks).status_code == 201
    res = upload(authed, django_capture_on_commit_callbacks)
    assert res.status_code == 402


def test_other_users_job_is_hidden(authed, django_user_model, api):
    other = django_user_model.objects.create_user("x@y.co", "password123")
    job = Job.objects.create(user=other, source_name="s", input_path="/i", output_path="/o")
    assert authed.get(f"/api/videos/{job.id}").status_code == 404
    assert authed.get("/api/videos/../../etc").status_code == 404


def test_delete_and_reedit(authed, django_capture_on_commit_callbacks, settings, fake_engine):
    job_id = upload(authed, django_capture_on_commit_callbacks).data["id"]
    with django_capture_on_commit_callbacks(execute=True):
        res = authed.post(f"/api/videos/{job_id}/reedit", {"edit_style": "classic"}, format="json")
    assert res.status_code == 200 and len(fake_engine) == 2
    assert authed.delete(f"/api/videos/{job_id}").status_code == 200
    assert not (settings.MEDIA_ROOT / str(Job.objects.get(pk=job_id).user_id) / job_id).exists()
    assert authed.get(f"/api/videos/{job_id}").status_code == 404
    assert authed.get("/api/me").data["used"] == 1            # deleted reels still count


def test_adult_upload_is_refused_and_erased(authed, django_capture_on_commit_callbacks, fake_engine):
    set_toolkit(Toolkit(transcriber=object(), moderator=lambda paths: "nudity"))
    job_id = upload(authed, django_capture_on_commit_callbacks).data["id"]
    job = Job.objects.get(pk=job_id)
    assert job.status == "failed" and "18+" in job.error
    assert not Path(job.input_path).exists()
    assert fake_engine == []
    assert Event.objects.filter(kind="upload_refused_adult").exists()


def test_broken_moderator_lets_upload_through(authed, django_capture_on_commit_callbacks):
    def broken(paths):
        raise RuntimeError("credit balance is too low")

    set_toolkit(Toolkit(transcriber=object(), moderator=broken))
    job_id = upload(authed, django_capture_on_commit_callbacks).data["id"]
    assert Job.objects.get(pk=job_id).status == "done"


def test_public_lists(api):
    assert api.get("/api/styles").status_code == 200
    plans = api.get("/api/plans").data
    assert {p["id"] for p in plans} == {"free", "creator", "pro"}
