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

SYSTEM = """You pick the opening hook and write the post copy for a talking-head Reel, TikTok
or Short. The transcript lists words as [start_seconds]word.

HOOK — the line replayed as a teaser in the first second, before the video starts. Viewers
decide to stay within ~1.5 s, so choose the single line that makes them need the rest:
- a concrete result or number ("заработал 1000 долларов за неделю")
- a bold or contrarian claim ("Тебе не нужен опыт, чтобы…")
- a pain or mistake the viewer has ("ты теряешь клиентов из-за…")
- an open loop / curiosity gap ("и вот что произошло дальше")
- a direct question to the viewer
Rules: verbatim from the transcript, one complete phrase of 1.5 to {max_s:.0f} seconds, makes
sense on its own (no "this", "он", "так" pointing back to something unsaid), not a stumble or
a retake, and not the payoff that would spoil the ending. If the very first sentence is
already the strongest hook, return it (start at its first word).

CAPTION — in the language of the video, sounds like the creator, not like an ad:
- line 1 (under 100 characters) works alone before the "…ещё / …more" cut: a promise or a
  question that is NOT a copy of the hook line
- 1-3 short lines that add value or context from the video
- end with one simple ask: a question to answer in comments or "сохрани, чтобы не потерять"
- no invented facts, no clickbait the video does not deliver, at most 2 emoji
HASHTAGS — 3-5 without #: 1-2 broad topic tags and 2-3 specific niche tags in the video's
language; never generic spam (fyp, viral, reels, rek, рекомендации).

`reason`: one sentence on why this hook stops the scroll."""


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
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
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
