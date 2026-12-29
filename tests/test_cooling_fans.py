"""What the fans really do while the cooling test asks them for a speed."""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling import CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.measure.cooling_store import load_cooling, save_cooling

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), (("cpu",),), (25.0, 50.0), everyday_s=0)


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingResult:
    test = CoolingTest(pc, pc, plan, limits, pc.clock, pc.sleep, FakeMeter())
    return test.run(lambda progress: None, lambda: False)


def at(result: CoolingResult, fan: str | None, asked: float = 100) -> MeasuredStep:
    step = next(s for s in result.steps if (s.fan, s.asked) == (fan, asked))
    assert isinstance(step, MeasuredStep)
    return step


def test_each_step_keeps_the_rpm(tmp_path: Path) -> None:
    plan = replace(PLAN, fans=("front", "rear"))
    result = run(SimulatedPC(no_rpm={"rear"}), plan)
    step = at(result, "front", 25)
    # The floor intake is not in the test, and stays on its own curve.
    assert step.rpm == {"front": 375, "floor": 600}
    assert step.others == {"floor": 40}
    save_cooling(result, tmp_path / "result")
    assert load_cooling(tmp_path / "result").steps == list(result.steps)


def stalling() -> SimulatedPC:
    return SimulatedPC(stops_below={"rear": 30}, starts_at={"rear": 60})


def test_a_fan_that_stopped_gets_a_push_before_its_next_speed() -> None:
    pc = stalling()
    result = run(pc)
    rear = [event for event in pc.events if event.startswith("rear")]
    assert rear == ["rear 25", "rear 100", "rear 50", "rear 100"]
    step = at(result, "rear", 50)
    assert (step.percents["rear"], step.rpm["rear"]) == (50, 750)
    assert step.temperatures["cpu"] == pytest.approx(
        pc.steady(("cpu",), {"front": 100, "rear": 50, "floor": 100})["cpu"], abs=0.4
    )


def test_a_step_of_a_stopped_fan_counts_as_none() -> None:
    result = run(stalling())
    step = at(result, "rear", 25)
    assert (step.percents["rear"], step.rpm["rear"]) == (0, 0)
    assert not open_steps(PLAN, result)
    (note,) = result.notes
    assert note.startswith("CPU load, Exhaust at 25%") and "0 RPM" in note
    # So the model does not take a stopped fan for a slow one.
    model = CoolingModel(result.steps, result.left_out)
    running = run(SimulatedPC())
    slow = CoolingModel(running.steps).effect("rear", "cpu", 25).degrees
    assert model.effect("rear", "cpu", 25).degrees >= slow - 0.3


def test_a_fan_without_rpm_may_have_stopped() -> None:
    pc = SimulatedPC(no_rpm={"rear"})
    result = run(pc)
    rear = [event for event in pc.events if event.startswith("rear")]
    assert rear == ["rear 25", "rear 100", "rear 50", "rear 100"]
    assert not result.notes


def test_a_fan_whose_rpm_is_always_zero_tells_nothing() -> None:
    result = run(SimulatedPC(starts_at={"rear": 101}, stops_below={"rear": 101}))
    assert at(result, "rear", 25).percents["rear"] == 25
    assert not result.notes


def test_a_fan_that_does_not_start_again_ends_the_test() -> None:
    pc = SimulatedPC(stops_below={"rear": 30}, starts_at={"rear": 101})
    with pytest.raises(CoolingTestError, match="Exhaust is not spinning"):
        run(pc)


def test_a_slow_board_is_waited_for() -> None:
    result = run(SimulatedPC(slew=2), replace(PLAN, percents=(25.0,)))
    for step in result.steps:
        asked = {fan: step.asked if fan == step.fan else 100 for fan in FANS}
        assert step.percents == asked


def test_a_drive_that_is_seldom_read_gets_time_for_a_new_reading() -> None:
    """It is read every 5 minutes, and full speed cools it at once."""
    drive = Part("Drive", {}, {"cpu": 6}, {"rear": 2}, always=20, read_every_s=300)
    pc = SimulatedPC(parts={**PARTS, "drive": drive}, cooler_s=20)
    plan = replace(PLAN, percents=(25.0,), longest_step_s=1200)
    result = run(pc, plan, {**LIMITS, "drive": 58})
    assert [left.sensor for left in result.left_out] == ["drive"]
    assert not open_steps(plan, result)
