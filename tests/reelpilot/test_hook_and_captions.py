import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from reelpilot.engine import captions as cap
from reelpilot.engine.hook import ClaudeHookPicker, parse_choice
from reelpilot.engine.models import Word

WORDS = [Word(i * 0.5, i * 0.5 + 0.4, t) for i, t in enumerate(
    "Я заработал первые 1000 долларов за неделю и вот как".split()
)]


def fake_client(payload: dict, stop_reason="end_turn"):
    client = MagicMock()
    client.beta.messages.create.return_value = SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=json.dumps(payload))],
    )
    return client


def test_picker_sends_transcript_and_parses_choice():
    client = fake_client({
        "start": 0.5, "end": 3.0, "reason": "сильное обещание",
        "caption": "Как я заработал $1000", "hashtags": ["#деньги", "фриланс"],
    })
    choice = ClaudeHookPicker(client)(WORDS, max_seconds=4)
    kwargs = client.beta.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["fallbacks"] == "default"
    assert "[0.50]заработал" in kwargs["messages"][0]["content"]
    assert choice.caption == "Как я заработал $1000"
    assert choice.hashtags == ["деньги", "фриланс"]
    assert choice.start == 0.5 and choice.end <= 3.3


def test_picker_returns_none_on_refusal():
    assert ClaudeHookPicker(fake_client({}, stop_reason="refusal"))(WORDS, 4) is None


def test_parse_choice_clamps_to_max_seconds():
    c = parse_choice({"start": 0, "end": 99, "reason": "", "caption": "", "hashtags": []}, WORDS, 2.0)
    assert c.end <= 2.0


def test_build_events_groups_and_highlights_each_word():
    words = [Word(0, 0.3, "a"), Word(0.3, 0.6, "b"), Word(0.6, 0.9, "c"), Word(3.0, 3.3, "d")]
    events = cap.build_events(words, per_caption=2)
    assert [e.words for e in events] == [("A", "B"), ("A", "B"), ("C",), ("D",)]
    assert [e.active for e in events] == [0, 1, 0, 0]
    assert events[2].end <= 3.0  # never overlaps next caption


def test_write_overlay_covers_full_duration(tmp_path):
    events = cap.build_events([Word(1.0, 1.5, "привет")], per_caption=3)
    listing = cap.write_overlay(events, total=4.0, width=108, height=192, out_dir=tmp_path)
    durations = [float(l.split()[1]) for l in listing.read_text().splitlines() if l.startswith("duration")]
    assert abs(sum(durations) - 4.0) < 1e-6
    assert (tmp_path / "cap_00000.png").exists()
