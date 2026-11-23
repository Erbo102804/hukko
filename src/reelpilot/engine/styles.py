"""Editing presets for creator uploads."""
from dataclasses import dataclass

from .models import EditOptions


@dataclass(frozen=True)
class EditingStyle:
    name: str
    words: int
    silence: float
    padding: float
    hook: bool
    size: float
    position: float
    accent: tuple[int, int, int, int]
    uppercase: bool = True
    close_zoom: float = 1.08
    shot_spacing: float = 3.5

    def options(self, language):
        return EditOptions(language=language, caption_style=self, words_per_caption=self.words,
                           min_silence=self.silence, padding=self.padding, hook=self.hook)


CLASSIC = EditingStyle("Классика", 3, .45, .08, True, .085, .68, (255, 214, 0, 255))
STYLES = {
    "classic": CLASSIC,
    "pulse": EditingStyle("Пульс", 1, .30, .045, True, .125, .59, (216, 255, 62, 255), close_zoom=1.14, shot_spacing=2.2),
    "story": EditingStyle("Рассказ", 5, .85, .18, False, .058, .75, (255, 255, 255, 255), False, close_zoom=1.045, shot_spacing=7),
}
