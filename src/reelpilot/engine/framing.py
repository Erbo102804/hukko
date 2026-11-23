"""Choose a stable horizontal crop for a single, consistently visible speaker."""
from pathlib import Path
from statistics import median

from .models import MediaInfo


def speaker_center(source: Path, info: MediaInfo) -> float:
    if info.width / info.height <= 0.62:
        return .5
    import cv2

    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    capture = cv2.VideoCapture(str(source))
    samples = []
    try:
        if detector.empty() or not capture.isOpened():
            return .5
        for fraction in (.05, .2, .35, .5, .65, .8, .95):
            capture.set(cv2.CAP_PROP_POS_MSEC, info.duration * fraction * 1000)
            ok, frame = capture.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            if abs(w / h - info.width / info.height) > .05:
                return .5
            width = min(640, w)
            small = cv2.resize(frame, (width, round(h * width / w)))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = detector.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5,
                                              minSize=(24, 24))
            if len(faces) == 1:
                x, _, fw, _ = faces[0]
                samples.append((x + fw / 2) / width)
    except cv2.error:
        return .5
    finally:
        capture.release()
    if len(samples) < 4 or max(samples) - min(samples) > .18:
        return .5
    return float(median(samples))
