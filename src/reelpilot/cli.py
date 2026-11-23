"""Command line entry: python -m reelpilot.cli path/to/video.mov"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from reelpilot.engine.hook import ClaudeHookPicker
from reelpilot.engine.models import EditOptions
from reelpilot.engine.pipeline import edit_video
from reelpilot.engine.transcribe import WhisperTranscriber


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="reelpilot", description="Автомонтаж видео для Reels/TikTok/Shorts")
    p.add_argument("video", type=Path)
    p.add_argument("-o", "--output", type=Path, help="куда сохранить (по умолчанию рядом, *_reel.mp4)")
    p.add_argument("--lang", help="язык речи, например ru или en (по умолчанию авто)")
    p.add_argument("--whisper", default="small", help="модель Whisper: tiny/base/small/medium/large-v3")
    p.add_argument("--no-hook", action="store_true", help="не ставить хук в начало")
    p.add_argument("--no-subs", action="store_true", help="без субтитров")
    p.add_argument("--keep-format", action="store_true", help="не переводить в 9:16")
    args = p.parse_args(argv)

    output = args.output or args.video.with_name(f"{args.video.stem}_reel.mp4")
    options = EditOptions(
        language=args.lang,
        whisper_model=args.whisper,
        hook=not args.no_hook,
        subtitles=not args.no_subs,
        vertical=not args.keep_format,
    )
    picker = None
    if options.hook:
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            picker = ClaudeHookPicker()
        else:
            print("⚠️  ANTHROPIC_API_KEY не задан — монтирую без хука и подписи.")

    try:
        result = edit_video(
            args.video, output, options,
            transcriber=WhisperTranscriber(options.whisper_model),
            hook_picker=picker,
            log=lambda m: print("•", m),
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2

    print(f"\n✅ Готово: {result.output}")
    print(f"   {result.source_seconds}s → {result.output_seconds}s, вырезано пауз: {result.cuts}")
    if result.hook:
        print(f"   Хук {result.hook.start:.1f}–{result.hook.end:.1f}s: {result.hook.reason}")
        print(f"\n📝 Подпись:\n{result.hook.caption}\n" + " ".join(f"#{t}" for t in result.hook.hashtags))
    for w in result.warnings:
        print(f"⚠️  {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
