import json

import pytest
from django.core.management import CommandError, call_command

from accounts.models import Event, User
from reelpilot.web import auth
from reelpilot.web.db import Database
from studio.models import Job, Post, SocialAccount, Strategy

pytestmark = pytest.mark.django_db


@pytest.fixture
def legacy(tmp_path):
    db = Database(tmp_path / "reelpilot.db")
    uid = db.create_user("old@user.kz", auth.hash_password("oldsecret1"), "1990-02-02")
    db.execute("UPDATE users SET plan = 'creator', created_at = 1700000000 WHERE id = ?", (uid,))
    db.create_job({"id": "a" * 32, "user_id": uid, "source_name": "talk.mp4", "input_path": "/u/1/a/source.mp4",
                   "output_path": "/u/1/a/reel.mp4", "edit_style": "cinema", "broll": {"on": False, "hints": []}})
    db.update_job("a" * 32, status="done", result=json.dumps({"output_seconds": 21, "hook": {"title": "Хук"}}))
    db.save_account(uid, "youtube", "Канал", "enc-access", "enc-refresh", 1800000000.0, "UC1")
    db.create_post({"id": "p" * 32, "job_id": "a" * 32, "user_id": uid, "platform": "youtube", "title": "T",
                    "description": "", "privacy": "public", "options": json.dumps({"share_to_feed": True})})
    db.update_post("p" * 32, status="published", url="https://youtu.be/x")
    db.save_strategy(uid, "UC1", "business", {"ideas": [1]})
    db.log_event(uid, "signup", {})
    db.log_event(None, "user_deleted", {})
    return tmp_path / "reelpilot.db", uid


def test_import_keeps_everything(legacy, api, django_user_model):
    path, uid = legacy
    call_command("import_legacy", str(path))
    u = User.objects.get(pk=uid)
    assert u.email == "old@user.kz" and u.plan == "creator" and str(u.birth_date) == "1990-02-02"
    assert u.created_at.timestamp() == 1700000000
    job = Job.objects.get(pk="a" * 32)
    assert job.status == "done" and job.result["hook"]["title"] == "Хук" and job.edit_style == "cinema"
    assert job.broll == {"on": False, "hints": []} and job.created_at.year >= 2026
    acc = SocialAccount.objects.get(user=u, platform="youtube")
    assert acc.access_token == "enc-access" and acc.external_id == "UC1"
    assert Post.objects.get(pk="p" * 32).url == "https://youtu.be/x"
    assert Strategy.objects.get(user=u).data == {"ideas": [1]}
    assert Event.objects.count() == 2
    # the old password works through the new API and is upgraded
    res = api.post("/api/auth/login", {"email": "old@user.kz", "password": "oldsecret1"}, format="json")
    assert res.status_code == 200
    u.refresh_from_db()
    assert u.password.startswith("pbkdf2_sha256$")
    # new users get fresh ids after the imported ones
    assert django_user_model.objects.create_user("new@user.kz", "password123").pk > uid


def test_import_refuses_twice(legacy):
    call_command("import_legacy", str(legacy[0]))
    with pytest.raises(CommandError):
        call_command("import_legacy", str(legacy[0]))
