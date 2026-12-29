from collections.abc import Mapping, Sequence

import numpy as np
import pytest
from sweeps import (
    PERCENTS,
    REV_PER_S,
    TH,
    constants_of,
    drawn,
    lines_of,
    sweep,
    tones_of,
)
from synth import RATE, fan_audio

from acousticurve.dsp.badspeeds import (
    BadRange,
    FixedTone,
    bad_steps,
    fixed_tones,
    merge_ranges,
)
from acousticurve.dsp.following import find_lines
from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.tones import constant_frequencies, find_tones, without


def bad_percents(
    bumps: Mapping[float, Mapping[int, float]],
    *,
    second_fan: bool = False,
    constant: Sequence[tuple[float, float]] = (),
    clicks: bool = False,
) -> list[float]:
    specs = sweep(bumps, second_fan=second_fan, constant=constant, clicks=clicks)
    bad = bad_steps(specs, lines_of(specs), constants_of(specs), TH)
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


@pytest.mark.parametrize(
    ("hidden", "hums"), [((85.0, 90.0, 95.0), []), ((85.0, 90.0), [100.0])]
)
def test_a_tone_needs_a_speed_beside_it_to_compare_with(
    hidden: tuple[float, ...], hums: list[float]
) -> None:
    """Three times the blade tone is heard at 100%. Whether it is there at the hidden
    speeds too, nobody can tell: the background has two tones just there."""
    around = (-1.4648, 1.4648)
    room = {27 * p * 15 / 60 + off: 14.0 for p in hidden for off in around}
    specs = [
        drawn(room | {9 * rev: 12.0} | ({27 * rev: 12.0} if p == 100 else {}))
        for p, rev in zip(PERCENTS.tolist(), REV_PER_S.tolist(), strict=True)
    ]
    constants = constant_frequencies([], [drawn(room)], REV_PER_S, TH)
    tones = [without(find_tones(s, TH.tone_excess_db), constants, TH) for s in specs]
    lines = find_lines(tones, PERCENTS, REV_PER_S, constants, TH)
    bad = bad_steps(specs, lines, constants, TH)
    assert [float(p) for p in PERCENTS[bad]] == hums


def test_no_false_alarm_for_a_plain_fan() -> None:
    assert bad_percents({}) == []


def test_no_false_alarm_for_clicks() -> None:
    assert bad_percents({}, clicks=True) == []


def test_no_false_alarm_for_two_fans() -> None:
    assert bad_percents({}, second_fan=True) == []


def test_no_false_alarm_for_a_constant_tone() -> None:
    assert bad_percents({}, constant=[(440, 2e-3)]) == []


def rattle(*, repeated: bool) -> list[FixedTone]:
    """A sweep in which 700 Hz sounds at 40 and 45% only."""
    specs = sweep()
    repeats: list[Spectrum | None] = [None] * len(specs)
    for i in (6, 7):
        rpm = float(PERCENTS[i]) * 15
        with_tone = fan_audio(rpm, seed=i, constant=[(700, 2e-3)])
        again = fan_audio(rpm, seed=50 + i, constant=[(700, 2e-3)] if repeated else [])
        specs[i] = compute_spectrum(with_tone, RATE)
        repeats[i] = compute_spectrum(again, RATE)
    return fixed_tones(specs, repeats, lines_of(specs), constants_of(specs), TH)


def test_rattle_that_repeats_is_confirmed() -> None:
    (tone,) = rattle(repeated=True)
    assert tone.freq_hz == pytest.approx(700, abs=3)
    assert tone.steps == (6, 7) and tone.confirmed


def test_rattle_that_does_not_repeat_is_unconfirmed() -> None:
    (tone,) = rattle(repeated=False)
    assert tone.steps == (6, 7) and not tone.confirmed


def test_blade_tone_that_is_fainter_than_its_multiple_is_no_rattle() -> None:
    """Three times the blade tone is clear at each speed from 65%. The blade tone itself
    is just loud enough for a tone at every second one."""
    specs = [
        drawn({9 * rev: 9.0 if i % 2 else 7.5, 27 * rev: 12.0} if p >= 65 else {})
        for i, (p, rev) in enumerate(
            zip(PERCENTS.tolist(), REV_PER_S.tolist(), strict=True)
        )
    ]
    lines = find_lines(tones_of(specs), PERCENTS, REV_PER_S, constants_of(specs), TH)
    (line,) = lines
    assert line.series(REV_PER_S).order == pytest.approx(9, abs=0.05)
    assert fixed_tones(specs, specs, lines, constants_of(specs), TH) == []
    assert not bad_steps(specs, lines, constants_of(specs), TH).any()


def test_ranges_merge_neighbours() -> None:
    bad = np.array([False, True, True, False, True])
    assert merge_ranges([10, 15, 20, 25, 30], [150, 225, 300, None, None], bad) == [
        BadRange(15, 20, 225, 300),
        BadRange(30, 30, None, None),
    ]
