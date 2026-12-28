import numpy as np
import pytest
from sweeps import PERCENTS, REV_PER_S, TH, constants_of, lines_of, sweep, tones_of
from synth import RATE, fan_audio

from acousticurve.dsp.following import find_lines
from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.tones import Tone, constant_frequencies, find_tones


def orders(specs: list[Spectrum]) -> list[float]:
    return sorted(line.series(REV_PER_S).order for line in lines_of(specs))


def test_finds_a_plain_tone() -> None:
    t = np.arange(8 * RATE) / RATE
    noise = np.random.default_rng(0).normal(size=len(t)) * 1e-3
    spectrum = compute_spectrum(noise + 1e-3 * np.sin(2 * np.pi * 440 * t), RATE)
    (tone,) = find_tones(spectrum, 8.0)
    assert tone.freq_hz == pytest.approx(440, abs=1.5) and tone.excess_db > 8


def test_blade_tone_is_followed() -> None:
    assert orders(sweep()) == [pytest.approx(9.0, abs=0.05)]


def test_two_fans_on_one_header_are_both_followed() -> None:
    found = orders(sweep(second_fan=True))
    assert found == [pytest.approx(9.0, abs=0.05), pytest.approx(9.405, abs=0.05)]


def test_constant_tone_is_not_a_fan() -> None:
    specs = sweep(constant=[(440, 2e-3)])
    assert any(abs(f - 440) < 3 for f in constants_of(specs))
    assert orders(specs) == [pytest.approx(9.0, abs=0.05)]


def test_two_constant_tones_side_by_side_are_both_known() -> None:
    """Which of them is the louder one can change from one recording to the next."""
    t = np.arange(8 * RATE) / RATE
    noise = np.random.default_rng(0).normal(size=len(t)) * 1e-3
    sound = noise + 3e-4 * np.sin(2 * np.pi * 73.2 * t)
    sound += 4e-4 * np.sin(2 * np.pi * 77.6 * t)
    room = compute_spectrum(sound, RATE)
    assert len(find_tones(room, TH.background_tone_excess_db, high_hz=100)) == 1
    known = constant_frequencies([], [room], np.array([]), TH)
    for freq in (73.2, 77.6):
        assert any(abs(f - freq) < 1.5 for f in known)


def test_no_fan_gives_no_series() -> None:
    still = [compute_spectrum(fan_audio(2, seed=i), RATE) for i in range(len(PERCENTS))]
    assert lines_of(still) == []


def test_fan_without_speed_signal() -> None:
    # The fan really does (percent + 4) * 15 rpm, which the code is not told.
    (line,) = find_lines(tones_of(sweep(offset=4)), PERCENTS, None, [], TH)
    assert line.series(REV_PER_S).run >= 15
    assert np.all(np.diff(line.freqs[line.heard]) > 0)


def test_still_fan_without_speed_signal() -> None:
    still = [compute_spectrum(fan_audio(2, seed=i), RATE) for i in range(len(PERCENTS))]
    assert find_lines(tones_of(still), PERCENTS, None, [], TH) == []


def made_up(percents: list[float], order: float) -> list[list[Tone]]:
    """The one tone of a fan with 1500 rpm at 100 %."""
    return [[Tone(order * p / 4, -60, 20)] for p in percents]


def test_a_tone_is_followed_past_speeds_where_another_fan_hides_it() -> None:
    percents = np.arange(20.0, 101.0, 10.0)
    tones = made_up(percents.tolist(), 9)
    hidden = [tones[i][0].freq_hz for i in (2, 4)]
    for i in (2, 4):
        tones[i].clear()
    for speeds in (percents / 4, None):
        (line,) = find_lines(tones, percents, speeds, hidden, TH)
        series = line.series(percents / 4)
        assert series.order == pytest.approx(9) and series.run == 7
        assert line.freqs == pytest.approx(9 * percents / 4)


def test_random_tones_are_no_fan() -> None:
    percents = np.arange(20.0, 101.0, 5.0)
    rng = np.random.default_rng(0)
    for _ in range(20):
        tones = [[Tone(f, -60, 9) for f in rng.uniform(40, 1000, 3)] for _ in percents]
        assert find_lines(tones, percents, None, [], TH) == []
