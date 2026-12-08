"""Editing presets: each one is a full "look" a top editor would build by hand.

A style controls pacing (how tight pauses are cut), captions (font, size, colours,
animation, box/glow, emoji), camera (gentle close-ups and hard punch-ins), sound
design (whoosh on cuts, hits on punches), colour grade and the progress bar.
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import EditOptions

RGBA = tuple[int, int, int, int]
WHITE: RGBA = (255, 255, 255, 255)

# ffmpeg colour grades (applied before captions, so text colours stay exact)
GRADE_PUNCHY = "eq=contrast=1.08:saturation=1.18,unsharp=5:5:0.6"
GRADE_WARM = "colortemperature=temperature=5600,eq=saturation=1.12:contrast=1.04"
GRADE_CINEMA = "curves=preset=medium_contrast,eq=saturation=0.92,vignette=PI/5"
GRADE_CLEAN = "eq=contrast=1.04:brightness=0.01:saturation=1.05"
GRADE_NIGHT = "eq=contrast=1.12:saturation=1.25:brightness=-0.02,vignette=PI/4"
GRADE_GOLDEN = "colortemperature=temperature=5000,eq=contrast=1.07:saturation=1.16,vignette=PI/6"
# teal shadows, orange highlights: the blockbuster look
# kept bright: lifted mids instead of a contrast curve that sank faces into shadow
GRADE_TEAL_ORANGE = ("colorbalance=rs=-.04:bs=.04:rh=.05:bh=-.04,"
                     "eq=gamma=1.12:brightness=0.03:contrast=1.04:saturation=0.95,vignette=PI/7")
INK: RGBA = (20, 20, 22, 255)


@dataclass(frozen=True)
class EditingStyle:
    name: str
    words: int                       # words per caption
    silence: float                   # cut pauses longer than this (s)
    padding: float                   # air kept around speech (s)
    hook: bool                       # replay the strongest line as a teaser
    size: float                      # caption font size, share of frame width
    position: float                  # caption baseline, share of frame height
    accent: RGBA                     # colour of the word being spoken
    uppercase: bool = True
    close_zoom: float = 1.08         # gentle close-up on whole phrases
    shot_spacing: float = 3.5
    keyword: RGBA | None = None      # colour of emphasised words (None = accent)
    font: str = "black"              # black | impact | condensed | rounded | sans | light
    animation: str = "pop"           # pop | bounce | none
    box: RGBA | None = None          # rounded plate behind the caption
    glow: RGBA | None = None         # soft neon glow around letters
    stroke: float = 1 / 9            # outline width, share of font size
    emoji: bool = False
    punch_zoom: float = 1.0          # hard push-in on punch words (1 = off)
    sfx: bool = False
    grade: str = ""
    progress: RGBA | None = None     # thin bar at the bottom showing progress
    tagline: str = ""                # one line for the style picker
    motion: str = "full"             # motion design: full | light (title only) | none
    jump_zoom: float = 1.0           # framing change on every cut (1 = off), like jump-cut edits
    shake: bool = False              # short camera shake on hits
    music: str = "upbeat"            # background bed: calm | upbeat | energetic | "" (none)
    ink: RGBA = WHITE                # colour of the words not being spoken
    active_box: bool = False         # the spoken word sits on an accent-coloured plate
    card: bool = False               # one floating card (box colour) behind the whole caption
    letterbox: float = 0.0           # cinema bars top and bottom, share of frame height
    title_fx: str = "sweep"          # title entrance: pop | sweep (pop + light sweep) | type (typewriter)

    def options(self, language):
        return EditOptions(language=language, caption_style=self, words_per_caption=self.words,
                           min_silence=self.silence, padding=self.padding, hook=self.hook)


CLASSIC = EditingStyle(
    "Классика", 3, .45, .08, True, .085, .68, (255, 214, 0, 255),
    punch_zoom=1.12, sfx=True, grade=GRADE_PUNCHY,
    jump_zoom=1.1, tagline="Жёлтая подсветка слова, мягкие наезды, звуки на склейках.")

STYLES: dict[str, EditingStyle] = {
    "classic": CLASSIC,
    "native": EditingStyle(
        "Нативный", 4, .45, .09, False, .056, .70, INK, False, font="sans", box=(255, 255, 255, 245),
        ink=INK, keyword=INK, stroke=0, animation="none", close_zoom=1.0, grade=GRADE_CLEAN,
        motion="none", music="",
        tagline="Как встроенный текст TikTok и Reels: белая плашка, без эффектов — живо и по-настоящему."),
    "retention": EditingStyle(
        "Удержание", 2, .28, .04, True, .1, .62, (255, 214, 0, 255), font="black", active_box=True,
        keyword=(90, 220, 255, 255), close_zoom=1.12, shot_spacing=2.0, animation="bounce", emoji=True,
        punch_zoom=1.2, sfx=True, grade=GRADE_PUNCHY, progress=(255, 214, 0, 235), jump_zoom=1.18,
        shake=True, music="energetic",
        tagline="Слово на жёлтой плашке, смена кадра каждые 2 секунды, звуки — максимум досмотров."),
    "cinema": EditingStyle(
        "Кино", 4, .70, .15, True, .056, .80, (255, 222, 160, 255), False, font="sans", stroke=0,
        keyword=(255, 222, 160, 255), close_zoom=1.06, shot_spacing=5, animation="none",
        grade=GRADE_TEAL_ORANGE, jump_zoom=1.12, motion="light", music="calm", letterbox=.1,
        title_fx="type", tagline="Кинополосы, сине-оранжевый цвет, смена планов и титры — дорого и атмосферно."),
    "vlog": EditingStyle(
        "Влог", 3, .50, .10, True, .07, .72, (255, 230, 150, 255), False, font="sans", stroke=0,
        keyword=(255, 200, 120, 255), emoji=True, punch_zoom=1.08, sfx=True, grade=GRADE_GOLDEN,
        jump_zoom=1.08, music="upbeat",
        tagline="Тёплый «золотой час», мягкие субтитры с тенью, эмодзи и лёгкая музыка — для влогов."),
    "notify": EditingStyle(
        "Уведомления", 5, .45, .08, True, .058, .70, (10, 132, 255, 255), False, font="sans",
        box=(255, 255, 255, 242), card=True, ink=INK, keyword=(10, 132, 255, 255), stroke=0,
        emoji=True, punch_zoom=1.08, sfx=True, grade=GRADE_CLEAN, jump_zoom=1.06,
        title_fx="type", tagline="Фразы всплывают карточками, как уведомления на iPhone — чисто и современно."),
    "pulse": EditingStyle(
        "Пульс", 1, .30, .045, True, .125, .59, (216, 255, 62, 255), close_zoom=1.14,
        shot_spacing=2.2, animation="bounce", punch_zoom=1.2, sfx=True, grade=GRADE_PUNCHY,
        jump_zoom=1.16, shake=True, music="energetic", tagline="Одно огромное слово, рваный темп, резкие наезды."),
    "story": EditingStyle(
        "Рассказ", 5, .85, .18, False, .058, .75, WHITE, False, close_zoom=1.045, shot_spacing=7,
        keyword=(255, 226, 150, 255), animation="none", grade=GRADE_CINEMA,
        motion="light", music="calm", title_fx="type", tagline="Спокойный темп, белые субтитры фразами, киношный цвет."),
    "hormozi": EditingStyle(
        "Хормози", 2, .32, .05, True, .11, .62, (255, 230, 0, 255), font="impact",
        keyword=(46, 230, 90, 255), close_zoom=1.1, shot_spacing=2.6, animation="bounce",
        stroke=1 / 7, punch_zoom=1.22, sfx=True, grade=GRADE_PUNCHY,
        jump_zoom=1.12, shake=True, music="energetic", tagline="Жирные субтитры, зелёные ключевые слова, наезд на каждом аргументе."),
    "blogger": EditingStyle(
        "Блогер", 3, .40, .07, True, .085, .66, (255, 92, 170, 255), font="rounded",
        keyword=(255, 200, 60, 255), emoji=True, punch_zoom=1.14, sfx=True, grade=GRADE_WARM,
        jump_zoom=1.08, tagline="Тёплый цвет, эмодзи к смыслу, розовые акценты."),
    "podcast": EditingStyle(
        "Подкаст", 4, .60, .12, True, .062, .74, (255, 214, 0, 255), False, font="sans",
        box=(12, 12, 14, 215), stroke=0, animation="none", close_zoom=1.06, shot_spacing=5,
        grade=GRADE_CLEAN,
        motion="light", music="calm", title_fx="type", tagline="Субтитры на тёмной плашке, ровный темп — для интервью и подкастов."),
    "expert": EditingStyle(
        "Эксперт", 4, .50, .09, True, .066, .72, WHITE, False, font="sans",
        keyword=(90, 170, 255, 255), stroke=1 / 12, animation="pop", punch_zoom=1.1,
        grade=GRADE_CLEAN, progress=(90, 170, 255, 235),
        jump_zoom=1.06, title_fx="type", tagline="Чистый деловой вид, синие ключевые слова, полоса прогресса."),
    "neon": EditingStyle(
        "Неон", 2, .38, .06, True, .1, .62, (0, 240, 255, 255), font="condensed",
        keyword=(255, 60, 220, 255), glow=(0, 200, 255, 200), stroke=1 / 14, animation="bounce",
        punch_zoom=1.16, sfx=True, grade=GRADE_NIGHT,
        jump_zoom=1.1, shake=True, music="energetic", tagline="Светящиеся буквы, ночной цвет, динамика."),
    "sales": EditingStyle(
        "Продажи", 3, .38, .06, True, .088, .66, (255, 64, 64, 255), keyword=(255, 214, 0, 255),
        emoji=True, punch_zoom=1.16, sfx=True, grade=GRADE_PUNCHY, progress=(255, 64, 64, 235),
        jump_zoom=1.12, shake=True, music="energetic", tagline="Красные акценты, цифры крупно, эмодзи и прогресс — для продающих роликов."),
    "minimal": EditingStyle(
        "Минимал", 4, .55, .1, False, .052, .78, WHITE, False, font="light", stroke=0,
        keyword=(255, 255, 255, 255), animation="none", close_zoom=1.0,
        grade="eq=saturation=0.9:contrast=1.03",
        motion="light", music="calm", title_fx="type", tagline="Тонкий шрифт без обводки, без эффектов — эстетика и спокойствие."),
}

# catalogue order: new looks alternate with the older ones so the picker never shows the same reel twice in a row
ORDER = ("classic", "native", "pulse", "retention", "story", "cinema", "hormozi", "vlog", "blogger",
         "notify", "podcast", "expert", "neon", "sales", "minimal")
STYLES = {k: STYLES[k] for k in ORDER} | {k: v for k, v in STYLES.items() if k not in ORDER}
