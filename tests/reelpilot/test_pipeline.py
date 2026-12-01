import json

import pytest

from conftest import needs_ffmpeg
from reelpilot.engine.media import probe
from reelpilot.engine.models import EditOptions, HookChoice, Word
from reelpilot.engine.pipeline import edit_video


def fake_transcriber(path, language):
    return [Word(0.2, 0.7, "Привет"), Word(0.8, 1.3, "всем"), Word(3.8, 4.5, "смотрите")], "ru"


def fake_picker(words, max_seconds):
    return HookChoice(3.8, 4.5, "интрига", "Смотри до конца", ["reels"])


def test_rejects_non_video(tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("x")
    with pytest.raises(ValueError):
        edit_video(bad, tmp_path / "o.mp4", EditOptions(), fake_transcriber)


@needs_ffmpeg
def test_end_to_end_cuts_silence_makes_vertical_and_adds_hook(talking_video, tmp_path):
    out = tmp_path / "reel.mp4"
    result = edit_video(talking_video, out, EditOptions(), fake_transcriber, fake_picker)

    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert info.has_audio
    # 6s source minus ~2s silence (+ padding); the hook line comes within seconds, so no replay
    assert 2.0 < result.output_seconds < 4.5
    assert result.cuts == 1
    meta = json.loads(out.with_suffix(".json").read_text())
    assert meta["hook"]["caption"] == "Смотри до конца"


@needs_ffmpeg
def test_hook_failure_does_not_break_edit(talking_video, tmp_path):
    def broken(words, max_seconds):
        raise RuntimeError("no network")

    result = edit_video(talking_video, tmp_path / "r.mp4", EditOptions(), fake_transcriber, broken)
    assert result.hook is None
    assert any("Хук не выбран" in w for w in result.warnings)
    assert result.output.exists()
