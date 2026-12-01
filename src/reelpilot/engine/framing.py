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


def face_band(source: Path, info: MediaInfo, center: float = .5, zoom: float = 1.12) -> tuple[float, float] | None:
    """Where the speaker's face sits vertically in the 9:16 output: (top, bottom) as shares of the
    frame height, widened for the camera push-ins. None when no steady single face is found."""
    import cv2

    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    capture = cv2.VideoCapture(str(source))
    tops, bottoms = [], []
    try:
        if detector.empty() or not capture.isOpened():
            return None
        for fraction in (.1, .3, .5, .7, .9):
            capture.set(cv2.CAP_PROP_POS_MSEC, info.duration * fraction * 1000)
            ok, frame = capture.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            crop_w = min(w, round(h * 9 / 16))
            x0 = int(min(max(w * center - crop_w / 2, 0), w - crop_w))
            crop = frame[:, x0:x0 + crop_w]
            scale = min(1.0, 480 / crop_w)
            small = cv2.resize(crop, (round(crop_w * scale), round(h * scale)))
            # even out lighting first: moody, backlit and neon-lit shots hide faces otherwise
            gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            faces = detector.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4,
                                              minSize=(max(24, small.shape[1] // 10),) * 2)
            if len(faces):
                _, y, _, fh = max(faces, key=lambda f: f[2] * f[3])     # the speaker is the biggest face
                # the box covers brows to lips: add forehead and hair above it, chin and neck below
                top, bottom = (y - fh * .35) / small.shape[0], (y + fh * 1.3) / small.shape[0]
                tops.append(.5 + (top - .5) * zoom)
                bottoms.append(.5 + (bottom - .5) * zoom)
    except cv2.error:
        return None
    finally:
        capture.release()
    if len(tops) < 3:
        return None
    return max(0.0, float(median(tops))), min(1.0, float(median(bottoms)))
