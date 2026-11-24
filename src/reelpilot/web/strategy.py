"""Content strategy: read what a creator already publishes, find what works, suggest ideas.

Sources: the creator's own reels edited in ReelPilot (transcripts) and their public
YouTube channel (titles + numbers). Claude turns that into a creator profile, the
formats that beat the creator's own median, what to stop doing, gaps, and ideas.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from statistics import median

from reelpilot.engine.styles import STYLES

from .viral import YouTubeTrends, iso_seconds

MODEL = "claude-opus-5-5"
HANDLE_RE = re.compile(r"^@[\w.\-]{3,30}$")
CHANNEL_ID_RE = re.compile(r"^UC[\w-]{22}$")


class StrategyError(Exception):
    pass


@dataclass
class ChannelVideo:
    title: str
    description: str
    views: int
    likes: int
    comments: int
    seconds: int
    days_ago: int
    vs_median: float        # views ÷ the channel's median views (1.0 = typical)


def parse_channel(value: str) -> dict:
    """'@name', 'youtube.com/@name', 'youtube.com/channel/UC…' -> channels.list params."""
    v = (value or "").strip()
    m = re.search(r"youtube\.com/(@[\w.\-]+)", v) or re.search(r"youtube\.com/channel/(UC[\w-]{22})", v)
    if m:
        v = m.group(1)
    if HANDLE_RE.match(v):
        return {"forHandle": v}
    if CHANNEL_ID_RE.match(v):
        return {"id": v}
    raise ValueError("Укажите канал как @имя или ссылку youtube.com/@имя")


def fetch_channel(yt: YouTubeTrends, channel: str, limit: int = 30, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    found = yt._get("channels", part="snippet,statistics,contentDetails", **parse_channel(channel))
    items = found.get("items") or []
    if not items:
        raise StrategyError("Канал не найден — проверьте @имя")
    ch = items[0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    listed = yt._get("playlistItems", part="contentDetails", playlistId=uploads, maxResults=limit)
    ids = [it["contentDetails"]["videoId"] for it in listed.get("items", [])]
    videos = yt._get("videos", part="snippet,statistics,contentDetails", id=",".join(ids)).get("items", []) if ids else []
    views = [int(v.get("statistics", {}).get("viewCount", 0)) for v in videos]
    mid = max(1, median(views)) if views else 1
    out = []
    for v, n in zip(videos, views):
        snip, stats = v.get("snippet", {}), v.get("statistics", {})
        published = datetime.fromisoformat(snip.get("publishedAt", now.isoformat()).replace("Z", "+00:00"))
        out.append(ChannelVideo(
            title=snip.get("title", ""), description=clip(snip.get("description") or "", 300),
            views=n, likes=int(stats.get("likeCount", 0)), comments=int(stats.get("commentCount", 0)),
            seconds=iso_seconds(v.get("contentDetails", {}).get("duration", "")),
            days_ago=max(0, (now - published).days), vs_median=round(n / mid, 2),
        ))
    return {"title": ch["snippet"].get("title", ""),
            "subscribers": int(ch.get("statistics", {}).get("subscriberCount", 0) or 0),
            "videos": out}


def clip(text: str, limit: int) -> str:
    """Shorten at a word boundary and mark it, so nobody mistakes a cut for the author's typo."""
    text = str(text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:—- ") + " […]"


def reelpilot_material(jobs: list[dict], limit: int = 15) -> list[dict]:
    """Transcripts and captions of the creator's finished reels."""
    out = []
    for job in jobs:
        if job["status"] != "done" or not job["result"]:
            continue
        r = json.loads(job["result"])
        text = (r.get("transcript") or "").strip()
        if not text:
            continue
        out.append({"style": STYLES.get(job.get("edit_style") or "classic", STYLES["classic"]).name,
                    "seconds": r.get("output_seconds"), "transcript": clip(text, 1500),
                    "caption": clip((r.get("hook") or {}).get("caption") or "", 800)})
        if len(out) >= limit:
            break
    return out


SCHEMA = {
    "type": "object",
    "properties": {
        "profile": {"type": "object", "properties": {
            "summary": {"type": "string"},
            "topics": {"type": "array", "items": {"type": "string"}},
            "tone": {"type": "string"},
            "formats": {"type": "array", "items": {"type": "string"}},
            "audience": {"type": "string"},
        }, "required": ["summary", "topics", "tone", "formats", "audience"], "additionalProperties": False},
        "works": {"type": "array", "items": {"type": "object", "properties": {
            "pattern": {"type": "string"}, "evidence": {"type": "string"}},
            "required": ["pattern", "evidence"], "additionalProperties": False}},
        "stop": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "ideas": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "format": {"type": "string"}, "first_line": {"type": "string"},
            "beats": {"type": "array", "items": {"type": "string"}}, "why": {"type": "string"},
            "style": {"type": "string", "enum": list(STYLES)}},
            "required": ["title", "format", "first_line", "beats", "why", "style"], "additionalProperties": False}},
    },
    "required": ["profile", "works", "stop", "gaps", "ideas"],
    "additionalProperties": False,
}

SYSTEM = """You are the content strategist a successful creator would hire. You get what this
creator already makes: transcripts of their short videos edited in ReelPilot and/or their
YouTube uploads with numbers, where `vs_median` is views divided by the channel's own median
(2.0 = twice their typical video). Optionally the niche and trends taking off right now.

Build:
- profile: a one-paragraph summary, 3-5 recurring topics, the tone of voice, the formats
  they use (list, story, tutorial, opinion, vlog…) and who the audience seems to be
- works: 2-4 patterns that beat their own median, each with evidence from the data
  ("3 videos with a number in the title average 2.4x"); if there are no numbers, say what
  looks strongest in the transcripts and mark it as a hypothesis
- stop: 1-3 things to drop or change, kindly and concretely
- gaps: 2-4 topics or formats their audience would want that they have not made
- ideas: exactly 10 videos they can film this week in their own voice and niche — lean on
  what works, fill gaps, ride a current trend where it fits. Each: a short title, the format,
  an opening line speakable in under 3 seconds, 3-4 beats with rough timing, why it should
  work for THIS creator, and the ReelPilot style that fits

Ground every claim in the data; never invent numbers. Write everything in {lang}.
Editing styles:
{styles}"""


def _limit(data: dict) -> dict:
    """Trim the model's output to sane sizes and valid styles."""
    p = data.get("profile") or {}
    ideas = []
    for i in (data.get("ideas") or [])[:10]:
        ideas.append({"title": clip(i.get("title", ""), 120), "format": clip(i.get("format", ""), 60),
                      "first_line": clip(i.get("first_line", ""), 200),
                      "beats": [clip(b, 300) for b in i.get("beats", [])][:4],
                      "why": clip(i.get("why", ""), 400),
                      "style": i.get("style") if i.get("style") in STYLES else "classic"})
    return {
        "profile": {"summary": clip(p.get("summary", ""), 900), "topics": [clip(t, 80) for t in p.get("topics", [])][:5],
                    "tone": clip(p.get("tone", ""), 250), "formats": [clip(f, 80) for f in p.get("formats", [])][:6],
                    "audience": clip(p.get("audience", ""), 300)},
        "works": [{"pattern": clip(w.get("pattern", ""), 200), "evidence": clip(w.get("evidence", ""), 300)}
                  for w in (data.get("works") or [])][:4],
        "stop": [clip(s, 400) for s in (data.get("stop") or [])][:3],
        "gaps": [clip(g, 400) for g in (data.get("gaps") or [])][:4],
        "ideas": ideas,
    }


class ClaudeStrategist:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, reels: list[dict], channel: dict | None, niche: str = "",
                 trends: list[dict] | None = None, lang: str = "ru") -> dict:
        material = {"niche": niche or "not given", "reelpilot_videos": reels}
        if channel:
            material["youtube_channel"] = {"title": channel["title"], "subscribers": channel["subscribers"],
                                           "uploads": [asdict(v) for v in channel["videos"]]}
        if trends:
            material["trending_now_in_niche"] = [{"title": t.get("title"), "vs_channel_avg": t.get("ratio")}
                                                 for t in trends[:6]]
        styles = "\n".join(f"- {k}: {s.name} — {s.tagline}" for k, s in STYLES.items())
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM.format(lang="Russian" if lang == "ru" else "English", styles=styles),
            messages=[{"role": "user", "content": "Creator material (JSON):\n"
                       + json.dumps(material, ensure_ascii=False)}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            raise StrategyError("Claude не вернул стратегию, попробуйте ещё раз")
        return _limit(json.loads(text))
