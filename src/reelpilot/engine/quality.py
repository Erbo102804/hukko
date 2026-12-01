"""Find bad shots the way an editor scrubbing the timeline would: blurry, too dark, the face
gone from the frame, or the camera swinging (picking up / putting down the phone).

Each moment is judged against the video's own typical frame, so a dim but steady room is
not "bad" — only the moments that are clearly worse than the rest are.
"""
from __future__ import annotations

from pathlib import Path
from statistics import median

import numpy as np

from .models import MediaInfo, Segment

STEP = .25            # seconds between sampled frames
MIN_BAD = .5          # shorter glitches are not worth a cut
REASONS = {"blur": "размыто", "dark": "темно", "no_face": "лицо вне кадра", "shake": "камера дёргается",
           "framing": "лицо съехало"}


def sample(source: Path, info: MediaInfo, step: float = STEP) -> list[dict]:
    """Per-moment measurements: sharpness, brightness, face found, motion since last frame."""
    import cv2

    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    capture = cv2.VideoCapture(str(source))
    out: list[dict] = []
    prev = None
    try:
        if not capture.isOpened():
            return []
        fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
        every = max(1, round(fps * step))       # read straight through: seeking is far slower
        index, t = -1, 0.0
        while True:
            index += 1
            if not capture.grab():
                break
            if index % every:
                continue
            t = index / fps
            ok, frame = capture.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            scale = 320 / max(w, h)
            small = cv2.resize(frame, (max(1, round(w * scale)), max(1, round(h * scale))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = detector.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.1, minNeighbors=4,
                                              minSize=(max(20, gray.shape[1] // 10),) * 2)
            motion = float(np.abs(gray.astype(np.int16) - prev).mean()) / 255 if prev is not None else 0.0
            box = max(faces, key=lambda f: f[2] * f[3]) if len(faces) else None
            out.append({"t": round(t, 3), "sharp": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
                        "light": float(gray.mean()) / 255, "face": box is not None, "motion": motion,
                        "fy": (box[1] + box[3] / 2) / gray.shape[0] if box is not None else None,
                        "fs": box[3] / gray.shape[0] if box is not None else None})
            prev = gray.astype(np.int16)
    except cv2.error:
        return []
    finally:
        capture.release()
    return out


def judge(samples: list[dict], step: float = STEP) -> list[tuple[Segment, str]]:
    """Group clearly-worse moments into spans with the main reason."""
    if len(samples) < 8:
        return []
    sharp = median(s["sharp"] for s in samples)
    light = median(s["light"] for s in samples)
    motion = median(s["motion"] for s in samples)
    faces = sum(s["face"] for s in samples) / len(samples)
    ys = [s["fy"] for s in samples if s.get("fy") is not None]
    sizes = [s["fs"] for s in samples if s.get("fs") is not None]
    face_y, face_size = (median(ys), median(sizes)) if len(ys) >= 4 else (None, None)
    flags: list[str | None] = []
    for s in samples:
        reason = None
        if s["motion"] > max(.08, motion * 4):
            reason = "shake"
        elif s["sharp"] < sharp * .25:
            reason = "blur"
        elif s["light"] < min(.12, light * .45):
            reason = "dark"
        elif faces >= .7 and not s["face"]:
            reason = "no_face"          # the speaker is normally in frame, here they are not
        elif face_y is not None and s.get("fy") is not None and (
                abs(s["fy"] - face_y) > .18 or s["fs"] < face_size * .6):
            reason = "framing"          # the phone tilted: face dropped, slid away or shrank
        flags.append(reason)
    spans: list[tuple[Segment, str]] = []
    i = 0
    while i < len(flags):
        if flags[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < len(flags) and flags[j + 1] is not None:
            j += 1
        start, end = samples[i]["t"], samples[j]["t"] + step
        if end - start >= MIN_BAD:
            reasons = [f for f in flags[i:j + 1] if f]
            spans.append((Segment(start, end), max(set(reasons), key=reasons.count)))
        i = j + 1
    return spans


def bad_shots(source: Path, info: MediaInfo) -> list[tuple[Segment, str]]:
    try:
        return judge(sample(source, info))
    except Exception:  # noqa: BLE001 - quality checks improve the cut, never block it
        return []
