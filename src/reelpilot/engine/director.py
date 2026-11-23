"""The "director": decides what a top editor would decide by ear.

- retakes: the speaker stumbled and started the sentence again -> drop the failed attempt
- emphasis: key words that get their own colour in captions
- punch: moments where the camera pushes in hard
- emoji: a few emoji that match what is being said

ClaudeDirector reads the transcript; HeuristicDirector is the free offline fallback.
Both return an EditPlan expressed in word indices, then `apply_plan` tags the words.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Protocol

from .models import Segment, Word

MODEL = "claude-opus-5-5"


@dataclass(frozen=True)
class EditPlan:
    retakes: list[tuple[int, int]] = field(default_factory=list)  # [first, last] word indices to drop
    emphasis: list[int] = field(default_factory=list)
    punch: list[int] = field(default_factory=list)
    emoji: dict[int, str] = field(default_factory=dict)


class Director(Protocol):
    def __call__(self, words: list[Word]) -> EditPlan: ...


def _norm(text: str) -> str:
    return re.sub(r"[^\w]", "", text.lower())


# --- offline heuristics -------------------------------------------------------

STOP = {
    "это", "чтобы", "который", "которые", "потому", "сегодня", "просто", "очень", "когда",
    "because", "people", "really", "something", "everything", "actually", "there", "about",
}
EMOJI = {
    r"деньг|доллар|рубл|тенге|сом|заработ|доход|прибыл|money|dollar|income|profit|cash": "💰",
    r"ошибк|нельзя|опасн|mistake|wrong|never|danger": "⚠️",
    r"секрет|тайн|secret|hidden": "🤫",
    r"быстр|скорост|fast|quick|speed": "⚡",
    r"огонь|горяч|топ|лучш|fire|hot|best": "🔥",
    r"иде|мысл|idea|think": "💡",
    r"рост|вырос|растёт|растет|grow|growth": "📈",
    r"время|час|минут|time|hour|minute": "⏰",
    r"люб|сердц|love|heart": "❤️",
    r"цел|goal|target": "🎯",
    r"работ|бизнес|клиент|work|business|client": "💼",
}


def find_retakes(words: list[Word], window: int = 14, ngram: int = 3) -> list[tuple[int, int]]:
    """A phrase that is restarted shortly after: keep the last attempt, drop the earlier one."""
    norms = [_norm(w.text) for w in words]
    spans: list[tuple[int, int]] = []
    i = 0
    while i + ngram <= len(words):
        key = norms[i:i + ngram]
        if all(key):
            for j in range(i + 1, min(i + window, len(words) - ngram + 1)):
                if norms[j:j + ngram] == key:
                    spans.append((i, j - 1))
                    i = j
                    break
            else:
                i += 1
                continue
            continue
        i += 1
    return spans


class HeuristicDirector:
    def __call__(self, words: list[Word]) -> EditPlan:
        emphasis, punch, emoji = [], [], {}
        last_punch, last_emoji = -99.0, -99.0
        for i, w in enumerate(words):
            n = _norm(w.text)
            strong = bool(re.search(r"\d", w.text)) or "$" in w.text or "%" in w.text
            weak = len(n) >= 7 and n not in STOP
            # numbers always win; long words only when the caption has no accent yet
            if strong or (weak and (not emphasis or i - emphasis[-1] >= 3)):
                emphasis.append(i)
                if w.start - last_punch >= 4.0:
                    punch.append(i)
                    last_punch = w.start
            if w.start - last_emoji >= 5.0:
                for pattern, sym in EMOJI.items():
                    if re.search(pattern, n):
                        emoji[i] = sym
                        last_emoji = w.start
                        break
        return EditPlan(find_retakes(words), emphasis, punch, emoji)


# --- Claude -------------------------------------------------------------------

SCHEMA = {
    "type": "object",
    "properties": {
        "retakes": {"type": "array", "items": {
            "type": "object",
            "properties": {"first": {"type": "integer"}, "last": {"type": "integer"}},
            "required": ["first", "last"], "additionalProperties": False}},
        "emphasis": {"type": "array", "items": {"type": "integer"}},
        "punch": {"type": "array", "items": {"type": "integer"}},
        "emoji": {"type": "array", "items": {
            "type": "object",
            "properties": {"word": {"type": "integer"}, "emoji": {"type": "string"}},
            "required": ["word", "emoji"], "additionalProperties": False}},
    },
    "required": ["retakes", "emphasis", "punch", "emoji"],
    "additionalProperties": False,
}

SYSTEM = """You are an elite short-form video editor (Reels, TikTok, Shorts). You get the
transcript of a raw talking-head recording, one word per entry as [index|start_seconds]word.
Make the edit decisions a top editor makes by listening:

retakes: spans where the speaker stumbled, misspoke or abandoned a sentence and then said it
again. Return the abandoned attempt as {first,last} word indices so it gets cut; keep the final,
clean take. Only real retakes, never content the viewer needs. Usually zero to a few.
emphasis: the key words a viewer must catch (numbers, results, the surprising word, the payoff).
About one per caption of 3 words at most, roughly 10-20% of words.
punch: moments for a hard camera push-in: the strongest beats (claim, number, twist, punchline).
At most one every 4 seconds.
emoji: a few emoji that match the meaning, attached to a word index. At most one every 5
seconds, none if they would feel cheap for the topic.
Return word indices only from the transcript."""


def format_indexed(words: list[Word], per_line: int = 14) -> str:
    entries = [f"[{i}|{w.start:.2f}]{w.text}" for i, w in enumerate(words)]
    return "\n".join(" ".join(entries[i:i + per_line]) for i in range(0, len(entries), per_line))


def parse_plan(data: dict, words: list[Word]) -> EditPlan:
    n = len(words)
    ok = lambda i: isinstance(i, int) and 0 <= i < n  # noqa: E731
    retakes = []
    for r in data.get("retakes", []):
        first, last = r.get("first"), r.get("last")
        # never let a "retake" swallow more than a quarter of the video
        if ok(first) and ok(last) and first <= last and (last - first + 1) <= max(3, n // 4):
            retakes.append((first, last))
    emoji = {}
    for e in data.get("emoji", []):
        sym = str(e.get("emoji", "")).strip()
        if ok(e.get("word")) and 0 < len(sym) <= 8:
            emoji[e["word"]] = sym
    return EditPlan(
        retakes=retakes,
        emphasis=sorted({i for i in data.get("emphasis", []) if ok(i)}),
        punch=sorted({i for i in data.get("punch", []) if ok(i)}),
        emoji=emoji,
    )


class ClaudeDirector:
    def __init__(self, client=None, fallback: Director | None = None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.fallback = fallback or HeuristicDirector()

    def __call__(self, words: list[Word]) -> EditPlan:
        if not words:
            return EditPlan()
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM,
            messages=[{"role": "user", "content": "Transcript:\n\n" + format_indexed(words)}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            return self.fallback(words)
        return parse_plan(json.loads(text), words)


# --- applying the plan ----------------------------------------------------------

def apply_plan(words: list[Word], plan: EditPlan) -> tuple[list[Word], list[Segment]]:
    """Tag words with emphasis/punch/emoji; return (tagged words, source spans to cut)."""
    emphasis, punch = set(plan.emphasis), set(plan.punch)
    dropped: set[int] = set()
    spans: list[Segment] = []
    for first, last in plan.retakes:
        dropped.update(range(first, last + 1))
        end = words[last + 1].start if last + 1 < len(words) else words[last].end
        spans.append(Segment(round(words[first].start - .02, 3), round(end - .02, 3)))
    tagged = [
        replace(w, emphasis=i in emphasis or i in punch, punch=i in punch,
                emoji=plan.emoji.get(i, ""))
        for i, w in enumerate(words) if i not in dropped
    ]
    return tagged, spans
