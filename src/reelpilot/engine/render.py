"""Build and run the single ffmpeg pass that produces the final reel."""
from __future__ import annotations

from pathlib import Path

from .media import run
from .models import MediaInfo, Segment


BROLL_SKIP = 1.0    # seconds cut from the head of every stock cutaway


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
    broll: list[tuple[Segment, Path]] | None = None, motion: Path | None = None,
    jumps: list[Segment] | None = None, jump_zoom: float = 1.0, shake: list[float] | None = None,
    music: Path | None = None, letterbox: float = 0.0,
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

    zoom_expr = camera_zoom(close_shots or [], zoom, punches or [], punch_zoom, jumps=jumps or [],
                            jump_zoom=jump_zoom, shaking=bool(shake))
    sw, sh = w, h
    if vertical:  # center-crop to 9:16, then scale
        frame = (f"crop='min(iw,ih*9/16)':'min(ih,iw*16/9)':"
                 f"x='clip(iw*{center:.5f}-ow/2,0,iw-ow)',scale={sw}:{sh}:flags=lanczos,setsar=1,fps={fps}")
    else:
        frame = f"scale={sw}:{sh}:flags=lanczos,setsar=1,fps={fps}"
    if grade:
        frame += f",{grade}"
    if zoom_expr:
        # Keep the overlay in screen coordinates: only the footage changes size.
        jx, jy = shake_offsets(shake or [], sh)
        frame += (f",zoompan=z='{zoom_expr}':x='iw/2-iw/zoom/2{jx}':"
                  f"y='ih/2-ih/zoom/2{jy}':d=1:s={w}x{h}:fps={fps}")
    parts.append(f"[vc]{frame}[base]")

    # Cutaways: stock clips cover the speaker (voice keeps going), under the captions.
    broll = broll or []
    has_fx, has_music = audio and sfx is not None, audio and music is not None
    first_broll = 1 + (captions is not None) + has_fx + has_music
    layer = "base"
    for k, (seg, _clip) in enumerate(broll):
        out_fade = max(seg.start, seg.end - .12)
        parts.append(
            # skip the first second: stock clips often open on black or a fade-in
            f"[{first_broll + k}:v]trim=start={BROLL_SKIP}:duration={seg.duration:.3f},"
            f"setpts=PTS-STARTPTS+{seg.start:.3f}/TB,"
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps}"
            f"{',' + grade if grade else ''},format=yuva420p,"
            f"fade=t=in:st={seg.start:.3f}:d=0.12:alpha=1,fade=t=out:st={out_fade:.3f}:d=0.12:alpha=1[br{k}]")
        parts.append(f"[{layer}][br{k}]overlay=0:0:eof_action=pass:"
                     f"enable='between(t,{seg.start:.3f},{seg.end:.3f})'[cut{k}]")
        layer = f"cut{k}"

    if letterbox > 0:        # cinema bars over footage and cutaways; titles and captions stay on top
        bar = round(h * min(letterbox, .2))
        parts.append(f"[{layer}]drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                     f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill[lb]")
        layer = "lb"
    if motion is not None:   # motion design sits over the footage and cutaways, under the captions
        parts.append(f"[{first_broll + len(broll)}:v]format=rgba,scale={w}:{h}[mo]")
        parts.append(f"[{layer}][mo]overlay=0:0:eof_action=pass:format=auto[moc]")
        layer = "moc"
    if captions is not None:
        parts.append(f"[1:v]format=rgba,scale={w}:{h}[cap]")
        parts.append(f"[{layer}][cap]overlay=0:0:eof_action=pass:format=auto[comp]")
    else:
        parts.append(f"[{layer}]null[comp]")
    bar = ""
    if progress:
        total = sum(s.duration for s in segments)
        r, g, b, a = progress
        thick = max(6, h // 160)
        bar = (f",drawbox=x=0:y=ih-{thick}:w='iw*min(1,t/{total:.3f})':h={thick}:"
               f"color=0x{r:02x}{g:02x}{b:02x}@{a / 255:.2f}:t=fill")
    parts.append(f"[comp]format=yuv420p{bar}[vout]")
    if audio:
        parts += audio_chain(1 + (captions is not None), has_fx, has_music)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if captions is not None:
        cmd += ["-f", "concat", "-safe", "0", "-i", str(captions)]
    if has_fx:
        cmd += ["-i", str(sfx)]
    if has_music:
        cmd += ["-i", str(music)]
    for _seg, clip in broll:
        cmd += ["-stream_loop", "-1", "-an", "-i", str(clip)]
    if motion is not None:
        cmd += ["-f", "concat", "-safe", "0", "-i", str(motion)]
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += [
        # crf 18 + high profile: platforms re-encode every upload, so give them a clean master
        "-c:v", "libx264", "-preset", "faster", "-crf", "18", "-profile:v", "high",
        "-movflags", "+faststart", str(output),
    ]
    return cmd


# Voice like a studio mic: rumble and hiss off, room noise tracked and removed, a gate drops what
# is left between phrases (-34 dB); levels evened, a little presence.
# (anlmdn would clean more but crashes ffmpeg 9 inside this graph.)
VOICE = ("highpass=f=90,lowpass=f=12000,afftdn=nr=20:nf=-40:tn=1,"
         "agate=threshold=0.02:ratio=4:range=0.02:attack=8:release=250,"
         "acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2,"
         "equalizer=f=3500:t=q:w=1.2:g=2,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000")
MUSIC_LEVEL = 0.2   # bed under the voice; ducked further while someone speaks


def audio_chain(first_input: int, fx: bool, music: bool) -> list[str]:
    """Filters from the concatenated speech [ac] to [aout]: voice, ducked music bed, effects."""
    parts = [f"[ac]{VOICE}[voice]"]
    mix = ["[voice]"]
    if music:
        parts.append("[voice]asplit=2[vmix][vkey]")
        mix = ["[vmix]"]
        parts.append(f"[{first_input + fx}:a]aresample=48000,volume={MUSIC_LEVEL}[bed]")
        parts.append("[bed][vkey]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=350[duck]")
        mix.append("[duck]")
    if fx:
        parts.append(f"[{first_input}:a]aresample=48000,volume=0.9[fx]")
        mix.append("[fx]")
    if len(mix) == 1:
        parts.append("[voice]anull[aout]")
    else:
        parts.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,"
                     "alimiter=limit=0.95[aout]")
    return parts


def shake_offsets(starts: list[float], height: int, dur: float = .28) -> tuple[str, str]:
    """A short decaying camera shake after each hit (punchline, sticker slam)."""
    if not starts:
        return "", ""
    amp = height * .006
    xs, ys = [], []
    for t in starts:
        win = f"between(ot,{t:.3f},{t + dur:.3f})*(1-(ot-{t:.3f})/{dur})"
        xs.append(f"{amp:.1f}*sin(ot*61)*{win}")
        ys.append(f"{amp * .8:.1f}*cos(ot*53)*{win}")
    return "+" + "+".join(xs), "+" + "+".join(ys)


def camera_zoom(close: list[Segment], close_zoom: float, punches: list[Segment],
                punch_zoom: float, ease: float = .12, *, jumps: list[Segment] = (),
                jump_zoom: float = 1.0, shaking: bool = False) -> str:
    """zoompan z-expression: hard jump-cut framing, eased push-ins (phrases, punch words)."""
    terms = []
    if jump_zoom > 1:   # alternate framing on cuts: no easing, it is a cut
        terms += [f"{jump_zoom - 1:.3f}*between(ot,{s.start:.3f},{s.end:.3f})" for s in jumps]
    for shots, z in ((close, close_zoom), (punches, punch_zoom)):
        if z <= 1:
            continue
        for s in shots:
            terms.append(f"{z - 1:.3f}*between(ot,{s.start:.3f},{s.end:.3f})"
                         f"*min(1,(ot-{s.start:.3f})/{ease})")
    if not terms:
        return "1.03" if shaking else ""     # a little headroom so the shake never shows edges
    peak = max(close_zoom, punch_zoom, jump_zoom * close_zoom) - 1
    return f"{'1.03' if shaking else '1'}+min({peak:.3f},{'+'.join(terms)})"


def render(cmd: list[str]) -> None:
    run(cmd)
