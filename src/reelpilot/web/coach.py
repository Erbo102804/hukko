"""Claude breaks down why trending shorts work and how to shoot your own version."""
from __future__ import annotations

import json

from reelpilot.engine.styles import STYLES

from .viral import Clip

MODEL = "claude-opus-5-5"

SCHEMA = {
    "type": "object",
    "properties": {
        "videos": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "format": {"type": "string"},
                "hook": {"type": "string", "description": "What stops the scroll in the first 2 seconds"},
                "why": {"type": "string", "description": "Why it spread, one or two sentences"},
                "first_line": {"type": "string", "description": "An opening line the viewer can say in their own video"},
                "beats": {"type": "array", "items": {"type": "string"}, "description": "3-4 beats of the user's version"},
                "style": {"type": "string", "enum": list(STYLES)},
            },
            "required": ["id", "format", "hook", "why", "first_line", "beats", "style"],
            "additionalProperties": False,
        }},
    },
    "required": ["videos"],
    "additionalProperties": False,
}

STYLE_GUIDE = "\n".join(f"- {k}: {s.name} — {s.tagline}" for k, s in STYLES.items())

SYSTEM = """You coach creators who film themselves on a phone. You get Shorts that are
taking off right now (each with title, channel, numbers vs the channel's own average,
description and thumbnail) and the creator's niche. For each video:

- format: the repeatable format in 2-5 words (numbered list, story with a twist, myth vs
  fact, before/after, POV, tutorial in 3 steps, reaction, hot take, day-in-the-life)
- hook: what stops the scroll in the first 2 seconds — read it from the title and the
  thumbnail text/face; name the device (number, pain, curiosity gap, contrarian claim, question)
- why: why it spread, tied to the numbers (e.g. "38x its channel average in 19 h — a
  small account, so the format did the work, not the audience")
- first_line: an opening line for the CREATOR'S OWN video in their niche — speakable in
  under 3 seconds, same hook device, new words; never copy the original title
- beats: 3-4 beats of their version with rough timing ("0-3 с: …", "3-15 с: …"), filmable
  in one take at home with a phone, ending with a simple call to action
- style: the ReelPilot editing style that fits the energy

Never claim to know what is said inside the video; you only see the data given.
Editing styles:
{styles}
Write every text field in {lang}."""


def describe(c: Clip) -> str:
    return (f"id: {c.id}\ntitle: {c.title}\nchannel: {c.channel}\n"
            f"views: {c.views} in {c.hours} h, {c.ratio}x the channel's average, {c.seconds} s long, "
            f"{c.likes} likes, {c.comments} comments\ndescription: {c.description or '—'}")


class ClaudeCoach:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, clips: list[Clip], lang: str, niche: str = "") -> None:
        """Attach `analysis` to each clip in place."""
        content: list[dict] = []
        for c in clips:
            if c.thumbnail.startswith("https://"):
                content.append({"type": "image", "source": {"type": "url", "url": c.thumbnail}})
            content.append({"type": "text", "text": describe(c)})
        content.append({"type": "text", "text": f"The creator's niche: {niche or 'general'}. "
                                                "Break down each video above for this creator."})
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM.format(styles=STYLE_GUIDE, lang="Russian" if lang == "ru" else "English"),
            messages=[{"role": "user", "content": content}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            raise RuntimeError("Claude не вернул разбор")
        by_id = {v["id"]: v for v in json.loads(text).get("videos", [])}
        for c in clips:
            a = by_id.get(c.id)
            if not a:
                continue
            c.analysis = {
                "format": str(a.get("format", ""))[:60],
                "hook": str(a.get("hook", ""))[:300], "why": str(a.get("why", ""))[:400],
                "first_line": str(a.get("first_line", ""))[:200],
                "beats": [str(b)[:200] for b in a.get("beats", [])][:4],
                "style": a.get("style") if a.get("style") in STYLES else "classic",
            }
