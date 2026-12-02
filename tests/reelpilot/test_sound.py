import wave
from pathlib import Path

import numpy as np

from reelpilot.engine import music, sfx
from reelpilot.engine.models import MediaInfo, Segment
from reelpilot.engine.render import audio_chain, build_command
from reelpilot.engine.styles import STYLES


def test_music_bed_is_stereo_normalised_and_fades(tmp_path):
    for mood in music.MOODS:
        data = music.bed(6, mood, seed=3)
        assert data.shape == (6 * music.RATE, 2)
        assert np.abs(data).max() <= 1.0 + 1e-9 and np.abs(data[: music.RATE // 2]).mean() < np.abs(data).mean()
        assert abs(data[-1]).max() < .01                       # fades out, no click at the end
    path = music.write_bed(5, "calm", tmp_path / "bed.wav")
    with wave.open(str(path)) as f:
        assert f.getnchannels() == 2 and f.getframerate() == 48000
    assert music.write_bed(5, "", tmp_path / "none.wav") is None


def test_styles_pick_a_mood():
    assert STYLES["hormozi"].music == "energetic" and STYLES["story"].music == "calm"
    assert all(s.music in music.MOODS or s.music == "" for s in STYLES.values())
    assert STYLES["native"].music == ""          # native look: just the voice, no bed


def test_pops_land_on_graphics_but_not_on_hits(tmp_path):
    path = sfx.build_track(6, [], [2.0], tmp_path / "fx.wav", pops=[2.1, 4.0])
    with wave.open(str(path)) as f:
        track = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float)
    at = lambda t: np.abs(track[int(t * 48000): int((t + .05) * 48000)]).max()  # noqa: E731
    assert at(4.0) > 1000 and at(3.0) == 0


def test_audio_chain_ducks_music_under_voice():
    parts = audio_chain(2, fx=True, music=True)
    graph = ";".join(parts)
    assert "afftdn" in parts[0] and "loudnorm" in parts[0]
    assert "[3:a]aresample=48000,volume=0.2[bed]" in graph     # music input comes after effects
    assert "[bed][vkey]sidechaincompress" in graph and "[2:a]" in graph
    assert graph.endswith("amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.95[aout]")
    assert audio_chain(1, False, False)[-1] == "[voice]anull[aout]"


def test_render_passes_music_input_before_cutaways(tmp_path):
    cmd = build_command(Path("in.mp4"), Path("out.mp4"), [Segment(0, 4)], MediaInfo(4, 1080, 1920, True),
                        (1080, 1920), True, captions=tmp_path / "c.txt", sfx=tmp_path / "fx.wav",
                        music=tmp_path / "m.wav", broll=[(Segment(1, 2), tmp_path / "b.mp4")])
    inputs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-i"]
    assert inputs[2:] == [str(tmp_path / "fx.wav"), str(tmp_path / "m.wav"), str(tmp_path / "b.mp4")]
    assert "[4:v]trim" in cmd[cmd.index("-filter_complex") + 1]    # cutaway index shifted past music


def test_dead_air_fills_long_static_stretches():
    from reelpilot.engine.timeline import dead_air
    assert dead_air([0, 2, 5, 8], 10) == []                       # something changes every <=3.5 s
    filled = dead_air([0, 2, 10], 12)                             # 8 s of the same shot
    assert len(filled) == 2 and all(2 < s.start and s.end < 10 for s in filled)
    assert all(s.start >= 1.0 for s in dead_air([0], 5))          # the hook second stays untouched


def test_colour_correction_lifts_dark_and_neutralises_cast():
    from reelpilot.engine.color import correction
    assert correction(.46, np.array([.45, .45, .45])) == ""                # already fine
    dark = correction(.25, np.array([.3, .3, .3]))
    assert dark.startswith("eq=gamma=") and 1 < float(dark.split("=")[2]) <= 1.35
    warm = correction(.46, np.array([.55, .45, .35]))                      # yellow bulb
    rm, gm, bm = (float(x.split("=")[1]) for x in warm.split("colorbalance=")[1].split(":"))
    assert rm < 0 < bm and abs(rm) <= .06


def test_hook_is_never_heard_twice_in_a_row():
    from reelpilot.engine.models import Segment as S
    from reelpilot.engine.timeline import place_hook
    body = [S(0, 4), S(5, 20), S(21, 40)]
    assert place_hook(S(0.1, 3), body, 4)[1] == "start"
    assert place_hook(S(2.3, 5.8), body, 4) == (body, "near")   # no replay, and no words lost
    segs, how = place_hook(S(2.3, 5.8), body, 4, preamble=3)   # opt-in: open on the hook
    assert how == "trim" and segs[0].start == 2.3 and segs[-1] == S(21, 40)
    assert place_hook(S(6, 9), body, 4)[1] == "near"           # comes soon anyway: no replay
    segs, how = place_hook(S(25, 28), body, 4)
    assert how == "teaser" and segs[0] == S(25, 28) and segs[1:] == body


def test_captions_move_off_the_face():
    from reelpilot.engine.pipeline import caption_place
    style = STYLES["neon"]
    assert caption_place(style, None) is style
    assert caption_place(style, (.05, .3)) is style                 # line is below the face already
    moved = caption_place(style, (.0, .75))                        # face fills the frame
    assert moved.position == .81 and moved.name == style.name


def test_bad_shots_are_judged_against_the_video_itself():
    from reelpilot.engine.quality import judge
    ok = {"sharp": 100.0, "light": .4, "face": True, "motion": .01}
    samples = [{"t": i * .25, **ok} for i in range(40)]
    for i in range(10, 14):
        samples[i].update(sharp=10.0)                  # 1 s of blur
    for i in range(30, 33):
        samples[i].update(face=False)                  # 0.75 s with the face out of frame
    samples[20].update(motion=.5)                      # a single jolt: too short to matter
    spans = judge(samples)
    assert [(s.start, s.end, r) for s, r in spans] == [(2.5, 3.5, "blur"), (7.5, 8.25, "no_face")]
    assert judge(samples[:5]) == []


def test_long_pauses_between_words_are_cut_even_in_a_noisy_room():
    from reelpilot.engine.models import Word
    from reelpilot.engine.timeline import word_gaps
    words = [Word(0, .5, "и"), Word(.7, 1.2, "всё."), Word(3.2, 3.6, "Начнём")]
    assert [(s.start, s.end) for s in word_gaps(words, .45)] == [(1.32, 3.08)]


def test_framing_drift_is_a_bad_shot():
    from reelpilot.engine.quality import judge
    ok = {"sharp": 100.0, "light": .4, "face": True, "motion": .01, "fy": .4, "fs": .3}
    samples = [{"t": i * .25, **ok} for i in range(40)]
    for i in range(20, 24):
        samples[i].update(fy=.75)                      # the phone tilted: face slid down
    assert [(s.start, s.end, r) for s, r in judge(samples)] == [(5.0, 6.0, "framing")]
