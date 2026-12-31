"""The quietest speeds of many fans. scipy's own solver knows the answers."""

import random
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np
import pytest
from scipy.optimize import Bounds, LinearConstraint, milp
from test_curves_samples import CPU, FRONT, GPU, RAM, sound

from acousticurve.analysis import StepResult
from acousticurve.curves.effects import CoolingModel
from acousticurve.curves.search import quietest_speeds
from acousticurve.curves.speeds import (
    Speeds,
    at_least,
    power,
    total_level,
    usable_speeds,
)
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.cooling_model import CoolingStep, Load

LOADS: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",), ("cpu", "gpu", "ram"))
TARGETS = {CPU: 85.0, GPU: 80.0, RAM: 65.0, "/nvme/0/temperature/0": 70.0}
LIMIT_S = 2.0


def random_pc(seed: int, count: int) -> tuple[CoolingModel, dict[str, Speeds]]:
    rng = random.Random(seed)
    fans = [f"/chip/control/{number}" for number in range(count)]
    full = dict.fromkeys(fans, 100.0)
    most = 40 / count
    steps: list[CoolingStep] = []
    for loads in LOADS:
        base = {s: t - rng.uniform(4, 14) for s, t in TARGETS.items()}
        steps.append(CoolingStep(loads, full, base, settled=True))
        for fan in fans:
            adds = {s: rng.uniform(0, most) for s in TARGETS}
            steps += [
                CoolingStep(
                    loads,
                    {**full, fan: percent},
                    {s: base[s] + adds[s] * (100 / percent - 1) / 3 for s in TARGETS},
                    settled=True,
                )
                for percent in (25.0, 50.0)
            ]
    speeds = {
        fan: usable_speeds(sound(FRONT, loud=-40 - rng.uniform(0, 12)), 25)
        for fan in fans
    }
    return CoolingModel(steps), speeds


def least_power(model: CoolingModel, speeds: Mapping[str, Speeds]) -> float:
    choices = [(fan, p) for fan, one in speeds.items() for p in one.allowed]
    cases = [(load, s) for s in TARGETS for load in model.constraints(s)]
    heat: Floats = np.array(
        [[model.added(*case, fan, p) for fan, p in choices] for case in cases]
    )
    room = [TARGETS[s] - model.base(load, s) for load, s in cases]
    one_each = np.array([[float(f == fan) for f, _ in choices] for fan in speeds])
    loud = np.array([power(speeds[fan].levels[p]) for fan, p in choices])
    found = milp(
        loud / loud.max(),
        integrality=np.ones(len(choices), dtype=np.int64),
        bounds=Bounds(0, 1),
        constraints=[
            LinearConstraint(heat, ub=room),
            LinearConstraint(one_each, 1, 1),
        ],
        options={"mip_rel_gap": 0},
    )
    assert found.success
    return float(found.fun * loud.max())


def loudness(speeds: Mapping[str, Speeds], found: Mapping[str, float]) -> float:
    return total_level(speeds[fan].levels[p] for fan, p in found.items())


def keeps_targets(model: CoolingModel, found: Mapping[str, float]) -> bool:
    return all(model.temperature(s, found) <= t + 1e-5 for s, t in TARGETS.items())


def seeds(count: int) -> Sequence[int]:
    return range(count * 100, count * 100 + 8)


@pytest.mark.parametrize("count", [1, 2, 4, 6, 7, 8])
def test_nothing_quieter_keeps_the_targets(count: int) -> None:
    louder_than_quiet = 0
    for seed in seeds(count):
        model, speeds = random_pc(seed, count)
        found = quietest_speeds(model, speeds, {}, TARGETS)
        assert keeps_targets(model, found)
        best = total_level([10 * np.log10(least_power(model, speeds))])
        assert loudness(speeds, found) == pytest.approx(best, abs=1e-3)
        louder_than_quiet += max(found.values()) > 20
    assert louder_than_quiet >= 4, "the targets matter"


@pytest.mark.parametrize("count", [8, 12, 20])
def test_many_fans_take_no_longer_than_two_seconds(count: int) -> None:
    """A PC with a fan hub or two. The last fraction of a decibel may be missed."""
    for seed in seeds(count)[:4]:
        model, speeds = random_pc(seed, count)
        started = time.perf_counter()
        found = quietest_speeds(model, speeds, {}, TARGETS)
        assert time.perf_counter() - started < LIMIT_S
        assert keeps_targets(model, found)
        best = total_level([10 * np.log10(least_power(model, speeds))])
        assert loudness(speeds, found) <= best + 0.1
        assert quietest_speeds(model, speeds, {}, TARGETS) == found


def test_targets_that_nothing_keeps_give_full_speed() -> None:
    model, speeds = random_pc(1, 12)
    found = quietest_speeds(model, speeds, {}, dict.fromkeys(TARGETS, 30.0))
    assert found == dict.fromkeys(speeds, 100.0)


def test_without_targets_every_fan_is_quiet() -> None:
    model, speeds = random_pc(1, 12)
    assert set(quietest_speeds(model, speeds, {}, {}).values()) == {20}
    assert quietest_speeds(model, {}, dict.fromkeys(speeds, 50.0), TARGETS) == {}


def test_an_answer_is_kept_when_the_tries_run_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acousticurve.curves.search._MOST_TRIES", 1)
    model, speeds = random_pc(2, 12)
    found = quietest_speeds(model, speeds, {}, TARGETS)
    assert keeps_targets(model, found)
    best = total_level([10 * np.log10(least_power(model, speeds))])
    assert loudness(speeds, found) <= best + 1


def test_of_two_speeds_that_sound_alike_the_slower_one_wins() -> None:
    model, speeds = random_pc(1, 1)
    (fan,) = speeds
    steps = [
        StepResult(p, p * 15, db, 1.3, False, True, [], [])
        for p, db in ((25.0, -50.0), (65.0, -50.0), (85.0, -50.1), (100.0, -45.0))
    ]
    alike = usable_speeds(replace(sound(FRONT), steps=steps), 20)
    assert alike.quiet == 25
    slow = {fan: at_least(alike, 65)}
    warm = {s: model.temperature(s, {fan: 65.0}) for s in TARGETS}
    assert quietest_speeds(model, slow, {}, warm) == {fan: 65}
    # Unless the faster one cools what needs it.
    assert quietest_speeds(model, slow, {}, {s: t - 0.01 for s, t in warm.items()}) == {
        fan: 85
    }
