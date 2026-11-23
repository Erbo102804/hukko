"""Ask Claude for the strongest opening moment + post caption."""
from __future__ import annotations

import json
from typing import Protocol

from .models import HookChoice, Word

MODEL = "claude-opus-5-5"

SCHEMA = {
    "type": "object",
    "properties": {
        "start": {"type": "number", "description": "Hook start, seconds"},
        "end": {"type": "number", "description": "Hook end, seconds"},
        "reason": {"type": "string"},
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["start", "end", "reason", "caption", "hashtags"],
    "additionalProperties": False,
}

SYSTEM = """You are a short-form video editor for Instagram Reels, TikTok and YouTube Shorts.
You get a timestamped transcript of a raw talking video. Pick the single strongest
moment to show in the first seconds as a teaser hook: a bold claim, a surprising fact,
a question or an emotional line that makes a viewer stop scrolling. It must be one
complete phrase of at most {max_s:.0f} seconds, taken verbatim from the transcript.
Also write the post caption in the language of the video: a first line that works on
its own before the "...more" cut, then 1-3 short lines, no emojis spam. Give 3-5
relevant hashtags without the # sign. Explain your hook choice in one sentence."""


class HookPicker(Protocol):
    def __call__(self, words: list[Word], max_seconds: float) -> HookChoice | None: ...


def format_transcript(words: list[Word], per_line: int = 12) -> str:
    lines = []
    for i in range(0, len(words), per_line):
        chunk = words[i : i + per_line]
        text = " ".join(f"[{w.start:.2f}]{w.text}" for w in chunk)
        lines.append(text)
    return "\n".join(lines)


class ClaudeHookPicker:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, words: list[Word], max_seconds: float) -> HookChoice | None:
        if not words:
            return None
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM.format(max_s=max_seconds),
            messages=[{
                "role": "user",
                "content": "Transcript (each word prefixed with its start time):\n\n"
                + format_transcript(words),
            }],
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            return None
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            return None
        return parse_choice(json.loads(text), words, max_seconds)


def parse_choice(data: dict, words: list[Word], max_seconds: float) -> HookChoice | None:
    """Validate model output against the real transcript bounds."""
    total = words[-1].end if words else 0.0
    start = max(0.0, float(data["start"]))
    end = min(total, float(data["end"]))
    if end <= start:
        return None
    end = min(end, start + max_seconds)
    # Snap end to the last word that finishes inside the window, so we never cut mid-word.
    inside = [w.end for w in words if w.start >= start - 0.05 and w.end <= end + 0.3]
    if inside:
        end = min(max(inside), start + max_seconds)
    tags = [t.lstrip("#").strip() for t in data.get("hashtags", []) if t.strip("# ")]
    return HookChoice(
        start=round(start, 3),
        end=round(end, 3),
        reason=str(data.get("reason", "")),
        caption=str(data.get("caption", "")).strip(),
        hashtags=tags[:5],
    )
