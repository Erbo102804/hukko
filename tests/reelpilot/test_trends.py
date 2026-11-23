import httpx
import pytest

from reelpilot.web import trends


def test_feed_ranking_and_source():
    from email.utils import parsedate_to_datetime

    now = parsedate_to_datetime("Mon, 23 Nov 2026 06:00:00 +0000").timestamp()
    raw = b"""<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
      <item><title>old</title><pubDate>Fri, 20 Nov 2026 00:00:00 +0000</pubDate></item>
      <item><title>NBA</title><pubDate>Mon, 23 Nov 2026 01:00:00 +0000</pubDate>
        <ht:approx_traffic>20K+</ht:approx_traffic></item>
      <item><title>New film</title><pubDate>Mon, 23 Nov 2026 04:30:00 +0000</pubDate></item>
    </channel></rss>"""
    rows = trends.parse_feed(raw, "GB", now)
    assert [r["title"] for r in rows] == ["New film", "NBA"]
    assert rows[1]["volume"] == 20000
    assert "табло" in rows[1]["idea"]
    assert "geo=GB" in rows[1]["source"]


def test_feed_failure_marks_cache_and_expires(monkeypatch):
    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(httpx, "get", offline)
    now = trends.time.time()
    loader = trends.Trends()
    loader.cache["US"] = {"updated": now - trends.TTL - 1, "items": [], "stale": False}
    assert loader.get("US")["stale"]
    with pytest.raises(RuntimeError):
        loader.get("GB")
