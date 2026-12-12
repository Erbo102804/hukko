import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from reelpilot.web import viral
from reelpilot.web.app import create_app
from reelpilot.web.coach import ClaudeCoach
from reelpilot.web.config import Settings

NOW = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)


def video(vid, channel, views, duration="PT35S", hours=10):
    published = NOW.timestamp() - hours * 3600
    return {"id": vid, "snippet": {"title": f"t-{vid}", "channelId": channel, "channelTitle": channel,
                                   "publishedAt": datetime.fromtimestamp(published, timezone.utc).isoformat().replace("+00:00", "Z"),
                                   "thumbnails": {"high": {"url": f"https://i.ytimg.com/vi/{vid}/hq.jpg"}}},
            "statistics": {"viewCount": str(views), "likeCount": "10", "commentCount": "2"},
            "contentDetails": {"duration": duration}}


VIDEOS = [video("big", "giant", 500_000), video("hit", "small", 300_000),
          video("long", "small", 900_000, duration="PT12M")]
CHANNELS = {"giant": {"viewCount": "500000000", "videoCount": "1000"},   # avg 500k -> ratio 1
            "small": {"viewCount": "200000", "videoCount": "100"}}       # avg 2k -> ratio 150


class FakeYouTube:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append(r)
        if self.fail:
            return httpx.Response(403, json={"error": {"message": "quota", "errors": [{"reason": self.fail}]}})
        path = r.url.path.rsplit("/", 1)[-1]
        if path == "search":
            return httpx.Response(200, json={"items": [{"id": {"videoId": v["id"]}} for v in VIDEOS]})
        if path == "videos":
            return httpx.Response(200, json={"items": VIDEOS})
        if path == "channels":
            return httpx.Response(200, json={"items": [{"id": k, "statistics": v} for k, v in CHANNELS.items()]})
        return httpx.Response(404, json={})


def trends(fake=None):
    fake = fake or FakeYouTube()
    return viral.YouTubeTrends("key", http=httpx.Client(transport=httpx.MockTransport(fake))), fake


def test_iso_duration():
    assert viral.iso_seconds("PT1M5S") == 65 and viral.iso_seconds("PT45S") == 45
    assert viral.iso_seconds("P1DT1H") == 90000 and viral.iso_seconds("junk") == 0


def test_outliers_rank_above_big_channels_and_long_videos_are_dropped():
    yt, fake = trends()
    clips = yt.fetch("business", "KZ", now=NOW)
    assert [c.id for c in clips] == ["hit", "big"]
    assert clips[0].ratio == 150.0 and clips[0].hours == 10.0
    search = fake.calls[0].url.params
    assert search["videoDuration"] == "short" and search["regionCode"] == "KZ"
    assert search["relevanceLanguage"] == "ru" and "бизнес" in search["q"]
    assert search["publishedAfter"] == "2026-11-21T12:00:00Z"


def test_custom_topic_is_validated():
    assert viral.query_for("business", "US", "coffee shop") == "coffee shop #shorts"
    with pytest.raises(ValueError):
        viral.query_for("business", "US", "<script>")
    with pytest.raises(ValueError):
        viral.query_for("nope", "US")


def test_cache_and_stale_on_quota():
    yt, fake = trends()
    first = yt.get("business", "KZ")
    assert yt.get("business", "KZ") is first and len(fake.calls) == 3  # served from cache
    yt.cache[("business", "KZ", "")]["updated"] = 0
    fake.fail = "quotaExceeded"
    assert yt.get("business", "KZ")["stale"]
    with pytest.raises(viral.ViralError, match="лимит"):
        yt.get("food", "KZ")


def test_coach_attaches_breakdown_and_validates_style():
    payload = {"videos": [{"id": "hit", "hook": "вопрос", "why": "интрига", "first_line": "Знаете, почему…",
                           "beats": ["a", "b", "c"], "style": "hormozi"},
                          {"id": "big", "hook": "x", "why": "y", "first_line": "z", "beats": [], "style": "nope"}]}
    client = MagicMock()
    client.beta.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(payload))])
    clips = viral.score(VIDEOS, CHANNELS, NOW)
    ClaudeCoach(client)(clips, "ru", "Кофейни")
    assert clips[0].analysis["style"] == "hormozi" and clips[0].analysis["beats"] == ["a", "b", "c"]
    assert clips[1].analysis["style"] == "classic"
    content = client.beta.messages.create.call_args.kwargs["messages"][0]["content"]
    assert content[0] == {"type": "image", "source": {"type": "url", "url": "https://i.ytimg.com/vi/hit/hq.jpg"}}
    assert "150.0x the channel's average" in content[1]["text"]
    assert "niche: Кофейни" in content[-1]["text"] and clips[0].analysis["format"] == ""


def test_api_endpoints(tmp_path):
    yt, _ = trends()
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False, viral=yt)
    c = TestClient(app)
    assert c.get("/api/viral").status_code == 401
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    opts = c.get("/api/viral/options").json()
    assert opts["available"] and not opts["ai"] and opts["niches"][0]["id"] == "business"
    data = c.get("/api/viral", params={"niche": "business", "region": "KZ"}).json()
    assert [i["id"] for i in data["items"]] == ["hit", "big"]
    assert c.get("/api/viral", params={"region": "XX"}).status_code == 400
    assert c.get("/api/viral", params={"q": "<b>"}).status_code == 400


def test_api_without_key(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False)
    c = TestClient(app)
    c.post("/api/signup", json={"email": "a@example.com", "password": "secret123", "birth_date": "1990-01-01"})
    assert c.get("/api/viral/options").json()["available"] is False
    assert c.get("/api/viral").status_code == 404
