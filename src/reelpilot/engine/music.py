"""Background music beds synthesised in code (no licensed tracks, so no copyright claims).

Three moods matched to editing styles: calm (pad + soft pluck), upbeat (pad, bass, light
groove) and energetic (four-on-the-floor kick, hats, driving bass). Everything is vectorised
numpy, so a minute of music takes well under a second. The bed is mixed far under the voice
and ducked further whenever someone speaks (see render.py).
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

RATE = 48000
MOODS = {
    #           bpm  kick  hats  bass  pluck
    "calm":      (84, False, False, False, True),
    "upbeat":    (102, True, True, True, False),
    "energetic": (124, True, True, True, False),
}
# I–V–vi–IV in a few keys: the progression people hear in half of all pop songs
KEYS = {"C": 0, "D": 2, "E": 4, "G": 7, "A": 9}
PROGRESSION = [(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")]


def _midi_hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def _chord(root: int, quality: str) -> list[int]:
    third = 3 if quality == "min" else 4
    return [root, root + third, root + 7, root + 12]


def _pad(freqs: list[float], n: int) -> np.ndarray:
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for f in freqs:
        for detune in (-0.12, 0.12):           # two slightly detuned voices = warmth
            ff = f * 2 ** (detune / 12)
            out += np.sin(2 * np.pi * ff * t) + 0.25 * np.sin(4 * np.pi * ff * t)
    attack, release = min(n, int(.35 * RATE)), min(n, int(.5 * RATE))
    env = np.ones(n)
    env[:attack] = np.linspace(0, 1, attack)
    env[n - release:] *= np.linspace(1, 0, release)
    return out * env / (2 * len(freqs))


def _kick(n: int) -> np.ndarray:
    t = np.arange(n) / RATE
    freq = 50 + 90 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t * 12)


def _hat(n: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n) / RATE
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0)          # crude high-pass: hats are bright
    return noise * np.exp(-t * 70) * .25


def _tone(freq: float, n: int, decay: float) -> np.ndarray:
    t = np.arange(n) / RATE
    return (np.sin(2 * np.pi * freq * t) + .3 * np.sin(4 * np.pi * freq * t)) * np.exp(-t * decay)


def _place(track: np.ndarray, sound: np.ndarray, at: float, gain: float) -> None:
    i = int(at * RATE)
    if i >= len(track):
        return
    piece = sound[: len(track) - i]
    track[i:i + len(piece)] += piece * gain


def bpm_of(mood: str) -> int:
    return MOODS.get(mood, MOODS["upbeat"])[0]


def bed(total: float, mood: str = "upbeat", key: str = "C", seed: int = 1,
        offset: float = 0.0) -> np.ndarray:
    """Stereo bed of `total` seconds, peak-normalised to 1, with gentle fade in/out.
    Bars start at `offset` seconds (mod one bar), so the grid can be lined up with the edit."""
    bpm, kick, hats, bass, pluck = MOODS.get(mood, MOODS["upbeat"])
    beat = 60 / bpm
    bar = beat * 4
    lead = (bar - offset % bar) % bar          # render this much extra and drop it from the start
    n = int(total * RATE)
    full = int((total + lead) * RATE) + 1
    left, right = np.zeros(full), np.zeros(full)
    total = total + lead
    rng = np.random.default_rng(seed)
    base = 48 + KEYS.get(key, 0)              # C3-ish
    kick_s, tone_n = _kick(int(.35 * RATE)), int(beat * RATE)
    bars = int(np.ceil(total / bar))
    for b in range(bars):
        start = b * bar
        root, quality = PROGRESSION[b % len(PROGRESSION)]
        notes = _chord(base + 12 + root, quality)
        pad = _pad([_midi_hz(x) for x in notes], int(bar * RATE))
        _place(left, pad, start, .55)
        _place(right, np.roll(pad, 240), start, .55)        # 5 ms offset = stereo width
        for k in range(4):
            t = start + k * beat
            if kick and (mood == "energetic" or k in (0, 2)):
                _place(left, kick_s, t, .9)
                _place(right, kick_s, t, .9)
            if hats:
                h = _hat(int(.08 * RATE), rng)
                _place(left, h, t + beat / 2, .5)
                _place(right, h, t + beat / 2 + .003, .5)
            if bass:
                b_tone = _tone(_midi_hz(base - 12 + root), tone_n, 5)
                _place(left, b_tone, t, .45)
                _place(right, b_tone, t, .45)
            if pluck:
                p = _tone(_midi_hz(notes[(b + k) % len(notes)] + 12), tone_n, 7)
                _place(left if k % 2 else right, p, t + beat / 2, .22)
    skip = int(lead * RATE)
    out = np.stack([left, right], axis=1)[skip:skip + n]
    peak = np.abs(out).max() or 1
    out /= peak
    fade_in, fade_out = min(n, int(.8 * RATE)), min(n, int(1.5 * RATE))
    out[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    out[n - fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    return out


def write_bed(total: float, mood: str, path: Path, seed: int = 1, offset: float = 0.0) -> Path | None:
    """WAV for the render; None when there is nothing to play."""
    if not mood or total < 1:
        return None
    keys = list(KEYS)
    data = bed(total, mood, keys[seed % len(keys)], seed, offset)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
    return path
