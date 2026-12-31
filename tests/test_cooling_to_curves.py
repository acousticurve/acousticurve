"""What the cooling test really measured, made into curves, on the PC it measured."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np
import pytest
from cooling_pc import FANS, FULL, FakeMeter, SimulatedPC
from test_curves_samples import FRONT, profile, sound

from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import CurveCheck
from acousticurve.curves.plan import (
    AveragedSensor,
    CurveError,
    CurvePlan,
    GraphCurve,
)
from acousticurve.limits import FULL_SPEED_C, TOO_WARM_C
from acousticurve.measure.cooling import CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan, Load

LOADS: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
PLAN = CoolingTestPlan(tuple(FANS), LOADS, everyday_s=60)
SOUNDS = profile(
    *(replace(sound(FRONT), identifier=fan, name=name) for fan, name in FANS.items())
)
EXHAUST_TOO_WARM = {"cpu": 71.5, "gpu": 90.0, "ram": 80.0}
"""At 25% and at 30%, under the processor's load."""
SLOWEST_TOO_WARM = {"cpu": 71.5, "gpu": 72.5, "ram": 80.0}
"""The exhaust and the front intakes at 25%, each under one load."""


def measure(
    limits: Mapping[str, float],
    seconds: float | None = None,
    plan: CoolingTestPlan = PLAN,
    *,
    protected: bool = True,
) -> CoolingResult:
    """Stopped after that many seconds. protected: by the test config, which keeps some
    parts from getting too warm at all."""
    pc = SimulatedPC() if protected else SimulatedPC(guard_band_c=None)
    stop_at = float("inf") if seconds is None else pc.now + seconds
    test = CoolingTest(pc, pc, plan, limits, pc.clock, pc.sleep, FakeMeter())
    try:
        return test.run(lambda progress: None, lambda: pc.now >= stop_at)
    except CoolingTestError as error:
        assert error.result is not None
        return error.result


def go_on(earlier: CoolingResult, room: float) -> CoolingResult:
    pc = SimulatedPC(room=room)
    test = CoolingTest(
        pc,
        pc,
        earlier.plan,
        earlier.limits,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
    )
    return test.run(lambda progress: None, lambda: False)


def measure_until(
    message: str, limits: Mapping[str, float] = SLOWEST_TOO_WARM
) -> CoolingResult:
    """Stopped in the step with this message."""
    pc = SimulatedPC()
    seen: list[str] = []
    test = CoolingTest(pc, pc, PLAN, limits, pc.clock, pc.sleep, FakeMeter())
    with pytest.raises(CoolingTestError) as caught:
        test.run(lambda now: seen.append(now.message), lambda: message in seen)
    assert caught.value.result is not None
    return caught.value.result


def users_own(temperatures: Mapping[str, float], limits: Mapping[str, float]) -> float:
    """Slow until 30 degrees below a limit, and at full speed there."""
    return max(
        float(np.interp(t, (limits[s] - 30, limits[s]), (30, FULL)))
        for s, t in temperatures.items()
    )


def planned(plan: CurvePlan, name: str, temperatures: Mapping[str, float]) -> float:
    curve = next(c for c in plan.curves if c.name == name)
    if isinstance(curve, GraphCurve):
        warm = dict(temperatures)
        for sensor in plan.sensors:
            sources = (
                (sensor.source,)
                if isinstance(sensor, AveragedSensor)
                else sensor.sources
            )
            warm[sensor.identifier] = max(warm[s] for s in sources)
        degrees, percents = zip(*curve.points, strict=True)
        return float(np.interp(warm[curve.sensor], degrees, percents))
    return max(planned(plan, one, temperatures) for one in curve.curves)


def warmest(
    plan: CurvePlan, limits: Mapping[str, float], loads: Sequence[Load], room: float
) -> dict[str, float]:
    """With the new curves, and the user's own for the fans that have none."""
    pc = SimulatedPC(room=room)
    chosen = {fan.identifier: fan.curve for fan in plan.fans}
    warm = pc.steady(loads, dict.fromkeys(FANS, FULL))
    most = warm
    for _ in range(500):
        percents = {
            fan: planned(plan, chosen[fan], warm)
            if fan in chosen
            else users_own(warm, limits)
            for fan in FANS
        }
        aims = pc.steady(loads, percents)
        warm = {s: t + 0.1 * (aims[s] - t) for s, t in warm.items()}
        most = {s: max(t, most[s]) for s, t in warm.items()}
    return most


def stays_cool(plan: CurvePlan, limits: Mapping[str, float], room: float = 22) -> None:
    """Also with speeds that were only calculated, and in a warmer room."""
    for loads in LOADS:
        for sensor, degrees in warmest(plan, limits, loads, room).items():
            assert degrees <= limits[sensor] + FULL_SPEED_C, (sensor, loads)


def notes_on(plan: CurvePlan, fan: str) -> list[str]:
    return [note for note in plan.notes if note.startswith(FANS[fan])]


def test_a_fan_whose_slower_speeds_got_too_warm_runs_fast_under_load() -> None:
    slow = replace(PLAN, percents=(25.0, 30.0))
    plan = build_plan(SOUNDS, measure(EXHAUST_TOO_WARM, plan=slow, protected=False), {})
    stays_cool(plan, EXHAUST_TOO_WARM)
    assert [fan.identifier for fan in plan.fans] == ["front", "rear", "floor"]
    needed = {fan.identifier: fan.needed_percent for fan in plan.fans}
    assert needed["rear"] >= 65, "halfway to full speed was tried as well"


@pytest.mark.parametrize("protected", [True, False])
def test_a_speed_that_got_too_warm_is_too_slow(protected: bool) -> None:
    measured = measure(SLOWEST_TOO_WARM, protected=protected)
    plan = build_plan(SOUNDS, measured, {})
    stays_cool(plan, SLOWEST_TOO_WARM)
    needed = {fan.identifier: fan.needed_percent for fan in plan.fans}
    assert needed["front"] >= 50 and needed["rear"] >= 50
    assert needed["floor"] == 20, "it cools nothing"


def test_fans_finished_before_the_stop_get_curves() -> None:
    result = measure_until("GPU load, Floor intake at 25%")
    plan = build_plan(SOUNDS, result, {})
    stays_cool(plan, SLOWEST_TOO_WARM)
    assert [fan.identifier for fan in plan.fans] == ["front", "rear"]
    (note,) = notes_on(plan, "floor")
    assert "not measured at enough speeds under the GPU load" in note


@pytest.mark.parametrize("room", [18, 26])
def test_a_test_that_went_on_in_another_room_temperature(room: float) -> None:
    limits = {"cpu": 80.0, "gpu": 84.0, "ram": 80.0}
    earlier = measure_until("GPU load, Front intakes at 50%", limits)
    plan = build_plan(SOUNDS, go_on(earlier, room), {})
    assert [fan.identifier for fan in plan.fans] == ["front", "rear", "floor"]
    stays_cool(plan, limits, max(room, 22))
    needed = {fan.identifier: fan.needed_percent for fan in plan.fans}
    # The processor's load was only measured before the stop.
    for loads, warmest_room in zip(LOADS, (22, max(room, 22)), strict=True):
        for sensor, degrees in (
            SimulatedPC(room=warmest_room).steady(loads, needed).items()
        ):
            assert degrees <= limits[sensor]


def test_a_load_that_was_never_run_leaves_every_fan_as_it_is() -> None:
    with pytest.raises(CurveError, match=r"stopped.*GPU.*Continue the test"):
        build_plan(SOUNDS, measure_until("GPU load, all fans at 100%"), {})


@pytest.mark.parametrize("limits", [EXHAUST_TOO_WARM, SLOWEST_TOO_WARM])
@pytest.mark.parametrize("seconds", range(400, 5000, 300))
@pytest.mark.parametrize("protected", [True, False])
def test_a_test_that_was_stopped_gives_no_unsafe_curve(
    limits: Mapping[str, float], seconds: float, protected: bool
) -> None:
    try:
        plan = build_plan(SOUNDS, measure(limits, seconds, protected=protected), {})
    except CurveError as error:
        assert "cooling test" in str(error) or "exceed the limit" in str(error)
        return
    stays_cool(plan, limits)


@pytest.mark.parametrize("below", [15, 10, 5])
def test_every_choice_of_limits_keeps_each_part_below_its_maximum(below: int) -> None:
    """In a room in which the slower speeds would be too warm for that limit."""
    maximums = {"cpu": 95.0, "gpu": 95.0}
    limits = {"cpu": 95.0 - below, "gpu": 95.0 - below, "ram": 80.0}
    room = limits["cpu"] - 52
    pc = SimulatedPC(room=room, maximums=maximums)
    slowest = pc.steady(("cpu",), dict.fromkeys(FANS, 25.0))
    assert slowest["cpu"] > limits["cpu"]
    test = CoolingTest(pc, pc, PLAN, limits, pc.clock, pc.sleep, FakeMeter())
    result = test.run(lambda progress: None, lambda: False)
    assert pc.guard_limits == limits
    for step in (*result.steps, *result.checks):
        for sensor, maximum in maximums.items():
            assert step.temperatures[sensor] <= limits[sensor] + TOO_WARM_C
            assert step.temperatures[sensor] < maximum - 2
    plan = build_plan(SOUNDS, result, {})
    stays_cool(plan, limits, room)
    stays_cool(plan, limits, room + 3)
    cool = dict.fromkeys(limits, 30.0)
    for fan in plan.fans:
        for sensor in (e.sensor for e in fan.effects if e.matters):
            warm = cool | {sensor: limits[sensor] + FULL_SPEED_C}
            assert planned(plan, fan.curve, warm) == FULL, (fan.name, sensor)


@pytest.mark.parametrize("spins_from", [65.0, 75.0])
def test_a_check_counts_with_a_fan_that_cannot_run_slowly(spins_from: float) -> None:
    """It keeps its own curve, as it was only measured near full speed. The check holds
    it at the slowest speed it had, and that has to be the one the curves expect."""
    fans = [
        replace(one, steps=[s for s in one.steps if s.percent >= spins_from])
        if one.identifier == "front"
        else one
        for one in SOUNDS.fans
    ]
    sounds = replace(SOUNDS, fans=fans)
    pc = SimulatedPC(guard_band_c=None)
    plan = replace(CoolingTestPlan.quick(tuple(FANS)), loads=(("cpu",),))
    limits = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
    result = CoolingTest(
        pc,
        pc,
        plan,
        limits,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        has_gpu=False,
        spins_from={"front": spins_from},
    ).run(lambda now: None, lambda: False, make_check=lambda r: CurveCheck(sounds, r))
    assert result.checked["front"] >= spins_from
    assert build_plan(sounds, result, {}).checked
