"""Pure timeline math: silences -> kept segments, filler cuts, word remapping."""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from .media import run
from .models import Segment, Word

# Hesitation sounds that are always safe to cut. Words like "ну"/"типа" are
# deliberately excluded: they often carry meaning and cutting them sounds choppy.
FILLERS = {
    "э", "ээ", "эээ", "эм", "эмм", "мм", "ммм", "хм",
    "uh", "uhh", "um", "umm", "uhm", "erm", "hmm",
}

_SILENCE_RE = re.compile(r"silence_(start|end): (-?[\d.]+)")


def detect_silences(path: Path, noise_db: float, min_duration: float) -> list[Segment]:
    proc = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f", "null", "-",
    ])
    return parse_silencedetect(proc.stderr)


def parse_silencedetect(stderr: str) -> list[Segment]:
    silences: list[Segment] = []
    start: float | None = None
    for kind, value in _SILENCE_RE.findall(stderr):
        t = max(0.0, float(value))
        if kind == "start":
            start = t
        elif start is not None:
            silences.append(Segment(start, t))
            start = None
    if start is not None:  # silence runs to end of file
        silences.append(Segment(start, float("inf")))
    return silences


def keep_segments(
    duration: float, silences: list[Segment], padding: float, min_keep: float
) -> list[Segment]:
    """Invert silences into speech segments, padded and merged."""
    keep: list[Segment] = []
    cursor = 0.0
    for s in sorted(silences, key=lambda s: s.start):
        if s.start > cursor:
            keep.append(Segment(cursor, s.start))
        cursor = max(cursor, s.end)
    if cursor < duration:
        keep.append(Segment(cursor, duration))

    padded = [
        Segment(round(max(0.0, k.start - padding), 3), round(min(duration, k.end + padding), 3))
        for k in keep
    ]
    merged: list[Segment] = []
    for seg in padded:
        if merged and seg.start <= merged[-1].end:
            merged[-1] = Segment(merged[-1].start, max(merged[-1].end, seg.end))
        else:
            merged.append(seg)
    return [s for s in merged if s.duration >= min_keep]


def _norm(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def cut_fillers(segments: list[Segment], words: list[Word], min_keep: float) -> list[Segment]:
    """Split segments around filler words like "ээ", "um"."""
    fillers = [w for w in words if _norm(w.text) in FILLERS]
    result = list(segments)
    for f in fillers:
        nxt: list[Segment] = []
        for seg in result:
            if f.end <= seg.start or f.start >= seg.end:
                nxt.append(seg)
                continue
            if f.start - seg.start >= min_keep:
                nxt.append(Segment(seg.start, f.start))
            if seg.end - f.end >= min_keep:
                nxt.append(Segment(f.end, seg.end))
        result = nxt
    return result


def remap_words(words: list[Word], segments: list[Segment]) -> list[Word]:
    """Map source-timeline words onto the output timeline built from `segments`.

    Segments may repeat source time (e.g. a hook teaser), so a word can appear twice.
    Fillers that were cut simply fall outside every segment and disappear.
    """
    out: list[Word] = []
    offset = 0.0
    for seg in segments:
        for w in words:
            mid = (w.start + w.end) / 2
            if seg.start <= mid < seg.end:
                start = max(w.start, seg.start) - seg.start + offset
                end = min(w.end, seg.end) - seg.start + offset
                out.append(replace(w, start=round(start, 3), end=round(end, 3)))
        offset += seg.duration
    return out


def clip_hook(hook: Segment, body: list[Segment], max_seconds: float) -> list[Segment]:
    """Return the hook as pieces of kept speech, so pauses inside it are cut too."""
    pieces: list[Segment] = []
    budget = max_seconds
    for seg in body:
        start, end = max(seg.start, hook.start), min(seg.end, hook.end)
        if end - start <= 0:
            continue
        take = min(end - start, budget)
        pieces.append(Segment(start, start + take))
        budget -= take
        if budget <= 0:
            break
    return pieces


def protect_speech(body: list[Segment], words: list[Word], duration: float) -> list[Segment]:
    """Keep consonants and short spoken fragments lost by the amplitude gate."""
    guards = [Segment(max(0, w.start - .035), min(duration, w.end + .045))
              for w in words if _norm(w.text) and _norm(w.text) not in FILLERS]
    merged: list[Segment] = []
    for part in sorted([*body, *guards], key=lambda seg: seg.start):
        if part.end <= part.start:
            continue
        if merged and part.start <= merged[-1].end:
            merged[-1] = Segment(merged[-1].start, max(part.end, merged[-1].end))
        else:
            merged.append(part)
    return merged


_CURRENCY = ("$", "€", "₸", "₽", "£")
_SUFFIX = re.compile(r"^(?:%|‰|₸|₽|€|\$|£)[.,!?…]*$")   # "70" + "%" -> "70%"
_DECIMAL = re.compile(r"^[.,]\d")                     # "19" + ".99" -> "19.99"


def join_split_numbers(words: list[Word], max_gap: float = .25) -> list[Word]:
    """Speech-to-text often splits one number into tokens ("19" ".99", "70" "%", "$" "100",
    "1" "000"); captions would show them with a stray space. Glue them back together."""
    out: list[Word] = []
    for w in words:
        prev = out[-1] if out else None
        glue = None
        if prev is not None and w.start - prev.end <= max_gap:
            p, t = prev.text, w.text
            if p[-1:].isdigit() and (_DECIMAL.match(t) or _SUFFIX.match(t)):
                glue = p + t
            elif re.search(r"\d[.,]$", p) and t[:1].isdigit() and w.start - prev.end <= .12:
                glue = p + t
            elif p in _CURRENCY and t[:1].isdigit():
                glue = p + t
            elif re.fullmatch(r"\d{1,3}", p) and re.match(r"\d{3}(?!\d)", t) and w.start - prev.end <= .15:
                glue = f"{p} {t}"
        if glue is None:
            out.append(w)
            continue
        out[-1] = replace(prev, end=w.end, text=glue, emphasis=prev.emphasis or w.emphasis,
                          punch=prev.punch or w.punch, emoji=prev.emoji or w.emoji,
                          broll=prev.broll or w.broll, gfx=prev.gfx or w.gfx)
    return out


def trim_to_speech(body: list[Segment], words: list[Word], lead: float = .12, tail: float = .3,
                   min_keep: float = .25, silences: list[Segment] = ()) -> list[Segment]:
    """Every kept piece starts just before its first word and ends just after its last one.

    Silence detection keeps whatever is not quiet: the rustle of reaching for the phone at the end
    of a take, stepping back after pressing record, a cut retake's leftovers. A piece with no
    kept word at all is dropped; the reel never runs on after the last word."""
    out: list[Segment] = []
    for seg in body:
        inside = [w for w in words if w.start < seg.end and seg.start < w.end]
        if not inside:
            continue
        start = max(seg.start, inside[0].start - lead)
        end = min(seg.end, inside[-1].end + tail)
        for q in silences:   # air reaching into a long pause shows the take being set up or stopped
            if q.start <= start < q.end:
                start = max(start, min(inside[0].start, q.end - .04))
            if q.start < end <= q.end:
                end = min(end, max(inside[-1].end, q.start + .08))
        if end - start >= min_keep:
            out.append(Segment(round(start, 3), round(end, 3)))
    return out


def bridge_zooms(groups: list[list[Segment]], gap: float = 1.0) -> list[list[Segment]]:
    """No zoom-in, zoom-out, zoom-in within a second: a push-in that ends shortly before the next
    one (of any kind: punch, close-up, jump-cut framing) holds until it, like an editor would."""
    starts = sorted(s.start for g in groups for s in g)
    out = []
    for g in groups:
        bridged = []
        for s in g:
            nxt = next((t for t in starts if t > s.end - 1e-6 and t > s.start), None)
            if nxt is not None and 0 <= nxt - s.end < gap:
                s = Segment(s.start, round(nxt, 3))
            bridged.append(s)
        out.append(bridged)
    return out


def ends_sentence(text: str) -> bool:
    return text.rstrip('»”"\')]').endswith((".", "!", "?", "…"))


def close_shots(words: list[Word], rest: float) -> list[Segment]:
    """Accent complete phrases, leaving enough time between changes in framing."""
    if not words:
        return []
    phrases = []
    start = words[0].start
    for previous, current in zip(words, words[1:]):
        if ends_sentence(previous.text) or current.start - previous.end >= .32:
            phrases.append(Segment(start, previous.end))
            start = current.start
    phrases.append(Segment(start, words[-1].end))
    result = []
    next_start = rest
    for phrase in phrases:
        if phrase.start >= next_start and 0.85 <= phrase.duration <= 5:
            result.append(phrase)
            next_start = phrase.end + rest
    return result


def cut_spans(body: list[Segment], spans: list[Segment], min_keep: float) -> list[Segment]:
    """Remove source-time spans (e.g. flubbed retakes) from the kept segments."""
    result = list(body)
    for cut in spans:
        nxt: list[Segment] = []
        for seg in result:
            if cut.end <= seg.start or cut.start >= seg.end:
                nxt.append(seg)
                continue
            if cut.start - seg.start >= min_keep:
                nxt.append(Segment(seg.start, cut.start))
            if seg.end - cut.end >= min_keep:
                nxt.append(Segment(cut.end, seg.end))
        result = nxt
    return result


def punch_shots(words: list[Word], hold: float = .9, rest: float = 1.5) -> list[Segment]:
    """Short, strong push-ins starting on words marked as punches (output timeline)."""
    shots: list[Segment] = []
    for w in words:
        if not w.punch or (shots and w.start < shots[-1].end + rest):
            continue
        shots.append(Segment(round(max(0.0, w.start - .04), 3), round(w.start + hold, 3)))
    return shots


def cut_points(segments: list[Segment], min_skip: float = .05, min_gap: float = 0.0) -> list[float]:
    """Output times where the footage jumps by at least `min_skip` s of source."""
    points, offset = [], 0.0
    for prev, cur in zip(segments, segments[1:]):
        offset += prev.duration
        if abs(cur.start - prev.end) >= min_skip and (not points or offset - points[-1] >= min_gap):
            points.append(round(offset, 3))
    return points


def dead_air(changes: list[float], total: float, max_gap: float = 3.5,
             hold: float = 1.6) -> list[Segment]:
    """Retention pass: wherever the picture would stay the same for longer than `max_gap`
    (no cut, zoom, cutaway or graphic), add a short re-framing in the middle of the gap.

    Editors keep something changing every 2-4 seconds; a static shot is where people swipe.
    The first second is left alone (the hook has its own energy).
    """
    marks = sorted({round(t, 3) for t in changes if 0 <= t <= total} | {0.0, round(total, 3)})
    out: list[Segment] = []
    for a, b in zip(marks, marks[1:]):
        gap = b - a
        if gap <= max_gap:
            continue
        pieces = int(gap // max_gap)            # a long monologue gets several changes
        step = gap / (pieces + 1)
        for k in range(1, pieces + 1):
            mid = a + step * k
            start = max(1.0, mid - hold / 2)
            end = min(total, start + min(hold, step * .8))
            if end - start >= .6:
                out.append(Segment(round(start, 3), round(end, 3)))
    return out


def place_hook(hook: Segment, body: list[Segment], max_seconds: float,
               near: float = 7.0, preamble: float = 0.0) -> tuple[list[Segment], str]:
    """Decide how the strongest line opens the reel, the way an editor would:

    - already at the very start: nothing to do ("start")
    - within the first `preamble` seconds: cut the warm-up before it, the reel opens on it ("trim");
      off by default — those first words are usually real content (the director cuts true fluff)
    - within the first `near` seconds: leave it, it comes soon anyway ("near")
    - later: replay it up front as a teaser, then the whole video ("teaser")
    Never play the same line twice within a few seconds — viewers hear that as a mistake.
    """
    if not body:
        return body, "start"
    at = 0.0                                   # output time where the hook begins
    for seg in body:
        if seg.end <= hook.start:
            at += seg.duration
        elif seg.start < hook.start:
            at += hook.start - seg.start
            break
        else:
            break
    if at <= .25:
        return body, "start"
    if at <= preamble:
        trimmed = []
        for seg in body:
            if seg.end <= hook.start:
                continue
            trimmed.append(Segment(max(seg.start, hook.start), seg.end))
        return (trimmed or body), "trim"
    total = sum(seg.duration for seg in body)
    # in a short reel the line comes soon anyway: hearing it twice within seconds sounds like a mistake
    if at <= max(near, min(20.0, total * .6)):
        return body, "near"
    teaser = clip_hook(hook, body, max_seconds)
    return (teaser + body if teaser else body), "teaser"


def word_gaps(words: list[Word], max_gap: float = .45, air: float = .12) -> list[Segment]:
    """Pauses between words longer than `max_gap`, as spans to cut (leaving `air` on both sides).

    The silence detector listens to loudness, so a noisy room (fan, street, AC) hides pauses;
    word timings show them anyway.
    """
    spans = []
    for prev, nxt in zip(words, words[1:]):
        if nxt.start - prev.end > max_gap:
            spans.append(Segment(round(prev.end + air, 3), round(nxt.start - air, 3)))
    return spans
