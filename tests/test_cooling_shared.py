"""The cooling test with all fans slowed together first."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import groupby, pairwise

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, SimulatedPC

from acousticurve.analysis import FanResult, StepResult
from acousticurve.curves.effects import CoolingModel
from acousticurve.curves.speeds import usable_speeds
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_together import compared_with, is_shared

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
"""Far from all of them: the processor gets to 67 degrees at 100%, 70 at 80% and 73 at
60%."""
PLAN = replace(CoolingTestPlan.quick(tuple(FANS), everyday_s=60), loads=(("cpu",),))


def build(
    pc: SimulatedPC,
    cpu: float = 90.0,
    plan: CoolingTestPlan = PLAN,
    earlier: CoolingResult | None = None,
    spins_from: Mapping[str, float] | None = None,
) -> CoolingTest:
    """cpu: the processor's limit."""
    return CoolingTest(
        pc,
        pc,
        plan,
        {**LIMITS, "cpu": cpu},
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        spins_from=spins_from or {},
        has_gpu=False,
    )


def run(
    pc: SimulatedPC,
    cpu: float = 90.0,
    plan: CoolingTestPlan = PLAN,
    spins_from: Mapping[str, float] | None = None,
) -> CoolingResult:
    test = build(pc, cpu, plan, spins_from=spins_from)
    return test.run(lambda now: None, lambda: False)


def unguarded() -> SimulatedPC:
    """The overheat protection would hold the fans of a warm step."""
    return SimulatedPC(guard_band_c=None)


def speeds(steps: Sequence[CoolingStep]) -> list[tuple[float, ...]]:
    return [tuple(step.percents[fan] for fan in FANS) for step in steps]


def test_one_fan_at_a_time_is_slowed_further_than_the_others() -> None:
    pc = SimulatedPC()
    result = run(pc)
    assert speeds(result.steps) == [
        (100, 100, 100),
        (60, 60, 60),
        (30, 60, 60),
        (60, 30, 60),
        (60, 60, 30),
        (60, 60, 60),
    ]
    assert [step.asked for step in result.steps] == [100, 60, 40, 40, 40, 60]
    for one in result.steps:
        assert one.temperatures == pytest.approx(
            pc.steady(one.loads, one.percents), abs=0.4
        )
    assert not open_steps(PLAN, result) and not result.notes
    first = pc.events.index("front 80")
    assert pc.events[first : first + 6] == [
        *("front 80", "rear 80", "floor 80"),
        *("front 60", "rear 60", "floor 60"),
    ], "80% is only passed through, as there is room for 60%"


def test_the_others_run_faster_where_there_is_less_room() -> None:
    result = run(unguarded(), cpu=79)
    assert speeds(result.steps) == [
        (100, 100, 100),
        (80, 80, 80),
        (40, 80, 80),
        (80, 40, 80),
        (80, 80, 40),
        (80, 80, 80),
    ]


def test_the_faster_speed_of_the_full_test_decides_on_the_room() -> None:
    """At 25% a fan may get a part too warm: at 50% it still tells what it does."""
    plan = replace(PLAN, percents=(25.0, 50.0))
    result = run(unguarded(), cpu=77, plan=plan)
    assert result.steps[-1].percents == dict.fromkeys(FANS, 80.0)
    own = {(step.fan, step.percents[step.fan]) for step in result.steps if step.fan}
    assert ("rear", 50) in own
    assert not open_steps(plan, result)


def test_without_room_the_others_stay_at_full_speed() -> None:
    result = run(unguarded(), cpu=71.5)
    assert speeds(result.steps) == [
        (100, 100, 100),
        (80, 80, 80),
        (40, 100, 100),
        (100, 40, 100),
        (100, 100, 40),
        (100, 100, 100),
    ]
    assert not open_steps(PLAN, result)


def test_a_shared_speed_that_gets_a_part_too_warm_ends_at_once() -> None:
    cpu = replace(PARTS["cpu"], fans={"front": 0.7, "rear": 0.9})
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, guard_band_c=None)
    seen: list[float] = []
    pc.on_read = lambda: seen.append(pc.room + sum(pc.heat["cpu"]))
    result = run(pc, cpu=70.5)
    assert not any(map(is_shared, result.steps))
    assert result.steps[-1].percents == dict.fromkeys(FANS, 100.0)
    assert max(seen) < 73, "it ends 1.5 degrees above the limit"
    assert not open_steps(PLAN, result)


@pytest.mark.parametrize(("limit", "tried"), [(64.5, False), (65.5, True)])
def test_all_fans_stay_at_full_speed_if_a_part_is_close_to_its_limit(
    limit: float, tried: bool
) -> None:
    """The card gets to 64 degrees at 100%. A processor would get less load."""
    pc = unguarded()
    seen: set[float] = set()
    pc.on_read = lambda: seen.update(pc.percent.values())
    plan = replace(PLAN, loads=(("gpu",),))
    limits = {**LIMITS, "gpu": limit}
    test = CoolingTest(pc, pc, plan, limits, pc.clock, pc.sleep, FakeMeter())
    result = test.run(lambda now: None, lambda: False)
    assert (80 in seen) is tried
    assert not open_steps(plan, result)


def test_heat_that_full_speed_does_not_stop_ends_the_test_at_once() -> None:
    """Also while all fans are slowed together. The part could pass its limit if it got
    more time under load."""
    pc = unguarded()
    left_80: list[float] = []

    def warm_spell() -> None:
        if 80 in pc.percent.values():
            pc.room = 31
        elif pc.room > 22:
            left_80.append(pc.now)
            pc.room = 40

    pc.on_read = warm_spell
    with pytest.raises(CoolingTestError) as caught:
        run(pc, cpu=78)
    assert left_80 and caught.value.ended_by == "heat"
    assert pc.started and not pc.active
    assert left_80[-1] - left_80[0] < 60


def test_a_stop_before_the_first_step_was_checked_is_told() -> None:
    """Another program ran only during that step, and nothing is left to measure."""
    pc = unguarded()

    def disturb() -> None:
        slowed = any(percent < 100 for percent in pc.percent.values())
        alone = pc.active and not slowed and 80 not in seen_percents
        seen_percents.update(pc.percent.values())
        pc.extra_w = {"cpu": 60.0} if alone else {}

    seen_percents: set[float] = set()
    pc.on_read = disturb
    seen: list[CoolingProgress] = []
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(
            seen.append,
            lambda: (
                any(now.message.endswith("at 60% again") for now in seen)
                and seen[-1].message.startswith("CPU load, all fans at 100%")
            ),
        )
    result = caught.value.result
    assert result is not None and not open_steps(PLAN, result)
    assert any("less reliable" in note for note in result.notes)


def test_a_fan_that_cannot_run_slower_than_the_others_is_measured_faster() -> None:
    """It would show nothing at 55% while they run at 60%."""
    result = run(SimulatedPC(), spins_from={"rear": 55.0, "floor": 45.0})
    own = {step.fan: step.percents for step in result.steps if step.fan}
    assert own["rear"] == {"front": 60, "rear": 100, "floor": 60}
    assert own["floor"] == {"front": 60, "rear": 60, "floor": 45}
    model = CoolingModel(result.steps, result.left_out)
    assert model.slowest("rear") == pytest.approx(50)
    assert model.effect("rear", "cpu", 60).degrees == pytest.approx(4, abs=0.7)


@pytest.mark.parametrize("percent", [50.0, 55.0])
def test_a_fan_without_an_rpm_keeps_the_speeds_at_which_it_was_heard(
    percent: float,
) -> None:
    """The shared 60% does not limit its curve."""
    pc = SimulatedPC(no_rpm={"rear"})
    result = run(pc, spins_from={"rear": percent})
    ran = {step.percents["rear"] for step in result.steps if step.fan == "rear"}
    assert ran == {50.0 if percent == 50 else 100.0}
    heard = [
        StepResult(float(p), None, -60 + p / 3, 1, p < percent, True, [], [])
        for p in range(20, 101, 5)
    ]
    fan = FanResult("Rear", "rear", heard, [], [], [], [], [])
    slowest = CoolingModel(result.steps, result.left_out).slowest("rear")
    assert usable_speeds(fan, slowest).quiet == percent


def test_no_fan_runs_slower_than_it_spins() -> None:
    result = run(SimulatedPC(), spins_from={"rear": 85.0})
    assert all(step.percents["rear"] >= 85 for step in result.steps)


def test_a_fan_that_gets_a_part_too_warm_is_tried_halfway_to_the_others() -> None:
    cpu = replace(PARTS["cpu"], fans={"rear": 1.3})
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, guard_band_c=None)
    result = run(pc, cpu=84)
    (left,) = result.left_out
    assert (left.fan, left.percent, left.sensor) == ("rear", 40, "cpu")
    assert left.percents == {"front": 80, "rear": 40, "floor": 80}
    assert left.reached_c == 85.5
    (step,) = [step for step in result.steps if step.fan == "rear"]
    assert (step.percents["rear"], step.asked) == (60, 40)
    assert not open_steps(PLAN, result)


def left_out(rear: float, others: float) -> CoolingResult:
    """A test that was stopped after the exhaust got the processor too warm."""
    result = run(unguarded())
    speeds = {**dict.fromkeys(FANS, others), "rear": rear}
    left = LeftOutStep(("cpu",), "rear", 40, "too-warm", "cpu", speeds, 88)
    return replace(result, steps=result.steps[:2], left_out=(left,))


def tried(earlier: CoolingResult, cpu: float) -> list[tuple[float, float]]:
    """The speeds of the exhaust and of the front fan, when the test goes on."""
    test = build(unguarded(), cpu, earlier=earlier)
    result = test.run(lambda now: None, lambda: False)
    assert not open_steps(PLAN, result)
    return [
        (step.percents["rear"], step.percents["front"])
        for step in result.steps
        if step.fan == "rear"
    ]


def test_a_test_that_goes_on_tries_halfway_beside_the_same_others() -> None:
    assert tried(left_out(rear=30, others=60), cpu=90) == [(45, 60)]


def test_too_warm_beside_slower_others_is_not_too_warm_beside_faster_ones() -> None:
    """With the limit at 71.5 there is no room for others at 60 or 80% any more."""
    assert tried(left_out(rear=30, others=60), cpu=71.5) == [(40, 100)]
    assert tried(left_out(rear=40, others=100), cpu=71.5) == [(70, 100)]


def test_every_load_starts_with_all_fans_at_full_speed() -> None:
    pc = SimulatedPC()
    plan = replace(PLAN, loads=(("cpu",), ("gpu",)))
    result = run(pc, plan=plan)
    starts = [at for at, event in enumerate(pc.events) if event.startswith("start")]
    for at in starts:
        latest = {
            fan: next(e for e in reversed(pc.events[:at]) if e.startswith(fan))
            if any(e.startswith(fan) for e in pc.events[:at])
            else f"{fan} 100"
            for fan in FANS
        }
        assert set(latest.values()) == {f"{fan} 100" for fan in FANS}
    assert len(result.steps) == 2 * 6


def test_a_room_that_got_warmer_does_not_end_the_test() -> None:
    """The last step only shows the drift, and all fans may be too slow for it now."""
    pc = unguarded()

    def warm() -> None:
        if "floor 30" in pc.events and pc.percent["floor"] == 60:
            pc.room = 32

    pc.on_read = warm
    result = run(pc, cpu=81.5)
    assert len(result.steps) == 5
    (note,) = result.notes
    assert "all fans at 60%" in note and "warmer" in note
    assert not open_steps(PLAN, result)


def test_the_room_of_the_last_step_is_compared_with_the_shared_speed() -> None:
    pc = SimulatedPC()

    def warm() -> None:
        if "floor 30" in pc.events:
            pc.room = 25

    pc.on_read = warm
    (note,) = [note for note in run(pc).notes if "at the end" in note]
    assert note.endswith(
        "were warmer at the end than at the start with the same fan speeds. The room "
        "may have changed."
    )
    assert all(part in note for part in ("the CPU", "the GPU"))


def test_a_disturbed_shared_step_is_not_built_on() -> None:
    pc = SimulatedPC()
    since: list[float] = []

    def disturb() -> None:
        slow = all(percent < 100 for percent in pc.percent.values())
        # Another program that keeps doing more.
        since.append(pc.now) if slow else since.clear()
        pc.extra_w = {"cpu": 0.15 * (since[-1] - since[0])} if slow else {}

    pc.on_read = disturb
    result = run(pc)
    assert result.steps[-1].percents == dict.fromkeys(FANS, 100.0)
    assert not any(
        is_shared(step) and step.power_change != "disturbed" for step in result.steps
    )
    own = [step for step in result.steps if step.fan]
    assert all(sorted(step.percents.values()) == [40, 100, 100] for step in own)


def test_a_stopped_test_finds_its_shared_speed_again() -> None:
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        build(SimulatedPC()).run(
            lambda now: seen.append(now.message),
            lambda: "CPU load, Exhaust at 30%" in seen,
        )
    earlier = caught.value.result
    assert earlier is not None
    assert open_steps(PLAN, earlier) == {("cpu",): {"rear": [40], "floor": [40]}}
    pc = SimulatedPC(room=26)
    result = build(pc, earlier=earlier).run(lambda now: None, lambda: False)
    assert not open_steps(PLAN, result)
    later = [step for step in result.steps if step.part == 1]
    assert speeds(later) == [
        (100, 100, 100),
        (60, 60, 60),
        (60, 30, 60),
        (60, 60, 30),
        (60, 60, 60),
    ]
    for step in later[2:4]:
        assert compared_with(result.steps, step) is later[1]


def test_progress_counts_the_shared_speeds_and_never_goes_back() -> None:
    for cpu in (90.0, 79.0, 75.0):
        seen: list[CoolingProgress] = []
        build(unguarded(), cpu).run(seen.append, lambda: False)
        texts = [text for text, _ in groupby(now.message for now in seen)]
        assert "CPU load, all fans at 80%" in texts
        during = [now for now in seen if now.stage == "shared"]
        assert {now.message for now in during} <= {
            "CPU load, all fans at 80%",
            "CPU load, all fans at 60%",
        }
        assert all(now.fan is None for now in during)
        shares = [now.done / now.total for now in seen if now.total]
        assert all(b >= a - 0.03 for a, b in pairwise(shares))
        assert seen[-1].done == seen[-1].total
        left = [now.seconds_left or 0 for now in seen]
        assert left == sorted(left, reverse=True) and left[-1] == 0


def test_a_plan_from_before_runs_as_it_did() -> None:
    result = run(SimulatedPC(), plan=replace(PLAN, shared=()))
    assert not any(map(is_shared, result.steps)) and len(result.steps) == 5
