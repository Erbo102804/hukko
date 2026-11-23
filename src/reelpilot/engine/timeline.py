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
