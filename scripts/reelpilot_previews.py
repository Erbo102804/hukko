"""Render the style-picker preview clips: one short muted-autoplay reel per editing style.

Usage (from the repo root):
    src/reelpilot/.venv/bin/python scripts/reelpilot_previews.py path/to/talking_clip.mp4 [--lang ru]
    src/reelpilot/.venv/bin/python scripts/reelpilot_previews.py path/to/folder  # <style>.mp4 per style

Writes src/reelpilot/web/static/styles/<style>.mp4 and <style>.webp (poster).
Use a real 15-40 s talking-head clip: the previews are what customers judge us by.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image  # noqa: E402
from reelpilot.engine.director import ClaudeDirector, HeuristicDirector  # noqa: E402
from reelpilot.engine.pipeline import edit_video  # noqa: E402
from reelpilot.engine.styles import STYLES  # noqa: E402
from reelpilot.engine.transcribe import WhisperTranscriber  # noqa: E402
from reelpilot.web.config import load_env_file  # noqa: E402

OUT = ROOT / "src/reelpilot/web/static/styles"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("clip", type=Path)
    p.add_argument("--lang", default="ru")
    p.add_argument("--seconds", type=float, default=14.0, help="length of each preview")
    p.add_argument("--only", nargs="*", help="style keys to render")
    args = p.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    load_env_file()                     # same keys as the server, so the AI director edits the previews
    whisper = WhisperTranscriber("small")
    cache: dict = {}

    def transcribe(path, language):  # a shared source is transcribed once
        if path not in cache:
            cache[path] = whisper(path, language)
        return cache[path]

    has_key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    director = ClaudeDirector() if has_key else HeuristicDirector()
    for key, style in STYLES.items():
        if args.only and key not in args.only:
            continue
        clip = args.clip / f"{key}.mp4" if args.clip.is_dir() else args.clip
        if not clip.is_file():
            print("–", key, "нет исходника", clip)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / "full.mp4"
            edit_video(clip, full, style.options(args.lang), transcribe, director=director)
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-i", str(full), "-t", str(args.seconds),
                "-vf", "scale=720:1280", "-c:v", "libx264", "-crf", "24", "-preset", "slow",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(OUT / f"{key}.mp4"),
            ], check=True)
            frame = Path(tmp) / "poster.png"
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-ss", "1.2", "-i", str(OUT / f"{key}.mp4"),
                "-frames:v", "1", str(frame),
            ], check=True)
            Image.open(frame).save(OUT / f"{key}.webp", quality=78)  # many ffmpeg builds lack libwebp
        print("✓", key, style.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
