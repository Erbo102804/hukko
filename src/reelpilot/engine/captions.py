"""Word-by-word captions rendered with Pillow into a transparent overlay track.

We don't rely on ffmpeg's libass/drawtext (many builds, incl. Homebrew's, lack them):
each caption state becomes a PNG and an ffmpeg concat list plays them as one stream.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .models import Word
from .timeline import ends_sentence
from .styles import CLASSIC, EditingStyle

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
WHITE = (255, 255, 255, 255)
HIGHLIGHT = (255, 214, 0, 255)
STROKE = (0, 0, 0, 255)


@dataclass(frozen=True)
class CaptionEvent:
    start: float
    end: float
    words: tuple[str, ...]
    active: int  # index of the word being spoken


def build_events(words: list[Word], per_caption: int, max_gap: float = 0.6, *, uppercase: bool = True) -> list[CaptionEvent]:
    """Group words into short captions; one event per spoken word."""
    groups: list[list[Word]] = []
    for w in words:
        if (groups and len(groups[-1]) < per_caption
                and not ends_sentence(groups[-1][-1].text)
                and w.start - groups[-1][-1].end <= max_gap):
            groups[-1].append(w)
        else:
            groups.append([w])

    events: list[CaptionEvent] = []
    for g_idx, group in enumerate(groups):
        texts = tuple(w.text.upper() if uppercase else w.text for w in group)
        next_start = groups[g_idx + 1][0].start if g_idx + 1 < len(groups) else None
        for i, w in enumerate(group):
            if i + 1 < len(group):
                end = group[i + 1].start
            else:  # hold the last word briefly, but never over the next caption
                end = w.end + 0.25
                if next_start is not None:
                    end = min(end, next_start)
            events.append(CaptionEvent(w.start, max(end, w.start + 0.05), texts, i))
    return events


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def render_frame(event: CaptionEvent | None, width: int, height: int,
                 style: EditingStyle = CLASSIC) -> Image.Image:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if event is None:
        return img
    draw = ImageDraw.Draw(img)
    size = int(width * style.size)
    font = _font(size)
    stroke = max(3, size // 9)
    space = draw.textlength(" ", font=font)

    # Shrink until the line fits in 90% of the width.
    while True:
        widths = [draw.textlength(t, font=font) for t in event.words]
        total = sum(widths) + space * (len(widths) - 1)
        if total <= width * 0.9 or size < 24:
            break
        size = int(size * 0.9)
        font = _font(size)
        stroke = max(3, size // 9)
        space = draw.textlength(" ", font=font)

    x = (width - total) / 2
    y = height * style.position  # lower third, above platform UI
    for i, (text, w) in enumerate(zip(event.words, widths)):
        color = style.accent if i == event.active else WHITE
        draw.text((x, y), text, font=font, fill=color, stroke_width=stroke, stroke_fill=STROKE)
        x += w + space
    return img


def write_overlay(
    events: list[CaptionEvent], total: float, width: int, height: int, out_dir: Path,
    style: EditingStyle = CLASSIC,
) -> Path:
    """Write PNG frames and an ffmpeg concat list covering [0, total]. Returns the list path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    blank = out_dir / "blank.png"
    render_frame(None, width, height).save(blank)

    entries: list[tuple[Path, float]] = []
    cursor = 0.0
    for n, ev in enumerate(events):
        start, end = max(ev.start, cursor), min(ev.end, total)
        if end <= start:
            continue
        if start > cursor:
            entries.append((blank, start - cursor))
        frame = out_dir / f"cap_{n:05d}.png"
        render_frame(ev, width, height, style).save(frame)
        entries.append((frame, end - start))
        cursor = end
    if cursor < total:
        entries.append((blank, total - cursor))

    lines = ["ffconcat version 1.0"]
    for path, dur in entries:
        lines += [f"file '{path.name}'", f"duration {dur:.3f}"]
    lines.append(f"file '{entries[-1][0].name}'" if entries else f"file '{blank.name}'")
    listing = out_dir / "captions.ffconcat"
    listing.write_text("\n".join(lines) + "\n")
    return listing
