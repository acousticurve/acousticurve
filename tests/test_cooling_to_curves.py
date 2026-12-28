"""What the cooling test really measured, made into curves, on the PC it measured."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np
import pytest
from cooling_pc import FANS, FULL, FakeMeter, SimulatedPC
from test_curves_samples import FRONT, profile, sound

from acousticurve.curves.builder import build_plan
from acousticurve.curves.plan import (
    AveragedSensor,
    CurveError,
    CurvePlan,
    FlatCurve,
    GraphCurve,
)
from acousticurve.measure.cooling import CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan, Load

LOADS: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
PLAN = CoolingTestPlan(tuple(FANS), LOADS, everyday_s=60)
SOUNDS = profile(
    *(replace(sound(FRONT), identifier=fan, name=name) for fan, name in FANS.items())
)
EXHAUST_TOO_WARM = {"cpu": 73.0, "gpu": 90.0, "ram": 80.0}
"""At 25 % and at 50 %, under the processor's load."""
SLOWEST_TOO_WARM = {"cpu": 75.0, "gpu": 76.0, "ram": 80.0}
"""The exhaust and the front intakes at 25 %, each under one load."""


def measure(limits: Mapping[str, float], seconds: float | None = None) -> CoolingResult:
    """Stopped after that many seconds."""
    pc = SimulatedPC()
    stop_at = float("inf") if seconds is None else pc.now + seconds
    test = CoolingTest(pc, pc, PLAN, limits, pc.clock, pc.sleep, FakeMeter())
    try:
        return test.run(lambda progress: None, lambda: pc.now >= stop_at)
    except CoolingTestError as error:
        assert error.result is not None
        return error.result


def measure_until(message: str) -> CoolingResult:
    """Stopped in the step with this message."""
    pc = SimulatedPC()
    limits = SLOWEST_TOO_WARM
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
    if isinstance(curve, FlatCurve):
        return curve.percent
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
    plan: CurvePlan, limits: Mapping[str, float], loads: Sequence[Load]
) -> dict[str, float]:
    """With the new curves, and the user's own for the fans that have none."""
    pc = SimulatedPC()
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


def stays_cool(plan: CurvePlan, limits: Mapping[str, float]) -> None:
    for loads in LOADS:
        for sensor, degrees in warmest(plan, limits, loads).items():
            assert degrees <= limits[sensor], (sensor, loads)


def notes_on(plan: CurvePlan, fan: str) -> list[str]:
    return [note for note in plan.notes if note.startswith(FANS[fan])]


def test_a_fan_whose_slower_speeds_got_too_warm_keeps_its_curve() -> None:
    plan = build_plan(SOUNDS, measure(EXHAUST_TOO_WARM), {})
    stays_cool(plan, EXHAUST_TOO_WARM)
    assert [fan.identifier for fan in plan.fans] == ["front", "floor"]
    (note,) = notes_on(plan, "rear")
    assert "too warm" in note and "CPU load" in note
    assert "stays on the curve it has now" in note


def test_a_speed_that_got_too_warm_is_too_slow() -> None:
    plan = build_plan(SOUNDS, measure(SLOWEST_TOO_WARM), {})
    stays_cool(plan, SLOWEST_TOO_WARM)
    needed = {fan.identifier: fan.needed_percent for fan in plan.fans}
    assert needed["front"] >= 50 and needed["rear"] >= 50
    assert needed["floor"] == 20


def test_fans_finished_before_the_stop_get_curves() -> None:
    result = measure_until("Graphics load, Floor intake at 25 %")
    plan = build_plan(SOUNDS, result, {})
    stays_cool(plan, SLOWEST_TOO_WARM)
    assert [fan.identifier for fan in plan.fans] == ["front", "rear"]
    (note,) = notes_on(plan, "floor")
    assert "not measured at enough speeds under the graphics load" in note


def test_a_load_that_was_never_run_leaves_every_fan_as_it_is() -> None:
    with pytest.raises(CurveError, match="go on with it"):
        build_plan(SOUNDS, measure_until("Graphics load, all fans at 100 %"), {})


@pytest.mark.parametrize("limits", [EXHAUST_TOO_WARM, SLOWEST_TOO_WARM])
@pytest.mark.parametrize("seconds", range(400, 5000, 300))
def test_a_test_that_was_stopped_gives_no_unsafe_curve(
    limits: Mapping[str, float], seconds: float
) -> None:
    try:
        plan = build_plan(SOUNDS, measure(limits, seconds), {})
    except CurveError as error:
        assert "cooling test" in str(error)
        return
    stays_cool(plan, limits)
