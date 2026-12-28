import numpy as np
import pytest
from sweeps import PERCENTS, REV_PER_S, TH, background, sweep, tones_of
from synth import RATE, fan_audio

from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.tones import (
    Series,
    Tone,
    constant_frequencies,
    find_series,
    find_series_without_rpm,
    find_tones,
)


def series_of(specs: list[Spectrum]) -> list[Series]:
    return find_series(tones_of(specs), REV_PER_S, TH.follow_min_steps, TH)


def orders(series: list[Series]) -> list[float]:
    return sorted(s.order for s in series)


def test_finds_a_plain_tone() -> None:
    t = np.arange(8 * RATE) / RATE
    noise = np.random.default_rng(0).normal(size=len(t)) * 1e-3
    spectrum = compute_spectrum(noise + 1e-3 * np.sin(2 * np.pi * 440 * t), RATE)
    (tone,) = find_tones(spectrum, 8.0)
    assert tone.freq_hz == pytest.approx(440, abs=1.5) and tone.excess_db > 8


def test_blade_tone_is_followed() -> None:
    assert orders(series_of(sweep())) == [pytest.approx(9.0, abs=0.05)]


def test_two_fans_on_one_header_are_both_followed() -> None:
    found = orders(series_of(sweep(second_fan=True)))
    assert found == [pytest.approx(9.0, abs=0.05), pytest.approx(9.405, abs=0.05)]


def test_constant_tone_is_not_a_fan() -> None:
    specs = sweep(constant=[(440, 2e-3)])
    constants = constant_frequencies(specs, [background()], TH)
    assert any(abs(f - 440) < 3 for f in constants)
    assert orders(series_of(specs)) == [pytest.approx(9.0, abs=0.05)]


def test_no_fan_gives_no_series() -> None:
    still = [compute_spectrum(fan_audio(2, seed=i), RATE) for i in range(len(PERCENTS))]
    assert series_of(still) == []


def test_fan_without_speed_signal() -> None:
    # The fan really does (percent + 4) * 15 rpm, which the code is not told.
    speeds, series = find_series_without_rpm(tones_of(sweep(offset=4)), PERCENTS, TH)
    assert series[0].run >= 15
    assert np.all(np.diff(speeds) > 0)


def test_still_fan_without_speed_signal() -> None:
    still = [compute_spectrum(fan_audio(2, seed=i), RATE) for i in range(len(PERCENTS))]
    assert find_series_without_rpm(tones_of(still), PERCENTS, TH)[1] == []


def made_up(percents: list[float], order: float) -> list[list[Tone]]:
    """The one tone of a fan with 1500 rpm at 100 %."""
    return [[Tone(order * p / 4, -60, 20)] for p in percents]


def test_a_tone_is_followed_past_speeds_where_another_fan_hides_it() -> None:
    percents = [float(p) for p in range(20, 101, 10)]
    speeds = np.array(percents) / 4
    tones = made_up(percents, 9)
    hidden = [tones[i][0].freq_hz for i in (2, 5)]
    for i in (2, 5):
        tones[i].clear()
    assert find_series(tones, speeds, 5, TH) == []
    (series,) = find_series(tones, speeds, 5, TH, constants=hidden)
    assert series.order == pytest.approx(9) and series.run == 7


def test_without_a_speed_signal_the_best_offset_counts() -> None:
    """At the faster speeds alone, others follow the tone nearly as well."""
    percents = np.arange(40.0, 101.0, 10.0)
    speeds, _ = find_series_without_rpm(made_up(percents.tolist(), 9), percents, TH)
    assert speeds / percents == pytest.approx(np.full(7, speeds[0] / 40))
