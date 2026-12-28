from collections.abc import Mapping, Sequence

import numpy as np
import pytest
from sweeps import PERCENTS, REV_PER_S, TH, background, sweep, tones_of
from synth import RATE, fan_audio

from acousticurve.dsp.badspeeds import (
    BadRange,
    FixedTone,
    bad_steps,
    fixed_tones,
    merge_ranges,
)
from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.tones import Series, constant_frequencies, find_series


def series_of(specs: Sequence[Spectrum]) -> list[Series]:
    return find_series(tones_of(specs), REV_PER_S, TH.follow_min_steps, TH)


def bad_percents(
    bumps: Mapping[float, Mapping[int, float]],
    *,
    second_fan: bool = False,
    constant: Sequence[tuple[float, float]] = (),
    clicks: bool = False,
) -> list[float]:
    specs = sweep(bumps, second_fan=second_fan, constant=constant, clicks=clicks)
    constants = constant_frequencies(specs, [background()], TH)
    bad = bad_steps(specs, REV_PER_S, series_of(specs), constants, TH)
    return [float(p) for p in PERCENTS[bad]]


@pytest.mark.parametrize(
    ("width", "extra_db"), [(1, 15), (2, 15), (4, 15), (8, 15), (6, 10)]
)
def test_hum_is_found(width: int, extra_db: float) -> None:
    hum = [50.0 + 5 * i for i in range(width)]
    assert bad_percents({p: {1: extra_db} for p in hum}) == hum


def test_harmonic_loud_at_one_speed_is_found() -> None:
    assert bad_percents({55: {2: 15}}) == [55]


def test_hum_with_two_fans() -> None:
    assert bad_percents({60: {1: 15}}, second_fan=True) == [60]


def test_no_false_alarm_for_a_plain_fan() -> None:
    assert bad_percents({}) == []


def test_no_false_alarm_for_clicks() -> None:
    assert bad_percents({}, clicks=True) == []


def test_no_false_alarm_for_two_fans() -> None:
    assert bad_percents({}, second_fan=True) == []


def test_no_false_alarm_for_a_constant_tone() -> None:
    assert bad_percents({}, constant=[(440, 2e-3)]) == []


def rattle(*, repeated: bool) -> list[FixedTone]:
    """A sweep in which 700 Hz sounds at 40 and 45 % only."""
    specs = sweep()
    repeats: list[Spectrum | None] = [None] * len(specs)
    for i in (6, 7):
        rpm = float(PERCENTS[i]) * 15
        with_tone = fan_audio(rpm, seed=i, constant=[(700, 2e-3)])
        again = fan_audio(rpm, seed=50 + i, constant=[(700, 2e-3)] if repeated else [])
        specs[i] = compute_spectrum(with_tone, RATE)
        repeats[i] = compute_spectrum(again, RATE)
    constants = constant_frequencies(specs, [background()], TH)
    return fixed_tones(specs, repeats, REV_PER_S, series_of(specs), constants, TH)


def test_rattle_that_repeats_is_confirmed() -> None:
    (tone,) = rattle(repeated=True)
    assert tone.freq_hz == pytest.approx(700, abs=3)
    assert tone.steps == (6, 7) and tone.confirmed


def test_rattle_that_does_not_repeat_is_unconfirmed() -> None:
    (tone,) = rattle(repeated=False)
    assert tone.steps == (6, 7) and not tone.confirmed


def test_ranges_merge_neighbours() -> None:
    bad = np.array([False, True, True, False, True])
    assert merge_ranges([10, 15, 20, 25, 30], [150, 225, 300, None, None], bad) == [
        BadRange(15, 20, 225, 300),
        BadRange(30, 30, None, None),
    ]
