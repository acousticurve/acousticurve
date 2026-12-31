"""Curves for a CPU that a few busy cores heat more than all of them."""

from collections.abc import Mapping
from dataclasses import replace

import pytest
from cooling_pc import FANS
from test_cooling_checked import SOUNDS
from test_few_cores import at_the_end, few_of, hot_cores, run

from acousticurve.curves.basis import find_basis
from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import CurveCheck
from acousticurve.curves.few_cores import few_cores_heat, on_few_cores
from acousticurve.curves.plan import CurvePlan, GraphCurve
from acousticurve.measure.cooling_model import CoolingResult, FewCores

FULL_SPEED = dict.fromkeys(FANS, 100.0)


def plan(result: CoolingResult) -> CurvePlan:
    return build_plan(SOUNDS, result, {})


def needed(made: CurvePlan) -> Mapping[str, float]:
    return {fan.identifier: fan.needed_percent for fan in made.fans}


def with_heat(hotter_c: float, share_c: float = 0.8) -> CoolingResult:
    """A test in which a few cores were so much hotter with all fans at 100%.

    share_c: of what slower fans cost with all cores busy."""
    result = run(hot_cores())
    few, fast, slow = few_of(result), result.steps[0], result.steps[-1]
    top, low = fast.temperatures["cpu"], slow.temperatures["cpu"]
    hot = replace(fast, temperatures={**fast.temperatures, "cpu": top + hotter_c})
    also = top + hotter_c + share_c * (low - top)
    warm = replace(slow, temperatures={**slow.temperatures, "cpu": also})
    return replace(result, few_cores=replace(few, steps=(hot, warm)))


def test_what_the_test_measured_is_what_the_curves_expect() -> None:
    pc = hot_cores()
    result = run(pc)
    heat = few_cores_heat(result)
    assert heat is not None
    model = find_basis(SOUNDS, result, {}).model
    for percent in (100.0, 80.0, 60.0):
        speeds = dict.fromkeys(FANS, percent)
        assert heat.temperature(model, "cpu", speeds) == pytest.approx(
            at_the_end(pc, speeds, 4), abs=1.5
        )


def test_the_share_needs_no_power_reading() -> None:
    result = with_heat(5, share_c=0.5)
    blind = [replace(step, power_w={}) for step in result.steps]
    few = few_of(result)
    steps = tuple(replace(step, power_w={}) for step in few.steps)
    heat = few_cores_heat(
        replace(result, steps=blind, few_cores=replace(few, steps=steps))
    )
    assert heat is not None and 0.5 < heat.share < 0.85


def test_one_speed_is_enough_to_expect_something() -> None:
    result = with_heat(5)
    few = few_of(result)
    heat = few_cores_heat(replace(result, few_cores=replace(few, steps=few.steps[:1])))
    assert heat is not None and 0 < heat.share <= 1


@pytest.mark.parametrize("few", [None, FewCores(("cpu", "gpu", "ram"))])
def test_without_the_effect_the_curves_are_as_before(few: FewCores | None) -> None:
    result = run(hot_cores(0.0))
    before = plan(replace(result, few_cores=None))
    assert plan(replace(result, few_cores=few)) == before
    assert on_few_cores(replace(result, few_cores=few)) is None


def test_the_needed_speeds_do_for_a_few_cores_too() -> None:
    result = with_heat(12)
    limits = {**result.limits, "cpu": 87.0}
    result = replace(result, limits=limits)
    before, now = plan(replace(result, few_cores=None)), plan(result)
    assert sum(needed(now).values()) > sum(needed(before).values())
    heat, basis = few_cores_heat(result), find_basis(SOUNDS, result, {})
    assert heat is not None and basis.few_cores is not None
    slower, faster = (
        heat.temperature(basis.model, "cpu", {**basis.others, **needed(made)})
        for made in (before, now)
    )
    assert slower > 87 >= faster - 0.01


@pytest.mark.parametrize("room_c", [1.5, 0.0, -6.0])
def test_a_few_degrees_that_fans_cannot_bring_cost_no_noise(room_c: float) -> None:
    result = with_heat(10)
    reached = few_of(result).steps[0].temperatures["cpu"]
    result = replace(result, limits={**result.limits, "cpu": reached + room_c})
    before, now = plan(replace(result, few_cores=None)), plan(result)
    assert needed(now) == needed(before)
    found = on_few_cores(result)
    assert found is not None
    assert found.room == ("little" if room_c == 1.5 else "none")


@pytest.mark.parametrize("hotter_c", [5.0, 12.0, 20.0])
def test_every_curve_still_reaches_full_speed_above_the_limit(hotter_c: float) -> None:
    result = with_heat(hotter_c)
    for curve in plan(result).curves:
        if isinstance(curve, GraphCurve) and "CPU" in curve.name:
            assert curve.points[-1] == (result.limits["cpu"] + 3, 100.0)


def test_the_average_is_no_longer_than_a_few_hot_cores_allow() -> None:
    result = with_heat(18)
    result = replace(result, limits={**result.limits, "cpu": 95.0})

    def seconds(of: CoolingResult) -> int:
        (cpu,) = [t for t in plan(of).temperatures if "cpu" in t.sensors]
        return cpu.averaging.seconds or 0

    assert seconds(result) <= seconds(replace(result, few_cores=None))


def check_of(hotter_c: float) -> tuple[CurveCheck, CoolingResult]:
    result = replace(with_heat(hotter_c), checked={}, checks=())
    result = replace(result, limits={**result.limits, "cpu": 87.0})
    return CurveCheck(SOUNDS, result), result


def test_the_check_raises_speeds_only_for_a_few_cores_if_that_helps() -> None:
    check, _ = check_of(8)
    assert check.tries_few_cores
    check.measured({"cpu": 70.0, "gpu": 60.0, "ram": 40.0}, check.speeds)
    assert check.confirmed
    before = dict(check.speeds)
    assert not check.on_few_cores({"cpu": 89.5, "gpu": 60.0, "ram": 40.0})
    assert all(check.speeds[fan] >= before[fan] for fan in FANS)
    assert check.speeds != before
    assert check.on_few_cores({"cpu": 87.0, "gpu": 60.0, "ram": 40.0})
    assert check.confirmed and check.speeds != before


def test_what_all_cores_confirmed_stays_if_faster_fans_are_not_enough() -> None:
    check, _ = check_of(8)
    check.measured({"cpu": 70.0, "gpu": 60.0, "ram": 40.0}, check.speeds)
    before, tries = dict(check.speeds), 1
    while not check.on_few_cores(None):
        tries += 1
    assert tries <= 3
    assert check.confirmed and dict(check.speeds) == before
