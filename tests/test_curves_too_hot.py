"""What the fans do for a part that gets hotter than its limit."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np
import pytest
from test_curves_loop import FanControl
from test_curves_samples import (
    CPU,
    FAN_NAMES,
    FLOOR,
    FRONT,
    GPU,
    NAMES,
    RAM,
    REAR,
    cooling,
    one_at_a_time,
    profile,
    sound,
    warmer,
)

from acousticurve.curves.basis import find_basis
from acousticurve.curves.builder import build_plan
from acousticurve.curves.export import export_config
from acousticurve.curves.plan import CurvePlan, GraphCurve
from acousticurve.measure.cooling_model import CoolingResult, Load, TemperatureLog

ALL = (FRONT, REAR, FLOOR)
PARTS = (CPU, GPU, RAM)
SOUNDS = profile(sound(FRONT), sound(REAR), sound(FLOOR))
COOL_C = 30.0


def result(
    full: Mapping[str, float],
    at_25: Mapping[str, Mapping[str, float]],
    limits: Mapping[str, float],
) -> CoolingResult:
    """at_25: by fan, how much warmer each part gets with this one at 25%."""

    def heat(percents: Mapping[str, float]) -> dict[str, float]:
        return {
            part: degrees
            + sum(warmer(percents[f], at_25.get(f, {}).get(part, 0.0)) for f in ALL)
            for part, degrees in full.items()
        }

    return cooling(one_at_a_time(heat, ALL), limits)


def random_result(seed: int) -> CoolingResult:
    rng = np.random.default_rng(seed)
    full = {part: float(rng.uniform(50, 70)) for part in PARTS}
    at_25 = {
        fan: {part: float(rng.choice([0, 0.2, 0.5, 0.7, 0.9, 3, 12])) for part in PARTS}
        for fan in ALL
    }
    limits = {part: full[part] + float(rng.uniform(1, 15)) for part in PARTS}
    return result(full, at_25, limits)


def ran(made: CurvePlan, part: str, degrees: Sequence[float]) -> list[dict[str, float]]:
    """The fan speeds each second, while only this part gets warm."""
    controls = [{"Identifier": fan} for fan in ALL]
    none: list[object] = []
    empty = {
        "FanControl": {"Controls": controls, "CustomSensors": none, "FanCurves": none}
    }
    control = FanControl(export_config(made, empty, {**NAMES, **FAN_NAMES}).config)
    cool = dict.fromkeys(NAMES, COOL_C)
    for _ in range(120):
        control.tick(cool)
    return [control.tick({**cool, part: celsius}) for celsius in degrees]


@pytest.mark.parametrize("seed", range(40))
def test_no_part_is_without_a_fan_that_follows_it(seed: int) -> None:
    measured = random_result(seed)
    made = build_plan(SOUNDS, measured, {})
    for part, limit in measured.limits.items():
        above = ran(made, part, [limit + 3.1] * 300)[-1]
        assert max(above.values()) == 100, "a little above the limit, those that help"
        assert ran(made, part, [limit + 5.1] * 300)[-1] == dict.fromkeys(ALL, 100.0)


def test_fans_that_only_cool_a_part_together_all_follow_it() -> None:
    """None of them does by more than chance, but nothing else cools the memory."""
    at_25 = {fan: {RAM: 0.8} for fan in ALL}
    measured = result({CPU: 50, RAM: 45}, at_25, {CPU: 85, RAM: 55})
    made = build_plan(SOUNDS, measured, {})
    assert ran(made, RAM, [58.0] * 300)[-1] == dict.fromkeys(ALL, 100.0)
    assert set(ran(made, RAM, [54.0] * 300)[-1].values()) == {20}


def test_a_fan_that_may_cool_a_part_helps_above_its_limit_and_not_before() -> None:
    at_25 = {FRONT: {CPU: 12}, REAR: {CPU: 0.7}, FLOOR: {CPU: 0.1}}
    measured = result({CPU: 65}, at_25, {CPU: 75})
    made = build_plan(SOUNDS, measured, {})
    at_limit = ran(made, CPU, [75.0] * 300)[-1]
    assert at_limit[FRONT] > 20 and at_limit[REAR] == at_limit[FLOOR] == 20
    above = ran(made, CPU, [78.0] * 300)[-1]
    assert above == {FRONT: 100, REAR: 100, FLOOR: 20}


def test_a_chip_that_is_hot_for_seconds_does_not_call_every_fan() -> None:
    at_25 = {FRONT: {CPU: 12}}
    made = build_plan(SOUNDS, result({CPU: 65}, at_25, {CPU: 75}), {})
    jumps = ([86.0] * 12 + [70.0] * 48) * 10
    assert max(speeds[FLOOR] for speeds in ran(made, CPU, jumps)) == 20
    assert max(speeds[FLOOR] for speeds in ran(made, CPU, [81.0] * 90)) == 100


def test_a_part_without_a_load_of_its_own_has_its_fans_before_the_limit() -> None:
    """The test shows which fans cool it, but not how warm its own load makes it. If
    they only began at the limit, they would go to full speed and stay there."""
    at_25 = {FRONT: {CPU: 12, RAM: 5}, REAR: {CPU: 12}}
    measured = result({CPU: 65, RAM: 40}, at_25, {CPU: 75, RAM: 65})
    steps = [replace(step, loads=("cpu", "gpu")) for step in measured.steps]
    made = build_plan(SOUNDS, cooling(steps, measured.limits), {})
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert needed[FRONT] > 25
    at_limit = ran(made, RAM, [65.1] * 300)[-1]
    assert at_limit[FRONT] == pytest.approx(needed[FRONT], abs=1)
    assert at_limit[REAR] == at_limit[FLOOR] == 20


@pytest.mark.parametrize("loads", [("cpu", "gpu"), ("cpu", "gpu", "ram")])
def test_fans_get_quiet_again_after_a_load(loads: tuple[Load, ...]) -> None:
    """RAM and drives are warm when they do nothing, and take long to cool down. A quick
    test records no everyday use, so nobody knows how warm."""
    at_25 = {FRONT: {CPU: 12, RAM: 5}, REAR: {CPU: 12}}
    measured = result({CPU: 65, RAM: 55}, at_25, {CPU: 75, RAM: 65})
    steps = [replace(step, loads=loads) for step in measured.steps]
    without = TemperatureLog(1, {})
    measured = replace(cooling(steps, measured.limits), everyday=without)
    made = build_plan(SOUNDS, measured, {})
    cools_down = [50 + 14 * math.exp(-t / 400) for t in range(1800)]
    speeds = ran(made, RAM, [50.0] * 300 + [64.0] * 1800 + cools_down)
    assert speeds[299] == dict.fromkeys(ALL, 20)
    assert speeds[2000][FRONT] > 20, "the load needs a faster fan"
    assert speeds[2100 + 900] == dict.fromkeys(ALL, 20), "15 minutes later"


@pytest.mark.parametrize(
    ("name", "limit", "starts", "slower_after"),
    [("Drive", 50, 45, 5), ("SSD", 70, 55, 5)],
)
def test_a_hard_disk_is_not_far_below_its_limit_when_it_does_nothing(
    name: str, limit: float, starts: float, slower_after: float
) -> None:
    """The test heats neither. Fans that speed up at 35 degrees for a hard disk would
    never be quiet."""
    drive = {"Drive": "/hdd/0/temperature/0", "SSD": "/nvme/0/temperature/0"}[name]
    measured = result({CPU: 65}, {FRONT: {CPU: 12}}, {CPU: 75, drive: limit})
    made = build_plan(SOUNDS, replace(measured, names={**NAMES, drive: name}), {})
    for curve in made.curves:
        if isinstance(curve, GraphCurve) and curve.sensor == drive:
            quiet_until = max(x for x, percent in curve.points if percent == 20)
            assert quiet_until == starts and curve.slower_after_c == slower_after
            assert curve.points[-1] == (limit + 3, 100)


def test_every_fan_is_at_full_speed_before_the_highest_possible_maximum() -> None:
    """No limit is closer to a known maximum than 5 degrees, and FanControl's curves
    end at 100."""
    at_25 = {FRONT: {CPU: 12}}
    made = build_plan(SOUNDS, result({CPU: 87}, at_25, {CPU: 97}), {})
    assert ran(made, CPU, [100.0] * 300)[-1] == dict.fromkeys(ALL, 100.0)


def test_a_fan_that_seemed_useless_helps_if_the_others_are_not_enough() -> None:
    at_25 = {FRONT: {CPU: 6}, FLOOR: {CPU: 0.7}, REAR: {CPU: 0.7}}
    enough = find_basis(SOUNDS, result({CPU: 60}, at_25, {CPU: 65}), {})
    assert enough.idle.keys() == {REAR, FLOOR}
    assert enough.quietest()[FLOOR] == 25
    not_enough = find_basis(SOUNDS, result({CPU: 60}, at_25, {CPU: 60.5}), {})
    assert not not_enough.idle
    assert min(not_enough.quietest().values()) > 25
