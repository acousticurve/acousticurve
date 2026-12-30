"""Fans that pulse together, told from the sweeps of the single ones."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest
from test_curves_samples import FLOOR, FRONT, REAR, profile

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.audible import (
    LINE_HZ,
    critical_band_hz,
    is_audible,
    swell_db,
)
from acousticurve.dsp.tones import Series, Tone
from acousticurve.pairs import ListenedPair, Pulses, Pulsing, pulsing

PERCENTS = tuple(float(p) for p in range(20, 101, 5))


def fan(
    identifier: str,
    *,
    top_rpm: float = 1500,
    blades: float = 9,
    level_db: float = -70,
    heard: Sequence[float] = PERCENTS,
    multiples: Mapping[int, float] = {1: 0.0},
    signal: bool = True,
    loud_db: float = -50,
    hidden: bool = True,
    excess_db: float = 25.0,
) -> FanResult:
    """level_db: of its tone at 100%. multiples: {multiple: dB louder than that}.
    heard: where its tones were found."""
    steps: list[StepResult] = []
    for percent in PERCENTS:
        rpm = top_rpm * percent / 100
        faster_db = 50 * math.log10(percent / 100)
        loudest = level_db + faster_db
        tones = [
            Tone(round(k * blades * rpm / 60, 1), loudest + more, excess_db)
            for k, more in multiples.items()
            if percent in heard
        ]
        level = loud_db + faster_db
        shown = rpm if signal else None
        steps.append(StepResult(percent, shown, level, 1, hidden, True, tones, []))
    order = blades if signal else blades * top_rpm / 1500
    series = [Series(order, len(heard))] if heard else []
    return FanResult(identifier, identifier, steps, series, [], [], [], [])


def found(
    *fans: FanResult, listened: Sequence[ListenedPair] = (), **percents: float
) -> list[Pulsing]:
    keys = {"front": FRONT, "rear": REAR, "floor": FLOOR}
    speeds = {keys[name]: percent for name, percent in percents.items()}
    return pulsing(replace(profile(*fans), pairs=[*listened]), speeds)


@pytest.mark.parametrize(("apart_db", "depth_db"), [(15, 3.1), (6, 9.5), (0, 40)])
def test_equal_tones_fade_out_and_others_hardly(
    apart_db: float, depth_db: float
) -> None:
    weaker = 10 ** (-apart_db / 10)
    assert swell_db(1, weaker, 0) == pytest.approx(depth_db, abs=0.1)
    assert swell_db(1, weaker, 1) < 7, "noise fills the gaps"


@pytest.mark.parametrize(
    ("freq_hz", "least_db"), [(186, 14.7), (400, 14.5), (1000, 16.9), (3000, 20.6)]
)
def test_a_tone_has_to_stand_out_of_its_critical_band(
    freq_hz: float, least_db: float
) -> None:
    """Above the noise for one Hz in the app's spectrum."""

    def heard(above_db: float) -> bool:
        tone = LINE_HZ * 10 ** (above_db / 10)
        return is_audible(tone, critical_band_hz(freq_hz), freq_hz)

    assert heard(least_db + 0.3) and not heard(least_db - 0.3)


def test_faint_tones_that_nobody_hears_do_not_pulse() -> None:
    assert found(fan(FRONT, excess_db=17), fan(REAR, excess_db=17), front=80, rear=80)
    faint = fan(FRONT, excess_db=13), fan(REAR, excess_db=13)
    assert not found(*faint, front=80, rear=80)


def test_a_fan_close_to_another_can_be_louder_than_alone() -> None:
    """So a pair of faint ones is listened to, but nothing else counts on it."""
    faint = fan(FRONT, excess_db=13), fan(REAR, excess_db=13)
    (meeting,) = Pulses(profile(*faint)).meetings([FRONT, REAR])
    assert 1 < abs(meeting.freqs_hz[0] - meeting.freqs_hz[1]) < 4
    assert not found(*faint, front=meeting.percents[0], rear=meeting.percents[1])
    lost = fan(FRONT, excess_db=3), fan(REAR, excess_db=3)
    assert not Pulses(profile(*lost)).meetings([FRONT, REAR])


@pytest.mark.parametrize("signal", [True, False])
def test_two_tones_a_few_hz_apart_pulse(*, signal: bool) -> None:
    """At 80%, nine blades at 1200 and 1248 rpm."""
    fans = fan(FRONT, signal=signal), fan(REAR, top_rpm=1560, signal=signal)
    (pair,) = found(*fans, front=80, rear=80)
    assert pair.fans == (FRONT, REAR) and pair.percents == (80, 80)
    assert pair.rate_hz == pytest.approx(7.2, abs=0.3)
    assert pair.freq_hz == pytest.approx(180, abs=8)
    assert pair.depth_db > 10 and not pair.heard
    assert not found(*fans, front=100, rear=70)


def test_equal_speeds_pulse_slowly_but_do() -> None:
    (pair,) = found(fan(FRONT), fan(REAR), front=60, rear=60)
    assert pair.rate_hz < 0.2


def test_a_fan_with_other_blades_pulses_at_another_speed() -> None:
    fans = fan(FRONT, blades=9), fan(REAR, blades=7)
    assert not found(*fans, front=70, rear=70)
    (pair,) = found(*fans, front=70, rear=90)
    assert pair.rate_hz == pytest.approx(0, abs=0.5)


def test_the_multiples_of_a_tone_pulse_as_well() -> None:
    """Often they are all that is heard of a tone."""
    fans = (
        fan(FRONT, multiples={2: 0.0}),
        fan(REAR, top_rpm=1530, multiples={2: 0.0}),
    )
    (pair,) = found(*fans, front=80, rear=80)
    assert pair.freq_hz == pytest.approx(365, abs=6)
    assert pair.rate_hz == pytest.approx(7.2, abs=0.4)


def test_a_far_weaker_tone_changes_nothing() -> None:
    loud = fan(FRONT, excess_db=30)
    assert found(loud, fan(REAR, level_db=-84), front=80, rear=80)
    assert not found(loud, fan(REAR, level_db=-88), front=80, rear=80)


def test_a_tone_that_was_not_heard_near_this_speed_does_not_count() -> None:
    fans = fan(FRONT, heard=PERCENTS[9:]), fan(REAR)
    assert found(*fans, front=80, rear=80)
    assert not found(*fans, front=57, rear=57)


def test_a_tone_that_was_missed_at_one_speed_counts_there() -> None:
    gap = fan(FRONT, heard=(*PERCENTS[:11], *PERCENTS[12:]))
    assert found(gap, fan(REAR), front=75, rear=75)
    slower = fan(FRONT, heard=PERCENTS[:11])
    assert not found(slower, fan(REAR), front=75, rear=75)


def test_a_loud_third_fan_hides_the_pulsing() -> None:
    fans = fan(FRONT), fan(REAR)
    loud = fan(FLOOR, heard=(), loud_db=-30, hidden=False)
    assert found(*fans, loud, front=80, rear=80)
    assert found(*fans, loud, front=80, rear=80, floor=20)
    assert not found(*fans, loud, front=80, rear=80, floor=100)


def test_a_fan_that_stands_still_does_not_pulse() -> None:
    still = replace(fan(REAR), silent=[20.0, 25.0, 30.0])
    assert not found(fan(FRONT), still, front=30, rear=30)
    assert not found(fan(FRONT), fan(REAR), front=0, rear=0)
    assert not found(fan(FRONT), front=80, rear=80), "nobody tested it"


def test_a_pair_that_nobody_heard_pulse_does_not() -> None:
    fans = fan(FRONT), fan(REAR)
    silent = ListenedPair((REAR, FRONT), (90.0, 90.0), 200.0, None, None)
    assert not found(*fans, listened=[silent], front=60, rear=60)
    loud = replace(silent, rate_hz=2.0, depth_db=12.0)
    (pair,) = found(*fans, listened=[loud], front=90, rear=90)
    assert pair.heard
    (pair,) = found(*fans, listened=[loud], front=60, rear=60)
    assert not pair.heard, "only predicted there"


def test_a_heard_pair_is_audible_near_the_speeds_of_the_recording_only() -> None:
    """Its tones are too faint in the sweeps for a prediction."""
    faint = fan(FRONT, excess_db=13), fan(REAR, excess_db=13)
    pair = ListenedPair((REAR, FRONT), (70.0, 72.0), 160.0, 2.4, 6.0)

    def heard(front: float, rear: float) -> list[Pulsing]:
        return found(*faint, listened=[pair], front=front, rear=rear)

    (there,) = heard(72, 70)
    assert there.heard and there.depth_db == pytest.approx(6)
    assert heard(80, 80) and heard(62, 62)
    assert not heard(83, 80), "one of them is 11 percent away"
    assert not heard(90, 90) and not heard(50, 50)
    assert not heard(80, 62), "their tones are far apart"


def test_elsewhere_a_heard_pair_counts_like_any_other() -> None:
    fans = fan(FRONT), fan(REAR)
    pair = ListenedPair((FRONT, REAR), (70.0, 72.0), 160.0, 2.4, 6.0)
    assert found(*fans, listened=[pair], front=90, rear=90) == found(
        *fans, front=90, rear=90
    )


def test_a_loud_third_fan_hides_a_heard_pair_too() -> None:
    faint = fan(FRONT, excess_db=13), fan(REAR, excess_db=13)
    loud = fan(FLOOR, heard=(), loud_db=-30, hidden=False)
    pair = ListenedPair((FRONT, REAR), (70.0, 72.0), 160.0, 2.4, 6.0)
    assert found(*faint, loud, listened=[pair], front=70, rear=72, floor=20)
    assert not found(*faint, loud, listened=[pair], front=70, rear=72, floor=100)


def test_the_deepest_comes_first() -> None:
    fans = fan(FRONT), fan(REAR, level_db=-79), fan(FLOOR)
    pairs = found(*fans, front=80, rear=80, floor=80)
    assert set(pairs[0].fans) == {FRONT, FLOOR}
    depths = [p.depth_db for p in pairs]
    assert depths == sorted(depths, reverse=True)


def test_many_speeds_are_looked_at_with_one_reading_of_the_result() -> None:
    sound = profile(fan(FRONT), fan(REAR))
    pulses = Pulses(sound)
    for percent in (50, 70, 90):
        speeds = {FRONT: float(percent), REAR: float(percent)}
        assert pulses.at(speeds) == pulsing(sound, speeds)
