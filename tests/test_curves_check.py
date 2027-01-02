"""The calculated speeds are tried together before anything is saved.

Fans only get faster from round to round. Searching again with a check as one more
measurement went ever slower instead, up to 52 °C over a limit.
"""

import math
from collections.abc import Mapping
from dataclasses import replace
from itertools import pairwise
from typing import override

import numpy as np
import pytest
from test_curves_samples import (
    CPU,
    FAN_NAMES,
    FLOOR,
    FRONT,
    GPU,
    RAM,
    REAR,
    cooling,
    profile,
    sound,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import MOST_ROUNDS, CurveCheck
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    LeftOutStep,
    Load,
)
from acousticurve.profile.store import Profile

ALL: tuple[Load, ...] = ("cpu", "gpu", "ram")
FANS = (FRONT, REAR, FLOOR)
FULL = dict.fromkeys(FANS, 100.0)


class Pc:
    """Fans that share an airflow: what they do multiplies, and does not add up."""

    def __init__(self, seed: int) -> None:
        self.rng = np.random.default_rng(seed)
        hot = zip((CPU, GPU, RAM), ((58, 72), (54, 66), (42, 50)), strict=True)
        self.base = {s: self.rng.uniform(*between) for s, between in hot}
        self.share = {
            s: self.rng.uniform(0, 1, 3) ** 2 * self.rng.uniform(0.15, 0.5)
            for s in self.base
        }
        self.limits = {CPU: 85.0, GPU: 80.0, RAM: 65.0}
        self.hums = {fan: 5.0 * self.rng.integers(6, 15) for fan in FANS}

    def heat(self, percents: Mapping[str, float]) -> dict[str, float]:
        found: dict[str, float] = {}
        for sensor, base in self.base.items():
            times = 1.0
            for share, fan in zip(self.share[sensor], FANS, strict=True):
                times *= 1 + share * (100 / percents[fan] - 1) / 3
            found[sensor] = 24 + (base - 24) * times
        return found

    def step(self, percents: Mapping[str, float]) -> CoolingStep:
        heat = {s: t + self.rng.normal(0, 0.25) for s, t in self.heat(percents).items()}
        return CoolingStep(ALL, percents, heat, settled=True)

    def quick_test(self) -> CoolingResult:
        settings = [FULL, *({**FULL, fan: 40.0} for fan in FANS), FULL]
        return cooling([self.step(s) for s in settings], self.limits)

    def sounds(self) -> Profile:
        hums = self.hums.items()
        return profile(*(sound(fan, bad=[(at, at + 5)]) for fan, at in hums))


def test_no_part_gets_over_its_limit_whatever_the_fans_do_together() -> None:
    rounds: list[int] = []
    calculated_too_warm = 0
    for seed in range(150):
        pc = Pc(seed)
        check = CurveCheck(pc.sounds(), pc.quick_test())
        first = pc.heat(check.speeds)
        most = pc.limits
        calculated_too_warm += any(first[s] > most[s] + 1 for s in first)
        while not check.over:
            before = dict(check.speeds)
            check.measured(pc.step(before).temperatures, before)
            assert all(check.speeds[fan] >= before[fan] for fan in FANS)
        assert check.confirmed
        heat = pc.heat(check.speeds)
        # Half a degree is allowed, and the readings have some noise.
        assert all(heat[s] < pc.limits[s] + 1.2 for s in heat), seed
        rounds.append(check.rounds)
    assert calculated_too_warm >= 5, "the check has something to find"
    assert max(rounds) <= MOST_ROUNDS
    assert float(np.mean(rounds)) < 2


def test_a_part_may_sit_at_its_limit() -> None:
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    speeds = dict(check.speeds)
    check.measured(pc.limits, speeds)
    assert check.confirmed and check.over and check.speeds == speeds
    assert check.rounds == 1


def test_a_part_that_would_run_its_fans_faster_than_tried_confirms_nothing() -> None:
    """Above its limit, its curve is faster than the speeds of the round. Half a degree
    is allowed, as no measurement is any more exact."""
    pc = Pc(1)
    for sensor, limit in pc.limits.items():
        check = CurveCheck(pc.sounds(), pc.quick_test())
        cool = dict.fromkeys(pc.limits, 50.0)
        check.measured({**cool, sensor: limit + 0.6}, check.speeds)
        assert not check.confirmed
        check = CurveCheck(pc.sounds(), pc.quick_test())
        check.measured({**cool, sensor: limit + 0.4}, check.speeds)
        assert check.confirmed


def test_speeds_that_only_a_cooler_room_makes_enough_are_not_confirmed() -> None:
    """The room was 4 °C warmer when the test began, and can be that warm again."""
    pc = Pc(1)
    tested = pc.quick_test()
    cooler = [
        replace(s, temperatures={k: t - 4 for k, t in s.temperatures.items()})
        if number
        else s
        for number, s in enumerate(tested.steps)
    ]
    now = {s: limit - 1 for s, limit in pc.limits.items()}
    check = CurveCheck(pc.sounds(), tested)
    check.measured(now, check.speeds)
    assert check.confirmed
    check = CurveCheck(pc.sounds(), replace(tested, steps=cooler))
    check.measured(now, check.speeds)
    assert not check.confirmed


def close_at_full_speed(pc: Pc, degrees: float) -> CoolingResult:
    """The processor is so much under its limit with every fan at full speed."""
    tested = pc.quick_test()
    hottest = min(step.temperatures[CPU] for step in tested.steps)
    return replace(tested, limits={**pc.limits, CPU: hottest + degrees})


@pytest.mark.parametrize("room_c", [0.5, -0.3])
def test_a_limit_that_only_full_speed_keeps_still_gives_speeds(room_c: float) -> None:
    pc = Pc(1)
    tested = close_at_full_speed(pc, room_c)
    check = CurveCheck(pc.sounds(), tested)
    assert max(check.speeds.values()) > 90
    check.measured(tested.limits, check.speeds)
    assert check.confirmed


def test_full_speed_is_confirmed_if_it_keeps_the_limits() -> None:
    """Nothing is faster, so nothing else could be tried."""
    pc = Pc(1)
    hot = {s: limit - 0.2 for s, limit in pc.limits.items()}
    check = CurveCheck(pc.sounds(), pc.quick_test())
    check.measured(hot, FULL)
    assert check.confirmed and check.speeds == FULL
    check = CurveCheck(pc.sounds(), pc.quick_test())
    check.measured({**hot, GPU: pc.limits[GPU] + 0.6}, FULL)
    assert not check.confirmed and check.over


def test_the_speeds_that_the_fans_really_ran_at_are_confirmed() -> None:
    """FanControl's overheat protection can hold them above the speeds that were asked
    for. Those would be too slow."""
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    ran = {fan: max(percent, 70.0) for fan, percent in check.speeds.items()}
    check.measured(dict.fromkeys(pc.limits, 50.0), ran)
    assert check.confirmed
    for fan, percent in check.speeds.items():
        assert percent >= 70
        assert not pc.hums[fan] <= percent <= pc.hums[fan] + 5


def test_speeds_are_confirmed_as_fast_as_the_protection_will_hold_them() -> None:
    """The part still warmed, so the protection had not made the fans faster yet."""
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    cool = dict.fromkeys(pc.limits, 50.0)
    check.measured({**cool, CPU: pc.limits[CPU] + 0.4}, check.speeds, 70.0)
    assert check.confirmed and min(check.speeds.values()) >= 70


@pytest.mark.parametrize("held", [60.0, 100.0])
def test_after_a_round_that_was_not_enough_only_what_the_fans_ran_at_counts(
    held: float,
) -> None:
    """As on a real PC: RAM at its limit was expected to get 2 °C above it. The
    protection never ran, but the next round had every fan at what it would do then."""
    for seed in range(20):
        pc = Pc(seed)
        tested = pc.quick_test()
        one, other = (CurveCheck(pc.sounds(), tested) for _ in range(2))
        hot = {**pc.heat(one.speeds), RAM: pc.limits[RAM] + 2}
        one.measured(hot, one.speeds)
        other.measured(hot, other.speeds, held)
        assert not other.confirmed and other.speeds == one.speeds


def test_too_hot_at_faster_speeds_than_asked_is_followed_by_even_faster_ones() -> None:
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    ran = {fan: max(percent, 70.0) for fan, percent in check.speeds.items()}
    check.measured({s: limit + 2 for s, limit in pc.limits.items()}, ran)
    assert not check.confirmed
    assert all(percent >= 70 for percent in check.speeds.values())
    assert check.speeds != ran


def test_a_part_that_came_too_close_to_its_limit_makes_the_fans_faster() -> None:
    """Such a round ends before the temperatures settle: nothing else is known."""
    pc = Pc(2)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    before = dict(check.speeds)
    check.too_hot(CPU)
    assert not check.confirmed and not check.over
    assert check.speeds != before
    assert all(check.speeds[fan] >= before[fan] for fan in FANS)


def test_a_part_that_the_model_does_not_know_does_not_mean_full_speed_at_once() -> None:
    """As on a real PC: RAM without a load of its own got too hot in the first round,
    and the next one ran every fan at 100%."""
    pc = Pc(2)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    seen = [dict(check.speeds)]
    while not check.over:
        check.too_hot("/memory/dimm/7/temperature/0")
        seen.append(dict(check.speeds))
    assert len(seen) == MOST_ROUNDS + 1 and seen[-1] == FULL
    for before, after in pairwise(seen[:-1]):
        assert sum(after.values()) > sum(before.values())
        assert all(after[fan] >= before[fan] for fan in FANS)
    assert seen[1] != FULL and seen[2] != FULL
    for speeds in seen:
        for fan, percent in speeds.items():
            assert not pc.hums[fan] <= percent <= pc.hums[fan] + 5


class CoolTogether(Pc):
    """As on a real PC: all fans at 80% kept the RAM cool enough, twice. The calculated
    speeds, with some fans faster and some slower than that, did not."""

    def __init__(self) -> None:
        super().__init__(1)
        self.limits[RAM] = 60.0
        self.warmer = 0.0

    @override
    def heat(self, percents: Mapping[str, float]) -> dict[str, float]:
        slow = {fan: 100 / percents[fan] - 1 for fan in FANS}
        ram = 56 + 2.4 * sum(slow.values()) + 14 * max(0.0, max(slow.values()) - 0.3)
        return {CPU: 60.0, GPU: 60.0, RAM: ram + self.warmer}

    def shared_test(self) -> CoolingResult:
        settings = [FULL, dict.fromkeys(FANS, 80.0)]
        settings += [{**FULL, fan: 40.0} for fan in FANS]
        steps = [CoolingStep(ALL, s, self.heat(s), settled=True) for s in settings]
        # Slowing one fan shows less than slowing several.
        steps[2:] = [
            replace(s, temperatures={**s.temperatures, RAM: 58.6}) for s in steps[2:]
        ]
        return cooling(steps, self.limits)


def test_after_a_part_got_too_hot_come_the_speeds_of_the_test() -> None:
    """Not full speed for all: that is 5 dB louder, and nobody needs it."""
    pc = CoolTogether()
    check = CurveCheck(pc.sounds(), pc.shared_test())
    first = dict(check.speeds)
    assert min(first.values()) < 80
    check.too_hot(RAM)
    second = dict(check.speeds)
    assert second == {fan: max(first[fan], 80.0) for fan in FANS}
    check.measured(pc.heat(second), second)
    assert check.confirmed and check.rounds == 2


def test_the_speeds_of_the_test_are_confirmed_like_any_other() -> None:
    """The room can be warmer by now. Then there is something between them and 100%."""
    pc = CoolTogether()
    check = CurveCheck(pc.sounds(), pc.shared_test())
    check.too_hot(RAM)
    second = dict(check.speeds)
    check.too_hot(RAM)
    third = dict(check.speeds)
    assert not check.over and third != FULL
    assert all(second[fan] < third[fan] < 100 for fan in FANS)
    check.too_hot(RAM)
    assert not check.over and check.speeds == FULL
    check.measured({CPU: 60.0, GPU: 60.0, RAM: 60.0}, FULL)
    assert check.confirmed and check.rounds == MOST_ROUNDS


def test_a_target_that_is_out_of_reach_does_not_mean_full_speed_at_once() -> None:
    """The round was measured to its end, but a little too warm."""
    pc = CoolTogether()
    check = CurveCheck(pc.sounds(), pc.shared_test())
    warm = {CPU: 60.0, GPU: 60.0, RAM: pc.limits[RAM] + 1.2}
    seen = [dict(check.speeds)]
    while not check.over:
        check.measured(warm, check.speeds)
        seen.append(dict(check.speeds))
    assert [speeds == FULL for speeds in seen] == [False, False, False, True, True]


@pytest.mark.parametrize(
    ("warmest", "tried"), [(60.0, True), (60.7, True), (62, False)]
)
def test_speeds_that_were_too_warm_in_the_test_are_not_tried(
    warmest: float, tried: bool
) -> None:
    """Up to 60.5 °C confirms them, and faster fans make up for a little. The
    model was just wrong, so it is not trusted with more."""
    pc = CoolTogether()
    full, shared, *others = pc.shared_test().steps
    shared = replace(shared, temperatures={**shared.temperatures, RAM: warmest})
    tested = cooling([full, shared, *others], pc.limits)
    check = CurveCheck(pc.sounds(), tested)
    first = dict(check.speeds)
    check.too_hot(RAM)
    assert check.speeds != FULL
    as_tested = {fan: max(first[fan], 80.0) for fan in FANS}
    assert (check.speeds == as_tested) == tried
    if not tried:
        halves = {fan: (first[fan] + 100) / 2 for fan in FANS}
        assert all(check.speeds[fan] >= halves[fan] for fan in FANS)


def test_the_parts_that_were_too_warm_are_named_and_not_the_closest_to_its_limit() -> (
    None
):
    """The GPU is at its limit, and may be."""
    pc = CoolTogether()
    pc.limits = {**pc.limits, GPU: 60.0}
    check = CurveCheck(pc.sounds(), pc.shared_test())
    assert check.too_warm == ()
    warm = {CPU: pc.limits[CPU] + 2, GPU: 60.0, RAM: pc.limits[RAM] + 3}
    check.measured(warm, check.speeds)
    assert check.too_warm == (RAM, CPU), "the one that is furthest off comes first"
    check.too_hot(CPU)
    assert check.too_warm == (CPU,)
    while not check.over:
        cool = {CPU: 60.0, GPU: 60.0, RAM: 56.0}
        check.measured(cool, check.speeds)
    assert check.confirmed and check.too_warm == (CPU,)


def test_full_speed_from_the_start_is_for_the_parts_that_any_slower_fan_warms() -> None:
    steps = [CoolingStep(ALL, FULL, {CPU: 60.0, GPU: 60.0, RAM: 63.5}, settled=True)]
    for fan in FANS:
        warmer = {CPU: 63.0, GPU: 60.2, RAM: 95.0}
        steps.append(CoolingStep(ALL, {**FULL, fan: 40.0}, warmer, settled=True))
    pc = CoolTogether()
    limits = {CPU: 85.0, GPU: 60.0, RAM: 63.3}
    check = CurveCheck(pc.sounds(), cooling(steps, limits))
    assert check.speeds == FULL and check.too_warm == (RAM,)


def test_what_left_every_slower_step_out_is_named() -> None:
    """Under this load, nothing slower than full speed was measured."""
    pc = Pc(4)
    cpu: tuple[Load, ...] = ("cpu",)
    steps = [pc.step(FULL), replace(pc.step(FULL), loads=cpu)]
    steps += [replace(pc.step({**FULL, fan: 40.0}), loads=cpu) for fan in FANS]
    test = cooling(steps, pc.limits)
    left = [LeftOutStep(ALL, fan, 40, "too-warm", GPU) for fan in FANS]
    test = replace(test, plan=replace(test.plan, loads=(ALL, cpu)), left_out=left)
    check = CurveCheck(pc.sounds(), test)
    assert check.speeds == FULL and GPU in check.too_warm


def test_what_made_the_overheat_protection_run_all_fans_at_full_speed_is_named() -> (
    None
):
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    assert check.speeds != FULL
    check.measured({CPU: pc.limits[CPU] + 0.4, GPU: 60.0, RAM: 50.0}, FULL)
    assert check.confirmed and check.speeds == FULL
    assert check.too_warm == (CPU,)


def test_after_the_last_round_all_fans_run_at_full_speed_unconfirmed() -> None:
    pc = Pc(3)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    while not check.over:
        check.too_hot(CPU)
    assert check.rounds <= MOST_ROUNDS and not check.confirmed
    assert check.speeds == FULL


def test_no_fan_is_tried_below_25_percent() -> None:
    """The sound test found them spinning at 20%, but with a cool PC."""
    for seed in range(30):
        check = CurveCheck(Pc(seed).sounds(), Pc(seed).quick_test())
        assert min(check.speeds.values()) >= 25


def test_no_round_uses_a_speed_that_hums() -> None:
    for seed in range(30):
        pc = Pc(seed)
        check = CurveCheck(pc.sounds(), pc.quick_test())
        while not check.over:
            for fan, percent in check.speeds.items():
                assert not pc.hums[fan] <= percent <= pc.hums[fan] + 5, FAN_NAMES[fan]
            check.measured(pc.step(check.speeds).temperatures, check.speeds)


@pytest.mark.parametrize("everything_measured", [True, False])
def test_no_round_repeats_a_speed_that_got_too_hot(
    *, everything_measured: bool
) -> None:
    """It was cool enough under the CPU load alone. Also not for a fan that keeps the
    user's curve, as one of the loads was not measured: every round would fail."""
    pc = Pc(5)
    test = pc.quick_test()
    others = [FULL, *({**FULL, fan: 40.0} for fan in (REAR, FLOOR))]
    slow = {**FULL, FRONT: 40.0}
    steps = [s for s in test.steps if s.percents[FRONT] == 100]
    steps += [replace(pc.step(s), loads=("cpu",)) for s in (*others, slow)]
    loads: list[tuple[Load, ...]] = [ALL, ("cpu",)]
    if not everything_measured:
        steps += [replace(pc.step(s), loads=("gpu",)) for s in others]
        loads.append(("gpu",))
    test = replace(
        test,
        plan=replace(test.plan, loads=tuple(loads)),
        steps=steps,
        left_out=[LeftOutStep(ALL, FRONT, 40, "too-warm", GPU)],
    )
    check = CurveCheck(pc.sounds(), test)
    assert check.speeds[FRONT] == 100


def test_a_temperature_that_is_missing_confirms_nothing() -> None:
    pc = Pc(4)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    with pytest.raises(ValueError, match="no value"):
        check.measured({CPU: 50.0, GPU: math.nan, RAM: 40.0}, check.speeds)


def run_check(pc: Pc, tested: CoolingResult) -> CoolingResult:
    check = CurveCheck(pc.sounds(), tested)
    rounds: list[CoolingStep] = []
    while not check.over:
        rounds.append(pc.step(dict(check.speeds)))
        check.measured(rounds[-1].temperatures, rounds[-1].percents)
    confirmed = dict(check.speeds) if check.confirmed else {}
    return replace(tested, checks=rounds, checked=confirmed)


class AnyOneIsEnough(Pc):
    """Slowing one fan shows nothing. Slowing all of them is too hot."""

    @override
    def heat(self, percents: Mapping[str, float]) -> dict[str, float]:
        slowest = 100 / max(percents.values()) - 1
        return {CPU: 65 + 10 * slowest, GPU: 60 + 8 * slowest, RAM: 45 + slowest}

    @override
    def step(self, percents: Mapping[str, float]) -> CoolingStep:
        return CoolingStep(ALL, percents, self.heat(percents), settled=True)


def test_fans_that_only_matter_together_get_the_speeds_of_the_check() -> None:
    pc = AnyOneIsEnough(1)
    tested = pc.quick_test()
    calculated = build_plan(pc.sounds(), tested, {})
    assert {fan.needed_percent for fan in calculated.fans} == {20}
    assert pc.heat(dict.fromkeys(FANS, 25.0))[CPU] > pc.limits[CPU]
    made = build_plan(pc.sounds(), run_check(pc, tested), {})
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert made.checked and pc.heat(needed)[CPU] <= pc.limits[CPU] + 0.5
    assert all("by itself" in fan.why for fan in made.fans)


class OneForNothing(Pc):
    """The floor intake makes no difference."""

    @override
    def heat(self, percents: Mapping[str, float]) -> dict[str, float]:
        return super().heat({**percents, FLOOR: 100})


@pytest.mark.parametrize("ended_early", [True, False])
def test_a_fan_that_cools_nothing_stays_slow_in_every_round_but_the_last(
    *, ended_early: bool
) -> None:
    pc = OneForNothing(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    for _ in range(MOST_ROUNDS - 2):
        assert check.speeds[FLOOR] == 25 and not check.over
        before = check.speeds
        if ended_early:
            check.too_hot(CPU)
        else:
            check.measured({s: t + 3 for s, t in pc.limits.items()}, check.speeds)
        assert check.speeds != before
