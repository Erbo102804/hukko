"""Final check of a finished reel, the way a senior editor watches a cut before sending it.

Claude looks at frames of the rendered video (the opening, every cutaway, a few moments in the
middle, the end) together with the transcript, and reports what works, what a viewer would
stumble on, and a 1-10 score. The report is shown next to the video; it never blocks delivery.
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

from .strategy import MODEL, clip

FRAME_PX = 360
MAX_FRAMES = 8

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["score", "verdict", "good", "issues"],
    "properties": {
        "score": {"type": "integer"},
        "verdict": {"type": "string"},
        "good": {"type": "array", "items": {"type": "string"}},
        "issues": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["at", "problem", "fix"],
            "properties": {"at": {"type": "number"}, "problem": {"type": "string"}, "fix": {"type": "string"}}}},
    },
}

SYSTEM = """You are a senior short-form video editor doing the final check of a reel before it
goes out. You get frames of the finished vertical video (with their timestamps), the transcript
and the editing style. Judge it as a viewer scrolling Reels/TikTok would, and as a pro editor:

- the first frame: does it stop the scroll (face, text, energy)?
- captions: readable, not covering the face or important things, not cut at the edges
- cutaways (stock footage): do they match what is being said at that moment?
- graphics and text on screen: readable, not overlapping captions, no typos
- the picture: exposure, colour, framing of the speaker (head not cut off)

Write in Russian. score: 1-10 (8+ only if you would post it as is). verdict: one sentence.
good: up to 3 short things that work. issues: up to 4 real problems with the time in seconds
("at"), what is wrong and how to fix it (the creator can re-edit with another style or reshoot).
No invented problems: if a frame looks fine, say nothing about it."""


def frame_times(total: float, broll: list[dict], hook_end: float | None = None) -> list[float]:
    """Moments worth checking: the opening, each cutaway, the middle, the end."""
    times = [.3]
    if hook_end:
        times.append(hook_end + .2)
    times += [round((b["start"] + b["end"]) / 2, 2) for b in broll]
    times += [total * f for f in (.25, .5, .75)]
    times.append(max(0.0, total - .5))
    out: list[float] = []
    for t in sorted(t for t in times if 0 <= t < total):
        if all(abs(t - o) > .8 for o in out):
            out.append(round(t, 2))
    return out[:MAX_FRAMES]


def grab(video: Path, at: float) -> str | None:
    """One JPEG frame, scaled down, as base64."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video),
         "-frames:v", "1", "-vf", f"scale=-2:{FRAME_PX * 16 // 9}", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
        capture_output=True)
    return base64.b64encode(proc.stdout).decode() if proc.returncode == 0 and proc.stdout else None


def finalize(data: dict) -> dict:
    return {"score": max(1, min(10, int(data.get("score") or 5))),
            "verdict": clip(data.get("verdict", ""), 300),
            "good": [clip(g, 200) for g in data.get("good") or []][:3],
            "issues": [{"at": round(float(i.get("at") or 0), 1), "problem": clip(i.get("problem", ""), 300),
                        "fix": clip(i.get("fix", ""), 300)} for i in data.get("issues") or []][:4]}


class ClaudeReviewer:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, video: Path, result: dict) -> dict | None:
        total = float(result.get("output_seconds") or 0)
        hook = result.get("hook") or {}
        hook_len = (hook["end"] - hook["start"]) if hook.get("end") else None
        content: list[dict] = [{"type": "text", "text": json.dumps({
            "style": result.get("style"), "seconds": total, "transcript": clip(result.get("transcript", ""), 3000),
            "cutaways": result.get("broll") or []}, ensure_ascii=False)}]
        for t in frame_times(total, result.get("broll") or [], hook_len):
            b64 = grab(video, t)
            if b64:
                content += [{"type": "text", "text": f"Frame at {t:.1f} s:"},
                            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}}]
        if len(content) < 3:
            return None
        response = self.client.beta.messages.create(
            model=MODEL, max_tokens=3000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM, messages=[{"role": "user", "content": content}])
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            return None
        return finalize(json.loads(text))
