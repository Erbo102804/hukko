"""Adult-content check of an upload before it is edited.

Hukko does not edit sexual or explicit content (terms of service). Claude looks at a few frames
spread across the uploaded clip(s); a reel it flags is refused before any editing starts.
If the check itself fails (network, API), the upload goes through and the failure is logged.
"""
from __future__ import annotations

import json
from pathlib import Path

from reelpilot.engine.media import probe

from .review import grab
from .strategy import MODEL, clip

MAX_FRAMES = 8
REFUSAL = ("Видео не прошло проверку: Hukko не монтирует контент 18+ (обнажённость, сексуальные сцены). "
           "Если это ошибка — напишите в поддержку.")

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["adult", "reason"],
    "properties": {"adult": {"type": "boolean"}, "reason": {"type": "string"}},
}

SYSTEM = """You moderate uploads to a video-editing service for social media creators.
You get frames from one uploaded video. Set adult=true only for content that is clearly 18+:
nudity (exposed genitals, female nipples, bare buttocks), sexual acts or sexual poses,
pornography or fetish content. Swimwear, gym clothes, underwear ads without nudity, kissing,
medical or breastfeeding context, art and ordinary people talking are NOT adult.
reason: a few words in English about what you saw (empty if adult=false)."""


def sample_times(durations: list[float], count: int = MAX_FRAMES) -> list[tuple[int, float]]:
    """(clip index, second) pairs spread evenly over all clips together."""
    total = sum(durations)
    if total <= 0:
        return []
    out: list[tuple[int, float]] = []
    for k in range(count):
        at = total * (k + .5) / count
        for i, d in enumerate(durations):
            if at < d:
                out.append((i, round(at, 2)))
                break
            at -= d
    return out


class ClaudeModerator:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, videos: list[Path]) -> str | None:
        """None if the video is fine, else the reason it is adult content."""
        durations = [probe(v).duration for v in videos]
        content: list[dict] = []
        for i, at in sample_times(durations):
            b64 = grab(videos[i], at)
            if b64:
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
        if not content:
            return None
        content.append({"type": "text", "text": "Frames of the uploaded video. Is it adult content?"})
        response = self.client.beta.messages.create(
            model=MODEL, max_tokens=1000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM, messages=[{"role": "user", "content": content}])
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason == "refusal":
            return "refused by the model"   # a model refusing to look at it is itself a red flag
        if text is None:
            return None
        data = json.loads(text)
        return clip(data.get("reason") or "adult content", 200) if data.get("adult") else None
