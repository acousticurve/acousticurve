"""A load that is too much for a PC, even with all of its fans at full speed."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    Load,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_store import load_cooling, save_cooling

LIMITS = {"cpu": 85.0, "gpu": 80.0, "ram": 65.0}
LOADS: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
PLAN = CoolingTestPlan(tuple(FANS), LOADS, (40.0,), everyday_s=0)


def pc_with(cpu: float, room: float = 22) -> SimulatedPC:
    """Whose processor gets this much warmer than the room under a full load."""
    part = replace(PARTS["cpu"], chip={"cpu": cpu / 2}, cooler={"cpu": cpu / 2})
    return SimulatedPC(parts={**PARTS, "cpu": part}, room=room)


def build(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    earlier: CoolingResult | None = None,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingTest:
    return CoolingTest(
        pc,
        pc,
        plan,
        limits,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        has_gpu=False,
    )


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    earlier: CoolingResult | None = None,
) -> CoolingResult:
    return build(pc, plan, earlier).run(lambda progress: None, lambda: False)


@pytest.mark.parametrize(
    ("degrees", "shares"),
    [(50, [1]), (60, [1, 0.7]), (90, [1, 0.7, 0.5]), (140, [1, 0.7, 0.5, 0.35])],
)
def test_a_load_that_gets_too_hot_is_lowered(
    degrees: float, shares: Sequence[float]
) -> None:
    pc = pc_with(degrees)
    result = run(pc)
    assert pc.shares == [*shares, 1]
    assert result.load_share == shares[-1]
    assert not open_steps(result.plan, result)
    steps = [step for step in result.steps if step.loads == ("cpu",)]
    assert len(steps) == 5, "none of a load that was too much"
    # At 100%, and so with room for what slower fans do.
    assert steps[0].temperatures["cpu"] == pytest.approx(
        22 + degrees * shares[-1], abs=0.4
    )
    assert len(result.load_rises) == 2
    notes = [note for note in result.notes if "% of the full load" in note]
    assert len(notes) == (len(shares) > 1)
    if notes:
        assert notes[0].startswith("CPU load") and f"{shares[-1]:.0%}" in notes[0]


def test_the_pc_cools_down_before_the_load_starts_again() -> None:
    pc = pc_with(60)
    stops: list[float] = []

    def watch() -> None:
        if not pc.active:
            stops.append(sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = watch
    result = run(pc)
    assert pc.events[:5] == ["begin 100", "start cpu", "stop", "start cpu", "front 40"]
    rise = result.load_rises[0].values["cpu"]
    assert rise[:30].max() < 26
    assert max(stops) < 85


def test_a_load_that_is_always_too_much_is_left_out() -> None:
    pc = pc_with(200)
    seen: list[CoolingProgress] = []
    result = build(pc).run(seen.append, lambda: False)
    assert pc.shares == [1, 0.7, 0.5, 0.35, 1]
    assert result.plan.loads == (("gpu",),)
    assert {step.loads for step in result.steps} == {("gpu",)}
    assert result.load_share == 1, "of what was measured"
    assert not open_steps(result.plan, result)
    (note,) = result.notes
    assert note.startswith("CPU load: left out") and "35%" in note
    assert (seen[-1].done, seen[-1].total) == (5, 5)


def test_nothing_is_left_when_every_load_is_too_much() -> None:
    pc = pc_with(200)
    with pytest.raises(CoolingTestError, match="35%") as caught:
        run(pc, replace(PLAN, loads=(("cpu",),)))
    assert caught.value.ended_by == "heat" and caught.value.result is None
    assert pc.events[-2:] == ["stop", "end"]


def test_a_part_that_was_warm_before_does_not_lower_the_load() -> None:
    """The load has nothing to do with it."""
    board = Part("Board", {}, {}, {}, always=30)
    pc = SimulatedPC(parts={**PARTS, "board": board})

    def warm_up() -> None:
        pc.stuck["board"] = 76

    pc.at[pc.now + 100] = warm_up
    result = build(pc, limits={**LIMITS, "board": 82}).run(
        lambda progress: None, lambda: False
    )
    assert result.load_share == 1 and not result.notes


def stopped_at(message: str, pc: SimulatedPC) -> CoolingResult:
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(lambda now: seen.append(now.message), lambda: message in seen)
    assert caught.value.result is not None
    return caught.value.result


def test_a_test_goes_on_with_the_share_it_had(tmp_path: Path) -> None:
    save_cooling(stopped_at("CPU load, Exhaust at 40%", pc_with(60)), tmp_path / "a")
    earlier = load_cooling(tmp_path / "a")
    assert earlier.load_share == 0.7
    pc = pc_with(60)
    result = run(pc, earlier.plan, earlier)
    assert pc.shares == [0.7, 1]
    assert result.load_share == 0.7
    assert not open_steps(result.plan, result)


def test_a_share_that_has_become_too_much_begins_that_load_afresh() -> None:
    """Steps under different loads do not compare."""
    earlier = stopped_at("CPU load, Exhaust at 40%", pc_with(60))
    pc = pc_with(60, room=37)
    seen: list[CoolingProgress] = []
    result = build(pc, earlier.plan, earlier).run(seen.append, lambda: False)
    assert seen[-1].done == seen[-1].total == 10
    assert pc.shares[:2] == [0.7, 0.5]
    steps = [step for step in result.steps if step.loads == ("cpu",)]
    assert {step.part for step in steps} == {1}
    assert [step.fan for step in steps] == [None, "front", "rear", "floor", None]
    assert result.load_share == 0.5
    (note,) = [note for note in result.notes if "before the test was stopped" in note]
    assert note.startswith("CPU load: ") and "CPU came close to its limit" in note


def test_notes_on_steps_that_no_longer_count_are_gone() -> None:
    earlier = stopped_at("CPU load, Exhaust at 40%", pc_with(60))
    old = "CPU load, Front intakes at 40%: the load kept changing."
    kept = "GPU load, Front intakes at 40%: the load kept changing."
    earlier = replace(earlier, notes=(*earlier.notes, old, kept))
    pc = pc_with(60, room=37)
    result = run(pc, earlier.plan, earlier)
    assert kept in result.notes and old not in result.notes


def test_a_test_in_one_go_measures_nothing_again() -> None:
    assert not any("measured again" in note for note in run(pc_with(60)).notes)
