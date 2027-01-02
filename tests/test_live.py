import threading
from itertools import pairwise

import numpy as np
import pytest
from synth import RATE, fan_audio

from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.lasting import LEAST_EXCESS_DB
from acousticurve.dsp.loudness import measure_loudness
from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.tones import Tone, find_tones
from acousticurve.ui import live
from acousticurve.ui.live import (
    LevelMeter,
    LiveFrame,
    LiveSnapshot,
    LiveView,
    Outline,
    axis_range,
    level_fraction,
    make_frame,
    pause_after,
)


def tone(hz: float, seconds: float, amplitude: float = 0.05) -> Floats:
    t = np.arange(int(seconds * RATE)) / RATE
    return amplitude * np.sin(2 * np.pi * hz * t)


def noise(seconds: float, amplitude: float = 1e-3) -> Floats:
    return np.random.default_rng(1).normal(size=int(seconds * RATE)) * amplitude


def snapshot_of(view: LiveView) -> LiveSnapshot:
    snapshot = view.snapshot()
    assert snapshot is not None
    return snapshot


def heard(samples: Floats, clipped: bool = False) -> LiveSnapshot:
    view = LiveView(RATE)
    view.add(samples, clipped)
    return snapshot_of(view)


def listened(samples: Floats, every_s: float = 0.1) -> list[LiveFrame]:
    """One picture after the other, as the listener makes them."""
    view = LiveView(RATE)
    frames: list[LiveFrame] = []
    size = int(every_s * RATE)
    for i in range(1, len(samples) // size + 1):
        view.add(samples[(i - 1) * size : i * size], False)
        if (snapshot := view.snapshot()) is not None:
            earlier = frames[-1] if frames else None
            frames.append(make_frame(snapshot, earlier, i * every_s))
    return frames


def changes(frames: list[LiveFrame]) -> int:
    """How many names came or went."""
    names = [{round(t.freq_hz) for t in frame.tones} for frame in frames]
    return sum(len(a ^ b) for a, b in pairwise(names))


def test_waits_for_two_seconds() -> None:
    view = LiveView(RATE)
    view.add(noise(1.9), False)
    assert view.snapshot() is None
    view.add(noise(0.1), False)
    assert view.snapshot() is not None


def test_marks_a_tone() -> None:
    tones = listened(noise(5) + tone(243, 5))[-1].tones
    assert len(tones) == 1
    assert tones[0].freq_hz == pytest.approx(243, abs=2)


def test_the_noise_does_not_decide_whether_a_tone_has_a_name() -> None:
    """Near the limit, a tone is found in one look and not in the next."""
    samples = noise(20)
    for hz, amplitude in ((218, 4.5e-5), (335, 4.5e-5), (656, 4.8e-5), (1164, 4.8e-5)):
        samples = samples + tone(hz, 20, amplitude)
    frames = listened(samples)
    assert len(frames[-1].tones) >= 2
    assert changes(frames) <= 6, "each comes about once"


def test_a_name_goes_soon_after_its_tone() -> None:
    frames = listened(np.concatenate([noise(6) + tone(243, 6), noise(5)]))
    gone = next(f.at for f in frames if f.at > 6 and not f.tones)
    assert 6 < gone <= 10.5


def test_noise_has_no_tones() -> None:
    rng = np.random.default_rng(5)
    frames = listened(rng.normal(size=60 * RATE) * 1e-3)
    assert all(frame.tones == () for frame in frames)


def test_marks_the_five_strongest_tones_loudest_first() -> None:
    samples = noise(5)
    for i in range(7):
        samples = samples + tone(1000 + 500 * i, 5, 0.001 * 1.6**i)
    frame = listened(samples)[-1]
    assert len(frame.lasting) == 7, "all of them count"
    freqs = [t.freq_hz for t in frame.tones]
    assert freqs == pytest.approx([4000, 3500, 3000, 2500, 2000], abs=2)


def test_keeps_only_the_last_two_seconds() -> None:
    view = LiveView(RATE)
    view.add(noise(1) + tone(243, 1), False)
    for block in np.split(noise(2), 20):
        view.add(block, False)
    assert find_tones(snapshot_of(view).spectrum, LEAST_EXCESS_DB) == []


def test_order_survives_the_wrap_around() -> None:
    whole = fan_audio(1200, seed=3, seconds=5)
    view = LiveView(RATE)
    for start in range(0, len(whole), 777):
        view.add(whole[start : start + 777], False)
    expected = heard(whole[-2 * RATE :]).spectrum.level_db
    assert snapshot_of(view).spectrum.level_db == pytest.approx(expected)


def test_level_follows_what_was_heard_last() -> None:
    view = LiveView(RATE)
    view.add(noise(2), False)
    quiet = snapshot_of(view).level_db
    view.add(noise(0.5, 1e-2), False)
    assert snapshot_of(view).level_db - quiet == pytest.approx(20, abs=1)


def test_peaks_are_held_until_reset() -> None:
    view = LiveView(RATE)
    view.add(tone(1000, 2) + noise(2), False)
    loud = snapshot_of(view)
    view.add(noise(2), False)
    after = snapshot_of(view)
    assert np.max(after.peak_hold_db) == np.max(loud.spectrum.level_db)
    assert np.all(after.peak_hold_db >= after.spectrum.level_db)
    view.reset_peaks()
    again = snapshot_of(view)
    assert again.peak_hold_db.tolist() == again.spectrum.level_db.tolist()


def test_no_signal_is_silence_and_quiet_is_not() -> None:
    silent = heard(np.zeros(2 * RATE))
    assert silent.silent
    assert find_tones(silent.spectrum, LEAST_EXCESS_DB) == []
    assert not heard(noise(2, 1e-6)).silent


def test_clipping_shows_for_a_second() -> None:
    view = LiveView(RATE)
    view.add(noise(2), False)
    view.add(noise(0.1), True)
    assert snapshot_of(view).clipped
    view.add(noise(0.8), False)
    assert snapshot_of(view).clipped
    view.add(noise(0.2), False)
    assert not snapshot_of(view).clipped


def test_correction_is_subtracted() -> None:
    samples = noise(2)
    view = LiveView(RATE, lambda freqs: np.full_like(freqs, 6.0))
    view.add(samples, False)
    assert heard(samples).level_db - snapshot_of(view).level_db == pytest.approx(6)


def test_adding_from_another_thread() -> None:
    view = LiveView(RATE)
    view.add(noise(2), False)

    def add() -> None:
        for _ in range(200):
            view.add(noise(0.01), False)

    thread = threading.Thread(target=add)
    thread.start()
    while thread.is_alive():
        assert np.all(np.isfinite(snapshot_of(view).spectrum.level_db))
    thread.join()


def test_outline_keeps_every_peak_in_few_points() -> None:
    snapshot = heard(noise(2) + tone(5000, 2))
    outline = Outline(snapshot.spectrum.freqs)
    freqs, levels = outline.freqs, outline.tops(snapshot.spectrum.level_db)
    assert len(freqs) == len(levels) <= 500
    assert freqs[0] >= 20
    assert freqs[-1] <= 20000
    assert np.all(np.diff(freqs) > 0)
    assert np.max(levels) == np.max(snapshot.spectrum.level_db)
    # A point is a 500th of the chart wide, which is 1.4% of the frequency.
    assert freqs[np.argmax(levels)] == pytest.approx(5000, rel=0.007)
    assert outline.across == pytest.approx(np.log(freqs / 20) / np.log(1000))


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
def test_the_quick_way_hears_the_same_as_the_sound_test(rate: int) -> None:
    def correction(freqs: Floats) -> Floats:
        return np.log10(freqs + 10)

    t = np.arange(2 * rate) / rate
    random = np.random.default_rng(4).normal(size=2 * rate)
    samples = 0.2 + 1e-3 * random + 0.1 * np.sin(2 * np.pi * 31 * t)
    view = LiveView(rate, correction)
    view.add(samples, False)
    quick, exact = snapshot_of(view), compute_spectrum(samples, rate, correction)
    assert quick.spectrum.freqs == pytest.approx(exact.freqs)
    hears = slice(int(np.searchsorted(exact.freqs, 20)), None)
    assert quick.spectrum.level_db[hears] == pytest.approx(
        exact.level_db[hears], abs=0.01
    )
    size = rate // 10
    loudest = max(
        measure_loudness(samples[-n * size :][:size], rate, correction).level_db
        for n in (3, 2, 1)
    )
    assert quick.level_db == pytest.approx(loudest, abs=0.01)


def test_tones_are_only_looked_for_when_their_names_may_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It takes longer than all the rest together."""
    looked: list[float] = []
    find = live.find_tones

    def look(spectrum: Spectrum, min_excess_db: float) -> list[Tone]:
        looked.append(min_excess_db)
        return find(spectrum, min_excess_db)

    monkeypatch.setattr(live, "find_tones", look)
    frame = None
    for i in range(30):
        frame = make_frame(heard(noise(2)), frame, i / 30)
    assert 3 <= len(looked) <= 4


def test_a_curve_goes_down_from_the_top_of_its_chart() -> None:
    frame = listened(noise(5) + tone(1000, 5))[-1]
    low, high = frame.limits
    assert np.all((frame.now.down >= 0) & (frame.now.down <= 1))
    top = np.max(frame.snapshot.spectrum.level_db)
    assert np.min(frame.now.down) == pytest.approx((high - top) / (high - low))
    peak = frame.now.across[np.argmin(frame.now.down)]
    assert peak == pytest.approx(np.log(1000 / 20) / np.log(1000), abs=0.002)
    (mark,) = frame.marks()
    assert mark.down == np.min(frame.now.down)
    assert mark.text == "Tone at 1,000 Hz"


def test_axis_holds_the_curve_in_round_numbers() -> None:
    freqs: Floats = np.array([20.0, 100.0, 1000.0, 9000.0])
    levels: Floats = np.array([-160.0, -93.0, -81.0, -101.0])
    assert axis_range(freqs, levels) == (-110, -70)


def test_the_axis_does_not_shrink_while_listening() -> None:
    quiet, loud = heard(noise(2)), heard(noise(2, 0.1))
    first = make_frame(loud, None, 0)
    second = make_frame(quiet, first, 1)
    assert second.limits[1] == first.limits[1]
    assert second.limits[0] < first.limits[0]
    assert make_frame(quiet, None, 0).limits[1] < first.limits[1]


def test_the_names_of_tones_do_not_flicker() -> None:
    """The curve moves about 30 times a second. Nobody could read names that do."""
    first = listened(noise(5) + tone(243, 5))[-1]
    other = heard(noise(2) + tone(600, 2))
    for after_s in (0.2, 0.35, 0.7, 1.0):
        later = make_frame(other, first, first.at + after_s)
        assert [t.freq_hz for t in later.tones] == [t.freq_hz for t in first.tones]
        assert later.now != first.now


@pytest.mark.parametrize(
    ("took_s", "pause_s"), [(0.0, 0.03), (0.009, 0.021), (0.025, 0.05), (0.2, 0.4)]
)
def test_a_slow_pc_draws_less_often(took_s: float, pause_s: float) -> None:
    """The spectra never take more than a third of a core."""
    assert pause_after(took_s, watched=True) == pytest.approx(pause_s)


def test_nobody_watches_the_spectrum() -> None:
    """It then only has to feed the level bar, also while a test runs."""
    assert pause_after(0.009, watched=False) == pytest.approx(0.091)
    assert pause_after(0.2, watched=False) == pytest.approx(0.4)


def test_silence_can_be_drawn() -> None:
    low, high = make_frame(heard(np.zeros(2 * RATE)), None, 0).limits
    assert -200 < low < high < 0


def test_a_tap_on_the_desk_shows() -> None:
    view = LiveView(RATE)
    view.add(noise(2), False)
    before = snapshot_of(view).level_db
    view.add(np.concatenate([noise(0.05, 0.1), noise(0.2)]), False)
    assert snapshot_of(view).level_db - before > 15


def test_the_meter_tells_a_tap_from_steady_sound() -> None:
    meter = LevelMeter()
    assert meter.highest_db is None
    for i, level in enumerate((-70, -68, -72, -69)):
        meter.add(level, i / 30)
    assert not meter.tapped
    meter.add(-55, 0.2)
    meter.add(-70, 0.3)
    assert meter.tapped
    assert meter.highest_db == -55


def test_sound_that_rises_slowly_is_no_tap() -> None:
    """However often the level is measured, which depends on the PC."""
    for each_s in (0.1, 0.03):
        meter = LevelMeter()
        for i in range(round(10 / each_s)):
            meter.add(-80 + 2.5 * i * each_s, i * each_s)
        assert not meter.tapped


def test_level_bar_stays_within_its_ends() -> None:
    assert level_fraction(-200) == 0
    assert level_fraction(-50) == pytest.approx(0.5)
    assert level_fraction(3) == 1


def test_says_whether_two_seconds_have_arrived() -> None:
    view = LiveView(RATE)
    view.add(noise(1.9), False)
    assert not view.is_full
    view.add(noise(0.1), False)
    assert view.is_full
