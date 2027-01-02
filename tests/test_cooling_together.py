"""All fans slowed together, and one at a time slowed further from there.

With the others at 100%, a fan that runs slower hardly shows: they make up for it.
"""

from dataclasses import replace

import pytest

from acousticurve.measure.cooling_heat import compare_with_last, power_notes
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
    TemperatureLog,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_together import (
    compared_with,
    expected_at,
    is_shared,
    leaves_room,
    own_speed,
    speeds_of_one,
    still_known,
    tells_enough,
)

FANS = ("front", "rear", "floor")
LOADS = ("cpu",)
FULL = CoolingStep(LOADS, dict.fromkeys(FANS, 100.0), {"cpu": 60, "ram": 50}, True)


def together(percent: float, cpu: float = 62, ram: float = 51) -> CoolingStep:
    speeds = dict.fromkeys(FANS, percent)
    heat = {"cpu": cpu, "ram": ram}
    return CoolingStep(LOADS, speeds, heat, True, asked=percent)


def alone(fan: str, percent: float, others: float, part: int = 0) -> CoolingStep:
    speeds = dict.fromkeys(FANS, others) | {fan: percent}
    heat = {"cpu": 65.0, "ram": 52.0}
    return CoolingStep(LOADS, speeds, heat, True, fan=fan, asked=40, part=part)


def result(plan: CoolingTestPlan, *left_out: LeftOutStep) -> CoolingResult:
    return CoolingResult(
        plan=plan,
        fans={fan: fan for fan in plan.fans},
        names={"cpu": "CPU", "ram": "RAM"},
        limits={"cpu": 80.0, "ram": 65.0},
        steps=[],
        everyday=TemperatureLog(1.0, {}),
        load_rises=[],
        left_out=list(left_out),
    )


def test_both_tests_slow_all_fans_together_first() -> None:
    quick, full = CoolingTestPlan.quick(FANS), CoolingTestPlan.full(FANS)
    assert quick.shared == full.shared == (80, 60)
    assert quick.slows_together and full.slows_together
    assert full.percents == (25, 50) and len(full.loads) == 3


def test_a_single_fan_has_no_others_to_slow() -> None:
    assert not CoolingTestPlan.quick(FANS[:1]).slows_together
    assert not CoolingTestPlan(FANS).slows_together, "a plan without a shared speed"


@pytest.mark.parametrize(
    ("percent", "shared", "runs_at"),
    [
        (40, 100, 40),
        (40, 80, 40),
        (40, 60, 30),
        (25, 60, 25),
        (50, 80, 50),
        (50, 60, 38),
    ],
)
def test_one_fan_gets_slower_the_slower_the_others_run(
    percent: float, shared: float, runs_at: float
) -> None:
    assert own_speed(percent, shared) == runs_at


def test_the_page_can_say_how_slow_one_fan_gets() -> None:
    assert speeds_of_one(CoolingTestPlan.quick(FANS)) == [(30, 40)]
    assert speeds_of_one(CoolingTestPlan.full(FANS)) == [(25, 25), (38, 50)]
    assert speeds_of_one(CoolingTestPlan.quick(FANS[:1])) == [(40, 40)]


def test_a_fan_that_hardly_differs_from_the_others_tells_too_little() -> None:
    assert tells_enough(30, 60) and tells_enough(45, 60) and tells_enough(70, 80)
    assert not tells_enough(55, 60) and not tells_enough(60, 60)
    # Half as much more is just enough, whatever the rounding.
    assert tells_enough(50, 60)


@pytest.mark.parametrize("others", [60.0, 80.0])
def test_what_a_fan_shows_at_full_speed_holds_for_somewhat_slower_ones(
    others: float,
) -> None:
    slowest = still_known(others)
    assert slowest < others
    assert tells_enough(slowest - 0.1, others)
    assert not tells_enough(slowest + 0.1, others)


def test_what_every_part_gets_to_at_the_next_shared_speed() -> None:
    warm = {"cpu": 63.0, "ram": 49.0}
    # From 80 to 60% a fan's air takes 2.7 times as much away as from 100 to 80%.
    assert expected_at(60, FULL, warm, 80) == pytest.approx({"cpu": 68, "ram": 50})


def test_room_is_needed_for_what_one_fan_more_does() -> None:
    limits = {"cpu": 80.0, "ram": 65.0}
    assert leaves_room(FULL, {"cpu": 65, "ram": 52}, limits, 60, 30)
    # One fan at 30% is expected to add three quarters of what all did.
    assert leaves_room(FULL, {"cpu": 70, "ram": 52}, limits, 60, 30)
    assert not leaves_room(FULL, {"cpu": 73, "ram": 52}, limits, 60, 30)
    assert not leaves_room(FULL, {"cpu": 65, "ram": 60}, limits, 60, 30)


def test_a_part_that_no_fan_cools_may_be_close_to_its_limit() -> None:
    """As a graphics card with its own fans, which is 3 degrees below on a real PC."""
    limits = {"cpu": 63.0, "ram": 65.0}
    assert leaves_room(FULL, {"cpu": 60.2, "ram": 52}, limits, 60, 30)


def test_a_step_is_compared_with_the_speeds_that_the_others_had() -> None:
    at_80, at_60 = together(80), together(60)
    steps = [FULL, at_80, at_60]
    assert is_shared(at_60) and not is_shared(FULL)
    assert compared_with(steps, alone("rear", 30, 60)) is at_60
    assert compared_with(steps, alone("rear", 40, 80)) is at_80
    assert compared_with(steps, alone("rear", 40, 100)) is FULL
    assert compared_with(steps, alone("rear", 30, 60, part=1)) is None


def test_a_note_about_the_power_says_what_it_is_compared_with() -> None:
    plan = CoolingTestPlan.quick(FANS, 0)
    full = replace(FULL, power_w={"cpu": 200.0})
    shared = replace(together(60), power_w={"cpu": 150.0})
    step = replace(
        alone("rear", 30, 60), power_w={"cpu": 120.0}, power_change="disturbed"
    )
    (note,) = power_notes(replace(result(plan), steps=[full, shared, step]))
    assert note.startswith(
        "CPU load, rear at 30%: the CPU drew 20% less power than with all fans at 60%,"
    )
    alone_ = replace(
        alone("rear", 40, 100), power_w={"cpu": 160.0}, power_change="disturbed"
    )
    (note,) = power_notes(replace(result(plan), steps=[full, shared, alone_]))
    assert "at 40%: the CPU drew 20% less power than at full fan speed," in note


def test_only_the_steps_after_the_first_are_judged_by_the_last() -> None:
    full = replace(FULL, power_w={"cpu": 200.0})
    shared = replace(together(60), power_w={"cpu": 150.0})
    step = replace(
        alone("rear", 30, 60), power_w={"cpu": 180.0}, power_change="disturbed"
    )
    last = replace(together(60), power_w={"cpu": 180.0}, power_change="own")
    judged = compare_with_last([full, shared, step, last], shared, last)
    assert [one.power_change for one in judged] == ["none", "disturbed", "none", "none"]


def test_the_speed_halfway_to_the_others_is_not_tried_twice() -> None:
    """At 60%, halfway from 38% is 49%, which is slower than the plan's 50."""
    plan = CoolingTestPlan(FANS[:1], (LOADS,), (50.0,), shared=(80.0, 60.0))
    hot = {f: 60.0 for f in FANS}
    left = LeftOutStep(LOADS, "front", 50, "too-warm", "cpu", hot | {"front": 38.0})
    assert open_steps(plan, result(plan, left)) == {LOADS: {"front": [50]}}
    halfway = LeftOutStep(LOADS, "front", 49, "too-warm", "cpu", hot | {"front": 49.0})
    assert not open_steps(plan, result(plan, left, halfway))


def test_a_fan_as_fast_as_the_others_has_no_speed_halfway() -> None:
    plan = CoolingTestPlan(FANS[:1], (LOADS,), (40.0,), shared=(80.0, 60.0))
    hot = {f: 60.0 for f in FANS}
    left = LeftOutStep(LOADS, "front", 40, "too-warm", "cpu", hot | {"front": 100.0})
    assert not open_steps(plan, result(plan, left))
    # One of the others may have to run faster to spin.
    left = replace(left, percents={"front": 100.0, "rear": 70.0, "floor": 60.0})
    assert not open_steps(plan, result(plan, left))
