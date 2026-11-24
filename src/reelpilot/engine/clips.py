"""Join several raw clips (takes, angles, phone files) into one source video, in order.

Clips from different phones/cameras differ in size, frame rate, orientation and audio, so each
is first normalised to the first clip's frame (cover-scaled and centre-cropped), 30 fps,
48 kHz stereo (silence added when a clip has no sound), then the parts are concatenated.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable

from .media import probe, run

MAX_SIDE = 1920


def target_size(first) -> tuple[int, int]:
    w, h = first.width, first.height
    scale = min(1.0, MAX_SIDE / max(w, h))
    return int(w * scale) // 2 * 2, int(h * scale) // 2 * 2


def normalize(src: Path, dst: Path, size: tuple[int, int]) -> None:
    info = probe(src)
    w, h = size
    video = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
             f"setsar=1,fps=30,format=yuv420p[v]")
    if info.has_audio:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
               "-filter_complex", video + ";[0:a]aresample=48000,aformat=channel_layouts=stereo[a]"]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
               "-f", "lavfi", "-t", f"{info.duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
               "-filter_complex", video + ";[1:a]anull[a]"]
    run(cmd + ["-map", "[v]", "-map", "[a]", "-t", f"{info.duration:.3f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
               str(dst)])


def join_clips(parts: list[Path], output: Path, log: Callable[[str], None] = lambda _m: None) -> Path:
    if not parts:
        raise ValueError("Нет файлов для склейки")
    if len(parts) == 1:
        return parts[0]
    size = target_size(probe(parts[0]))
    with tempfile.TemporaryDirectory(prefix="reelpilot-join-") as tmp:
        normalized = []
        for i, part in enumerate(parts, 1):
            log(f"Готовлю файл {i} из {len(parts)}…")
            dst = Path(tmp) / f"n{i:02d}.mp4"
            normalize(part, dst, size)
            normalized.append(dst)
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p in normalized))
        log("Склеиваю файлы в один…")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing.name,
             "-c", "copy", "-movflags", "+faststart", str(output.resolve())], cwd=Path(tmp))
    return output
