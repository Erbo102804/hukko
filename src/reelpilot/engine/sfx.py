"""Sound design synthesised in code (no licensed samples): whooshes on cuts, hits on punch-ins."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

RATE = 48000


def _env(n: int, attack: float, rate: int = RATE) -> np.ndarray:
    a = max(1, int(attack * rate))
    env = np.ones(n)
    env[:a] = np.linspace(0, 1, a) ** 2
    env[a:] = np.exp(-np.linspace(0, 6, n - a))
    return env


def whoosh(seconds: float = .32, seed: int = 7) -> np.ndarray:
    """Airy swish: noise through a sweeping low-pass, fast swell and tail."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    noise = rng.standard_normal(n)
    out = np.empty(n)
    acc = 0.0
    cut = np.linspace(.02, .35, n) ** 1.5  # one-pole low-pass opening up
    for i in range(n):
        acc += cut[i] * (noise[i] - acc)
        out[i] = acc
    out *= _env(n, seconds * .45)
    return out / (np.abs(out).max() or 1)


def hit(seconds: float = .38) -> np.ndarray:
    """Short cinematic thump: falling sine plus a soft click."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    freq = 120 * np.exp(-t * 9) + 48
    body = np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t * 9)
    click = np.random.default_rng(3).standard_normal(n) * np.exp(-t * 180) * .35
    out = body + click
    return out / np.abs(out).max()


def pop(seconds: float = .09) -> np.ndarray:
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    freq = 1400 * np.exp(-t * 30) + 380
    out = np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t * 45)
    return out / np.abs(out).max()


def build_track(total: float, cuts: list[float], punches: list[float], path: Path,
                min_gap: float = 1.0, pops: list[float] = ()) -> Path | None:
    """Write a mono WAV with effects placed on the output timeline. None if nothing to add.

    hits on punch words, pops when a graphic lands, whooshes on cuts (not on top of the others).
    """
    events: list[tuple[float, np.ndarray, float]] = []
    for t in sorted(punches):
        events.append((t - .02, hit(), .30))
    for t in sorted(pops):
        if all(abs(t - e[0]) >= .3 for e in events):
            events.append((t, pop(), .22))
    for t in sorted(cuts):
        if all(abs(t - e[0]) >= min_gap for e in events):
            events.append((t - .16, whoosh(), .16))  # swell peaks right on the cut
    if not events:
        return None
    track = np.zeros(int(total * RATE) + RATE)
    for start, sound, gain in events:
        i = max(0, int(start * RATE))
        piece = sound[: len(track) - i] * gain
        track[i:i + len(piece)] += piece
    track = np.clip(track[: int(total * RATE)], -1, 1)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((track * 32767).astype("<i2").tobytes())
    return path
