"""Build and run the single ffmpeg pass that produces the final reel."""
from __future__ import annotations

from pathlib import Path

from .media import run
from .models import MediaInfo, Segment


def output_size(info: MediaInfo, vertical: bool, width: int, height: int) -> tuple[int, int]:
    if vertical:
        return width, height
    return info.width // 2 * 2, info.height // 2 * 2


def build_command(
    source: Path,
    output: Path,
    segments: list[Segment],
    info: MediaInfo,
    size: tuple[int, int],
    vertical: bool,
    captions: Path | None = None,
    fps: int = 30,
    *, close_shots: list[Segment] | None = None, zoom: float = 1.0, center: float = .5,
) -> list[str]:
    if not segments:
        raise ValueError("Nothing to render: no segments kept")
    w, h = size
    audio = info.has_audio
    parts: list[str] = []
    concat_in = ""
    for i, s in enumerate(segments):
        parts.append(f"[0:v]trim=start={s.start:.3f}:end={s.end:.3f},setpts=PTS-STARTPTS[v{i}]")
        concat_in += f"[v{i}]"
        if audio:
            edge = min(.006, s.duration / 4)
            fades = ""
            if i > 0:
                fades += f",afade=t=in:st=0:d={edge:.5f}"
            if i + 1 < len(segments):
                fades += f",afade=t=out:st={s.duration - edge:.5f}:d={edge:.5f}"
            parts.append(f"[0:a]atrim=start={s.start:.3f}:end={s.end:.3f},asetpts=PTS-STARTPTS{fades}[a{i}]")
            concat_in += f"[a{i}]"
    parts.append(
        f"{concat_in}concat=n={len(segments)}:v=1:a={1 if audio else 0}[vc]" + ("[ac]" if audio else "")
    )

    if vertical:  # center-crop to 9:16, then scale
        frame = (f"crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
                 f"x='clip(iw*{center:.5f}-ow/2,0,iw-ow)',scale={w}:{h},setsar=1,fps={fps}")
    else:
        frame = f"scale={w}:{h},setsar=1,fps={fps}"
    if close_shots and zoom > 1:
        # Keep the overlay in screen coordinates: only the footage changes size.
        ranges = "+".join(f"between(ot,{s.start:.3f},{s.end:.3f})" for s in close_shots)
        frame += (f",zoompan=z='if({ranges},{zoom},1)':x='iw/2-iw/zoom/2':"
                  f"y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps}")
    parts.append(f"[vc]{frame}[base]")

    if captions is not None:
        parts.append(f"[1:v]format=rgba,scale={w}:{h}[cap]")
        parts.append("[base][cap]overlay=0:0:eof_action=pass:format=auto,format=yuv420p[vout]")
    else:
        parts.append("[base]format=yuv420p[vout]")
    if audio:
        parts.append("[ac]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if captions is not None:
        cmd += ["-f", "concat", "-safe", "0", "-i", str(captions)]
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart", str(output),
    ]
    return cmd


def render(cmd: list[str]) -> None:
    run(cmd)
