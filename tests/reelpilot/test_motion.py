from pathlib import Path

from PIL import Image, ImageDraw

from reelpilot.engine import captions as cap
from reelpilot.engine.director import HeuristicDirector, _fix, apply_plan, parse_plan
from reelpilot.engine.models import MediaInfo, Segment, Word
from reelpilot.engine.motion import Graphic, number_text, parse_number, render_motion, write_motion
from reelpilot.engine.pipeline import motion_graphics
from reelpilot.engine.render import build_command, shake_offsets
from reelpilot.engine.styles import STYLES


def words(texts, step=.5):
    return [Word(i * step, i * step + .4, t) for i, t in enumerate(texts)]


def test_numbers_parse_and_format():
    assert parse_number("$1000") == (1000.0, "$", "")
    assert parse_number("50%") == (50.0, "", "%")
    assert parse_number("2,5") == (2.5, "", "")
    assert parse_number("ошибка") is None
    assert number_text(1000, "$") == "$1 000" and number_text(2.5) == "2,5"


def test_director_graphics_are_validated_per_style():
    w = words(["Три", "ошибки", "в", "продажах."] + ["слово"] * 20 + ["$1000", "долларов"] + ["слово"] * 4)
    data = {"graphics": [
        {"kind": "title", "word": 0, "text": "3 ошибки в продажах", "number": "", "position": 0, "total": 0},
        {"kind": "title", "word": 1, "text": "второй заголовок", "number": "", "position": 0, "total": 0},
        {"kind": "sticker", "word": 2, "text": "СТОП", "number": "", "position": 0, "total": 0},     # < 2 s
        {"kind": "list", "word": 8, "text": "ошибка", "number": "", "position": 1, "total": 3},
        {"kind": "counter", "word": 24, "text": "долларов", "number": "$1000", "position": 0, "total": 0},
        {"kind": "sticker", "word": 25, "text": "НЕ МОЛЧИ", "number": "", "position": 0, "total": 0},  # too close
        {"kind": "counter", "word": 27, "text": "x", "number": "много", "position": 0, "total": 0},     # no number
    ]}
    plan = parse_plan(data, w, STYLES["hormozi"])
    assert set(plan.graphics) == {0, 8, 24}
    assert plan.graphics[24] == {"kind": "counter", "text": "", "value": 1000.0, "prefix": "$", "suffix": ""}  # "долларов" only repeated "$"
    assert set(parse_plan(data, w, STYLES["podcast"]).graphics) == {0}        # light: title only


def test_fixes_keep_punctuation_and_reach_the_words():
    assert _fix("ошибтов.", "ошибок") == "ошибок." and _fix("«Привет»,", "Привет") == "«Привет»,"
    w = words(["первый", "ошибтов.", "дальше"])
    plan = parse_plan({"fixes": [{"word": 1, "text": "ошибок"}, {"word": 2, "text": "две слова"}]}, w)
    tagged, _ = apply_plan(w, plan)
    assert [x.text for x in tagged] == ["первый", "ошибок.", "дальше"]


def test_heuristic_director_counts_numbers():
    w = words(["Я"] * 6 + ["заработал", "$500", "долларов"])
    plan = HeuristicDirector()(w, style=STYLES["classic"])
    assert plan.graphics[7]["kind"] == "counter" and plan.graphics[7]["value"] == 500.0


def test_motion_graphics_follow_output_words():
    tagged = [Word(0, .4, "Три", gfx='{"kind": "title", "text": "3 ошибки"}'), Word(5, 5.4, "раз"),
              Word(6, 6.4, "100", gfx='{"kind": "counter", "text": "", "value": 100}'),
              Word(7, 7.4, "стоп", gfx='{"kind": "sticker", "text": "СТОП"}')]
    gs = motion_graphics(tagged, total=8.0)
    assert [(g.kind, g.start, g.end) for g in gs] == [("title", 0, 3.0), ("counter", 6, 6.95), ("sticker", 7, 8.0)]


def test_motion_layer_draws_and_holds(tmp_path):
    style = STYLES["hormozi"]
    gs = [Graphic("title", 0, 2.5, "3 ошибки в продажах"), Graphic("counter", 3, 5, "долларов", 1000, 0, "$")]
    still = render_motion(gs, [], 4.5, 540, 960, style)
    assert still.getbbox() is not None                      # the counter is on screen
    assert render_motion([], [], 1, 540, 960, style).getbbox() is None
    listing = write_motion(gs, [3.0], 6.0, 540, 960, tmp_path, style)
    text = listing.read_text()
    durations = [float(l.split()[1]) for l in text.splitlines() if l.startswith("duration")]
    assert abs(sum(durations) - 6.0) < 0.05
    assert len(list(tmp_path.glob("*.png"))) < 80           # animated frames only where things move
    assert write_motion([], [], 5, 540, 960, tmp_path / "none", style) is None


def test_long_captions_wrap_instead_of_shrinking():
    style = STYLES["hormozi"]
    draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    size, _font, _space, lines = cap._fit(draw, ("ПЕРВУЮ", "ТЫСЯЧУ", "ДОЛЛАРОВ"), style, 1080)
    assert size == int(1080 * style.size) and len(lines) == 2
    frame = cap.render_frame(cap.CaptionEvent(0, 1, ("ПЕРВУЮ", "ТЫСЯЧУ", "ДОЛЛАРОВ"), 1), 1080, 1920, style)
    assert frame.getbbox() is not None


def test_render_adds_motion_jump_cuts_and_shake(tmp_path):
    cmd = build_command(Path("in.mp4"), Path("out.mp4"), [Segment(0, 3), Segment(4, 8)],
                        MediaInfo(8, 1080, 1920, True), (1080, 1920), True, captions=tmp_path / "c.txt",
                        motion=tmp_path / "m.txt", jumps=[Segment(3, 7)], jump_zoom=1.12, shake=[5.0])
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[2:v]format=rgba" in graph and "[base][mo]overlay" in graph and "[moc][cap]overlay" in graph
    assert "0.120*between(ot,3.000,7.000)" in graph and "sin(ot*61)" in graph
    assert cmd[cmd.index(str(tmp_path / "m.txt")) - 5] == "-f"
    assert shake_offsets([], 1920) == ("", "")


def test_layout_keeps_graphics_off_the_face():
    from reelpilot.engine.motion import Layout, layout_for
    assert layout_for(None, .74) == Layout()
    low_face = layout_for((.35, .55), .75)              # room above the head
    assert low_face.title_top + .17 <= .35
    big_face = layout_for((.05, .45), .78)              # face at the top: title under the chin
    assert big_face.title_top >= .45 and big_face.center > .45
    full = layout_for((.02, .7), .72)                   # face fills the frame
    assert full.title_top == .04 and full.center == .12            # never on the mouth


def test_graphics_stay_above_high_captions_without_a_face():
    from reelpilot.engine.motion import layout_for
    assert layout_for(None, .62).center == .44
    assert layout_for(None, .74).center == .5
