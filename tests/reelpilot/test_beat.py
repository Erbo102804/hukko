import numpy as np

from reelpilot.engine import beat, music
from reelpilot.engine.models import Segment
from reelpilot.engine.motion import Graphic, _animating, render_motion, sweep_phase, typed_chars
from reelpilot.engine.styles import STYLES


def test_grid_follows_the_tempo_and_phase():
    grid = beat.beat_grid(4, 120, offset=.25)
    assert grid[:3] == [.25, .75, 1.25] and grid[-1] <= 4


def test_offset_puts_cuts_on_beats():
    bpm = 120                                   # beat every .5 s
    cuts = [1.13, 2.13, 3.63]                   # all .13 past a whole half-second
    off = beat.best_offset([], bpm, cuts)
    grid = beat.beat_grid(5, bpm, off)
    assert all(min(abs(b - c) for b in grid) <= beat.HIT for c in cuts)


def test_snapping_moves_only_close_events():
    grid = [1.0, 1.5, 2.0]
    assert beat.snap_time(1.08, grid) == 1.0
    assert beat.snap_time(1.25, grid) == 1.25                 # too far: the word wins
    segs = beat.snap_segments([Segment(1.9, 2.6), Segment(1.95, 2.1)], grid)
    assert segs[0] == Segment(2.0, 2.6) and segs[1] == Segment(1.95, 2.1)   # never shorter than .3 s
    g = beat.snap_graphics([Graphic("sticker", 1.42, 3.0, "WOW")], grid)[0]
    assert g.start == 1.5 and g.end == 3.0


def test_music_phase_shift_moves_the_first_kick():
    plain = music.bed(4, "energetic", seed=1)
    shifted = music.bed(4, "energetic", seed=1, offset=.25)
    assert plain.shape == shifted.shape == (4 * music.RATE, 2)
    assert not np.allclose(plain, shifted)
    assert music.bpm_of("energetic") == 124 and music.bpm_of("nope") == music.bpm_of("upbeat")


def test_typewriter_and_sweep_titles():
    g = Graphic("title", 0.0, 4.0, "3 ошибки в рилсах")
    assert typed_chars(g, 0.0) == 0 and typed_chars(g, .45) == 10
    half = render_motion([g], [], .3, 540, 960, STYLES["cinema"])          # typewriter
    full = render_motion([g], [], 1.5, 540, 960, STYLES["cinema"])
    count = lambda im: sum(1 for px in im.getdata() if px[3] > 200)
    assert 0 < count(half) < count(full)
    assert _animating([g], [], .3, STYLES["cinema"])                         # typing needs frames
    assert sweep_phase(g, 0.1, 4) is None and sweep_phase(g, .6, 4) is not None
    assert _animating([g], [], .6, STYLES["classic"])                        # the sweep too
