from collections.abc import Callable, Mapping
from dataclasses import fields, replace
from pathlib import Path

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    TemperatureLog,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.measure.cooling_store import load_cooling, save_cooling

LIMITS = {"cpu": 75.0, "gpu": 85.0, "ram": 80.0}
"""The exhaust at 25% is too warm for the processor."""
PLAN = CoolingTestPlan(tuple(FANS), (("cpu",), ("gpu",)), everyday_s=60)


def build(
    pc: SimulatedPC,
    earlier: CoolingResult | None = None,
    plan: CoolingTestPlan = PLAN,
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


def never() -> bool:
    return False


def ignore(progress: CoolingProgress) -> None:
    pass


def stop_in(message: str, limits: Mapping[str, float] = LIMITS) -> CoolingResult:
    """What is left of a test that was stopped in this step."""
    seen: list[str] = []
    test = build(SimulatedPC(), limits=limits)
    with pytest.raises(CoolingTestError) as caught:
        test.run(lambda now: seen.append(now.message), lambda: message in seen)
    assert caught.value.result is not None
    return caught.value.result


def speeds(result: CoolingResult) -> list[tuple[object, ...]]:
    """What was measured or left out, but for full speed."""
    measured = [(s.loads, s.fan, s.asked) for s in result.steps if s.fan is not None]
    left = [(one.loads, one.fan, one.percent) for one in result.left_out]
    return sorted([*measured, *left], key=str)


def refused(
    earlier: CoolingResult, pc: SimulatedPC, plan: CoolingTestPlan = PLAN
) -> str:
    with pytest.raises(CoolingTestError) as caught:
        build(pc, earlier, plan).run(ignore, never)
    assert caught.value.result is None
    assert not any(event.startswith("start") for event in pc.events)
    assert "new cooling test" in str(caught.value)
    return str(caught.value)


@pytest.fixture(scope="module")
def whole() -> CoolingResult:
    return build(SimulatedPC()).run(ignore, never)


def test_every_finished_step_is_saved_and_can_be_gone_on_from(
    tmp_path: Path, whole: CoolingResult
) -> None:
    path = tmp_path / "cooling.json"
    saved: list[CoolingResult] = []

    def save(result: CoolingResult) -> None:
        save_cooling(result, path)
        saved.append(load_cooling(path))

    build(SimulatedPC()).run(ignore, never, save)
    assert [len(one.steps) for one in saved[:4]] == [0, 1, 2, 3]
    assert len(saved[0].everyday.values["cpu"]) == 60
    assert not open_steps(saved[-1].plan, saved[-1])
    for one in saved:
        result = build(SimulatedPC(), one, one.plan).run(ignore, never)
        assert speeds(result) == speeds(whole)
        assert len(result.everyday.values["cpu"]) == 60


def test_only_what_is_missing_is_measured() -> None:
    earlier = stop_in("CPU load, Floor intake at 25%")
    pc = SimulatedPC()
    result = build(pc, earlier).run(ignore, never)
    assert pc.events == [
        "begin 100",
        "start cpu",
        *("floor 25", "floor 100"),
        "stop",
        "start gpu",
        *("front 25", "front 50", "front 100"),
        *("rear 25", "rear 50", "rear 100"),
        *("floor 25", "floor 100"),
        *("stop", "stop", "end"),
    ]
    assert not any("stopped early" in note for note in result.notes)


def test_finished_loads_do_not_run_again() -> None:
    earlier = stop_in("GPU load, Floor intake at 25%")
    pc = SimulatedPC()
    build(pc, earlier).run(ignore, never)
    assert [e for e in pc.events if e.startswith("start")] == ["start gpu"]


def test_a_warmer_room_does_not_count_as_a_warmer_fan() -> None:
    high = {**LIMITS, "cpu": 90.0}
    whole = build(SimulatedPC(), limits=high).run(ignore, never)
    earlier = stop_in("CPU load, Exhaust at 50%", high)
    result = build(SimulatedPC(room=26), earlier, limits=high).run(ignore, never)
    assert {step.part for step in result.steps} == {0, 1}
    before, after = CoolingModel(whole.steps), CoolingModel(result.steps)
    for fan in FANS:
        for sensor in PARTS:
            expected = before.effect(fan, sensor, 25).degrees
            found = after.effect(fan, sensor, 25).degrees
            assert found == pytest.approx(expected, abs=0.6)
    # What matters for a limit is the warmer room.
    full = dict.fromkeys(FANS, 100.0)
    assert after.temperature("cpu", full) == pytest.approx(
        before.temperature("cpu", full) + 4, abs=0.5
    )


def test_stopped_twice() -> None:
    earlier = stop_in("CPU load, Exhaust at 50%")
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        build(SimulatedPC(), earlier).run(
            lambda now: seen.append(now.message),
            lambda: "GPU load, Front intakes at 50%" in seen,
        )
    assert caught.value.result is not None
    result = build(SimulatedPC(), caught.value.result).run(ignore, never)
    assert {step.part for step in result.steps} == {0, 1, 2}
    assert len(speeds(result)) == len(set(speeds(result))) == 2 * 3 * 2


def test_progress_goes_on_where_it_stopped() -> None:
    earlier = stop_in("GPU load, Front intakes at 50%")
    seen: list[CoolingProgress] = []
    build(SimulatedPC(), earlier).run(seen.append, never)
    assert {now.total for now in seen if now.total} == {16}
    first = next(now for now in seen if now.stage == "load-rise")
    # Full speed is measured again, so that step does not count yet.
    assert first.done == 8 + 1
    assert seen[-1].done == 16


def test_everyday_use_is_recorded_if_there_is_none() -> None:
    earlier = stop_in("CPU load, Exhaust at 50%")
    empty = replace(earlier, everyday=TemperatureLog(1.0, {}))
    result = build(SimulatedPC(), empty).run(ignore, never)
    assert len(result.everyday.values["cpu"]) == 60


@pytest.fixture(scope="module")
def stopped() -> CoolingResult:
    return stop_in("CPU load, Exhaust at 50%")


def test_other_fans_are_refused(
    stopped: CoolingResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    fewer = replace(PLAN, fans=("front", "rear"))
    assert "Different fans" in refused(stopped, SimulatedPC(), fewer)
    monkeypatch.setitem(FANS, "rear", "Radiator")
    text = refused(stopped, SimulatedPC())
    assert '"Exhaust"' in text and '"Radiator"' in text


def test_other_sensors_are_refused(stopped: CoolingResult) -> None:
    renamed = {**PARTS, "cpu": replace(PARTS["cpu"], name="Core #5")}
    text = refused(stopped, SimulatedPC(parts=renamed))
    assert '"CPU"' in text and '"Core #5"' in text
    more = {**PARTS, "new": Part("Pump", {}, {}, {})}
    assert "Pump" in refused(stopped, SimulatedPC(parts=more))
    changed = replace(stopped, names={**stopped.names, "old": "Old card"})
    limited = replace(changed, limits={**stopped.limits, "old": 80})
    assert "Old card" in refused(limited, SimulatedPC())


def test_sensors_that_were_only_measured_may_change(stopped: CoolingResult) -> None:
    changed = replace(stopped, names={**stopped.names, "old": "Old card"})
    more = {**PARTS, "new": Part("Board", {}, {}, {}, guarded=False)}
    result = build(SimulatedPC(parts=more), changed).run(ignore, never)
    assert result.names == stopped.names


def test_other_loads_are_refused(stopped: CoolingResult) -> None:
    assert "loads" in refused(stopped, SimulatedPC(can=["cpu", "ram"]))


def test_a_file_that_cannot_be_written_does_not_end_the_test(
    whole: CoolingResult,
) -> None:
    def fail(result: CoolingResult) -> None:
        raise OSError("disk full")

    result = build(SimulatedPC()).run(ignore, never, fail)
    assert speeds(result) == speeds(whole)
    (note,) = [note for note in result.notes if "saved" in note]
    assert "disk full" in note


def test_a_saved_result_does_not_change_afterwards() -> None:
    saved: list[CoolingResult] = []
    keep: Callable[[CoolingResult], None] = saved.append
    build(SimulatedPC()).run(ignore, never, keep)
    assert len(saved[0].steps) == 0 and len(saved[1].steps) == 1


@pytest.mark.parametrize("share", [0.7, 0.5, 0.35])
@pytest.mark.parametrize("stopped_in", ["CPU load, Exhaust at 50%", None])
def test_a_cpu_load_that_was_lowered_in_another_way_does_not_go_on(
    share: float, stopped_in: str | None
) -> None:
    """Half of the threads heated a processor far more than half of the time does."""
    earlier = (
        stop_in(stopped_in) if stopped_in else build(SimulatedPC()).run(ignore, never)
    )
    steps = [
        replace(step, shares={"cpu": share}, pauses=False)
        if isinstance(step, MeasuredStep) and "cpu" in step.loads
        else step
        for step in earlier.steps
    ]
    pc = SimulatedPC()
    with pytest.raises(CoolingTestError, match="lowered the CPU load in another way"):
        build(pc, replace(earlier, steps=steps)).run(ignore, never)
    assert "start cpu" not in pc.events


def test_a_test_begun_with_version_0_0_2_goes_on() -> None:
    """It knew only full loads, and did not write down how much of them ran."""
    earlier = stop_in("GPU load, Exhaust at 50%")
    known = [field.name for field in fields(CoolingStep)]
    steps = [
        CoolingStep(**{name: getattr(step, name) for name in known})
        for step in earlier.steps
    ]
    result = build(SimulatedPC(), replace(earlier, steps=steps)).run(ignore, never)
    assert [*result.steps[: len(steps)]] == steps
    assert not open_steps(PLAN, result)
