"""Automatic colour correction before the style's grade, the way an editor balances a shot first.

Phone footage is often too dark (room light) or tinted (warm bulbs, cold daylight through a
window). We sample a few frames, measure brightness and the colour cast on the mid-tones, and
return a gentle ffmpeg correction. The style's creative grade is applied after it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .models import MediaInfo

TARGET_LUMA = .46        # comfortable exposure for a face on a phone screen
MAX_GAMMA = 1.35         # never lift so hard that noise shows
MAX_CAST = .06           # largest colour correction, per channel (share of full scale)


def measure(source: Path, info: MediaInfo, samples: int = 6) -> tuple[float, np.ndarray] | None:
    """(mean luma 0-1, mean RGB of the mid-tones 0-1) over a few frames, or None."""
    import cv2

    capture = cv2.VideoCapture(str(source))
    pixels = []
    try:
        if not capture.isOpened():
            return None
        for k in range(samples):
            capture.set(cv2.CAP_PROP_POS_MSEC, info.duration * (k + .5) / samples * 1000)
            ok, frame = capture.read()
            if ok:
                small = cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA)
                pixels.append(small[:, :, ::-1].reshape(-1, 3) / 255.0)   # BGR -> RGB
    except cv2.error:
        return None
    finally:
        capture.release()
    if not pixels:
        return None
    rgb = np.concatenate(pixels)
    luma = rgb @ np.array([.2126, .7152, .0722])
    mid = rgb[(luma > .2) & (luma < .8)]
    return float(luma.mean()), (mid if len(mid) else rgb).mean(axis=0)


def correction(luma: float, rgb: np.ndarray) -> str:
    """ffmpeg filters for exposure and white balance; "" when the shot is already fine."""
    filters = []
    if luma < TARGET_LUMA - .06:
        # ffmpeg eq: out = in^(1/gamma), so gamma > 1 lifts shadows and mids, highlights stay
        gamma = min(MAX_GAMMA, float(np.log(max(luma, .05)) / np.log(TARGET_LUMA)))
        filters.append(f"eq=gamma={gamma:.3f}")
    elif luma > TARGET_LUMA + .2:
        filters.append(f"eq=gamma={max(.85, float(np.log(luma) / np.log(TARGET_LUMA + .12))):.3f}")
    grey = float(rgb.mean())
    shift = np.clip(grey - rgb, -MAX_CAST, MAX_CAST)    # push each channel toward neutral
    if np.abs(shift).max() > .015:
        r, g, b = (float(x) for x in shift)
        filters.append(f"colorbalance=rm={r:.3f}:gm={g:.3f}:bm={b:.3f}")
    return ",".join(filters)


def auto_correct(source: Path, info: MediaInfo) -> str:
    try:
        measured = measure(source, info)
    except Exception:  # noqa: BLE001 - colour is a polish step, never a blocker
        return ""
    return correction(*measured) if measured else ""
