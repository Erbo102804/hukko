"""Orchestrates: probe -> transcribe -> cut -> hook -> captions -> render."""
from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import captions as cap
from . import sfx as sound
from . import render as rnd
from . import timeline as tl
from .director import Director, HeuristicDirector, apply_plan
from .framing import speaker_center
from .hook import HookPicker
from .media import probe, require_ffmpeg
from .models import EditOptions, HookChoice, Segment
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

    def to_json(self) -> dict:
        d = asdict(self)
        d["output"] = str(self.output)
        return d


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
) -> EditResult:
    require_ffmpeg()
    source = validate_input(source)
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    info = probe(source)
    warnings: list[str] = []

    log("Распознаю речь…")
    words, language = transcriber(source, options.language) if info.has_audio else ([], None)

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
    retakes = 0
    if words:
        log("Монтирую как режиссёр: дубли, акценты, наезды…")
        try:
            plan = (director or HeuristicDirector())(words, style=options.caption_style)
        except Exception as exc:  # the AI director is an upgrade, never a blocker
            warnings.append(f"ИИ-режиссёр недоступен, использую базовый: {exc}")
            plan = HeuristicDirector()(words)
        words, spans = apply_plan(words, plan)
        retakes = len(spans)
        body = tl.cut_spans(body, spans, options.min_keep)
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
            teaser = tl.clip_hook(Segment(hook.start, hook.end), body, options.max_hook_seconds)
            # The opening line already is the hook when its first frame is at the start.
            if teaser and teaser[0].start > body[0].start + .25:
                segments = teaser + body

    size = rnd.output_size(info, options.vertical, options.width, options.height)
    out_words = tl.remap_words(words, segments)
    style = options.caption_style or cap.CLASSIC
    punches = tl.punch_shots(out_words) if style.punch_zoom > 1 else []
    shots = [s for s in tl.close_shots(out_words, style.shot_spacing)
             if not any(p.start < s.end and s.start < p.end for p in punches)]
    total = sum(s.duration for s in segments)

    with tempfile.TemporaryDirectory(prefix="reelpilot-") as tmp:
        listing = None
        if options.subtitles and out_words:
            log("Рисую субтитры…")
            events = cap.build_events(out_words, options.words_per_caption, uppercase=style.uppercase)
            listing = cap.write_overlay(events, total, size[0], size[1], Path(tmp), style)
        fx = None
        if style.sfx and info.has_audio:
            cuts = tl.cut_points(segments, min_skip=.8, min_gap=2.5)
            fx = sound.build_track(total, cuts, [p.start for p in punches], Path(tmp) / "sfx.wav")
        log("Рендерю ролик…")
        center = speaker_center(source, info) if options.vertical else .5
        cmd = rnd.build_command(source, output, segments, info, size, options.vertical, listing,
                                close_shots=shots, zoom=style.close_zoom, center=center,
                                punches=punches, punch_zoom=style.punch_zoom, grade=style.grade,
                                progress=style.progress, sfx=fx)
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
    )
    output.with_suffix(".json").write_text(
        json.dumps(result.to_json(), ensure_ascii=False, indent=2)
    )
    return result
