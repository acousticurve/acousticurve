"""Fans that pulse together, told from the sweeps of the single ones."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import combinations, pairwise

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
from acousticurve.profile.store import Profile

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


type _Sweep = Sequence[tuple[float, float, float, Sequence[tuple[float, float, float]]]]

# Two fans of nine blades on one CPU cooler, as a real sound test heard them, while the
# other fans of the PC ran on: percent, rpm, level, and Hz, level and excess of each
# tone.
# Together they pulse clearly.
COOLER_FRONT: _Sweep = (
    (60, 891, -79.1, [(39.6, -113.2, 12.7)]),
    (65, 958, -78.9, [(256.3, -99.3, 10.2), (433.6, -102.9, 9.2)]),
    (70, 1034, -77.9, [(67.4, -108.4, 9.5), (279.8, -98.9, 9.7), (468.8, -100.4, 9.5)]),
    (75, 1111, -77.8, []),
    (80, 1182, -77.2, [(178.7, -102.6, 8.0)]),
    (85, 1256, -78.6, [(253.4, -93.7, 14.5), (949.2, -101.6, 8.8)]),
    (90, 1326, -77.0, [(200.7, -97.0, 10.7), (603.5, -97.7, 10.0)]),
    (95, 1403, -75.6, [(212.4, -90.4, 16.9), (424.8, -97.5, 8.8)]),
    (100, 1467, -74.0, [(668.0, -95.6, 12.3)]),
)
COOLER_MIDDLE: _Sweep = (
    (60, 917, -79.3, [(139.2, -103.0, 12.4), (247.6, -102.1, 8.4)]),
    (65, 999, -78.5, [(150.9, -101.5, 12.8)]),
    (70, 1077, -78.0, [(162.6, -97.4, 15.4), (487.8, -99.1, 10.9)]),
    (75, 1150, -77.4, []),
    (80, 1230, -78.8, [(186.0, -99.7, 10.4), (247.6, -94.6, 13.9)]),
    (85, 1301, -76.9, [(196.3, -92.8, 15.5), (392.6, -99.2, 10.2)]),
    (90, 1376, -76.0, [(208.0, -92.9, 15.1), (417.5, -97.0, 11.4)]),
    (95, 1456, -74.6, [(219.7, -95.7, 12.2), (439.5, -97.2, 9.6)]),
    (100, 1527, -72.9, [(231.4, -94.7, 12.7), (694.3, -92.0, 13.3)]),
)


def cooler_fan(identifier: str, sweep: _Sweep, order: float | None) -> FanResult:
    """order: None if no tone was followed."""
    steps = [
        StepResult(p, rpm, db, 1, p <= 80, True, [Tone(*tone) for tone in tones], [])
        for p, rpm, db, tones in sweep
    ]
    series: list[Series] = [] if order is None else [Series(order, 8)]
    return FanResult(identifier, identifier, steps, series, [], [], [], [])


def cooler() -> Profile:
    return profile(
        cooler_fan(FRONT, COOLER_FRONT, None),
        cooler_fan(REAR, COOLER_MIDDLE, 9.066),
    )


def test_a_fan_whose_tone_was_heard_at_a_few_speeds_is_listened_to() -> None:
    (meeting,) = Pulses(cooler()).meetings([FRONT, REAR])
    first, second = meeting.freqs_hz
    assert 1 < abs(first - second) < 4
    percent, rpm = meeting.percents[0], meeting.rpms[0]
    assert 75 <= percent < 100 and rpm is not None
    assert first == pytest.approx(9.07 * rpm / 60, rel=0.01), "its blades, not another"
    assert not pulsing(cooler(), {FRONT: 80.0, REAR: 78.0}), "too faint to predict"


def test_once_heard_such_a_pair_is_reported_there() -> None:
    pair = ListenedPair((FRONT, REAR), (90.0, 86.0), 200.0, 2.4, 6.0)
    listened = replace(cooler(), pairs=[pair])
    (there,) = pulsing(listened, {FRONT: 90.0, REAR: 86.0})
    assert there.heard and there.rate_hz < 5


def test_silence_only_tells_about_the_speeds_and_the_tone_listened_to() -> None:
    fans = fan(FRONT), fan(REAR)
    silent = ListenedPair((FRONT, REAR), (90.0, 87.0), 200.0, None, None)
    listened = replace(profile(*fans), pairs=[silent])
    alone = profile(*fans)
    assert pulsing(alone, {FRONT: 90.0, REAR: 87.0})
    assert not pulsing(listened, {FRONT: 90.0, REAR: 87.0})
    far = {FRONT: 60.0, REAR: 58.0}
    assert pulsing(alone, far) and pulsing(listened, far) == pulsing(alone, far)
    other = replace(alone, pairs=[replace(silent, freq_hz=600.0)])
    assert pulsing(other, {FRONT: 90.0, REAR: 87.0})


def test_nobody_listens_at_a_slower_speed_than_was_measured() -> None:
    """The fan may stand still there."""
    slow, fast = fan(FRONT, top_rpm=560), fan(REAR, top_rpm=1500)
    for meeting in Pulses(profile(slow, fast)).meetings([FRONT, REAR]):
        assert min(meeting.percents) >= PERCENTS[0]


def test_a_step_at_no_speed_does_no_harm() -> None:
    still = replace(fan(FRONT).steps[0], percent=0.0, rpm=None)
    steps = [still, *(replace(s, rpm=None) for s in fan(FRONT).steps)]
    odd = replace(fan(FRONT), steps=steps)
    Pulses(profile(odd, fan(REAR))).meetings([FRONT, REAR])
    Pulses(profile(replace(odd, series=[]), fan(REAR))).meetings([FRONT, REAR])


def test_faint_pairs_come_last_but_are_not_left_out() -> None:
    fans = fan(FRONT), fan(REAR), fan(FLOOR, excess_db=4)
    meetings = Pulses(profile(*fans)).meetings([FLOOR, FRONT, REAR])
    assert len(meetings) == 3 and set(meetings[0].fans) == {FRONT, REAR}


def test_fans_whose_tones_never_meet_are_not_listened_to() -> None:
    slow = fan(REAR, top_rpm=300, blades=5)
    assert not Pulses(profile(fan(FRONT, heard=PERCENTS[4:]), slow)).meetings(
        [FRONT, REAR]
    )


def test_a_slower_place_to_listen_is_taken_if_it_is_about_as_good() -> None:
    (meeting,) = Pulses(profile(fan(FRONT), fan(REAR))).meetings([FRONT, REAR])
    assert max(meeting.percents) < 100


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
    assert not found(*fans, listened=[silent], front=88, rear=88)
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


def test_a_faint_swell_counts_nowhere() -> None:
    """Neither for the curves nor for Results, although a microphone found it."""
    fans = fan(FRONT), fan(REAR)
    clear = ListenedPair((FRONT, REAR), (90.0, 88.0), 200.0, 2.5, 3.5)
    faint = replace(clear, depth_db=2.5)
    at = {FRONT: 90.0, REAR: 88.0}
    assert clear.pulses and not clear.is_faint
    assert pulsing(replace(profile(*fans), pairs=[clear]), at)
    assert faint.is_faint and not faint.pulses
    assert not pulsing(replace(profile(*fans), pairs=[faint]), at)
    silent = replace(faint, rate_hz=None, depth_db=None)
    assert not silent.is_faint and not silent.pulses


def test_a_fan_keeps_its_speed_from_one_pair_to_the_next() -> None:
    fans = [fan(f"/chip/control/{i}", top_rpm=1500 + 10 * i) for i in range(4)]
    names = [f.identifier or "" for f in fans]
    meetings = Pulses(profile(*fans)).meetings(names)
    assert {frozenset(m.fans) for m in meetings} == {
        frozenset(pair) for pair in combinations(names, 2)
    }
    kept = [
        bool(
            set(zip(a.fans, a.percents, strict=True))
            & set(zip(b.fans, b.percents, strict=True))
        )
        for a, b in pairwise(meetings)
    ]
    assert sum(kept) >= 4


def test_pairs_without_an_answer_come_last_the_latest_at_the_end() -> None:
    fans = [fan(f"/chip/control/{i}", top_rpm=1500 + 10 * i) for i in range(4)]
    names = [f.identifier or "" for f in fans]
    first, second, *_ = Pulses(profile(*fans)).meetings(names)
    tried = replace(profile(*fans), undecided_pairs=[second.fans, first.fans])
    order = [meeting.fans for meeting in Pulses(tried).meetings(names)]
    assert len(order) == 6 and order[-2:] == [second.fans, first.fans]
