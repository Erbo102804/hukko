"""Motion design layer: kinetic titles, count-up numbers, slam-in stickers, list badges, flashes.

Rendered like the captions (Pillow frames + an ffconcat list), as its own transparent track
between the footage and the captions. Frames are drawn only while something animates;
static stretches are one held frame, so a 60 s reel needs a few hundred PNGs at most.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .captions import FRAME, STROKE, WHITE, _font
from .styles import CLASSIC, EditingStyle

IN, OUT, COUNT = .36, .22, .7          # seconds: entrance, exit, count-up
STAGGER = .07                          # title words appear one after another
CHAR, CARET = .045, .9                 # typewriter: seconds per letter, caret blink after typing
SWEEP, SWEEP_EVERY = .55, 2.4          # light sweep over a title: duration, repeat period
KINDS = ("title", "counter", "sticker", "list")


@dataclass(frozen=True)
class Graphic:
    kind: str           # title | counter | sticker | list
    start: float
    end: float
    text: str           # title / sticker text, counter label, list label ("ОШИБКА")
    value: float = 0.0  # counter target, list position
    total: int = 0      # list length (1/3)
    prefix: str = ""    # "$" before a counter
    suffix: str = ""    # "%" / "K" after a counter


def ease_out_back(x: float, k: float = 1.70158) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 + (k + 1) * (x - 1) ** 3 + k * (x - 1) ** 2


def ease_out(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ink(color: tuple) -> tuple:
    """Black or white text on a coloured plate, whichever reads better."""
    r, g, b = color[:3]
    return (17, 17, 17, 255) if (r * 299 + g * 587 + b * 114) / 1000 > 150 else WHITE


def number_text(value: float, prefix: str = "", suffix: str = "") -> str:
    whole = abs(value - round(value)) < 1e-6
    body = f"{round(value):,}".replace(",", " ") if whole else f"{value:.1f}".replace(".", ",")
    return f"{prefix}{body}{suffix}"


def parse_number(text: str) -> tuple[float, str, str] | None:
    """'$1000' -> (1000, '$', ''), '50%' -> (50, '', '%'), '2,5' -> (2.5, '', '')."""
    m = re.fullmatch(r"([$€₸₽]?)\s*(\d[\d\s]*(?:[.,]\d+)?)\s*([%kKкК]?\+?|млн|тыс)?", text.strip())
    if not m:
        return None
    value = float(m.group(2).replace(" ", "").replace(",", "."))
    return value, m.group(1), (m.group(3) or "")


def _sticker(text: str, size: int, color: tuple, style: EditingStyle) -> Image.Image:
    font = _font(style.font, size)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = probe.textbbox((0, 0), text, font=font)
    pad_x, pad_y = size * .45, size * .3
    w, h = int(r - l + pad_x * 2), int(b - t + pad_y * 2)
    img = Image.new("RGBA", (w + 24, h + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((16, 18, 16 + w, 18 + h), radius=size * .28, fill=(0, 0, 0, 110))     # drop shadow
    d.rounded_rectangle((8, 8, 8 + w, 8 + h), radius=size * .28, fill=color)
    d.text((8 + pad_x - l, 8 + pad_y - t), text, font=font, fill=ink(color))
    return img


def _paste(img: Image.Image, layer: Image.Image, cx: float, cy: float, scale: float = 1.0,
           angle: float = 0.0, alpha: float = 1.0) -> None:
    if scale <= .01 or alpha <= .01:
        return
    if scale != 1:
        layer = layer.resize((max(1, round(layer.width * scale)), max(1, round(layer.height * scale))), Image.BICUBIC)
    if angle:
        layer = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    if alpha < 1:
        layer = layer.copy()
        layer.putalpha(layer.getchannel("A").point(lambda a: round(a * alpha)))
    img.alpha_composite(layer, (round(cx - layer.width / 2), round(cy - layer.height / 2)))


def _wrap(text: str, font, max_w: float) -> list[str]:
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines: list[str] = []
    for word in text.split():
        if lines and probe.textlength(f"{lines[-1]} {word}", font=font) <= max_w:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


@dataclass(frozen=True)
class Layout:
    """Where graphics go, as shares of the frame height (kept off the speaker's face)."""
    title_top: float = .1
    center: float = .5          # counters and stickers


def layout_for(face: tuple[float, float] | None, captions: float) -> Layout:
    """Put titles above the head when there is room, else under the chin; counters and stickers
    in the free space between the face and the captions, or above the head."""
    if face is None:   # no face found: centre, but always clear of a caption line placed high
        return Layout(center=round(min(.5, captions - .18), 3))
    top, bottom = face
    title_h = .17                                   # two lines and the accent bar
    if top - .03 >= title_h + .04:
        title_top = max(.04, top - .03 - title_h)
    elif captions - .06 - (bottom + .02) >= title_h:
        title_top = bottom + .02
    else:
        title_top = .04
    if captions - .08 - (bottom + .02) >= .16:
        center = (bottom + .02 + captions - .08) / 2
    elif top >= .26:
        center = top / 2 + .02
    else:
        center = .12                                # the face fills the frame: up on the hair, never the mouth
    return Layout(round(title_top, 3), round(center, 3))


LAYOUT = Layout()


def _title_lines(img: Image.Image, g: Graphic, style: EditingStyle):
    w, _h = img.size
    size = int(w * .088)
    font = _font(style.font, size)
    return size, font, _wrap(g.text.upper(), font, w * .82)[:3]


def typed_chars(g: Graphic, t: float) -> int:
    return max(0, int((t - g.start) / CHAR))


def sweep_phase(g: Graphic, t: float, words: int) -> float | None:
    """0..1 while a light sweep crosses the title, else None (first right after it lands)."""
    landed = g.start + IN + STAGGER * max(0, words - 1)
    if t < landed:
        return None
    local = (t - landed) % SWEEP_EVERY
    return local / SWEEP if local < SWEEP and t < g.end - OUT else None


def _sweep(img: Image.Image, lines, font, size: float, top: float, line_h: float, phase: float) -> None:
    """A soft diagonal band of light passes over the title letters."""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    for li, line in enumerate(lines):
        md.text(((w - md.textlength(line, font=font)) / 2, top + li * line_h), line, font=font, fill=255)
    band_w = int(w * .22)
    strip = Image.new("L", (band_w, 1))
    strip.putdata([int(255 * math.sin(math.pi * x / max(1, band_w - 1))) for x in range(band_w)])
    cx = -band_w + (w + 2 * band_w) * phase
    band = Image.new("L", (w, h), 0)
    band.paste(strip.resize((band_w, h)), (int(cx - band_w / 2), 0))
    band = band.transform((w, h), Image.AFFINE, (1, .35, -top * .35, 0, 1, 0))   # lean it diagonally
    light = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    light.putalpha(ImageChops.multiply(mask, band).point(lambda v: int(v * .85)))
    img.alpha_composite(light)


def _title_typed(img: Image.Image, g: Graphic, t: float, style: EditingStyle, lay: Layout) -> None:
    """Typewriter: letters appear one by one behind a blinking cursor, lines keep their final place."""
    w, h = img.size
    size, font, lines = _title_lines(img, g, style)
    line_h = size * 1.18
    top = h * lay.title_top
    out = ease_out(1 - (g.end - t) / OUT) if g.end - t < OUT else 0.0
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    left = typed_chars(g, t)
    total = sum(len(x) for x in lines)
    caret = None
    for li, line in enumerate(lines):
        lw = d.textlength(line, font=font)
        x, y = (w - lw) / 2, top + li * line_h
        shown = line[:max(0, min(len(line), left))]
        left -= len(line)
        if shown:
            d.text((x, y), shown, font=font, fill=WHITE, stroke_width=max(3, size // 11), stroke_fill=STROKE)
        if 0 < len(shown) < len(line) or (shown == line and left <= 0 and caret is None):
            caret = (x + d.textlength(shown, font=font) + size * .08, y)
        if not shown:
            break
    done_at = g.start + total * CHAR
    if caret and (t < done_at or (t < done_at + CARET and int((t - done_at) / .25) % 2 == 0)):
        cx, cy = caret
        d.rectangle((cx, cy + size * .12, cx + size * .09, cy + size * 1.05), fill=style.accent)
    if out > 0:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * (1 - out))))
    img.alpha_composite(layer)


def _title(img: Image.Image, g: Graphic, t: float, style: EditingStyle, lay: Layout = LAYOUT) -> None:
    if style.title_fx == "type":
        _title_typed(img, g, t, style, lay)
        return
    w, h = img.size
    size, font, lines = _title_lines(img, g, style)
    d = ImageDraw.Draw(img)
    line_h = size * 1.18
    top = h * lay.title_top
    out = ease_out(1 - (g.end - t) / OUT) if g.end - t < OUT else 0.0
    words = [(li, wd) for li, line in enumerate(lines) for wd in line.split()]
    # accent bar wipes in under the title
    bar = ease_out((t - g.start) / IN)
    bar_w = w * .26 * bar * (1 - out)
    if bar_w > 1:
        y_bar = top + line_h * len(lines) + size * .25
        d.rounded_rectangle((w / 2 - bar_w / 2, y_bar, w / 2 + bar_w / 2, y_bar + size * .14),
                            radius=size * .07, fill=style.accent)
    space = d.textlength(" ", font=font)
    n = -1
    for li, line in enumerate(lines):
        line_words = line.split()
        widths = [d.textlength(x, font=font) for x in line_words]
        x = (w - sum(widths) - space * (len(widths) - 1)) / 2
        for wd, ww in zip(line_words, widths):
            n += 1
            p = ease_out_back((t - g.start - n * STAGGER) / IN)
            alpha = min(1.0, max(0.0, (t - g.start - n * STAGGER) / (IN * .5))) * (1 - out)
            if alpha > 0:
                layer = Image.new("RGBA", (int(ww + size), int(line_h + size)), (0, 0, 0, 0))
                key = n == len(words) - 1 or any(ch.isdigit() for ch in wd)
                ImageDraw.Draw(layer).text((size / 2, size / 2), wd, font=font,
                                           fill=style.accent if key else WHITE,
                                           stroke_width=max(3, size // 11), stroke_fill=STROKE)
                y = top + li * line_h + (1 - p) * size * .9 - out * size * .5
                _paste(img, layer, x + ww / 2, y + line_h / 2, 1.0, 0.0, alpha)
            x += ww + space
    phase = sweep_phase(g, t, len(words)) if style.title_fx == "sweep" else None
    if phase is not None:
        _sweep(img, lines, font, size, top, line_h, phase)


def _counter(img: Image.Image, g: Graphic, t: float, style: EditingStyle, lay: Layout = LAYOUT) -> None:
    w, h = img.size
    size = int(w * .2)
    local = t - g.start
    shown = g.value * ease_out(local / COUNT)
    text = number_text(round(shown) if abs(g.value) >= 10 else shown, g.prefix, g.suffix)
    if local >= COUNT:
        text = number_text(g.value, g.prefix, g.suffix)
    out = ease_out(1 - (g.end - t) / OUT) if g.end - t < OUT else 0.0
    font = _font(style.font, size)
    layer = Image.new("RGBA", (w, int(size * 2.2)), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    tw = d.textlength(text, font=font)
    glow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).text(((w - tw) / 2, size * .1), text, font=font, fill=style.accent)
    layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(size / 9)))
    d.text(((w - tw) / 2, size * .1), text, font=font, fill=WHITE, stroke_width=max(4, size // 14),
           stroke_fill=STROKE)
    if g.text:
        small = _font(style.font, int(size * .32))
        lw = d.textlength(g.text.upper(), font=small)
        d.text(((w - lw) / 2, size * 1.35), g.text.upper(), font=small, fill=style.accent,
               stroke_width=max(2, size // 30), stroke_fill=STROKE)
    _paste(img, layer, w / 2, h * lay.center, ease_out_back(local / IN) * (1 - out * .3), 0.0, 1 - out)


def _sticker_at(img: Image.Image, g: Graphic, t: float, style: EditingStyle, lay: Layout = LAYOUT) -> None:
    w, h = img.size
    local = t - g.start
    out = ease_out(1 - (g.end - t) / OUT) if g.end - t < OUT else 0.0
    plate = _sticker(g.text.upper(), int(w * .075), style.accent, style)
    slam = 1.7 - .7 * ease_out_back(local / (IN * .8), 2.4)       # from big to size, with overshoot
    wiggle = -4 + 1.5 * math.sin(local * 9) * max(0.0, 1 - local / 1.2)
    _paste(img, plate, w / 2, h * (lay.center + .02), slam * (1 - out * .4), wiggle, min(1.0, local / .08) * (1 - out))


def _list(img: Image.Image, g: Graphic, t: float, style: EditingStyle, lay: Layout = LAYOUT) -> None:
    w, h = img.size
    local = t - g.start
    out = ease_out(1 - (g.end - t) / OUT) if g.end - t < OUT else 0.0
    label = f"{g.text.upper()} {int(g.value)}" + (f"/{g.total}" if g.total else "")
    plate = _sticker(label, int(w * .066), style.accent, style)
    x = -plate.width / 2 + (plate.width / 2 + w * .06 + plate.width / 2) * ease_out(local / IN) - out * w * .3
    # below the app's top bar (Reels/TikTok draw their own buttons over the top ~12%)
    _paste(img, plate, x, h * .155, 1.0, 0.0, 1 - out)


DRAW = {"title": _title, "counter": _counter, "sticker": _sticker_at, "list": _list}


def render_motion(graphics: list[Graphic], flashes: list[float], t: float, width: int, height: int,
                  style: EditingStyle = CLASSIC, lay: Layout = LAYOUT) -> Image.Image:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for g in graphics:
        if g.start <= t < g.end:
            DRAW[g.kind](img, g, t, style, lay)
    for f in flashes:
        if f <= t < f + .12:
            a = round(170 * (1 - (t - f) / .12))
            img.alpha_composite(Image.new("RGBA", (width, height), (255, 255, 255, a)))
    return img


def _title_busy(g: Graphic, t: float, style: EditingStyle) -> bool:
    if style.title_fx == "type":
        return t < g.start + len(g.text) * CHAR + CARET
    return style.title_fx == "sweep" and sweep_phase(g, t, len(g.text.split())) is not None


def _animating(graphics: list[Graphic], flashes: list[float], t: float,
               style: EditingStyle = CLASSIC) -> bool:
    for g in graphics:
        if g.start <= t < g.end:
            if g.kind == "title" and _title_busy(g, t, style):
                return True
            settle = COUNT if g.kind == "counter" else IN + (STAGGER * 6 if g.kind == "title" else 0)
            if t < g.start + max(settle, 1.2 if g.kind == "sticker" else 0) or t >= g.end - OUT:
                return True
    return any(f <= t < f + .12 for f in flashes)


def write_motion(graphics: list[Graphic], flashes: list[float], total: float, width: int, height: int,
                 out_dir: Path, style: EditingStyle = CLASSIC, lay: Layout = LAYOUT) -> Path | None:
    """Frames + an ffconcat list for the motion layer, or None when there is nothing to draw."""
    graphics = [g for g in graphics if g.kind in DRAW and g.end > g.start and g.start < total]
    flashes = [f for f in flashes if 0 <= f < total]
    if not graphics and not flashes:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[tuple[Path, float]] = []
    held: dict[tuple, Path] = {}
    steps = int(math.ceil(total / FRAME))
    k = 0
    while k < steps:
        t = k * FRAME
        if _animating(graphics, flashes, t, style):
            path = out_dir / f"mo_{k:06d}.png"
            render_motion(graphics, flashes, t, width, height, style, lay).save(path, compress_level=1)
            entries.append((path, FRAME))
            k += 1
            continue
        state = tuple(i for i, g in enumerate(graphics) if g.start <= t < g.end)
        n = 1
        while k + n < steps and not _animating(graphics, flashes, (k + n) * FRAME, style) and \
                tuple(i for i, g in enumerate(graphics) if g.start <= (k + n) * FRAME < g.end) == state:
            n += 1
        if state not in held:
            path = out_dir / f"mo_hold_{len(held):04d}.png"
            render_motion(graphics, [], t, width, height, style, lay).save(path, compress_level=1)
            held[state] = path
        entries.append((held[state], n * FRAME))
        k += n
    lines = ["ffconcat version 1.0"]
    for path, dur in entries:
        lines += [f"file '{path.name}'", f"duration {dur:.6f}"]
    lines.append(f"file '{entries[-1][0].name}'")
    listing = out_dir / "motion.ffconcat"
    listing.write_text("\n".join(lines) + "\n")
    return listing
