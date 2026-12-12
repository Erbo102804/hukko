import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from reelpilot.web import strategy
from reelpilot.web.app import create_app
from reelpilot.web.config import Settings
from reelpilot.web.viral import YouTubeTrends

NOW = datetime(2026, 11, 24, tzinfo=timezone.utc)
PLAN = {
    "profile": {"summary": "Автор про продажи", "topics": ["продажи", "клиенты"], "tone": "энергичный",
                "formats": ["список"], "audience": "фрилансеры"},
    "works": [{"pattern": "Цифра в названии", "evidence": "2 ролика, в среднем 3.1x"}],
    "stop": ["Длинные вступления"], "gaps": ["Ответы на возражения"],
    "ideas": [{"title": f"Идея {i}", "format": "список", "first_line": "Вот почему…", "beats": ["a", "b", "c"],
               "why": "заходит", "style": "hormozi" if i else "nope"} for i in range(12)],
}


def youtube_transport(calls):
    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        path = r.url.path.rsplit("/", 1)[-1]
        if path == "channels":
            if r.url.params.get("forHandle") == "@nobody":
                return httpx.Response(200, json={"items": []})
            return httpx.Response(200, json={"items": [{"id": "UC1", "snippet": {"title": "Ербол о продажах"},
                                                        "statistics": {"subscriberCount": "1200"},
                                                        "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if path == "playlistItems":
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": v}} for v in ("a", "b", "c")]})
        if path == "videos":
            def v(vid, views, title):
                return {"id": vid, "snippet": {"title": title, "publishedAt": "2026-11-20T00:00:00Z"},
                        "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": "PT40S"}}
            return httpx.Response(200, json={"items": [v("a", 1000, "Обычный"), v("b", 3000, "3 ошибки"),
                                                       v("c", 500, "Влог")]})
        return httpx.Response(404, json={})
    return handler


def test_parse_channel_inputs():
    assert strategy.parse_channel("@erbol_sales") == {"forHandle": "@erbol_sales"}
    assert strategy.parse_channel("https://www.youtube.com/@erbol_sales/shorts") == {"forHandle": "@erbol_sales"}
    uc = "UC" + "a" * 22
    assert strategy.parse_channel(f"https://youtube.com/channel/{uc}") == {"id": uc}
    with pytest.raises(ValueError):
        strategy.parse_channel("https://evil.example/@x")


def test_fetch_channel_scores_against_own_median():
    calls = []
    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_transport(calls))))
    ch = strategy.fetch_channel(yt, "@erbol", now=NOW)
    assert ch["title"] == "Ербол о продажах" and ch["subscribers"] == 1200
    assert [v.vs_median for v in ch["videos"]] == [1.0, 3.0, 0.5] and ch["videos"][1].days_ago == 4
    assert len(calls) == 3  # quota-cheap: channels + playlistItems + videos


def test_strategist_trims_output_and_validates_style():
    client = MagicMock()
    client.beta.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(PLAN))])
    out = strategy.ClaudeStrategist(client)([{"transcript": "Три ошибки"}], None, "Бизнес", [{"title": "t", "ratio": 9}])
    assert len(out["ideas"]) == 10 and out["ideas"][0]["style"] == "classic" and out["ideas"][1]["style"] == "hormozi"
    sent = client.beta.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "Три ошибки" in sent and "Бизнес" in sent and "trending_now_in_niche" in sent


def make_app(tmp_path, calls, strategist=True):
    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_transport(calls))))
    fake = MagicMock(return_value=strategy._limit(PLAN)) if strategist else None
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, viral=yt, strategist=fake)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    return app, c, fake


def test_strategy_api_flow(tmp_path):
    app, c, fake = make_app(tmp_path, [])
    assert c.get("/api/strategy").json() == {"available": True, "youtube": True, "connected": None, "instagram": None, "reels": 0, "latest": None}
    assert c.post("/api/strategy", json={}).status_code == 400            # nothing to analyse yet
    assert c.post("/api/strategy", json={"channel": "evil.com"}).status_code == 400
    assert c.post("/api/strategy", json={"channel": "@nobody"}).status_code == 400
    r = c.post("/api/strategy", json={"channel": "@erbol", "niche": "business"})
    assert r.status_code == 200 and r.json()["data"]["channel"]["title"] == "Ербол о продажах"
    reels, channel, niche, trends = fake.call_args.args
    assert channel["videos"][1].vs_median == 3.0 and niche == "Бизнес"
    latest = c.get("/api/strategy").json()["latest"]
    assert latest["channel"] == "@erbol" and len(latest["data"]["ideas"]) == 10
    assert c.post("/api/strategy", json={"channel": "@erbol"}).status_code == 429   # cooldown


def test_strategy_uses_reelpilot_transcripts_and_is_deleted_with_user(tmp_path):
    app, c, fake = make_app(tmp_path, [])
    db = app.state.db
    job = c.post("/api/videos", files={"file": ("a.mp4", b"x", "video/mp4")}).json()
    db.update_job(job["id"], status="done", result=json.dumps({"transcript": "Привет, сегодня про продажи",
                                                                "output_seconds": 12}))
    assert c.get("/api/strategy").json()["reels"] == 1
    assert c.post("/api/strategy", json={}).status_code == 200
    assert fake.call_args.args[0][0]["transcript"].startswith("Привет")
    c.delete("/api/me")
    assert db.one("SELECT COUNT(*) AS n FROM strategies")["n"] == 0


def test_strategy_unavailable_without_claude(tmp_path):
    app, c, _ = make_app(tmp_path, [], strategist=False)
    assert c.get("/api/strategy").json()["available"] is False
    assert c.post("/api/strategy", json={"channel": "@erbol"}).status_code == 404


def test_clip_marks_cuts_at_word_boundary():
    assert strategy.clip("коротко", 50) == "коротко"
    assert strategy.clip("раз два три четыре", 12) == "раз два три […]"
    assert strategy.clip("раз два три четыре", 10) == "раз два […]"


def test_fetch_insights_reads_retention_audience_and_traffic():
    from datetime import date
    from reelpilot.web.channel_analytics import fetch_insights

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.headers["Authorization"] == "Bearer tok" and r.url.params["ids"] == "channel==MINE"
        dims = r.url.params["dimensions"]
        table = {
            "video": (["video", "views", "averageViewDuration", "averageViewPercentage", "subscribersGained",
                       "likes", "shares", "comments"], [["b", 3000, 31, 87.4, 12, 90, 7, 3]]),
            "ageGroup,gender": (["ageGroup", "gender", "viewerPercentage"], [["age18-24", "male", 61.2]]),
            "insightTrafficSourceType": (["insightTrafficSourceType", "views"], [["SHORTS", 900], ["YT_SEARCH", 100]]),
            "country": (["country", "views"], [["KZ", 700]]),
        }[dims]
        return httpx.Response(200, json={"columnHeaders": [{"name": n} for n in table[0]], "rows": table[1]})

    out = fetch_insights(httpx.Client(transport=httpx.MockTransport(handler)), "tok", today=date(2026, 11, 24))
    assert out["videos"]["b"] == {"avg_view_percent": 87.4, "avg_view_seconds": 31, "subs_gained": 12, "shares": 7}
    assert out["audience"] == ["18-24 М: 61%"] and out["traffic"] == ["лента Shorts: 90%", "поиск YouTube: 10%"]
    assert out["countries"] == ["KZ"]


def test_fetch_insights_without_scope_says_reconnect():
    from reelpilot.web.channel_analytics import AnalyticsUnavailable, fetch_insights
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={})))
    with pytest.raises(AnalyticsUnavailable):
        fetch_insights(http, "tok")


def test_connected_channel_is_analysed_with_private_analytics(tmp_path):
    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(youtube_transport([]))))
    fake = MagicMock(return_value=strategy._limit(PLAN))
    platform = SimpleNamespace(key="youtube", label="YouTube", refresh_margin=60.0,
                               insights=MagicMock(return_value={"videos": {"b": {
                                   "avg_view_percent": 91.0, "avg_view_seconds": 36, "subs_gained": 20, "shares": 4}},
                                   "audience": ["18-24 М: 60%"], "period_days": 365}))
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, viral=yt, strategist=fake, platforms=[platform])
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    db, box = app.state.db, app.state.publisher.box
    uid = db.user_by_email("a@example.com")["id"]
    db.save_account(uid, "youtube", "Ербол", box.seal("at"), box.seal("rt"), 9e12, "UC" + "x" * 22)
    assert c.get("/api/strategy").json()["connected"] == "Ербол"
    r = c.post("/api/strategy", json={})
    assert r.status_code == 200 and r.json()["data"]["channel"]["analytics"] is True
    channel = fake.call_args.args[1]
    best = channel["videos"][1]
    assert best.avg_view_percent == 91.0 and best.subs_gained == 20
    assert channel["insights"] == {"audience": ["18-24 М: 60%"]}
    assert platform.insights.call_args.args[0].access_token == "at"


def test_fetch_instagram_scores_reels_and_reads_insights():
    from reelpilot.web.instagram_insights import fetch_instagram

    def handler(r: httpx.Request) -> httpx.Response:
        path = r.url.path
        if path == "/v27.0/1784":
            return httpx.Response(200, json={"username": "homa", "followers_count": 208, "media_count": 3})
        if path == "/v27.0/1784/media":
            return httpx.Response(200, json={"data": [
                {"id": f"m{i}", "caption": f"Пост {i}", "media_type": "VIDEO", "media_product_type": "REELS",
                 "timestamp": "2026-11-20T10:00:00+0000", "like_count": 10 * i, "comments_count": i}
                for i in (1, 2, 3)] + [{"id": "p", "media_type": "IMAGE", "media_product_type": "FEED",
                                       "timestamp": "2026-11-01T10:00:00+0000", "like_count": 5}]})
        if path.endswith("/insights"):
            if path.startswith("/v27.0/m3"):
                return httpx.Response(400, json={"error": {"message": "no permission"}})
            views = 1000 if "m1" in path else 4000
            return httpx.Response(200, json={"data": [
                {"name": "views", "values": [{"value": views}]}, {"name": "saved", "values": [{"value": 9}]},
                {"name": "ig_reels_avg_watch_time", "values": [{"value": 6400}]}]})
        return httpx.Response(404, json={})

    out = fetch_instagram(httpx.Client(transport=httpx.MockTransport(handler)), "https://graph.facebook.com/v27.0",
                          "1784", "tok", now=NOW)
    assert out["username"] == "homa" and out["followers"] == 208 and out["insights"] is True
    reels = out["posts"][:3]
    assert reels[0]["views"] == 1000 and reels[0]["saves"] == 9 and reels[0]["avg_watch_seconds"] == 6.4
    assert "views" not in reels[2] and out["posts"][3]["type"] == "image" and reels[0]["days_ago"] == 3
    assert out["scored_by"] == "likes" and reels[2]["vs_median"] == 2.0


def test_connected_instagram_is_analysed_without_typing(tmp_path, monkeypatch):
    from reelpilot.web import strategy_routes
    monkeypatch.setattr(strategy_routes, "fetch_instagram", lambda http, graph, acc, tok: {
        "username": "homa", "followers": 208, "posts": [{"type": "reel", "likes": 5}], "insights": False})
    fake = MagicMock(return_value=strategy._limit(PLAN))
    ig = SimpleNamespace(key="instagram", label="Instagram", refresh_margin=60.0, http=None, graph="g",
                         refresh=lambda t: t)
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, strategist=fake, platforms=[ig])
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    db, box = app.state.db, app.state.publisher.box
    uid = db.user_by_email("a@example.com")["id"]
    db.save_account(uid, "instagram", "@homa", box.seal("at"), None, 9e12, "1784")
    assert c.get("/api/strategy").json()["instagram"] == "@homa"
    r = c.post("/api/strategy", json={})
    assert r.status_code == 200 and r.json()["data"]["instagram"]["username"] == "homa"
    assert fake.call_args.kwargs["instagram"]["followers"] == 208 and fake.call_args.args[1] is None


def test_channel_search_by_name(tmp_path):
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        if r.url.path.endswith("/search"):
            assert r.url.params["type"] == "channel" and r.url.params["q"] == "Britain House"
            return httpx.Response(200, json={"items": [{"snippet": {"channelId": "UC1"}}]})
        return httpx.Response(200, json={"items": [{"id": "UC1", "snippet": {
            "title": "Britain House Files", "customUrl": "@britainhousefiles",
            "thumbnails": {"default": {"url": "https://yt3.example/a.jpg"}}}, "statistics": {"subscriberCount": "12"}}]})

    yt = YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, viral=yt)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    assert c.get("/api/strategy/channels?q=B").json() == []
    found = c.get("/api/strategy/channels?q=Britain House").json()
    assert found == [{"id": "UC1", "title": "Britain House Files", "handle": "@britainhousefiles",
                      "thumb": "https://yt3.example/a.jpg", "subscribers": 12}]
