import json
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.tiktok import TikTok


def test_tiktok_direct_post(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, secret_key="test" * 10)
    tt = TikTok("key", "secret", "https://example.com/oauth/tiktok/callback",
                "https://example.com")
    app = create_app(settings, lambda *_: ([], None), start_worker=False, platforms=[tt])
    client = TestClient(app)
    db = app.state.db
    init_calls = []

    def fake_post(url, *, headers, data, json, timeout):
        if url.endswith("oauth/token/"):
            assert data["code"] == "one-time-code"
            body = {"access_token": "access", "refresh_token": "refresh",
                    "expires_in": 3600, "open_id": "creator"}
            return httpx.Response(200, json=body)
        assert headers == {"Authorization": "Bearer access"}
        if url.endswith("creator_info/query/"):
            body = {"creator_nickname": "Автор", "creator_username": "author",
                    "privacy_level_options": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"],
                    "max_video_post_duration_sec": 60, "comment_disabled": False,
                    "duet_disabled": True, "stitch_disabled": True}
        elif url.endswith("video/init/"):
            assert json["post_info"]["disable_comment"] is False
            assert json["post_info"]["disable_duet"] is True
            assert json["source_info"]["source"] == "PULL_FROM_URL"
            media = urlsplit(json["source_info"]["video_url"])
            assert media.scheme == "https"
            assert client.get(media.path + "?" + media.query + "x").status_code == 404
            media_response = TestClient(app).get(media.path + "?" + media.query)
            assert media_response.content == b"video"
            init_calls.append(media.path + "?" + media.query)
            body = {"publish_id": "publish-id"}
        else:
            assert url.endswith("status/fetch/")
            assert json == {"publish_id": "publish-id"}
            body = {"status": "PUBLISH_COMPLETE"}
        return httpx.Response(200, json={"data": body, "error": {"code": "ok"}})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert client.post("/api/signup", json={"email": "author@example.com",
                                            "password": "test-password", "birth_date": "1990-01-01"}).status_code == 200
    redirect = client.get("/oauth/tiktok/start", follow_redirects=False)
    params = parse_qs(urlsplit(redirect.headers["location"]).query)
    assert params["scope"] == ["video.publish"]
    assert client.get("/oauth/tiktok/callback", params={
        "state": params["state"][0], "code": "one-time-code",
    }, follow_redirects=False).headers["location"] == "/app?tiktok=connected"
    creator = client.get("/api/accounts/tiktok/creator").json()
    assert creator["privacy"] == {"SELF_ONLY": "Только я"}

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    job = "a" * 32
    db.create_job({"id": job, "user_id": 1, "source_name": "video.mp4",
                   "input_path": str(video), "output_path": str(video)})
    db.update_job(job, status="done", result=json.dumps({"output_seconds": 30}))
    route = f"/api/videos/{job}/publish"
    payload = {"platform": "tiktok", "description": "Подпись", "privacy": "SELF_ONLY",
               "comment": True}
    assert client.post(route, json=payload).status_code == 400
    payload["tiktok_consent"] = True
    assert client.post(route, json={**payload, "duet": True}).status_code == 400
    db.update_job(job, result=json.dumps({"output_seconds": 61}))
    assert client.post(route, json=payload).status_code == 400
    db.update_job(job, result=json.dumps({"output_seconds": 30}))
    response = client.post(route, json=payload)
    assert response.status_code == 202, response.text
    assert client.post(route, json=payload).status_code == 409
    app.state.publisher.process(response.json()["id"])
    post = client.get(f"/api/videos/{job}").json()["posts"][0]
    assert post["status"] == "published"
    assert post["url"] is None
    assert len(init_calls) == 1
    assert client.get(init_calls[0]).status_code == 404
