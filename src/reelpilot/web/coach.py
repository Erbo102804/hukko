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
                "hook": {"type": "string", "description": "What stops the scroll in the first 2 seconds"},
                "why": {"type": "string", "description": "Why it spread, one or two sentences"},
                "first_line": {"type": "string", "description": "An opening line the viewer can say in their own video"},
                "beats": {"type": "array", "items": {"type": "string"}, "description": "3-4 beats of the user's version"},
                "style": {"type": "string", "enum": list(STYLES)},
            },
            "required": ["id", "hook", "why", "first_line", "beats", "style"],
            "additionalProperties": False,
        }},
    },
    "required": ["videos"],
    "additionalProperties": False,
}

STYLE_GUIDE = "\n".join(f"- {k}: {s.name} — {s.tagline}" for k, s in STYLES.items())

SYSTEM = """You are a short-form video strategist for creators who film themselves talking
to camera. For each trending Short you get its title, channel, numbers, description and
thumbnail. Explain in plain words what hook stops the scroll, why it spread (format, emotion,
promise, controversy, curiosity gap), and turn it into a version the user can film today with
a phone in one take, without copying the original: an opening line in their own words and
3-4 short beats. Never invent facts about the original you cannot see in the data.
Pick the editing style that fits best:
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

    def __call__(self, clips: list[Clip], lang: str) -> None:
        """Attach `analysis` to each clip in place."""
        content: list[dict] = []
        for c in clips:
            if c.thumbnail.startswith("https://"):
                content.append({"type": "image", "source": {"type": "url", "url": c.thumbnail}})
            content.append({"type": "text", "text": describe(c)})
        content.append({"type": "text", "text": "Break down each video above."})
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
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
                "hook": str(a.get("hook", ""))[:300], "why": str(a.get("why", ""))[:400],
                "first_line": str(a.get("first_line", ""))[:200],
                "beats": [str(b)[:200] for b in a.get("beats", [])][:4],
                "style": a.get("style") if a.get("style") in STYLES else "classic",
            }
