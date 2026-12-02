"""Build the onboarding videos from cabinet screenshots, drawn panels and a voiceover.

    src/reelpilot/.venv/bin/python scripts/make_tutorial.py how-it-works <folder with screenshots>
    src/reelpilot/.venv/bin/python scripts/make_tutorial.py connect-socials <folder with screenshots>

Each scene: step title on top, a cropped screenshot below with a slow push-in, and a
spoken line (free Microsoft Edge neural voice
`ru-RU-SvetlanaNeural` via edge-tts, falling back to macOS `say`). Swap in a real voice later by putting
<folder>/<tutorial>/v1.m4a … vN.m4a: they are used instead of the synthetic voice.
Writes src/reelpilot/web/static/tutorial/<tutorial>.mp4 and .webp (poster).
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
LOGO = ROOT / "src/reelpilot/web/static/brand/hukko-logo-120.png"

def shot(file, box, label, title, line, focus=None):
    """`focus` = a rectangle on the screenshot to ring in the accent colour (the button to press)."""
    return {"shot": file, "box": box, "label": label, "title": title, "line": line, "focus": focus}


def card(heading, lines, label, title, line, button="", kind="window"):
    """A drawn panel: a simplified sign-in window ("window") or a numbered checklist ("steps")."""
    return {"card": {"heading": heading, "lines": lines, "button": button, "kind": kind},
            "label": label, "title": title, "line": line}


CONNECT_BOX = (440, 370, 1000, 690)   # publish block with the three "Подключить" buttons on connect.jpg
BTN = {"youtube": (452, 443, 715, 496), "instagram": (452, 533, 673, 586), "tiktok": (452, 623, 646, 676)}
SAFE = "Отключить можно в любой момент кнопкой «отключить» рядом с названием аккаунта."

TUTORIALS = {
    # screenshots s1..s7: landing, styles, upload, finished reel, publish, profile, ideas
    "how-it-works": [
        shot("s1.jpg", (110, 190, 690, 625), "", "Монтаж без монтажёра",
             "Привет! Это Хукко. Он сам монтирует ваши видео. Покажу, как пользоваться, меньше чем за минуту."),
        shot("s2.jpg", (250, 80, 930, 545), "Шаг 1", "Выберите стиль",
             "Шаг первый. Выберите стиль монтажа: листайте живые примеры и нажмите на тот, что нравится."),
        shot("s3.jpg", (420, 300, 1050, 530), "Шаг 2", "Загрузите видео",
             "Шаг второй. Загрузите видео, снятое на телефон. Просто перетащите файл."),
        shot("s4.jpg", (250, 25, 930, 385), "Шаг 3", "Получите ролик",
             "Через пару минут ролик готов: паузы и оговорки вырезаны, есть субтитры, хук и подпись с хэштегами."),
        shot("s5.jpg", (448, 0, 1000, 445), "Шаг 4", "Опубликуйте",
             "Шаг четвёртый. Подключите Ютуб или Инстаграм и публикуйте одной кнопкой."),
        shot("s6.jpg", (250, 315, 900, 640), "Шаг 5", "Узнайте, что снимать",
             "Во вкладке «Мои идеи» искусственный интеллект изучит ваши ролики и расскажет, что у вас заходит."),
        shot("s7.jpg", (250, 40, 900, 340), "", "10 идей со сценариями",
             "И предложит десять идей со сценарием. Нажмите «Снять это» — и вперёд!"),
    ],
    "connect-youtube": [
        card("Подключаем YouTube", ["Откройте готовый ролик", "Нажмите «Подключить YouTube-канал»",
                                    "Разрешите доступ в окне Google"], "", "YouTube за 3 шага",
             "Подключаем Ютуб за три шага. Это нужно сделать один раз.", kind="steps"),
        shot("connect.jpg", CONNECT_BOX, "Шаг 1", "Нажмите «Подключить»",
             "Откройте готовый ролик в разделе «Мои ролики» и в блоке «Куда публикуем?» нажмите «Подключить Ютуб-канал».",
             focus=BTN["youtube"]),
        card("Вход через Google", ["Выберите аккаунт Google,", "к которому привязан ваш канал", "",
                                   "Hukko просит доступ:", "• публиковать видео на канал", "• видеть название канала"],
             "Шаг 2", "Нажмите «Разрешить»",
             "Откроется окно Гугл. Выберите аккаунт, где ваш канал, и нажмите «Разрешить». "
             "Пароль вводится только на сайте Гугл, мы его не видим.", button="Разрешить"),
        shot("connected.jpg", (448, 40, 1000, 440), "Шаг 3", "Публикуйте",
             "Готово: рядом появится название канала. Проверьте заголовок, выберите доступ и нажмите «Опубликовать в Ютуб Шортс». " + SAFE),
    ],
    "connect-instagram": [
        card("Подключаем Instagram", ["Включите профессиональный аккаунт", "Нажмите «Подключить Instagram»",
                                      "Разрешите доступ"], "", "Instagram за 3 шага",
             "Подключаем Инстаграм за три шага.", kind="steps"),
        card("В приложении Instagram", ["Профиль, затем меню (три полоски)", "«Тип аккаунта и инструменты»",
                                        "«Переключиться на профессиональный»", "Выберите «Автор»"],
             "Шаг 1", "Профессиональный аккаунт",
             "Сначала включите профессиональный аккаунт, это бесплатно. В приложении Инстаграм откройте профиль, меню, "
             "«Тип аккаунта и инструменты» и переключитесь на профессиональный аккаунт автора. Без этого Инстаграм не разрешает публиковать через сервисы.",
             kind="steps"),
        shot("connect.jpg", CONNECT_BOX, "Шаг 2", "Нажмите «Подключить»",
             "Теперь в кабинете откройте готовый ролик и нажмите «Подключить Инстаграм».", focus=BTN["instagram"]),
        card("Вход через Instagram", ["Войдите в свой Instagram", "", "Hukko просит доступ:",
                                      "• публиковать Reels", "• видеть имя аккаунта"],
             "Шаг 3", "Разрешите доступ",
             "Войдите в свой Инстаграм и нажмите «Разрешить». Пароль вводится только на сайте Инстаграма.", button="Разрешить"),
        card("Готово", ["Рядом появится @ваш_аккаунт", "Проверьте подпись к ролику", "Нажмите «Опубликовать в Instagram Reels»"],
             "", "Публикуйте", "Готово: рядом появится имя аккаунта. Проверьте подпись и нажмите «Опубликовать». " + SAFE,
             kind="steps"),
    ],
    "connect-tiktok": [
        card("Подключаем TikTok", ["Нажмите «Подключить TikTok»", "Авторизуйтесь в TikTok",
                                   "Выберите настройки поста"], "", "TikTok за 3 шага",
             "Подключаем ТикТок за три шага.", kind="steps"),
        shot("connect.jpg", CONNECT_BOX, "Шаг 1", "Нажмите «Подключить»",
             "Откройте готовый ролик и в блоке «Куда публикуем?» нажмите «Подключить ТикТок».", focus=BTN["tiktok"]),
        card("Вход через TikTok", ["Войдите в свой TikTok", "", "Hukko просит доступ:",
                                   "• публиковать видео", "• видеть имя аккаунта"],
             "Шаг 2", "Авторизуйте",
             "Войдите в свой ТикТок и нажмите «Авторизовать». Пароль вводится только на сайте ТикТока.", button="Авторизовать"),
        card("Перед публикацией", ["Кто увидит ролик", "Комментарии, дуэты, стежки",
                                   "Отметьте согласие с правилами", "Нажмите «Опубликовать в TikTok»"],
             "Шаг 3", "Настройте пост",
             "Перед каждой публикацией выберите, кто увидит ролик, разрешите или выключите комментарии и дуэты, "
             "отметьте согласие с правилами ТикТока и нажмите «Опубликовать». " + SAFE, kind="steps"),
    ],
    # screenshots: connect.jpg (publish block with "Подключить" buttons), connected.jpg (YouTube connected)
    "connect-socials": [
        card("Публикация одной кнопкой", ["YouTube Shorts", "Instagram Reels", "TikTok"], "", "Подключите соцсети",
             "Покажу, как подключить Ютуб, Инстаграм и ТикТок, чтобы публиковать ролики прямо из Хукко.",
             kind="steps"),
        shot("connect.jpg", (440, 370, 1000, 690), "Шаг 1", "Откройте ролик",
             "Откройте готовый ролик в разделе «Мои ролики». Внизу карточки есть блок «Куда публикуем?» с кнопками «Подключить»."),
        card("Вход через Google", ["Выберите аккаунт Google,", "к которому привязан ваш канал", "",
                                   "Hukko просит доступ:", "• публиковать видео на канал", "• видеть название канала"],
             "YouTube", "Нажмите «Разрешить»",
             "Нажмите «Подключить Ютуб-канал». Откроется окно Гугл: выберите аккаунт, где ваш канал, и нажмите «Разрешить». "
             "Пароль вводится только на сайте Гугл, мы его не видим.", button="Разрешить"),
        shot("connected.jpg", (448, 40, 1000, 440), "YouTube", "Канал подключён",
             "Вы вернётесь в кабинет, и рядом появится название канала. Проверьте название ролика и нажмите «Опубликовать»."),
        card("Instagram: тип аккаунта", ["Профиль, затем меню (три полоски)", "«Тип аккаунта и инструменты»",
                                         "«Переключиться на профессиональный»", "Выберите «Автор»"],
             "Instagram", "Нужен проф. аккаунт",
             "Для Инстаграма нужен профессиональный аккаунт, это бесплатно. В приложении Инстаграм откройте меню, "
             "«Тип аккаунта и инструменты» и переключитесь на профессиональный аккаунт автора.", kind="steps"),
        card("Вход через Instagram", ["Войдите в свой Instagram", "", "Hukko просит доступ:",
                                      "• публиковать Reels", "• видеть имя аккаунта"],
             "Instagram", "Разрешите доступ",
             "Затем в кабинете нажмите «Подключить Инстаграм», войдите и разрешите доступ.", button="Разрешить"),
        card("Вход через TikTok", ["Войдите в свой TikTok", "", "Перед публикацией выберите:",
                                   "• кто увидит ролик", "• комментарии и дуэты", "• согласие с правилами TikTok"],
             "TikTok", "Авторизуйте TikTok",
             "С ТикТоком так же: нажмите «Подключить ТикТок» и авторизуйтесь. Перед публикацией выберите, кто увидит ролик, "
             "и подтвердите согласие.", button="Авторизовать"),
        card("Безопасно", ["Пароль вводите только на сайте соцсети", "Мы публикуем только по вашей кнопке",
                           "Отключить можно в любой момент"],
             "", "Вы всё контролируете",
             "Мы публикуем только по вашей кнопке. Отключить соцсеть можно в любой момент кнопкой «отключить». Готово!",
             kind="steps"),
    ],
}


def font(path: str, size: int, index: int = 0):
    return ImageFont.truetype(path, size, index=index)


def header(img: Image.Image) -> None:
    """Brand row at the top: the Hukko logo and the name."""
    logo = Image.open(LOGO).convert("RGBA").resize((64, 64), Image.LANCZOS)
    img.paste(logo, (70, 88), logo)
    ImageDraw.Draw(img).text((150, 92), "Hukko", font=font(FONT, 46), fill="white")


def frame(folder: Path, scene: dict) -> Image.Image:
    bg = Image.new("RGB", (W, H), (11, 10, 16))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-200, 900, W + 200, 2300), fill=(70, 40, 140))
    bg = Image.blend(bg, glow.filter(ImageFilter.GaussianBlur(220)), 0.55)
    header(bg)
    d = ImageDraw.Draw(bg)
    y = 250
    if scene["label"]:
        d.text((70, y), scene["label"].upper(), font=font(TEXT, 40, 1), fill=VIOLET)
        y += 64
    size = 92
    while d.textlength(scene["title"], font=font(FONT, size)) > W - 140:
        size -= 4
    d.text((70, y), scene["title"], font=font(FONT, size), fill="white")
    if "card" in scene:
        draw_card(d, scene["card"])
        return bg

    full = Image.open(folder / scene["shot"]).convert("RGB")
    if scene.get("focus"):
        x0, y0, x1, y1 = scene["focus"]
        ring = ImageDraw.Draw(full)
        ring.rounded_rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), 16, outline=ACCENT, width=5)
    shot_img = full.crop(scene["box"])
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


def fitted(d: ImageDraw.ImageDraw, text: str, path: str, size: int, width: int, index: int = 0):
    """Largest font (down to 60% of `size`) that fits `width`."""
    f = font(path, size, index)
    while d.textlength(text, font=f) > width and size > 24:
        size -= 2
        f = font(path, size, index)
    return f


def draw_card(d: ImageDraw.ImageDraw, c: dict) -> None:
    """Neutral schematic panel (no third-party logos): a sign-in window or a checklist."""
    x0, x1, top = 90, W - 90, 600
    rows = [l for l in c["lines"]]
    height = 150 + 78 * len(rows) + (150 if c["button"] else 40)
    if c["kind"] == "window":
        d.rounded_rectangle((x0, top, x1, top + height), 36, fill=(246, 244, 251))
        d.rounded_rectangle((x0, top, x1, top + 90), 36, fill=(226, 222, 240))
        d.rectangle((x0, top + 50, x1, top + 90), fill=(226, 222, 240))
        for i, col in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
            d.ellipse((x0 + 34 + i * 40, top + 30, x0 + 58 + i * 40, top + 54), fill=col)
        d.text((x0 + 60, top + 120), c["heading"], font=fitted(d, c["heading"], FONT, 52, x1 - x0 - 120), fill=(25, 22, 35))
        y = top + 210
        for line in rows:
            d.text((x0 + 60, y), line, font=fitted(d, line, TEXT, 42, x1 - x0 - 120), fill=(60, 56, 75))
            y += 78
        if c["button"]:
            bw = d.textlength(c["button"], font=font(TEXT, 46, 1)) + 120
            d.rounded_rectangle((x1 - 60 - bw, y + 20, x1 - 60, y + 120), 50, fill=(108, 86, 230))
            d.text((x1 - 60 - bw + 60, y + 44), c["button"], font=font(TEXT, 46, 1), fill="white")
    else:
        d.rounded_rectangle((x0, top, x1, top + height), 36, fill=(24, 20, 34), outline=(74, 61, 114), width=4)
        d.text((x0 + 60, top + 60), c["heading"], font=fitted(d, c["heading"], FONT, 50, x1 - x0 - 120), fill=ACCENT)
        y = top + 160
        for n, line in enumerate(rows, 1):
            d.ellipse((x0 + 60, y - 4, x0 + 116, y + 52), fill=VIOLET)
            d.text((x0 + 88, y + 24), str(n), font=font(FONT, 34), fill=(17, 17, 17), anchor="mm")
            d.text((x0 + 140, y), line, font=fitted(d, line, TEXT, 44, x1 - x0 - 200, 1), fill="white")
            y += 78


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
    if len(sys.argv) != 3 or sys.argv[1] not in TUTORIALS or not Path(sys.argv[2]).is_dir():
        print(__doc__)
        return 2
    name, folder = sys.argv[1], Path(sys.argv[2])
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        parts = []
        for n, scene in enumerate(TUTORIALS[name], 1):
            img = tmp / f"f{n}.png"
            frame(folder, scene).save(img)
            audio = voice(scene["line"], folder / name, n, tmp)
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
                        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(OUT / f"{name}.mp4")],
                       check=True)
        poster = tmp / "poster.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", str(OUT / f"{name}.mp4"),
                        "-frames:v", "1", str(poster)], check=True)
        Image.open(poster).save(OUT / f"{name}.webp", quality=80)
    print("✓", OUT / f"{name}.mp4", f"{duration(OUT / f'{name}.mp4'):.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
