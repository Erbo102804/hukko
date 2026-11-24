"""Word-by-word captions rendered with Pillow into a transparent overlay track.

We don't rely on ffmpeg's libass/drawtext (many builds, incl. Homebrew's, lack them):
each caption state becomes a PNG and an ffmpeg concat list plays them as one stream.
Animation (pop/bounce) is a few extra frames at the start of each word.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .models import Word
from .styles import CLASSIC, EditingStyle
from .timeline import ends_sentence

SUP = "/System/Library/Fonts/Supplemental/"
SYS = "/System/Library/Fonts/"
LINUX = "/usr/share/fonts/truetype/dejavu/"
# (path, ttc index, variable-font instance)
ROBOTO = "/usr/share/fonts/truetype/roboto/unhinted/"
# macOS fonts first, then the Debian packages installed in deploy/Dockerfile
FONTS: dict[str, list[tuple[str, int, str | None]]] = {
    "black": [(SUP + "Arial Black.ttf", 0, None), (ROBOTO + "RobotoTTF/Roboto-Black.ttf", 0, None)],
    "impact": [(SUP + "Impact.ttf", 0, None), (ROBOTO + "RobotoCondensed-Bold.ttf", 0, None)],
    "condensed": [(SYS + "HelveticaNeue.ttc", 9, None), (ROBOTO + "RobotoCondensed-Bold.ttf", 0, None)],
    "rounded": [(SYS + "SFNSRounded.ttf", 0, "Heavy"),
                ("/usr/share/fonts/truetype/comfortaa/Comfortaa-Bold.ttf", 0, None)],
    "sans": [(SYS + "HelveticaNeue.ttc", 1, None), (ROBOTO + "RobotoTTF/Roboto-Bold.ttf", 0, None)],
    "light": [(SYS + "HelveticaNeue.ttc", 7, None), (ROBOTO + "RobotoTTF/Roboto-Light.ttf", 0, None)],
}
FALLBACK = [(LINUX + "DejaVuSans-Bold.ttf", 0, None), (SUP + "Arial Bold.ttf", 0, None)]
EMOJI_FONTS = [(SYS + "Apple Color Emoji.ttc", 160), ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)]

WHITE = (255, 255, 255, 255)
HIGHLIGHT = CLASSIC.accent
STROKE = (0, 0, 0, 255)
FRAME = 0.04  # exact in decimal, so overlay durations add up
# scale of the active word on its first frames
ANIMATIONS = {"pop": (1.18, 1.07), "bounce": (1.32, 1.12, 0.97), "none": ()}


@dataclass(frozen=True)
class CaptionEvent:
    start: float
    end: float
    words: tuple[str, ...]
    active: int                              # index of the word being spoken
    keys: tuple[bool, ...] = ()              # emphasised words
    emoji: str = ""                          # shown above the caption


def build_events(words: list[Word], per_caption: int, max_gap: float = 0.6, *,
                 uppercase: bool = True) -> list[CaptionEvent]:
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
        keys = tuple(w.emphasis for w in group)
        emoji = next((w.emoji for w in group if w.emoji), "")
        next_start = groups[g_idx + 1][0].start if g_idx + 1 < len(groups) else None
        for i, w in enumerate(group):
            if i + 1 < len(group):
                end = group[i + 1].start
            else:  # hold the last word briefly, but never over the next caption
                end = w.end + 0.25
                if next_start is not None:
                    end = min(end, next_start)
            events.append(CaptionEvent(w.start, max(end, w.start + 0.05), texts, i, keys, emoji))
    return events


@lru_cache(maxsize=64)
def _font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for path, index, instance in FONTS.get(kind, []) + FALLBACK:
        if Path(path).exists():
            font = ImageFont.truetype(path, size, index=index)
            if instance:
                try:
                    font.set_variation_by_name(instance)
                except (OSError, ValueError):
                    pass
            return font
    return ImageFont.load_default(size)


@lru_cache(maxsize=32)
def _emoji(symbol: str, size: int) -> Image.Image | None:
    for path, native in EMOJI_FONTS:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, native)
            canvas = Image.new("RGBA", (native * 3, native * 2), (0, 0, 0, 0))
            ImageDraw.Draw(canvas).text((native // 2, native // 4), symbol, font=font, embedded_color=True)
        except OSError:
            continue
        box = canvas.getbbox()
        if not box:
            return None
        glyph = canvas.crop(box)
        scale = size / max(glyph.size)
        return glyph.resize((max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale))),
                            Image.LANCZOS)
    return None


def _fit(draw: ImageDraw.ImageDraw, words: tuple[str, ...], style: EditingStyle, width: int):
    size = int(width * style.size)
    while True:
        font = _font(style.font, size)
        space = draw.textlength(" ", font=font)
        widths = [draw.textlength(t, font=font) for t in words]
        total = sum(widths) + space * (len(widths) - 1)
        if total <= width * 0.88 or size < 24:
            return size, font, space, widths, total
        size = int(size * 0.92)


def render_frame(event: CaptionEvent | None, width: int, height: int,
                 style: EditingStyle = CLASSIC, scale: float = 1.0) -> Image.Image:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if event is None:
        return img
    draw = ImageDraw.Draw(img)
    size, font, space, widths, total = _fit(draw, event.words, style, width)
    stroke = round(size * style.stroke)
    keyword = style.keyword or style.accent
    ascent, descent = font.getmetrics()
    line_h = ascent + descent
    x0 = (width - total) / 2
    y = height * style.position - line_h / 2

    if style.box:
        pad_x, pad_y = size * .45, size * .28
        draw.rounded_rectangle((x0 - pad_x, y - pad_y, x0 + total + pad_x, y + line_h + pad_y),
                               radius=size * .35, fill=style.box)

    # word placements; the active word may be scaled around its own centre
    placed = []
    x = x0
    # The popping word is wider: lay the line out again so it never overlaps its neighbours.
    fonts = [(font, stroke)] * len(event.words)
    if scale != 1.0 and 0 <= event.active < len(event.words):
        fonts[event.active] = (_font(style.font, max(8, round(size * scale))), round(stroke * scale))
        widths = [draw.textlength(t, font=f) for t, (f, _) in zip(event.words, fonts)]
        x = (width - (sum(widths) + space * (len(widths) - 1))) / 2
    for i, (text, w) in enumerate(zip(event.words, widths)):
        if i == event.active:
            color = style.accent
        elif i < len(event.keys) and event.keys[i]:
            color = keyword
        else:
            color = WHITE
        f, s = fonts[i]
        a2, d2 = f.getmetrics()
        placed.append((x, y + line_h / 2 - (a2 + d2) / 2, text, f, s, color))
        x += w + space

    if style.glow:
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for px, py, text, f, s, _ in placed:
            gd.text((px, py), text, font=f, fill=style.glow, stroke_width=max(s, size // 10),
                    stroke_fill=style.glow)
        img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(size / 5)))
        draw = ImageDraw.Draw(img)
    for px, py, text, f, s, color in placed:
        if s:
            draw.text((px, py), text, font=f, fill=color, stroke_width=s, stroke_fill=STROKE)
        else:
            shadow = (0, 0, 0, 150) if not style.box else None
            if shadow:
                draw.text((px + size * .04, py + size * .05), text, font=f, fill=shadow)
            draw.text((px, py), text, font=f, fill=color)

    if style.emoji and event.emoji:
        glyph = _emoji(event.emoji, round(size * 1.35 * (scale if scale > 1 else 1)))
        if glyph is not None:
            img.alpha_composite(glyph, (round(width / 2 - glyph.width / 2),
                                        round(y - glyph.height - size * .35)))
    return img


def write_overlay(
    events: list[CaptionEvent], total: float, width: int, height: int, out_dir: Path,
    style: EditingStyle = CLASSIC,
) -> Path:
    """Write PNG frames and an ffmpeg concat list covering [0, total]. Returns the list path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    blank = out_dir / "blank.png"
    render_frame(None, width, height).save(blank, compress_level=1)
    steps = ANIMATIONS.get(style.animation, ())

    entries: list[tuple[Path, float]] = []
    cursor = 0.0
    for n, ev in enumerate(events):
        start, end = max(ev.start, cursor), min(ev.end, total)
        if end <= start:
            continue
        if start > cursor:
            entries.append((blank, start - cursor))
        t = start
        for k, scale in enumerate(steps):
            if end - t <= FRAME * 1.5:
                break
            frame = out_dir / f"cap_{n:05d}_{k}.png"
            render_frame(ev, width, height, style, scale).save(frame, compress_level=1)
            entries.append((frame, FRAME))
            t += FRAME
        frame = out_dir / f"cap_{n:05d}.png"
        render_frame(ev, width, height, style).save(frame, compress_level=1)
        entries.append((frame, end - t))
        cursor = end
    if cursor < total:
        entries.append((blank, total - cursor))

    lines = ["ffconcat version 1.0"]
    for path, dur in entries:
        lines += [f"file '{path.name}'", f"duration {dur:.6f}"]
    lines.append(f"file '{entries[-1][0].name}'" if entries else f"file '{blank.name}'")
    listing = out_dir / "captions.ffconcat"
    listing.write_text("\n".join(lines) + "\n")
    return listing
