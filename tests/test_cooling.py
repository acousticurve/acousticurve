import logging
from collections.abc import Callable, Mapping
from dataclasses import replace

import numpy as np
import pytest
from cooling_pc import FANS, PARTS, SimulatedPC

from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
)

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(
    ("front", "rear", "floor"),
    loads=(("cpu",),),
    percents=(25.0, 100.0),
    everyday_s=60,
)


def build(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingTest:
    return CoolingTest(pc, pc, plan, limits, pc.clock, pc.sleep)


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingResult:
    return build(pc, plan, limits).run(lambda progress: None, lambda: False)


def fails(pc: SimulatedPC, plan: CoolingTestPlan = PLAN) -> str:
    """What the user is told. The PC must be back to normal."""
    with pytest.raises(CoolingTestError) as caught:
        run(pc, plan)
    assert pc.events[-2:] == ["stop", "end"]
    return str(caught.value)


def step(result: CoolingResult, **percents: float) -> CoolingStep:
    wanted = {fan: percents.get(fan, 100.0) for fan in FANS}
    return next(s for s in result.steps if s.percents == wanted)


def later(pc: SimulatedPC, seconds: float, action: Callable[[], None]) -> None:
    pc.at[pc.now + seconds] = action


def test_each_fan_is_measured_against_every_temperature() -> None:
    pc = SimulatedPC()
    result = run(pc, replace(PLAN, loads=(("cpu",), ("gpu", "ram"))))
    assert len(result.steps) == 2 * (1 + 3 * 2 + 1)
    for one in result.steps:
        assert one.settled
        assert one.temperatures == pytest.approx(
            pc.steady(one.loads, one.percents), abs=0.4
        )
    assert result.names == {key: part.name for key, part in PARTS.items()}
    assert result.limits == LIMITS


def test_a_fan_that_cools_nothing_shows_no_difference() -> None:
    result = run(SimulatedPC())
    full = result.steps[0].temperatures
    assert step(result, floor=25).temperatures == pytest.approx(full, abs=0.4)
    assert step(result, rear=25).temperatures["ram"] - full["ram"] > 3


def test_order_of_a_whole_test() -> None:
    pc = SimulatedPC()
    run(pc)
    assert pc.events == [
        "begin 100",
        "start cpu",
        *("front 25", "front 100", "rear 25", "rear 100", "floor 25", "floor 100"),
        "stop",
        "stop",
        "end",
    ]


def test_everyday_use_is_recorded_on_the_users_own_curves() -> None:
    pc = SimulatedPC()
    begun_after: list[bool] = []
    pc.on_read = lambda: begun_after.append("begin 100" in pc.events)
    result = run(pc)
    assert begun_after.index(True) in (60, 61)
    assert result.everyday.interval_s == 1.0
    assert {len(values) for values in result.everyday.values.values()} == {60}


def test_everyday_recording_can_be_cut_short() -> None:
    pc = SimulatedPC()
    test = build(pc, replace(PLAN, everyday_s=1800))
    later(pc, 100, test.skip_everyday)
    result = test.run(lambda progress: None, lambda: False)
    assert 98 <= len(result.everyday.values["cpu"]) <= 101
    assert len(result.steps) == 8


def test_load_rise_starts_30_seconds_before_the_load() -> None:
    result = run(SimulatedPC(), replace(PLAN, loads=(("cpu",), ("gpu",))))
    assert len(result.load_rises) == 2
    for rise, sensor, warmer in zip(
        result.load_rises, ("cpu", "gpu"), (20, 12), strict=True
    ):
        values = rise.values[sensor]
        # The load before it has cooled down by then.
        assert np.ptp(values[:30]) < 1
        assert values[50] - values[29] > 0.9 * warmer
        assert values[-120:].mean() == pytest.approx(values[-1], abs=0.4)


def test_a_step_ends_when_its_time_is_up() -> None:
    pc = SimulatedPC(cooler_s=900)
    result = run(pc, replace(PLAN, longest_step_s=200))
    assert not result.steps[0].settled
    assert len(result.load_rises[0].values["cpu"]) == 230


def test_loads_would_end_by_themselves_only_after_the_test() -> None:
    pc = SimulatedPC(cooler_s=900)
    result = run(pc, replace(PLAN, longest_step_s=200))
    assert len(result.steps) == 8
    assert pc.ends_at > pc.now


def test_a_step_that_gets_too_warm_is_left_out() -> None:
    pc = SimulatedPC()
    warm: list[float] = []

    def watch() -> None:
        if pc.percent["rear"] == 25:
            warm.append(sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = watch
    # 67 degrees with every fan at full speed, 74.5 with the exhaust at 25 %.
    result = run(pc, limits={**LIMITS, "cpu": 75})
    assert max(warm) == pytest.approx(73, abs=0.3)
    assert len(result.steps) == 7
    assert all(s.percents["rear"] == 100 for s in result.steps)
    assert pc.events.count("rear 100") == 1


def test_fans_run_at_full_speed_for_a_minute_after_a_warm_step() -> None:
    pc = SimulatedPC()
    changes: list[tuple[float, float, float]] = []

    def watch() -> None:
        now = (pc.percent["rear"], pc.percent["floor"])
        if not changes or changes[-1][1:] != now:
            changes.append((pc.now, *now))

    pc.on_read = watch
    run(pc, replace(PLAN, percents=(25.0,)), limits={**LIMITS, "cpu": 75})
    slow = next(i for i, change in enumerate(changes) if change[1] == 25)
    assert changes[slow + 1][1:] == (100, 100)
    assert changes[slow + 2][1:] == (100, 25)
    assert changes[slow + 2][0] - changes[slow + 1][0] == pytest.approx(60, abs=1.5)


def test_too_warm_at_full_speed_stops_the_test() -> None:
    pc = SimulatedPC()
    with pytest.raises(CoolingTestError, match="CPU"):
        run(pc, limits={**LIMITS, "cpu": 60})
    assert pc.events == ["begin 100", "start cpu", "stop", "end"]


def test_still_too_warm_after_the_minute_stops_the_test() -> None:
    pc = SimulatedPC()

    def heat_wave() -> None:
        if pc.percent["rear"] == 25:
            pc.room = 60

    pc.on_read = heat_wave
    assert "CPU" in fails(pc)
    assert pc.events[-3:] == ["rear 100", "stop", "end"]


def test_a_load_that_dies_stops_the_test() -> None:
    pc = SimulatedPC()

    def die() -> None:
        pc.active = ()

    later(pc, 800, die)
    assert "load" in fails(pc)


def test_a_load_that_cannot_start_stops_the_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc = SimulatedPC()

    def start(loads: object, seconds: float) -> None:
        raise OSError("no such file")

    monkeypatch.setattr(pc, "start", start)
    assert "could not start" in fails(pc)


def test_frozen_fancontrol_stops_the_test() -> None:
    pc = SimulatedPC()

    def freeze() -> None:
        if pc.percent["rear"] == 25:
            raise FanControlError("FanControl stopped answering.")

    pc.on_read = freeze
    assert fails(pc) == "FanControl stopped answering."


def test_fans_are_given_back_when_the_loads_do_not_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc = SimulatedPC()

    def stop() -> None:
        raise PermissionError

    monkeypatch.setattr(pc, "stop", stop)
    with pytest.raises(PermissionError):
        run(pc)
    assert pc.events[-1] == "end"


@pytest.mark.parametrize("seconds", [20, 75, 300, 700])
def test_cancelling_takes_effect_within_a_second(seconds: float) -> None:
    pc = SimulatedPC()
    stop_at = pc.now + seconds
    with pytest.raises(CoolingTestError, match="cancelled"):
        build(pc).run(lambda progress: None, lambda: pc.now >= stop_at)
    assert pc.now - stop_at <= 1
    assert pc.events[-2:] == ["stop", "end"]


def test_a_temperature_that_disappears_stops_the_test() -> None:
    pc = SimulatedPC()
    later(pc, 500, lambda: pc.missing.add("gpu"))
    assert "Graphics card" in fails(pc)


def test_a_short_gap_in_a_temperature_is_bridged() -> None:
    pc = SimulatedPC()
    later(pc, 20, lambda: pc.missing.add("gpu"))
    later(pc, 25, pc.missing.clear)
    result = run(pc)
    assert len(result.everyday.values["gpu"]) == 60
    assert np.all(np.isfinite(result.everyday.values["gpu"]))


def test_a_temperature_without_a_value_is_left_out_unless_it_has_a_limit() -> None:
    result = run(SimulatedPC(missing={"ram"}), limits={"cpu": 90, "gpu": 85})
    assert set(result.names) == {"cpu", "gpu"}
    assert "limit" in fails(SimulatedPC(missing={"ram"}))


def test_fancontrols_limit_counts_where_the_user_gave_none() -> None:
    result = run(SimulatedPC(), limits={"cpu": 80})
    assert result.limits == {"cpu": 80, "gpu": 90, "ram": 90}


def test_a_step_tells_the_speed_the_guard_held() -> None:
    result = run(SimulatedPC(guard_percent=55), replace(PLAN, percents=(25.0,)))
    assert result.steps[1].percents == {
        "front": pytest.approx(55),
        "rear": 100,
        "floor": 100,
    }


def test_drift_of_the_room_is_noted(caplog: pytest.LogCaptureFixture) -> None:
    pc = SimulatedPC()
    with caplog.at_level(logging.WARNING):
        run(pc)
        assert not caplog.records
        pc = SimulatedPC()

        def warmer_room() -> None:
            pc.room = 24

        later(pc, 1000, warmer_room)
        run(pc)
    assert any("CPU" in record.getMessage() for record in caplog.records)


def test_loads_the_pc_cannot_run_are_left_out() -> None:
    pc = SimulatedPC(can=["cpu", "ram"])
    run(pc, replace(PLAN, loads=(("cpu",), ("gpu",), ("cpu", "gpu"), ("cpu", "ram"))))
    started = [event for event in pc.events if event.startswith("start")]
    assert started == ["start cpu", "start cpu+ram"]
    assert "load" in fails(SimulatedPC(can=[]))


def test_a_pc_that_slept_stops_the_test() -> None:
    pc = SimulatedPC()

    def doze() -> None:
        pc.now += 3600

    later(pc, 700, doze)
    assert "sleep" in fails(pc)


def test_a_slow_reading_does_not_stretch_the_recording() -> None:
    pc = SimulatedPC()
    started = pc.now
    begun: list[float] = []

    def stall() -> None:
        pc.now += 10

    def watch() -> None:
        if "begin 100" in pc.events:
            begun.append(pc.now)

    later(pc, 20, stall)
    pc.on_read = watch
    result = run(pc)
    assert len(result.everyday.values["cpu"]) == 60
    assert begun[0] - started == pytest.approx(61, abs=1)


def test_wrong_plans_are_refused() -> None:
    assert "fan" in fails(SimulatedPC(), replace(PLAN, fans=()))
    assert "fan" in fails(SimulatedPC(), replace(PLAN, fans=("gone",)))
    assert "temperature" in fails(SimulatedPC(parts={}))


def test_progress_counts_the_steps() -> None:
    pc = SimulatedPC()
    seen: list[CoolingProgress] = []
    build(pc).run(seen.append, lambda: False)
    assert [p.stage for p in seen if p.stage != "step"] == [
        "everyday",
        "cool-down",
        "load-rise",
        "repeat",
        "restoring",
    ]
    assert {p.total for p in seen} == {8}
    assert [p.done for p in seen if p.stage == "step"] == [1, 2, 3, 4, 5, 6]
    assert seen[-1].done == 8
    messages = [p.message for p in seen]
    assert "CPU load, Exhaust at 25 %" in messages
    assert len(set(messages)) == len(messages)


def test_progress_counts_down_everyday_use() -> None:
    pc = SimulatedPC()
    seen: list[CoolingProgress] = []
    build(pc, replace(PLAN, everyday_s=150)).run(seen.append, lambda: False)
    everyday = [p.message for p in seen if p.stage == "everyday"]
    assert len(everyday) == 3
    assert "3 minutes" in everyday[0]
    assert "1 minute" in everyday[-1] and "1 minutes" not in everyday[-1]
