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
# cutaways: at most this many per reel, this far apart (s), and none over the final line (last s)
BROLL_MAX, BROLL_GAP, BROLL_CLEAR_END = 2, 10.0, 3.0


@dataclass(frozen=True)
class EditPlan:
    retakes: list[tuple[int, int]] = field(default_factory=list)  # [first, last] word indices to drop
    emphasis: list[int] = field(default_factory=list)
    punch: list[int] = field(default_factory=list)
    emoji: dict[int, str] = field(default_factory=dict)
    broll: list[tuple[int, int, str]] = field(default_factory=list)  # [first, last, stock query]
    graphics: dict[int, dict] = field(default_factory=dict)          # word -> motion graphic
    fixes: dict[int, str] = field(default_factory=dict)              # word -> corrected spelling


class Director(Protocol):
    def __call__(self, words: list[Word], style=None, hints: list[str] = (), bad=()) -> EditPlan: ...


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
    def __call__(self, words: list[Word], style=None, hints: list[str] = (), bad=()) -> EditPlan:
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
        graphics, last = {}, -99.0
        if getattr(style, "motion", "full") == "full":
            from .motion import parse_number
            for i, w in enumerate(words):
                num = parse_number(w.text.strip(".,!?…:;"))
                if num and w.start >= 2.0 and w.start - last >= 4.0 and num[0] >= 2:
                    nxt = words[i + 1].text.strip(".,!?…:;") if i + 1 < len(words) else ""
                    graphics[i] = {"kind": "counter", "text": nxt if nxt.isalpha() and len(nxt) <= 14 else "",
                                   "value": num[0], "prefix": num[1], "suffix": num[2]}
                    last = w.start
        return EditPlan(find_retakes(words), emphasis, punch, emoji, graphics=graphics)


# --- Claude -------------------------------------------------------------------

SCHEMA = {
    "type": "object",
    "properties": {
        "notes": {"type": "string", "description": "2-4 short sentences: topic, tone, where the beats are"},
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
        "broll": {"type": "array", "items": {
            "type": "object",
            "properties": {"first": {"type": "integer"}, "last": {"type": "integer"},
                           "query": {"type": "string", "description": "2-4 English words for a stock video search"}},
            "required": ["first", "last", "query"], "additionalProperties": False}},
        "graphics": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["title", "counter", "sticker", "list"]},
                "word": {"type": "integer", "description": "the word where it appears"},
                "text": {"type": "string", "description": "title text / sticker text / counter label / list label"},
                "number": {"type": "string", "description": "counter value as spoken, e.g. $1000, 50%, 3; else empty"},
                "position": {"type": "integer", "description": "list item number, else 0"},
                "total": {"type": "integer", "description": "list length if known, else 0"}},
            "required": ["kind", "word", "text", "number", "position", "total"], "additionalProperties": False}},
        "fixes": {"type": "array", "items": {
            "type": "object",
            "properties": {"word": {"type": "integer"}, "text": {"type": "string"}},
            "required": ["word", "text"], "additionalProperties": False}},
    },
    "required": ["notes", "retakes", "emphasis", "punch", "emoji", "broll", "graphics", "fixes"],
    "additionalProperties": False,
}

SYSTEM = """You are the editor behind the most-watched talking-head Reels, TikToks and Shorts.
A creator filmed themselves on a phone; you decide the cut the way a top editor does while
listening. The transcript lists every word as [index|start_seconds]word. A marker like
(pause 1.2s) before a word means silence before it.

Write `notes` first: the topic, the tone (energetic, calm, serious, funny) and where the
strongest beats are. Then decide:

RETAKES — what to cut. A retake is an attempt the speaker abandoned and then redid. Signals:
- the same opening words said again shortly after ("Три ошибки, из-за которых ты… стоп. Три ошибки…")
- a self-correction ("за пять… ой, за три минуты" — cut "за пять… ой,", keep "за три минуты")
- restart cues: стоп, ой, нет, ещё раз, сначала, извините, короче (as a restart), wait, sorry,
  let me start again, scratch that — the cue word belongs to the cut
- a sentence that breaks off mid-thought, followed by a pause and a cleaner version
- words spoken over a BAD SHOT (listed with the transcript: blurry, dark, face out of frame,
  camera swinging): if they are a retake or not essential, cut them; if they matter, keep
  them and cover that moment with a BROLL cutaway so the viewer never sees the bad picture
Return the abandoned attempt plus its cue as {first,last}; always keep the LAST complete
take. Never cut repetition used for rhetoric ("снова и снова", a deliberate list), never cut
the only mention of a fact, never cut more than one sentence at a time. Most videos have 0-2.
Cut, as a retake, anything not meant for the viewer: remarks to the person filming or to
oneself and comments about the recording itself ("похоже, записал", "похоже, это было
полчаса", "ну всё", "так, ещё раз", "нормально?", "сколько уже снял?", "так," before a restart),
mumbled or garbled words that make no sense, and the chatter after the last real point —
the reel must END on its strongest finished sentence, never on a trailing remark.
Speech recognition mishears names: fix them in `fixes` (клаус/клауф/клоуд → Клод, чат гпт →
ChatGPT, ютуб → YouTube) when the context makes the real name obvious.
When several clips are joined, a clip may restart the same idea ("начнём с того…" in the
middle): keep the better, complete version and cut the other.
Also cut, as a retake, dead weight a paid editor would drop: a warm-up that delays the point
("всем привет, сегодня я хочу рассказать…" before the real first line), a sentence that only
repeats what was just said, an aside that loses the thread. Keep the meaning whole and cut no
more than about 15% of the speech this way.

EMPHASIS — words drawn in the accent colour. Pick the word a viewer must not miss in each
caption: a number, price, result, time frame, a strong verb, the surprising or contrasting
word, the payoff of the sentence, a name. Never filler or function words (и, но, это, the,
and, very). At most one per caption group, never two words in a row, about 10-20% of words.

PUNCH — a hard camera push-in. Put it on the beat where tension lands: the number reveal,
the bold claim, the twist, the punchline, a direct question to the viewer. One within the
first 2 seconds when the opening line is strong. Respect the style's spacing below; fewer
strong punches beat many weak ones.

EMOJI — only when the style allows it. A literal, instantly readable match for a concrete
idea (💰 money, ⏰ time, 🔥 hit, ⚠️ mistake). None on sad, serious or sensitive topics, none
on a word that is already a punch, never two close together.

BROLL — cutaways: stock footage that covers the speaker for a moment while the voice goes on,
like a top editor illustrating what is said. Pick the 1-2 moments where a concrete, filmable thing
is named (money counted, a phone with messages, a cafe, a city at night, a gym, typing on a
laptop). At most 2 per reel, at least 10 seconds apart. Each covers 1.5-3 seconds of speech
({first,last} words), never the first 2 seconds (the face sells the hook), never the final line
or call to action (the speaker closes on camera), never a punch word. `query` is 2-4 plain
English words a stock site tags footage with ("counting money", "typing laptop", "stairs house"):
common nouns first, every word visible in the shot, no names, brands or text. Abstract talk with nothing to show -> fewer or none. If suggested shots are
given, prefer them when the speech matches.

GRAPHICS — motion design, like the top editors of 2026. Only where it adds meaning:
- title: ONE headline on the first words, 2-6 words that sell the video ("3 ошибки в продажах").
  Its own words, not a copy of the caption. Skip if the opening is a story with no thesis.
- counter: when a number is the point (price, result, %, count). `number` as written with
  its sign ("$1000", "50%", "3"), `text` a 1-2 word label ("долларов", "клиентов") or empty.
- sticker: a 1-3 word punchline slammed on screen at a turning point ("НЕ МОЛЧИ", "СТОП").
- list: when the speaker enumerates ("первая…", "вторая…"): `text` the item noun ("ошибка"),
  `position` its number, `total` the list length if said.
Counters and stickers at least 3 s apart, never on the first 2 s (the title owns them), at
most one per 5 s of video. Calm or sad topics: title only.

FIXES — speech recognition mistakes in the transcript ("ошибтов" -> "ошибок", a wrong name,
a misheard word that breaks the sentence). Give the corrected word only; keep the language
and the word count, never rewrite style or grammar the speaker chose.

Use only word indices from the transcript.

Example (style Хормози: punch every ~3 s, no emoji)
[0|0.00]Три [1|0.30]ошибки, [2|0.70]из-за [3|0.90]которых [4|1.10]ты… (pause 0.6s) [5|1.95]стоп. (pause 0.4s)
[6|2.70]Три [7|3.00]ошибки, [8|3.40]из-за [9|3.60]которых [10|3.80]ты [11|4.00]теряешь [12|4.50]клиентов.
[13|5.20]Первая: [14|5.70]ты [15|5.90]не [16|6.10]называешь [17|6.60]цену.
-> retakes [{first:0,last:5}], emphasis [6,12,15,17], punch [6,17], emoji []"""

# per-style pacing hints so the decisions match the look the user picked
PUNCH_GAP = {"pulse": 2.5, "hormozi": 3.0, "sales": 3.5, "classic": 4.0, "blogger": 4.0,
             "neon": 3.5, "expert": 6.0, "podcast": 7.0}


def style_brief(style) -> str:
    if style is None:
        return "Style: Классика — punch every ~4 s, no emoji."
    key = next((k for k, v in _styles().items() if v is style), "")
    gap = PUNCH_GAP.get(key)
    punch = f"punch at most every ~{gap:.0f} s" if gap and style.punch_zoom > 1 else "no punches (calm style)"
    emoji = "emoji allowed, at most one per ~5 s" if style.emoji else "no emoji"
    return f"Style: {style.name} — {style.tagline} {punch}, {emoji}, captions of {style.words} words."


def _styles():
    from .styles import STYLES  # local import: styles imports models only, avoid cycles

    return STYLES


def format_indexed(words: list[Word], per_line: int = 14) -> str:
    entries = []
    for i, w in enumerate(words):
        gap = w.start - words[i - 1].end if i else 0.0
        mark = f"(pause {gap:.1f}s) " if gap >= 0.35 else ""
        entries.append(f"{mark}[{i}|{w.start:.2f}]{w.text}")
    return "\n".join(" ".join(entries[i:i + per_line]) for i in range(0, len(entries), per_line))


def _spaced(indices: list[int], words: list[Word], min_gap: float) -> list[int]:
    out: list[int] = []
    for i in sorted(set(indices)):
        if not out or words[i].start - words[out[-1]].start >= min_gap:
            out.append(i)
    return out


def parse_plan(data: dict, words: list[Word], style=None) -> EditPlan:
    """Validate Claude's plan against the transcript and the style's limits."""
    n = len(words)
    ok = lambda i: isinstance(i, int) and 0 <= i < n  # noqa: E731
    retakes, taken = [], set()
    for r in sorted(data.get("retakes", []), key=lambda r: r.get("first", 0) if isinstance(r, dict) else 0):
        first, last = r.get("first"), r.get("last")
        # a retake is short and never swallows a quarter of the video; trailing chatter at the very
        # end may go too, but all cuts together leave at least 60% of the speech
        size = last - first + 1 if ok(first) and ok(last) else 0
        if (ok(first) and ok(last) and first <= last and (first > 0 or last + 1 < n)
                and size <= max(3, n // 4) and len(taken) + size <= n * .4
                and not taken & set(range(first, last + 1))):
            retakes.append((first, last))
            taken.update(range(first, last + 1))
    keep = lambda i: ok(i) and i not in taken  # noqa: E731
    emphasis = [i for i in sorted({i for i in data.get("emphasis", []) if keep(i)})]
    emphasis = [i for j, i in enumerate(emphasis) if j == 0 or i - emphasis[j - 1] > 1][: max(1, n * 3 // 10)]
    key = next((k for k, v in _styles().items() if v is style), "classic") if style is not None else "classic"
    if style is not None and style.punch_zoom <= 1:
        punch = []
    else:
        punch = _spaced([i for i in data.get("punch", []) if keep(i)], words, PUNCH_GAP.get(key, 4.0) * 0.75)
    emoji = {}
    if style is None or style.emoji:
        last_t = -99.0
        for e in sorted(data.get("emoji", []), key=lambda e: e.get("word", 0) if isinstance(e, dict) else 0):
            sym = str(e.get("emoji", "")).strip()
            i = e.get("word")
            if keep(i) and 0 < len(sym) <= 8 and i not in punch and words[i].start - last_t >= 4.0:
                emoji[i] = sym
                last_t = words[i].start
    broll, last_end = [], -99.0
    kept = [i for i in range(len(words)) if keep(i)]
    finale = words[kept[-1]].end - BROLL_CLEAR_END if kept else 0.0   # the last line is said on camera
    for b in sorted(data.get("broll", []), key=lambda b: b.get("first", 0) if isinstance(b, dict) else 0):
        first, last = b.get("first"), b.get("last")
        query = re.sub(r"[^\w \-]", "", str(b.get("query", ""))).strip()[:60]
        if not (keep(first) and keep(last) and first <= last and query):
            continue
        span = range(first, last + 1)
        start, end = words[first].start, words[last].end
        if (start >= 2.0 and 1.0 <= end - start <= 4.0 and start - last_end >= BROLL_GAP and end <= finale
                and not taken & set(span) and not set(span) & set(punch)):
            broll.append((first, last, query))
            last_end = end
        if len(broll) == BROLL_MAX:
            break
    return EditPlan(retakes=retakes, emphasis=emphasis, punch=punch, emoji=emoji, broll=broll,
                    graphics=parse_graphics(data.get("graphics", []), words, keep, style),
                    fixes=parse_fixes(data.get("fixes", []), words, keep))


CURRENCY_WORDS = {"$": ("доллар", "dollar", "usd", "бакс"), "€": ("евро", "euro", "eur"),
                  "₽": ("рубл", "руб"), "₸": ("тенге", "тг"), "%": ("процент", "percent")}


def _unit_label(text: str, signs: str) -> str:
    """Drop a label that only repeats the number's own sign ("$1 000" + "долларов")."""
    low = text.lower()
    if any(low.startswith(w) for sign in signs for w in CURRENCY_WORDS.get(sign, ())):
        return ""
    return text


def parse_graphics(items: list, words: list[Word], keep, style=None) -> dict[int, dict]:
    from .motion import parse_number
    level = getattr(style, "motion", "full") if style is not None else "full"
    if level == "none":
        return {}
    out: dict[int, dict] = {}
    last_mid, title = -99.0, False
    duration = words[-1].end if words else 0
    budget = max(2, int(duration / 5))
    for g in sorted((g for g in items if isinstance(g, dict)), key=lambda g: g.get("word", 0)):
        i, kind, text = g.get("word"), g.get("kind"), str(g.get("text", "")).strip()
        if not keep(i) or i in out:
            continue
        t = words[i].start
        if kind == "title" and not title and t < 3.0 and 2 <= len(text.split()) <= 7 and len(text) <= 48:
            out[i], title = {"kind": "title", "text": text}, True
        elif level != "full":
            continue
        elif kind in ("counter", "sticker") and t >= 2.0 and t - last_mid >= 3.0 and budget > 0:
            if kind == "counter" and (num := parse_number(str(g.get("number", "")))) and len(text) <= 16:
                out[i] = {"kind": "counter", "text": _unit_label(text, num[1] + num[2]), "value": num[0],
                          "prefix": num[1], "suffix": num[2]}
            elif kind == "sticker" and 0 < len(text) <= 20 and len(text.split()) <= 3:
                out[i] = {"kind": "sticker", "text": text}
            else:
                continue
            last_mid, budget = t, budget - 1
        elif kind == "list" and 0 < len(text) <= 14 and 1 <= int(g.get("position") or 0) <= 12:
            out[i] = {"kind": "list", "text": text, "value": int(g["position"]),
                      "total": max(0, min(12, int(g.get("total") or 0)))}
    return out


def parse_fixes(items: list, words: list[Word], keep) -> dict[int, str]:
    out = {}
    for f in items:
        if not isinstance(f, dict):
            continue
        i, text = f.get("word"), str(f.get("text", "")).strip()
        if keep(i) and text and len(text) <= 28 and len(text.split()) == 1 and text != words[i].text \
                and len(text) <= 2.5 * len(words[i].text) + 4:
            out[i] = text
    return out


class ClaudeDirector:
    def __init__(self, client=None, fallback: Director | None = None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.fallback = fallback or HeuristicDirector()

    def __call__(self, words: list[Word], style=None, hints: list[str] = (), bad=()) -> EditPlan:
        if not words:
            return EditPlan()
        shots = ("\nSuggested cutaway shots from the creator's storyboard: " + "; ".join(hints[:8])) if hints else ""
        if bad:
            shots += "\nBAD SHOTS (picture problems, in seconds): " + "; ".join(
                f"{seg.start:.1f}-{seg.end:.1f} s {reason}" for seg, reason in list(bad)[:12])
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"{style_brief(style)}{shots}\nVideo length: "
                       f"{words[-1].end:.1f} s.\n\nTranscript:\n\n{format_indexed(words)}"}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            return self.fallback(words)
        return parse_plan(json.loads(text), words, style)


# --- applying the plan ----------------------------------------------------------

def _fix(original: str, fixed: str | None) -> str:
    """Corrected spelling, keeping the original punctuation around the word."""
    if not fixed:
        return original
    lead = re.match(r"^\W*", original).group(0)
    tail = re.search(r"\W*$", original).group(0)
    return lead + fixed.strip(".,!?…:;\"«»()") + tail


def apply_plan(words: list[Word], plan: EditPlan) -> tuple[list[Word], list[Segment]]:
    """Tag words with emphasis/punch/emoji; return (tagged words, source spans to cut)."""
    emphasis, punch = set(plan.emphasis), set(plan.punch)
    cover = {i: q for first, last, q in plan.broll for i in range(first, last + 1)}
    gfx = {i: json.dumps(g, ensure_ascii=False) for i, g in plan.graphics.items()}
    dropped: set[int] = set()
    spans: list[Segment] = []
    for first, last in plan.retakes:
        dropped.update(range(first, last + 1))
        end = words[last + 1].start if last + 1 < len(words) else words[last].end
        spans.append(Segment(round(words[first].start - .02, 3), round(end - .02, 3)))
    tagged = [
        replace(w, emphasis=i in emphasis or i in punch, punch=i in punch,
                emoji=plan.emoji.get(i, ""), broll=cover.get(i, ""), gfx=gfx.get(i, ""),
                text=_fix(w.text, plan.fixes.get(i)))
        for i, w in enumerate(words) if i not in dropped
    ]
    return tagged, spans
