"""Speech-to-text with word timestamps (faster-whisper, runs locally)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Protocol

from .models import Word


class Transcriber(Protocol):
    def __call__(self, path: Path, language: str | None) -> tuple[list[Word], str]:
        """Return (words, detected_language)."""


def load_audio(path: Path, rate: int = 16000):
    """Decode to 16 kHz mono float32 with ffmpeg (avoids PyAV version clashes)."""
    import numpy as np

    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path),
         "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
        capture_output=True, check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32)


class WhisperTranscriber:
    def __init__(self, model_size: str = "small") -> None:
        self.model_size = model_size
        self._model = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel  # heavy import, load lazily

            self._model = WhisperModel(self.model_size, device="auto", compute_type="int8")
        return self._model

    def __call__(self, path: Path, language: str | None) -> tuple[list[Word], str]:
        segments, info = self._load().transcribe(
            load_audio(path),
            language=language,
            word_timestamps=True,
            vad_filter=False,  # we want hesitations kept so we can cut them
        )
        words = [
            Word(float(w.start), float(w.end), w.word.strip())
            for seg in segments
            for w in (seg.words or [])
            if w.word.strip()
        ]
        return words, info.language
