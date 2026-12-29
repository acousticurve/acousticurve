"""The calculated speeds are tried together before anything is saved.

Fans only get faster from round to round. Searching again with a check as one more
measurement went ever slower instead, up to 52 °C over a limit.
"""

import math
from collections.abc import Mapping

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

from acousticurve.curves.check import CONFIRMED_C, MOST_ROUNDS, CurveCheck
from acousticurve.measure.cooling_model import CoolingResult, CoolingStep, Load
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
    calculated_too_hot = 0
    for seed in range(150):
        pc = Pc(seed)
        check = CurveCheck(pc.sounds(), pc.quick_test())
        first = pc.heat(check.speeds)
        calculated_too_hot += any(first[s] > pc.limits[s] for s in first)
        while not check.over:
            before = dict(check.speeds)
            check.measured(pc.step(before).temperatures)
            assert all(check.speeds[fan] >= before[fan] for fan in FANS)
        assert check.confirmed
        heat = pc.heat(check.speeds)
        assert all(heat[s] < pc.limits[s] for s in heat), seed
        rounds.append(check.rounds)
    assert calculated_too_hot >= 5, "the check has something to find"
    assert max(rounds) <= MOST_ROUNDS
    assert float(np.mean(rounds)) < 2


def test_speeds_that_stay_cool_are_confirmed_at_once() -> None:
    pc = Pc(1)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    speeds = dict(check.speeds)
    check.measured({s: limit - CONFIRMED_C for s, limit in pc.limits.items()})
    assert check.confirmed and check.over and check.speeds == speeds
    assert check.rounds == 1


def test_a_part_that_came_too_close_to_its_limit_makes_the_fans_faster() -> None:
    """Such a round ends before the temperatures settle: nothing else is known."""
    pc = Pc(2)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    before = dict(check.speeds)
    check.too_hot(CPU)
    assert not check.confirmed and not check.over
    assert check.speeds != before
    assert all(check.speeds[fan] >= before[fan] for fan in FANS)


def test_after_the_last_round_all_fans_run_at_full_speed_unconfirmed() -> None:
    pc = Pc(3)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    while not check.over:
        check.too_hot(CPU)
    assert check.rounds <= MOST_ROUNDS and not check.confirmed
    assert check.speeds == FULL


def test_no_round_uses_a_speed_that_hums() -> None:
    for seed in range(30):
        pc = Pc(seed)
        check = CurveCheck(pc.sounds(), pc.quick_test())
        while not check.over:
            for fan, percent in check.speeds.items():
                assert not pc.hums[fan] <= percent <= pc.hums[fan] + 5, FAN_NAMES[fan]
            check.measured(pc.step(check.speeds).temperatures)


def test_a_temperature_that_is_missing_confirms_nothing() -> None:
    pc = Pc(4)
    check = CurveCheck(pc.sounds(), pc.quick_test())
    with pytest.raises(ValueError, match="no value"):
        check.measured({CPU: 50.0, GPU: math.nan, RAM: 40.0})
