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
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123"})
    return app, c, fake


def test_strategy_api_flow(tmp_path):
    app, c, fake = make_app(tmp_path, [])
    assert c.get("/api/strategy").json() == {"available": True, "youtube": True, "reels": 0, "latest": None}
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
