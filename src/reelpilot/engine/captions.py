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


def _layout(draw, words: tuple[str, ...], font, space: float, max_w: float) -> list[list[int]]:
    """Word indices per line, greedy, at a fixed font size."""
    lines: list[list[int]] = []
    width = 0.0
    for i, t in enumerate(words):
        w = draw.textlength(t, font=font)
        if lines and width + space + w <= max_w:
            lines[-1].append(i)
            width += space + w
        else:
            lines.append([i])
            width = w
    return lines


def _fit(draw: ImageDraw.ImageDraw, words: tuple[str, ...], style: EditingStyle, width: int):
    """Keep the style's size and wrap to a second line; shrink only if that is still too wide."""
    size = int(width * style.size)
    while True:
        font = _font(style.font, size)
        space = draw.textlength(" ", font=font)
        lines = _layout(draw, words, font, space, width * 0.86)
        widest = max(draw.textlength(t, font=font) for t in words) if words else 0
        if (len(lines) <= 2 and widest <= width * 0.86) or size < 24:
            return size, font, space, lines
        size = int(size * 0.93)


def contrast(color: tuple) -> tuple:
    """Black or white text on a coloured plate, whichever reads better."""
    r, g, b = color[:3]
    return (17, 17, 17, 255) if (r * 299 + g * 587 + b * 114) / 1000 > 150 else WHITE


def _card(img: Image.Image, boxes: list, size: int, fill: tuple) -> Image.Image:
    """One rounded card behind all caption lines, floating on a soft shadow (notification look)."""
    pad_x, pad_y = size * .7, size * .45
    rect = (min(b[0] for b in boxes) - pad_x, boxes[0][1] - pad_y,
            max(b[2] for b in boxes) + pad_x, boxes[-1][3] + pad_y)
    radius = size * .55
    shade = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rounded_rectangle((rect[0], rect[1] + size * .18, rect[2], rect[3] + size * .18),
                                            radius=radius, fill=(0, 0, 0, 110))
    img = Image.alpha_composite(img, shade.filter(ImageFilter.GaussianBlur(size / 3)))
    ImageDraw.Draw(img).rounded_rectangle(rect, radius=radius, fill=fill)
    return img


def render_frame(event: CaptionEvent | None, width: int, height: int,
                 style: EditingStyle = CLASSIC, scale: float = 1.0) -> Image.Image:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if event is None:
        return img
    draw = ImageDraw.Draw(img)
    size, font, space, lines = _fit(draw, event.words, style, width)
    stroke = round(size * style.stroke)
    keyword = style.keyword or style.accent
    ascent, descent = font.getmetrics()
    line_h = ascent + descent
    gap = line_h * .02
    block_h = line_h * len(lines) + gap * (len(lines) - 1)
    top = height * style.position - block_h / 2

    # the popping word is drawn bigger: its line is laid out again so it never overlaps neighbours
    fonts = [(font, stroke)] * len(event.words)
    if scale != 1.0 and 0 <= event.active < len(event.words):
        fonts[event.active] = (_font(style.font, max(8, round(size * scale))), round(stroke * scale))
    placed = []
    boxes = []
    for li, line in enumerate(lines):
        widths = [draw.textlength(event.words[i], font=fonts[i][0]) for i in line]
        total = sum(widths) + space * (len(widths) - 1)
        x = (width - total) / 2
        y = top + li * (line_h + gap)
        boxes.append((x, y, x + total, y + line_h))
        for i, w in zip(line, widths):
            if i == event.active:
                color = contrast(style.accent) if style.active_box else style.accent
            elif i < len(event.keys) and event.keys[i]:
                color = keyword
            else:
                color = style.ink
            f, s = fonts[i]
            a2, d2 = f.getmetrics()
            if i == event.active and style.active_box:
                chip = (x - size * .16, y + line_h * .06, x + w + size * .16, y + line_h * .94)
                s = 0                                # no outline on the plate: cleaner
            placed.append((x, y + line_h / 2 - (a2 + d2) / 2, event.words[i], f, s, color))
            x += w + space

    if style.box and style.card:
        img = _card(img, boxes, size, style.box)
        draw = ImageDraw.Draw(img)
    elif style.box:
        pad_x, pad_y = size * .45, size * .28
        for x0, y0, x1, y1 in boxes:
            draw.rounded_rectangle((x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y),
                                   radius=size * .35, fill=style.box)
    y = top
    # a soft shadow under the text lifts it off busy backgrounds, like pro captions
    if not style.box:
        shade = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for px, py, text, f, s, _ in placed:
            sd.text((px + size * .05, py + size * .07), text, font=f, fill=(0, 0, 0, 170),
                    stroke_width=s, stroke_fill=(0, 0, 0, 170))
        img = Image.alpha_composite(img, shade.filter(ImageFilter.GaussianBlur(size / 14)))
        draw = ImageDraw.Draw(img)

    if style.glow:
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for px, py, text, f, s, _ in placed:
            gd.text((px, py), text, font=f, fill=style.glow, stroke_width=max(s, size // 10),
                    stroke_fill=style.glow)
        img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(size / 5)))
        draw = ImageDraw.Draw(img)
    if style.active_box and 0 <= event.active < len(event.words):
        draw.rounded_rectangle(chip, radius=size * .18, fill=style.accent)
    for px, py, text, f, s, color in placed:
        if s:
            draw.text((px, py), text, font=f, fill=color, stroke_width=s, stroke_fill=STROKE)
        else:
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
