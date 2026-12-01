"""Storyboard: turn an idea into a shot list the creator can film, with stock cutaways to preview.

Each shot says what to say on camera, the on-screen text, and which cutaway covers it
(an English stock query). The same queries are sent with the upload, so the editor puts
those cutaways in the final reel.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .strategy import clip

MODEL = "claude-opus-5-5"
PER_HOUR = 20

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "shots": {"type": "array", "items": {"type": "object", "properties": {
            "seconds": {"type": "number", "description": "how long this shot lasts"},
            "say": {"type": "string", "description": "the exact words to say on camera"},
            "on_screen": {"type": "string", "description": "short on-screen text, or empty"},
            "cutaway": {"type": "string", "description": "what the cutaway shows, in the creator's language, or empty"},
            "query": {"type": "string", "description": "2-4 English words for a stock video search, or empty"},
        }, "required": ["seconds", "say", "on_screen", "cutaway", "query"], "additionalProperties": False}},
        "tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "shots", "tips"],
    "additionalProperties": False,
}

SYSTEM = """You are a short-form video director. Turn the idea into a storyboard a creator films
alone on a phone in one go, talking to camera: 4-7 shots, 20-45 seconds in total.

- shot 1 is the hook: the opening line, under 3 seconds, face to camera, no cutaway
- `say` is exactly what to say, in the creator's voice and language, short spoken sentences
- `on_screen` is 2-5 words of text that reinforce the shot (a number, the key claim) or empty
- 2-4 shots get a cutaway: real-world footage that illustrates what is said (counting money,
  typing on a laptop, a busy cafe). `query` is 2-4 plain English words a stock site
  understands; no people's names, brands, logos or on-screen text. Shots without a cutaway
  have empty `cutaway` and `query`
- the last shot is a clear call to action (comment, save, follow) tied to the topic
- `tips`: 2-3 practical filming tips for this specific video (light, framing, energy)

Write everything except `query` in {lang}."""


class StoryboardError(Exception):
    pass


class Idea(BaseModel):
    title: str = Field(max_length=200)
    first_line: str = Field("", max_length=300)
    beats: list[str] = Field(default_factory=list, max_length=8)
    format: str = Field("", max_length=100)
    lang: str = "ru"


def _limit(data: dict) -> dict:
    shots = []
    for s in (data.get("shots") or [])[:8]:
        shots.append({"seconds": max(1.0, min(15.0, float(s.get("seconds") or 3))),
                      "say": clip(s.get("say", ""), 400), "on_screen": clip(s.get("on_screen", ""), 60),
                      "cutaway": clip(s.get("cutaway", ""), 120),
                      "query": "".join(c for c in str(s.get("query", "")) if c.isalnum() or c in " -")[:60].strip()})
    return {"title": clip(data.get("title", ""), 120), "shots": shots,
            "tips": [clip(t, 200) for t in (data.get("tips") or [])][:3]}


class ClaudeStoryboard:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, idea: Idea) -> dict:
        beats = "\n".join(f"- {clip(b, 300)}" for b in idea.beats[:8])
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM.format(lang="Russian" if idea.lang == "ru" else "English"),
            messages=[{"role": "user", "content": f"Idea: {idea.title}\nFormat: {idea.format or 'any'}\n"
                       f"Opening line: {idea.first_line or 'write one'}\nBeats:\n{beats or '- (none)'}"}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            raise StoryboardError("Не получилось расписать раскадровку, попробуйте ещё раз")
        return _limit(json.loads(text))


def register(app: FastAPI, *, storyboarder, stock, current_user: Callable) -> None:
    hits: dict[int, deque] = defaultdict(deque)

    @app.get("/api/storyboard")
    def storyboard_state(user: dict = Depends(current_user)):
        return {"available": storyboarder is not None, "stock": stock.site if stock is not None else None}

    @app.post("/api/storyboard")
    def make_storyboard(idea: Idea, user: dict = Depends(current_user)):
        if storyboarder is None:
            raise HTTPException(404, "Раскадровка включится, когда на сервере подключат Claude")
        now, q = time.time(), hits[user["id"]]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= PER_HOUR:
            raise HTTPException(429, "Слишком много раскадровок за час, попробуйте позже")
        q.append(now)
        try:
            board = storyboarder(idea)
        except StoryboardError as exc:
            raise HTTPException(502, str(exc)) from exc
        board["stock"] = stock.site if stock is not None else None
        for shot in board["shots"]:
            shot["previews"] = []
            if stock is not None and shot["query"]:
                try:
                    shot["previews"] = stock.previews(shot["query"])
                except Exception:  # previews are a bonus; the storyboard itself is what matters
                    pass
        return board
