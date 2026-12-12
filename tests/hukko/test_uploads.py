import json

import pytest

from studio import tasks
from studio.engine import Toolkit, set_toolkit
from studio.models import Job

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    class R:
        def to_json(self):
            return {}

    def edit_video(src, out, options, **kw):
        out.write_bytes(src.read_bytes())
        return R()

    monkeypatch.setattr(tasks, "edit_video", edit_video)
    set_toolkit(Toolkit(transcriber=object()))
    yield
    set_toolkit(None)


def send(api, upload_id, offset, data):
    return api.generic("PUT", f"/api/uploads/{upload_id}?offset={offset}", data,
                       content_type="application/octet-stream")


def test_upload_in_pieces_then_edit(authed, django_capture_on_commit_callbacks):
    content = b"A" * 10 + b"B" * 10
    start = authed.post("/api/uploads", {"name": "phone.MOV", "size": len(content)}, format="json")
    assert start.status_code == 201
    uid = start.data["id"]
    assert send(authed, uid, 0, content[:10]).data == {"offset": 10, "done": False}
    wrong = send(authed, uid, 0, content[10:])
    assert wrong.status_code == 409 and wrong.data["offset"] == 10       # resume from the server's offset
    assert send(authed, uid, 10, content[10:]).data == {"offset": 20, "done": True}
    with django_capture_on_commit_callbacks(execute=True):
        res = authed.post("/api/videos", {"uploads": json.dumps([uid])}, format="multipart")
    assert res.status_code == 201
    job = Job.objects.get(pk=res.data["id"])
    assert job.status == "done" and job.source_name == "phone.MOV"
    with open(job.output_path, "rb") as f:
        assert f.read() == content


def test_unfinished_or_foreign_upload_is_refused(authed, api, django_user_model):
    uid = authed.post("/api/uploads", {"name": "a.mp4", "size": 100}, format="json").data["id"]
    send(authed, uid, 0, b"x" * 10)
    res = authed.post("/api/videos", {"uploads": json.dumps([uid])}, format="multipart")
    assert res.status_code == 400 and "не до конца" in res.data["detail"]
    assert authed.post("/api/videos", {"uploads": json.dumps(["0" * 32])}, format="multipart").status_code == 404
    assert authed.post("/api/uploads", {"name": "a.exe", "size": 10}, format="json").status_code == 400
    assert send(authed, uid, 10, b"x" * 200).status_code == 413
