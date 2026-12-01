import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from conftest import needs_ffmpeg
from reelpilot.web import review


def test_frame_times_cover_opening_cutaways_and_end():
    times = review.frame_times(20, [{"start": 5, "end": 7}, {"start": 5.2, "end": 6.9}], hook_end=2.5)
    assert times[0] == .3 and 2.7 in times and 6.0 in times and 19.5 in times
    assert len(times) <= review.MAX_FRAMES and all(b - a > .8 for a, b in zip(times, times[1:]))


def test_finalize_clamps():
    out = review.finalize({"score": 14, "verdict": "ok", "good": ["a"] * 5,
                           "issues": [{"at": 1.234, "problem": "p", "fix": "f"}] * 6})
    assert out["score"] == 10 and len(out["good"]) == 3 and len(out["issues"]) == 4 and out["issues"][0]["at"] == 1.2


@needs_ffmpeg
def test_reviewer_sends_frames(talking_video):
    client = MagicMock()
    client.beta.messages.create.return_value = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(
        type="text", text=json.dumps({"score": 7, "verdict": "Хорошо", "good": ["хук"], "issues": []}))])
    out = review.ClaudeReviewer(client)(talking_video, {"output_seconds": 4, "transcript": "привет", "broll": []})
    sent = client.beta.messages.create.call_args.kwargs["messages"][0]["content"]
    assert out["score"] == 7 and sum(b["type"] == "image" for b in sent) >= 3
