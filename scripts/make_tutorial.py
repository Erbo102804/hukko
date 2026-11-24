"""Build the 'How ReelPilot works' onboarding video from cabinet screenshots + a voiceover.

    src/reelpilot/.venv/bin/python scripts/make_tutorial.py <folder with s1.jpg … s7.jpg>

Each scene: step title on top, a cropped screenshot below with a slow push-in, and a
spoken line (free Microsoft Edge neural voice
`ru-RU-SvetlanaNeural` via edge-tts, falling back to macOS `say`). Swap in a real voice later by putting
v1.m4a … v7.m4a next to the screenshots: they are used instead of `say`.
Writes src/reelpilot/web/static/tutorial/how-it-works.mp4 and .webp (poster).
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/reelpilot/web/static/tutorial"
W, H = 1080, 1920
FONT = "/System/Library/Fonts/Supplemental/Arial Black.ttf"
TEXT = "/System/Library/Fonts/HelveticaNeue.ttc"
ACCENT, VIOLET = (216, 255, 62), (169, 152, 255)

# (crop box on a 1470x745 screenshot, step label, title, spoken line)
SCENES = [
    ((110, 190, 690, 625), "", "Монтаж без монтажёра",
     "Привет! Это РилПайлот. Он сам монтирует ваши видео. Покажу, как пользоваться, меньше чем за минуту."),
    ((250, 80, 930, 545), "Шаг 1", "Выберите стиль",
     "Шаг первый. Выберите стиль монтажа: листайте живые примеры и нажмите на тот, что нравится."),
    ((420, 300, 1050, 530), "Шаг 2", "Загрузите видео",
     "Шаг второй. Загрузите видео, снятое на телефон. Просто перетащите файл."),
    ((250, 25, 930, 385), "Шаг 3", "Получите ролик",
     "Через пару минут ролик готов: паузы и оговорки вырезаны, есть субтитры, хук и подпись с хэштегами."),
    ((448, 0, 1000, 445), "Шаг 4", "Опубликуйте",
     "Шаг четвёртый. Подключите Ютуб или Инстаграм и публикуйте одной кнопкой."),
    ((250, 315, 900, 640), "Шаг 5", "Узнайте, что снимать",
     "Во вкладке «Мои идеи» искусственный интеллект изучит ваши ролики и расскажет, что у вас заходит."),
    ((250, 40, 900, 340), "", "10 идей со сценариями",
     "И предложит десять идей со сценарием. Нажмите «Снять это» — и вперёд!"),
]


def font(path: str, size: int, index: int = 0):
    return ImageFont.truetype(path, size, index=index)


def frame(shot: Path, box, label: str, title: str) -> Image.Image:
    bg = Image.new("RGB", (W, H), (11, 10, 16))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-200, 900, W + 200, 2300), fill=(70, 40, 140))
    bg = Image.blend(bg, glow.filter(ImageFilter.GaussianBlur(220)), 0.55)
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle((70, 90, 130, 150), 14, fill=ACCENT)
    d.polygon([(92, 105), (92, 135), (118, 120)], fill=(17, 17, 17))
    d.text((150, 92), "Reel", font=font(FONT, 46), fill="white")
    d.text((150 + d.textlength("Reel", font=font(FONT, 46)), 92), "Pilot", font=font(FONT, 46), fill=ACCENT)
    y = 250
    if label:
        d.text((70, y), label.upper(), font=font(TEXT, 40, 1), fill=VIOLET)
        y += 64
    size = 92
    while d.textlength(title, font=font(FONT, size)) > W - 140:
        size -= 4
    d.text((70, y), title, font=font(FONT, size), fill="white")

    shot_img = Image.open(shot).convert("RGB").crop(box)
    scale = (W - 100) / shot_img.width
    shot_img = shot_img.resize((W - 100, round(shot_img.height * scale)), Image.LANCZOS)
    max_h = H - 620
    if shot_img.height > max_h:
        shot_img = shot_img.crop((0, 0, shot_img.width, max_h))
    mask = Image.new("L", shot_img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, *shot_img.size), 28, fill=255)
    top = 560 + (max_h - shot_img.height) // 2
    d.rounded_rectangle((46, top - 4, 54 + shot_img.width, top + shot_img.height + 4), 32, outline=(74, 61, 114), width=4)
    bg.paste(shot_img, (50, top), mask)
    return bg


VOICE = os.environ.get("TUTORIAL_VOICE", "ru-RU-SvetlanaNeural")  # free Microsoft Edge neural voice


def neural(text: str, out: Path) -> bool:
    """Free Edge neural TTS (no key). Returns False if the service is unavailable."""
    try:
        import edge_tts
    except ImportError:
        return False
    for attempt in range(3):
        try:
            asyncio.run(edge_tts.Communicate(text, VOICE, rate="+6%").save(str(out)))
            if out.stat().st_size > 1000:
                return True
        except Exception:  # transient "no audio received" happens; retry, then fall back
            time.sleep(1 + attempt)
    return False


def voice(text: str, folder: Path, n: int, tmp: Path) -> Path:
    custom = folder / f"v{n}.m4a"
    if custom.exists():
        return custom
    out = tmp / f"v{n}.mp3"
    if neural(text, out):
        return out
    print(f"  сцена {n}: нейроголос недоступен, использую голос macOS")
    out = tmp / f"v{n}.aiff"
    subprocess.run(["say", "-v", "Milena", "-r", "178", "-o", str(out), text], check=True)
    return out


def duration(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(path)], capture_output=True, text=True, check=True).stdout)


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if not folder or not folder.is_dir():
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        parts = []
        for n, (box, label, title, line) in enumerate(SCENES, 1):
            img = tmp / f"f{n}.png"
            frame(folder / f"s{n}.jpg", box, label, title).save(img)
            audio = voice(line, folder, n, tmp)
            secs = duration(audio) + 0.5
            part = tmp / f"p{n}.mp4"
            frames = int(secs * 30)
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(img), "-i", str(audio),
                "-filter_complex",
                f"[0:v]scale=1188:2112,zoompan=z='1+0.035*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':"
                f"d=1:s={W}x{H}:fps=30,format=yuv420p[v];[1:a]apad,aresample=48000[a]",
                "-map", "[v]", "-map", "[a]", "-t", f"{secs:.2f}", "-c:v", "libx264", "-crf", "20",
                "-c:a", "aac", "-ar", "48000", str(part)], check=True)
            parts.append(part)
        listing = tmp / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        full = tmp / "full.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                        "-c", "copy", str(full)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(full), "-vf", "scale=540:960",
                        "-af", "loudnorm=I=-16:TP=-1.5", "-c:v", "libx264", "-crf", "26", "-preset", "slow",
                        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(OUT / "how-it-works.mp4")],
                       check=True)
        poster = tmp / "poster.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", str(OUT / "how-it-works.mp4"),
                        "-frames:v", "1", str(poster)], check=True)
        Image.open(poster).save(OUT / "how-it-works.webp", quality=80)
    print("✓", OUT / "how-it-works.mp4", f"{duration(OUT / 'how-it-works.mp4'):.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
