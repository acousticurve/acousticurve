"""What the fans really do while the cooling test asks them for a speed."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC
from test_cooling_checked import Script

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling import CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    SpeedCheck,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.measure.cooling_store import load_cooling, save_cooling

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), (("cpu",),), (25.0, 50.0), everyday_s=0)


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
    spins_from: Mapping[str, float] | None = None,
    earlier: CoolingResult | None = None,
    make_check: Callable[[CoolingResult], SpeedCheck] | None = None,
) -> CoolingResult:
    test = CoolingTest(
        pc,
        pc,
        plan,
        limits,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        spins_from=spins_from or {},
    )
    return test.run(lambda progress: None, lambda: False, None, make_check)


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
    pc = SimulatedPC(parts={**PARTS, "drive": drive}, cooler_s=20, guard_band_c=None)
    plan = replace(PLAN, percents=(25.0,), longest_step_s=1200)
    result = run(pc, plan, {**LIMITS, "drive": 54.5})
    assert [left.sensor for left in result.left_out] == ["drive"]
    assert not open_steps(plan, result)


# What the sound test knows


def weak() -> SimulatedPC:
    """Its exhaust stops below 45%."""
    return SimulatedPC(stops_below={"rear": 45}, starts_at={"rear": 60})


QUICK = replace(PLAN, percents=(40.0,))


def test_no_step_is_slower_than_a_fan_is_known_to_spin() -> None:
    pc = weak()
    stopped: list[float] = []
    pc.on_read = lambda: stopped.append(pc.now) if pc.rpm("rear") == 0 else None
    result = run(pc, QUICK, spins_from={"rear": 45, "front": 20})
    assert not stopped and not result.notes
    step = at(result, "rear", 40)
    assert (step.percents["rear"], step.rpm["rear"]) == (45, 675)
    assert at(result, "front", 40).percents["front"] == 40
    # The plan's speed counts as done.
    assert not open_steps(QUICK, result)


def test_two_speeds_that_become_the_same_are_measured_once() -> None:
    pc = SimulatedPC()
    result = run(pc, spins_from={"rear": 55})
    assert [event for event in pc.events if event.startswith("rear")] == [
        "rear 55",
        "rear 100",
    ]
    slow = at(result, "rear", 25)
    assert replace(slow, asked=50.0) == at(result, "rear", 50)
    assert slow.percents["rear"] == 55
    assert not open_steps(PLAN, result)
    model = CoolingModel(result.steps, result.left_out)
    assert model.slowest("rear") == 55 and model.knows("rear", ("cpu",))


def test_the_same_speed_is_not_tried_again_if_it_got_too_warm() -> None:
    cpu = replace(PARTS["cpu"], fans={"rear": 0.8})
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, guard_band_c=None)
    result = run(pc, limits={**LIMITS, "cpu": 72.5}, spins_from={"rear": 55})
    assert [event for event in pc.events if event.startswith("rear")] == [
        "rear 55",
        "rear 100",
        "rear 78",
        "rear 100",
    ], "not 55 again, but halfway to full speed"
    left = [(one.fan, one.percent, one.why) for one in result.left_out]
    assert ("rear", 25, "too-warm") in left and ("rear", 50, "too-warm") in left
    assert not open_steps(PLAN, result)


def test_a_fan_that_only_spins_at_full_speed_has_a_step_all_the_same() -> None:
    result = run(SimulatedPC(), QUICK, spins_from={"rear": 100})
    assert at(result, "rear", 40).percents["rear"] == 100
    assert not open_steps(QUICK, result)


def test_the_check_tries_no_speed_at_which_a_fan_stands_still() -> None:
    """Such as that of a fan that the sound test does not know, and that had stopped in
    its step."""
    check = Script({"front": 40.0, "rear": 40.0, "floor": 0.0})
    result = run(weak(), QUICK, spins_from={"rear": 45}, make_check=check.make)
    (step,) = result.checks
    assert step.percents == {"front": 40, "rear": 45, "floor": 25}
    assert result.checked == step.percents
