"""Editing on the beat.

The music bed is synthesised, so its tempo is known exactly: no beat tracking needed.
1. Pick the phase of the beat grid so that as many cuts, punch-ins and graphics as possible
   already land on a beat (downbeats count double).
2. Pull the remaining punch-ins, close-ups and graphics onto the nearest beat when it is close
   enough that the picture still matches the word being said.
"""
from __future__ import annotations

from dataclasses import replace

from .models import Segment

SNAP = .12        # move an event onto a beat only if it is at most this far away (s)
HIT = .06         # an event this close to a beat already counts as "on the beat"


def beat_grid(total: float, bpm: float, offset: float = 0.0) -> list[float]:
    """Beat times in [0, total] for a grid whose bars start at `offset` (mod one bar)."""
    beat = 60 / bpm
    first = offset % beat
    n = int((total - first) / beat) + 1
    return [round(first + k * beat, 4) for k in range(max(0, n)) if first + k * beat <= total]


def best_offset(moments: list[float], bpm: float, cuts: list[float] = (), step: float = .01) -> float:
    """Bar phase (s) that puts the most moments on beats; cuts weigh double, downbeats too."""
    beat = 60 / bpm
    bar = beat * 4
    if not moments and not cuts:
        return 0.0
    weighted = [(t, 1.0) for t in moments] + [(t, 2.0) for t in cuts]
    best, best_score = 0.0, -1.0
    for k in range(int(bar / step)):
        off = k * step
        score = 0.0
        for t, w in weighted:
            pos = (t - off) % beat
            if min(pos, beat - pos) <= HIT:
                down = (t - off) % bar
                score += w * (2 if min(down, bar - down) <= HIT else 1)
        if score > best_score + 1e-9:
            best, best_score = off, score
    return round(best, 3)


def nearest(t: float, beats: list[float]) -> float:
    return min(beats, key=lambda b: abs(b - t)) if beats else t


def snap_time(t: float, beats: list[float], tol: float = SNAP) -> float:
    b = nearest(t, beats)
    return round(b, 3) if abs(b - t) <= tol else t


def snap_segments(segs: list[Segment], beats: list[float], tol: float = SNAP) -> list[Segment]:
    """Move each segment's start onto a beat (end kept), never making it shorter than .3 s."""
    out = []
    for s in segs:
        start = snap_time(s.start, beats, tol)
        out.append(Segment(start, s.end) if s.end - start >= .3 else s)
    return out


def snap_graphics(graphics: list, beats: list[float], tol: float = SNAP) -> list:
    """Graphics enter on the beat (the hold end stays, so nothing overlaps more than before)."""
    out = []
    for g in graphics:
        start = snap_time(g.start, beats, tol)
        out.append(replace(g, start=start) if g.end - start >= .6 else g)
    return out
