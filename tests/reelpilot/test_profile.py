import io
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from reelpilot.web import profile_audit, profile_data
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.viral import YouTubeTrends

NOW = datetime(2026, 11, 25, tzinfo=timezone.utc)
UC = "UC" + "a" * 22


def png(color="red", size=(800, 800)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def answer(platform="instagram", score=99):
    parts = [{"key": k, "score": score, "finding": "видно", "fix": "сделать"} for k, *_ in profile_audit.RUBRIC[platform]]
    return {"verdict": "Непонятно, о чём профиль", "parts": parts[1:] + [{"key": "bio", "score": -5, "finding": "x", "fix": "y"}],
            "names": ["Ербол | Продажи", "b", "c", "d"], "bios": ["Помогаю продавать\nБез скриптов", " ", "c" * 400],
            "cta": "Забери гайд ↓", "quick_wins": ["1", "2", "3", "4"]}


def test_finalize_clamps_scores_and_sums_total():
    out = profile_audit.finalize("instagram", answer())
    weights = {k: w for k, _, w, _ in profile_audit.RUBRIC["instagram"]}
    assert [p["key"] for p in out["parts"]] == list(weights)          # rubric order kept
    assert all(p["score"] <= p["max"] for p in out["parts"])
    bio = next(p for p in out["parts"] if p["key"] == "bio")
    assert bio["score"] == 0 and bio["status"] == "bad"
    name = next(p for p in out["parts"] if p["key"] == "name")      # the model skipped it
    assert name["score"] == 0 and name["finding"] == "Нет данных"
    grid = next(p for p in out["parts"] if p["key"] == "grid")
    assert grid["score"] == 15 and grid["status"] == "good"           # 99 clamped to the weight
    assert out["score"] == 100 - weights["bio"] - weights["name"]     # total computed here, not by the model
    assert len(out["names"]) == 3 and len(out["bios"]) == 2 and len(out["bios"][1]) == 150


def test_images_are_shrunk_and_sent_after_labels():
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=png())))
    b64 = profile_data.fetch_image(http, "https://cdn.example/p.jpg")
    assert b64 and max(Image.open(io.BytesIO(__import__("base64").b64decode(b64))).size) == 384
    assert profile_data.fetch_image(http, "http://insecure.example/p.jpg") is None
    blocks = profile_audit.content({"platform": "youtube", "fields": {"name": "Ербол"}, "recent": [],
                                    "images": {"avatar": b64, "banner": b64, "grid": [b64, b64]}})
    kinds = [b["type"] for b in blocks]
    assert kinds == ["text", "text", "image", "text", "image", "text", "image", "image"]
    assert "video thumbnails" in blocks[5]["text"]


def test_auditor_sends_rubric_and_pictures():
    client = MagicMock()
    client.beta.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(answer("youtube", 5)))])
    out = profile_audit.ClaudeProfileAuditor(client)(
        {"platform": "youtube", "fields": {"name": "Ербол"}, "recent": [], "images": {"grid": ["AAAA"]}})
    kw = client.beta.messages.create.call_args.kwargs
    assert "banner" in kw["system"] and "Russian" in kw["system"]
    assert any(b["type"] == "image" for b in kw["messages"][0]["content"])
    assert out["platform"] == "youtube" and out["score"] == 5 * 7 + 0


def youtube_handler(r: httpx.Request) -> httpx.Response:
    path = r.url.path.rsplit("/", 1)[-1]
    if r.url.host == "img.example":
        return httpx.Response(200, content=png())
    if path == "channels":
        return httpx.Response(200, json={"items": [{"id": UC, "snippet": {
            "title": "Ербол о продажах", "customUrl": "@erbol", "description": "Про продажи",
            "thumbnails": {"high": {"url": "https://img.example/avatar.jpg"}}},
            "statistics": {"subscriberCount": "1200", "videoCount": "40"},
            "brandingSettings": {"image": {"bannerExternalUrl": "https://img.example/banner"},
                                 "channel": {"keywords": "продажи"}},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
    if path == "playlistItems":
        return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "a"}}]})
    if path == "videos":
        return httpx.Response(200, json={"items": [{"id": "a", "snippet": {
            "title": "3 ошибки", "publishedAt": "2026-11-20T00:00:00Z",
            "thumbnails": {"high": {"url": "https://img.example/a.jpg"}}}, "statistics": {"viewCount": "900"}}]})
    if path == "playlists":
        return httpx.Response(200, json={"pageInfo": {"totalResults": 3}})
    return httpx.Response(404, json={})


def test_youtube_profile_reads_branding_and_thumbnails():
    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_handler)))
    p = profile_data.youtube_profile(yt, UC, now=NOW)
    assert p["fields"]["handle"] == "@erbol" and p["fields"]["has_banner"] and p["fields"]["playlists"] == 3
    assert p["recent"] == [{"title": "3 ошибки", "views": 900, "days_ago": 5}]
    assert p["images"]["avatar"] and p["images"]["banner"] and len(p["images"]["grid"]) == 1


def make_app(tmp_path, **kw):
    fake = MagicMock(side_effect=lambda profile: profile_audit.finalize(profile["platform"], answer(profile["platform"], 3)))
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, auditor=fake, **kw)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    return app, c, fake


def test_profile_api_youtube_by_search_and_cooldown(tmp_path):
    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_handler)))
    app, c, fake = make_app(tmp_path, viral=yt)
    state = c.get("/api/profile").json()
    assert state == {"available": True, "youtube_search": True, "instagram": None, "youtube": None, "latest": {}}
    assert c.post("/api/profile", json={"platform": "tiktok"}).status_code == 400
    assert c.post("/api/profile", json={"platform": "instagram"}).status_code == 400     # not connected
    assert c.post("/api/profile", json={"platform": "youtube", "channel": "evil"}).status_code == 400
    r = c.post("/api/profile", json={"platform": "youtube", "channel": UC})
    assert r.status_code == 200 and r.json()["data"]["account"] == "Ербол о продажах"
    assert fake.call_args.args[0]["fields"]["subscribers"] == 1200
    assert c.get("/api/profile").json()["latest"]["youtube"]["data"]["score"] == 3 * 7 + 0
    assert c.post("/api/profile", json={"platform": "youtube", "channel": UC}).status_code == 429


def test_profile_api_connected_instagram(tmp_path, monkeypatch):
    from reelpilot.web import profile_routes
    monkeypatch.setattr(profile_routes, "instagram_profile", lambda http, graph, acc, tok: {
        "platform": "instagram", "fields": {"username": "homa_2810", "bio": "старое"}, "recent": [], "images": {}})
    ig = SimpleNamespace(key="instagram", label="Instagram", refresh_margin=60.0, http=None, graph="g",
                         refresh=lambda t: t)
    app, c, fake = make_app(tmp_path, platforms=[ig])
    db, box = app.state.db, app.state.publisher.box
    uid = db.user_by_email("a@example.com")["id"]
    db.save_account(uid, "instagram", "@homa_2810", box.seal("at"), None, 9e12, "1784")
    assert c.get("/api/profile").json()["instagram"] == "@homa_2810"
    r = c.post("/api/profile", json={"platform": "instagram"}).json()["data"]
    assert r["account"] == "homa_2810" and r["current"] == {"bio": "старое"}
    c.delete("/api/me")
    assert db.latest_audit(uid, "instagram") is None


def test_youtube_update_channel_keeps_other_branding():
    sent = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"items": [{"brandingSettings": {
                "channel": {"description": "старое", "unsubscribedTrailer": "vid1", "country": "KZ"},
                "image": {"bannerExternalUrl": "https://b"}}}]})
        sent.append(json.loads(r.content))
        return httpx.Response(200, json={"id": UC})

    from reelpilot.web.platforms import Tokens
    from reelpilot.web.youtube import YouTube
    yt = YouTube("id", "secret", "https://hukko.app/oauth/youtube/callback",
                 http=httpx.Client(transport=httpx.MockTransport(handler)))
    yt.update_channel(Tokens("at", "rt", 9e12), UC, description="Новое <описание>",
                      keywords=["продажи", "холодные звонки", 'x"y'])
    ch = sent[0]["brandingSettings"]["channel"]
    assert ch["description"] == "Новое ‹описание›" and ch["unsubscribedTrailer"] == "vid1" and ch["country"] == "KZ"
    assert ch["keywords"] == 'продажи "холодные звонки" xy'
    assert sent[0]["brandingSettings"]["image"] == {"bannerExternalUrl": "https://b"} and sent[0]["id"] == UC


def test_apply_only_to_the_connected_audited_channel(tmp_path):
    yt_api = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_handler)))
    calls = []
    platform = SimpleNamespace(key="youtube", label="YouTube", refresh_margin=60.0, refresh=lambda t: t,
                               update_channel=lambda tokens, cid, description=None, keywords=None:
                               calls.append((cid, description, keywords)))
    app, c, fake = make_app(tmp_path, viral=yt_api, platforms=[platform])
    assert c.post("/api/profile/apply", json={"platform": "instagram", "bio": 0}).status_code == 400
    assert c.post("/api/profile/apply", json={"platform": "youtube", "bio": 0}).status_code == 400  # not connected
    db, box = app.state.db, app.state.publisher.box
    uid = db.user_by_email("a@example.com")["id"]
    db.save_account(uid, "youtube", "Ербол", box.seal("at"), box.seal("rt"), 9e12, UC)
    assert c.post("/api/profile/apply", json={"platform": "youtube", "bio": 0}).status_code == 400  # no audit yet
    assert c.post("/api/profile", json={"platform": "youtube"}).status_code == 200  # connected channel, no typing
    assert c.post("/api/profile/apply", json={"platform": "youtube", "bio": 7}).status_code == 400
    assert c.post("/api/profile/apply", json={"platform": "youtube"}).status_code == 400            # nothing chosen
    assert c.post("/api/profile/apply", json={"platform": "youtube", "bio": 0, "keywords": True}).json() == {"ok": True}
    cid, description, keywords = calls[0]
    assert cid == UC and description.startswith("Помогаю продавать") and keywords == []
