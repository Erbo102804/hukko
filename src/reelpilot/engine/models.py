"""Shared value types for the editing engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .styles import EditingStyle


@dataclass(frozen=True)
class Word:
    """One spoken word with timestamps (seconds) in some timeline."""

    start: float
    end: float
    text: str
    emphasis: bool = False   # key word: drawn in the style's keyword colour
    punch: bool = False      # camera punches in when this word is spoken
    emoji: str = ""          # shown above the caption that contains this word
    broll: str = ""          # stock-footage search query covering this word (cutaway)
    gfx: str = ""            # motion graphic that starts on this word (JSON, see director.Gfx)


@dataclass(frozen=True)
class Segment:
    """A [start, end) slice of the source video, in seconds."""

    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    width: int
    height: int
    has_audio: bool


@dataclass(frozen=True)
class HookChoice:
    """What Claude picked: the teaser moment plus post copy."""

    start: float
    end: float
    reason: str
    caption: str
    hashtags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EditOptions:
    silence_db: float = -35.0          # quieter than this counts as silence
    min_silence: float = 0.45          # cut pauses longer than this (s)
    padding: float = 0.08              # keep this much air around speech (s)
    min_keep: float = 0.25             # drop speech fragments shorter than this
    remove_fillers: bool = True
    hook: bool = True
    max_hook_seconds: float = 4.0
    subtitles: bool = True
    words_per_caption: int = 3
    vertical: bool = True
    width: int = 1080
    height: int = 1920
    language: str | None = None        # None = auto-detect
    whisper_model: str = "small"
    caption_style: EditingStyle | None = None
    music: bool = True                 # background bed under the voice (style picks the mood)
