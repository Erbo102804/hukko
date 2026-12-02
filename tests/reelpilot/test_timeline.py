import pytest

from reelpilot.engine import timeline as tl
from reelpilot.engine.models import Segment, Word

STDERR = """
[silencedetect @ 0x1] silence_start: 1.5
[silencedetect @ 0x1] silence_end: 3.5 | silence_duration: 2
[silencedetect @ 0x1] silence_start: 8.2
"""


def test_parse_silencedetect_handles_open_ended_silence():
    s = tl.parse_silencedetect(STDERR)
    assert s[0] == Segment(1.5, 3.5)
    assert s[1].start == 8.2 and s[1].end == float("inf")


def test_keep_segments_inverts_pads_and_drops_tiny():
    keep = tl.keep_segments(10.0, [Segment(1.5, 3.5), Segment(8.2, 10.0)], padding=0.1, min_keep=0.25)
    assert keep == [Segment(0.0, 1.6), Segment(3.4, 8.3)]


def test_keep_segments_merges_overlapping_padding():
    keep = tl.keep_segments(5.0, [Segment(2.0, 2.1)], padding=0.1, min_keep=0.1)
    assert keep == [Segment(0.0, 5.0)]


def test_cut_fillers_splits_segment_around_hesitation():
    words = [Word(0.0, 0.5, "Привет"), Word(1.0, 1.4, "ээ,"), Word(1.5, 2.0, "друзья")]
    out = tl.cut_fillers([Segment(0.0, 2.0)], words, min_keep=0.25)
    assert out == [Segment(0.0, 1.0), Segment(1.4, 2.0)]


def test_cut_fillers_keeps_meaningful_words():
    words = [Word(0.0, 0.5, "ну"), Word(0.5, 1.0, "типа")]
    assert tl.cut_fillers([Segment(0, 1)], words, 0.1) == [Segment(0, 1)]


def test_remap_words_shifts_and_duplicates_for_hook():
    words = [Word(0.2, 0.6, "a"), Word(5.0, 5.4, "hook"), Word(9.0, 9.5, "gone")]
    segments = [Segment(4.9, 5.5), Segment(0.0, 1.0), Segment(4.0, 6.0)]
    out = tl.remap_words(words, segments)
    assert [w.text for w in out] == ["hook", "a", "hook"]
    assert out[0].start == pytest.approx(0.1)
    assert out[1].start == pytest.approx(0.6 + 0.2)
    assert out[2].start == pytest.approx(0.6 + 1.0 + 1.0)


def test_clip_hook_follows_kept_speech_and_budget():
    body = [Segment(0, 2), Segment(3, 10)]
    assert tl.clip_hook(Segment(1, 6), body, max_seconds=3) == [Segment(1, 2), Segment(3, 5)]


def test_protect_speech_preserves_quiet_word_but_not_hesitation():
    speech = [Word(.95, 1.25, "тише"), Word(1.4, 1.65, "ээ")]
    body = tl.protect_speech([Segment(0, 1), Segment(2, 3)], speech, 3)
    assert body[0].end == pytest.approx(1.295)
    assert body[1].start == 2


def test_close_shots_follow_phrases_and_respect_spacing():
    words = [Word(0, 1, "Начало."), Word(2.4, 3, "Вот"), Word(3, 4, "деталь!"),
             Word(4.1, 5.4, "Дальше."), Word(7.5, 9, "Финал.")]
    assert tl.close_shots(words, 2.2) == [Segment(2.4, 4), Segment(7.5, 9)]
    assert tl.close_shots(words, 7) == [Segment(7.5, 9)]


@pytest.mark.parametrize("tokens, expected", [
    (["за", "19", ".99", "только"], ["за", "19.99", "только"]),
    (["70", "%", "бизнеса"], ["70%", "бизнеса"]),
    (["цена", "$", "100"], ["цена", "$100"]),
    (["2", ",5", "часа"], ["2,5", "часа"]),
    (["1", "000", "подписчиков"], ["1 000", "подписчиков"]),
    (["50", "%."], ["50%."]),
])
def test_split_numbers_are_glued_back(tokens, expected):
    words = [Word(i * .3, i * .3 + .25, t) for i, t in enumerate(tokens)]
    out = tl.join_split_numbers(words)
    assert [w.text for w in out] == expected
    assert out[-1].end == words[-1].end


def test_numbers_far_apart_or_sentence_end_stay_separate():
    words = [Word(0, .3, "19."), Word(1.2, 1.5, "99"), Word(2, 2.3, "в"), Word(2.35, 2.6, "2024")]
    assert [w.text for w in tl.join_split_numbers(words)] == ["19.", "99", "в", "2024"]


def test_trim_to_speech_drops_wordless_heads_tails_and_pieces():
    words = [Word(1.0, 1.4, "ошибка"), Word(1.5, 2.0, "два"), Word(6.0, 6.5, "чаще")]
    body = [Segment(0.0, 3.0), Segment(3.2, 4.5), Segment(5.5, 9.0)]   # middle piece: just rustle
    out = tl.trim_to_speech(body, words, lead=.1, tail=.3)
    assert out == [Segment(0.9, 2.3), Segment(5.9, 6.8)]               # ends right after the last word


def test_bridge_zooms_holds_a_push_in_through_a_short_gap():
    punches = [Segment(1.0, 2.0)]
    shots = [Segment(4.0, 5.0)]
    jumps = [Segment(2.6, 3.5), Segment(8.0, 9.0)]
    p, s, j = tl.bridge_zooms([punches, shots, jumps], gap=1.0)
    assert p == [Segment(1.0, 2.6)]                 # 0.6 s of wide shot before the jump: held
    assert j == [Segment(2.6, 4.0), Segment(8.0, 9.0)]
    assert s == [Segment(4.0, 5.0)]                 # 3 s until the next push-in: let it breathe


def test_trim_air_does_not_reach_into_long_pauses():
    words = [Word(2.0, 2.4, "ошибка"), Word(5.0, 5.5, "дальше")]
    pauses = [Segment(0.5, 1.98), Segment(5.52, 7.0)]
    out = tl.trim_to_speech([Segment(0.0, 8.0)], words, lead=.12, tail=.3, silences=pauses)
    assert out == [Segment(1.94, 5.6)]
