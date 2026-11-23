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
    punches: list[Segment] | None = None, punch_zoom: float = 1.0, grade: str = "",
    progress: tuple[int, int, int, int] | None = None, sfx: Path | None = None,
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
    if grade:
        frame += f",{grade}"
    zoom_expr = camera_zoom(close_shots or [], zoom, punches or [], punch_zoom)
    if zoom_expr:
        # Keep the overlay in screen coordinates: only the footage changes size.
        frame += (f",zoompan=z='{zoom_expr}':x='iw/2-iw/zoom/2':"
                  f"y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps}")
    parts.append(f"[vc]{frame}[base]")

    if captions is not None:
        parts.append(f"[1:v]format=rgba,scale={w}:{h}[cap]")
        parts.append("[base][cap]overlay=0:0:eof_action=pass:format=auto[comp]")
    else:
        parts.append("[base]null[comp]")
    bar = ""
    if progress:
        total = sum(s.duration for s in segments)
        r, g, b, a = progress
        thick = max(6, h // 160)
        bar = (f",drawbox=x=0:y=ih-{thick}:w='iw*min(1,t/{total:.3f})':h={thick}:"
               f"color=0x{r:02x}{g:02x}{b:02x}@{a / 255:.2f}:t=fill")
    parts.append(f"[comp]format=yuv420p{bar}[vout]")
    sfx_input = 1 + (captions is not None)
    if audio and sfx is not None:
        parts.append("[ac]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[voice]")
        parts.append(f"[{sfx_input}:a]aresample=48000,volume=0.9[fx]")
        parts.append("[voice][fx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]")
    elif audio:
        parts.append("[ac]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if captions is not None:
        cmd += ["-f", "concat", "-safe", "0", "-i", str(captions)]
    if audio and sfx is not None:
        cmd += ["-i", str(sfx)]
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart", str(output),
    ]
    return cmd


def camera_zoom(close: list[Segment], close_zoom: float, punches: list[Segment],
                punch_zoom: float, ease: float = .12) -> str:
    """zoompan z-expression: eased push-ins (gentle on phrases, hard on punch words)."""
    terms = []
    for shots, z in ((close, close_zoom), (punches, punch_zoom)):
        if z <= 1:
            continue
        for s in shots:
            terms.append(f"{z - 1:.3f}*between(ot,{s.start:.3f},{s.end:.3f})"
                         f"*min(1,(ot-{s.start:.3f})/{ease})")
    if not terms:
        return ""
    peak = max(close_zoom, punch_zoom) - 1
    return f"1+min({peak:.3f},{'+'.join(terms)})"


def render(cmd: list[str]) -> None:
    run(cmd)
