import json
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from conftest import needs_ffmpeg
from reelpilot.engine import captions as cap
from reelpilot.engine import render as rnd
from reelpilot.engine import sfx
from reelpilot.engine import timeline as tl
from reelpilot.engine.director import (ClaudeDirector, EditPlan, HeuristicDirector, apply_plan,
                                       find_retakes, parse_plan)
from reelpilot.engine.media import probe
from reelpilot.engine.models import Segment, Word
from reelpilot.engine.pipeline import edit_video
from reelpilot.engine.styles import STYLES


def words_of(text: str, step: float = .4) -> list[Word]:
    return [Word(round(i * step, 3), round(i * step + .3, 3), t) for i, t in enumerate(text.split())]


def test_retake_keeps_last_attempt():
    words = words_of("я заработал первую ну я заработал первую тысячу за неделю")
    assert find_retakes(words) == [(0, 3)]
    tagged, spans = apply_plan(words, EditPlan(retakes=[(0, 3)]))
    assert [w.text for w in tagged][:3] == ["я", "заработал", "первую"]
    assert len(tagged) == len(words) - 4
    assert spans == [Segment(round(words[0].start - .02, 3), round(words[4].start - .02, 3))]


def test_heuristic_marks_numbers_and_emoji():
    plan = HeuristicDirector()(words_of("я заработал 1000 долларов за одну неделю"))
    assert 2 in plan.emphasis and plan.punch
    assert "💰" in plan.emoji.values()


def test_claude_plan_is_validated_against_transcript():
    words = words_of("раз два три четыре пять шесть семь восемь")
    data = {"retakes": [{"first": 0, "last": 1}, {"first": 0, "last": 7}, {"first": 5, "last": 2}],
            "emphasis": [3, 99, -1], "punch": [4], "emoji": [{"word": 2, "emoji": "🔥"},
                                                            {"word": 50, "emoji": "x"}]}
    plan = parse_plan(data, words)
    assert plan.retakes == [(0, 1)]           # too long and reversed spans are dropped
    assert plan.emphasis == [3] and plan.punch == [4] and plan.emoji == {2: "🔥"}


def test_claude_director_request_and_fallback():
    client = MagicMock()
    payload = {"retakes": [], "emphasis": [1], "punch": [], "emoji": []}
    client.beta.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(payload))])
    words = words_of("привет всем друзья")
    assert ClaudeDirector(client)(words).emphasis == [1]
    kwargs = client.beta.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-opus-5-5" and "[1|0.40]всем" in kwargs["messages"][0]["content"]

    client.beta.messages.create.return_value = SimpleNamespace(stop_reason="refusal", content=[])
    fallback = MagicMock(return_value=EditPlan(emphasis=[2]))
    assert ClaudeDirector(client, fallback)(words).emphasis == [2]


def test_remap_keeps_tags_and_cut_spans():
    tagged = [Word(1.0, 1.4, "a", emphasis=True, punch=True, emoji="🔥")]
    out = tl.remap_words(tagged, [Segment(.5, 2.0)])
    assert out[0].punch and out[0].emoji == "🔥" and out[0].start == pytest.approx(.5)
    assert tl.cut_spans([Segment(0, 10)], [Segment(2, 4)], .25) == [Segment(0, 2), Segment(4, 10)]


def test_punch_shots_and_cut_points():
    ws = [Word(0.5, .8, "a", punch=True), Word(1.0, 1.3, "b", punch=True), Word(4, 4.3, "c", punch=True)]
    assert [s.start for s in tl.punch_shots(ws)] == [.46, 3.96]
    segs = [Segment(0, 2), Segment(3, 5), Segment(5.01, 6), Segment(8, 9)]
    assert tl.cut_points(segs, min_skip=.8) == [2.0, 4.99]


def test_camera_zoom_expression():
    assert rnd.camera_zoom([], 1.08, [], 1.0) == ""
    expr = rnd.camera_zoom([Segment(1, 2)], 1.08, [Segment(3, 3.9)], 1.2)
    assert expr.startswith("1+min(0.200,") and "between(ot,3.000,3.900)" in expr


def test_sfx_track_is_written(tmp_path):
    path = sfx.build_track(3.0, cuts=[1.0], punches=[2.0], path=tmp_path / "fx.wav")
    with wave.open(str(path)) as f:
        assert f.getframerate() == sfx.RATE and f.getnframes() == 3 * sfx.RATE
    assert sfx.build_track(3.0, [], [], tmp_path / "none.wav") is None


def test_every_style_renders_a_caption_frame():
    ws = [Word(0, .3, "Я"), Word(.3, .6, "заработал", emphasis=True, emoji="💰"), Word(.6, .9, "1000")]
    for key, style in STYLES.items():
        ev = cap.build_events(ws, style.words, uppercase=style.uppercase)[0]
        for scale in (1.0, 1.3):
            img = cap.render_frame(ev, 270, 480, style, scale)
            assert img.getbbox() is not None, key


@needs_ffmpeg
@pytest.mark.parametrize("key", ["hormozi", "expert", "neon"])
def test_full_style_render(talking_video, tmp_path, key):
    def transcriber(path, language):
        return [Word(0.2, 0.7, "Привет"), Word(0.8, 1.3, "заработал"), Word(3.8, 4.5, "1000")], "ru"

    out = tmp_path / f"{key}.mp4"
    result = edit_video(talking_video, out, STYLES[key].options("ru"), transcriber)
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio
    assert result.style == STYLES[key].name


def test_styles_api(tmp_path):
    from fastapi.testclient import TestClient
    from reelpilot.web.app import create_app
    from reelpilot.web.config import Settings

    app = create_app(Settings(data_dir=tmp_path, secret_key="k" * 32), lambda p, l: ([], None), None,
                     start_worker=False)
    styles = TestClient(app).get("/api/styles").json()
    assert [s["id"] for s in styles] == list(STYLES)
    for s in styles:
        assert s["tagline"] and s["video"].endswith(f"/{s['id']}.mp4")
