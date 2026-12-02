"""Orchestrates: probe -> transcribe -> cut -> hook -> captions -> render."""
from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable

from . import beat
from . import captions as cap
from . import music as bed
from . import sfx as sound
from . import render as rnd
from . import timeline as tl
from .motion import Graphic, layout_for, write_motion
from .director import Director, HeuristicDirector, apply_plan
from .color import auto_correct
from .framing import face_band, speaker_center
from .hook import HookPicker
from .media import probe, require_ffmpeg
from .quality import bad_shots
from .models import EditOptions, HookChoice, Segment, Word
from .transcribe import Transcriber

ALLOWED_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}


@dataclass
class EditResult:
    output: Path
    source_seconds: float
    output_seconds: float
    cuts: int
    language: str | None
    hook: HookChoice | None
    transcript: str
    warnings: list[str] = field(default_factory=list)
    retakes: int = 0
    style: str = ""
    broll: list[dict] = field(default_factory=list)   # cutaways used: output-time start/end + query

    def to_json(self) -> dict:
        d = asdict(self)
        d["output"] = str(self.output)
        return d


def motion_graphics(words: list[Word], total: float) -> list[Graphic]:
    """Graphics anchored on output-timeline words; each holds until the next one in its slot."""
    anchored = []
    seen = set()
    for w in words:
        if w.gfx and w.gfx not in seen:      # a hook teaser can repeat a word; keep the first
            seen.add(w.gfx)
            anchored.append((w.start, json.loads(w.gfx)))
    out: list[Graphic] = []
    for n, (start, g) in enumerate(anchored):
        hold = {"title": 3.0, "counter": 2.2, "sticker": 1.6, "list": 3.5}.get(g["kind"], 2.0)
        end = start + hold
        same = [s for s, h in anchored[n + 1:] if h["kind"] == g["kind"] or
                {h["kind"], g["kind"]} <= {"counter", "sticker"}]
        if same:
            end = min(end, same[0] - .05)
        end = min(end, total)
        if end - start >= .6:
            out.append(Graphic(g["kind"], round(start, 3), round(end, 3), g.get("text", ""),
                               float(g.get("value") or 0), int(g.get("total") or 0),
                               g.get("prefix", ""), g.get("suffix", "")))
    return out


def caption_place(style, face: tuple[float, float] | None):
    """Move the caption line off the mouth: below the chin, or into the lower third."""
    if face is None:
        return style
    top, bottom = face
    if not (top - .02 < style.position < bottom + .03):
        return style                                 # the line is already clear of the face
    below = bottom + .06
    return replace(style, position=round(min(max(below, .74), .84), 3))


def broll_spans(words: list[Word], min_len: float = 1.0) -> list[tuple[Segment, str]]:
    """Group consecutive output-timeline words tagged with the same stock query into spans."""
    spans: list[tuple[Segment, str]] = []
    for w in words:
        if not w.broll:
            continue
        if spans and spans[-1][1] == w.broll and w.start - spans[-1][0].end < .6:
            spans[-1] = (Segment(spans[-1][0].start, w.end), w.broll)
        else:
            spans.append((Segment(w.start, w.end), w.broll))
    return [(Segment(round(s.start, 3), round(s.end + .15, 3)), q) for s, q in spans if s.duration >= min_len]


def validate_input(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Video not found: {path}")
    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError(f"Unsupported file type {path.suffix}; use one of {sorted(ALLOWED_SUFFIXES)}")
    return path


def edit_video(
    source: Path,
    output: Path,
    options: EditOptions,
    transcriber: Transcriber,
    hook_picker: HookPicker | None = None,
    log: Callable[[str], None] = lambda _m: None,
    director: Director | None = None,
    stock: Callable[[str, float, Path], Path | None] | None = None,
    broll_hints: list[str] = (),
) -> EditResult:
    """`stock(query, seconds, folder)` downloads a cutaway clip or returns None (see web/stock.py)."""
    require_ffmpeg()
    source = validate_input(source)
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    info = probe(source)
    warnings: list[str] = []

    log("Распознаю речь…")
    words, language = transcriber(source, options.language) if info.has_audio else ([], None)
    words = tl.join_split_numbers(words)

    log("Ищу паузы…")
    if info.has_audio:
        silences = tl.detect_silences(source, options.silence_db, options.min_silence)
        body = tl.keep_segments(info.duration, silences, options.padding, options.min_keep)
    else:
        body = [Segment(0.0, info.duration)]
        warnings.append("В видео нет звука: паузы и субтитры пропущены")
    if options.remove_fillers and words:
        body = tl.cut_fillers(body, words, options.min_keep)
    if words:
        body = tl.protect_speech(body, words, info.duration)
        # dead air between sentences, even when room noise kept it above the silence threshold
        body = tl.cut_spans(body, tl.word_gaps(words, max(.45, options.min_silence)), options.min_keep)
    log("Ищу неудачные кадры…")
    bad = bad_shots(source, info)
    if bad:   # a bad picture with nobody talking (reaching for the phone, a swing) simply goes
        quiet = [seg for seg, _r in bad if not any(w.start < seg.end and seg.start < w.end for w in words)]
        if quiet:
            body = tl.cut_spans(body, quiet, options.min_keep)
    retakes = 0
    if words:
        log("Монтирую как режиссёр: дубли, акценты, наезды…")
        try:
            plan = (director or HeuristicDirector())(words, style=options.caption_style, hints=list(broll_hints),
                                                     bad=bad)
        except Exception as exc:  # the AI director is an upgrade, never a blocker
            warnings.append(f"ИИ-режиссёр недоступен, использую базовый: {exc}")
            plan = HeuristicDirector()(words)
        words, spans = apply_plan(words, plan)
        retakes = len(spans)
        body = tl.cut_spans(body, spans, options.min_keep)
        # no wordless heads and tails: no fumbling with the phone at the joins or after the last word
        body = tl.trim_to_speech(body, words, lead=max(.1, options.padding), tail=max(.25, options.padding + .15),
                                 min_keep=options.min_keep, silences=silences if info.has_audio else [])
    if not body:
        body = [Segment(0.0, info.duration)]
        warnings.append("Не нашёл речь: оставил видео целиком")

    hook: HookChoice | None = None
    segments = list(body)
    if options.hook and hook_picker is not None and words:
        log("Выбираю хук…")
        try:
            hook = hook_picker(words, options.max_hook_seconds)
        except Exception as exc:  # network/auth problems must not kill the edit
            warnings.append(f"Хук не выбран: {exc}")
        if hook is not None:
            segments, _how = tl.place_hook(Segment(hook.start, hook.end), body, options.max_hook_seconds)

    size = rnd.output_size(info, options.vertical, options.width, options.height)
    out_words = tl.remap_words(words, segments)
    style = options.caption_style or cap.CLASSIC
    punches = tl.punch_shots(out_words) if style.punch_zoom > 1 else []
    shots = [s for s in tl.close_shots(out_words, style.shot_spacing)
             if not any(p.start < s.end and s.start < p.end for p in punches)]
    total = sum(s.duration for s in segments)

    center = speaker_center(source, info) if options.vertical else .5
    face = face_band(source, info, center) if options.vertical else None
    style = caption_place(style, face)              # captions under the chin when the face fills the frame

    with tempfile.TemporaryDirectory(prefix="reelpilot-") as tmp:
        listing = None
        if options.subtitles and out_words:
            log("Рисую субтитры…")
            events = cap.build_events(out_words, options.words_per_caption, uppercase=style.uppercase)
            listing = cap.write_overlay(events, total, size[0], size[1], Path(tmp), style)
        motion = None
        graphics = motion_graphics(out_words, total)
        music_on = bool(options.music and style.music and info.has_audio)
        offset = 0.0
        if music_on:   # line the beat grid up with the edit, then pull push-ins and graphics onto it
            bpm = bed.bpm_of(style.music)
            offset = beat.best_offset([p.start for p in punches] + [g.start for g in graphics], bpm,
                                      tl.cut_points(segments, min_skip=0))
            grid = beat.beat_grid(total, bpm, offset)
            punches, shots = beat.snap_segments(punches, grid), beat.snap_segments(shots, grid)
            graphics = beat.snap_graphics(graphics, grid)
        fx = None
        if style.sfx and info.has_audio:
            cuts = tl.cut_points(segments, min_skip=.8, min_gap=2.5)
            pops = [g.start for g in graphics if g.kind != "title"] if style.motion != "none" else []
            fx = sound.build_track(total, cuts, [p.start for p in punches], Path(tmp) / "sfx.wav", pops=pops)
        bed_path = None
        if music_on:
            # the same reel always gets the same tune; different reels get different keys
            seed = sum(map(ord, source.name)) % 97
            bed_path = bed.write_bed(total, style.music, Path(tmp) / "music.wav", seed=seed, offset=offset)
        if graphics and style.motion != "none":
            log("Анимирую графику…")
            flashes = [g.start for g in graphics if g.kind == "sticker"]
            lay = layout_for(face, style.position)          # keep titles and numbers off the face
            motion = write_motion(graphics, flashes, total, size[0], size[1], Path(tmp) / "motion", style, lay)
        jumps = []
        if style.jump_zoom > 1:   # every other kept piece is framed tighter: the classic jump cut
            at = 0.0
            for n, seg in enumerate(segments):
                if n % 2 and seg.duration >= .7:
                    jumps.append(Segment(round(at, 3), round(at + seg.duration, 3)))
                at += seg.duration
        hits = []
        if style.shake:
            hits = sorted({round(p.start, 3) for p in punches} |
                          {g.start for g in graphics if g.kind == "sticker"})
        cutaways = []
        if stock is not None:
            spans = broll_spans(out_words)
            if spans:
                log("Подбираю перебивки из стоков…")
            for seg, query in spans:
                try:
                    clip = stock(query, seg.duration, Path(tmp))
                except Exception as exc:  # stock footage is a bonus, never a blocker
                    warnings.append(f"Перебивка «{query}» не загрузилась: {exc}")
                    continue
                if clip is not None:
                    cutaways.append((seg, query, clip))
        # retention: never let the picture sit still for long (needs a style that re-frames)
        changes = ([0.0] + tl.cut_points(segments, min_skip=0)
                   + [x for p in punches for x in (p.start, p.end)] + [x for s in shots for x in (s.start, s.end)]
                   + [x for j in jumps for x in (j.start, j.end)] + [g.start for g in graphics]
                   + [x for seg, _q, _c in cutaways for x in (seg.start, seg.end)])
        filler = tl.dead_air(changes, total) if (style.jump_zoom > 1 or style.close_zoom > 1) else []
        if style.jump_zoom > 1:
            jumps = sorted(jumps + filler, key=lambda s: s.start)
        else:
            shots = sorted(shots + filler, key=lambda s: s.start)
        punches, shots, jumps = tl.bridge_zooms([punches, shots, jumps])   # no zoom pumping
        log("Рендерю ролик…")
        fix = auto_correct(source, info)          # balance the shot first, then the style's look
        grade = ",".join(x for x in (fix, style.grade) if x)
        cmd = rnd.build_command(source, output, segments, info, size, options.vertical, listing,
                                close_shots=shots, zoom=style.close_zoom, center=center,
                                punches=punches, punch_zoom=style.punch_zoom, grade=grade,
                                progress=style.progress, sfx=fx,
                                broll=[(seg, clip) for seg, _q, clip in cutaways], motion=motion,
                                jumps=jumps, jump_zoom=style.jump_zoom, shake=hits, music=bed_path,
                                letterbox=style.letterbox)
        rnd.render(cmd)

    result = EditResult(
        output=output,
        source_seconds=round(info.duration, 2),
        output_seconds=round(probe(output).duration, 2),
        cuts=max(0, len(body) - 1),
        language=language,
        hook=hook,
        transcript=" ".join(w.text for w in words),
        warnings=warnings,
        retakes=retakes,
        style=style.name,
        broll=[{"start": round(seg.start, 2), "end": round(seg.end, 2), "query": q}
               for seg, q, _clip in cutaways],
    )
    output.with_suffix(".json").write_text(
        json.dumps(result.to_json(), ensure_ascii=False, indent=2)
    )
    return result
