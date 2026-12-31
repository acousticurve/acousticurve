import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from itertools import groupby

import numpy as np
import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.curves.effects import CoolingModel
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.board_sensors import case_warmed_c, wrong_sensors
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    HeatSource,
    LeftOutStep,
)
from acousticurve.measure.cooling_resume import open_steps

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(
    ("front", "rear", "floor"),
    loads=(("cpu",),),
    percents=(25.0, 50.0),
    everyday_s=60,
)


def build(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
    meter: FakeMeter | None = None,
    earlier: CoolingResult | None = None,
) -> CoolingTest:
    return CoolingTest(
        pc,
        pc,
        plan,
        limits,
        pc.clock,
        pc.sleep,
        meter or FakeMeter(),
        earlier=earlier,
        has_gpu=False,
    )


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingResult:
    return build(pc, plan, limits).run(lambda progress: None, lambda: False)


def stopped(pc: SimulatedPC, plan: CoolingTestPlan = PLAN) -> CoolingTestError:
    """The error of a test that ends early. The PC must be back to normal."""
    with pytest.raises(CoolingTestError) as caught:
        run(pc, plan)
    assert pc.events[-2:] == ["stop", "end"]
    return caught.value


def fails(pc: SimulatedPC, plan: CoolingTestPlan = PLAN) -> str:
    return str(stopped(pc, plan))


def step(result: CoolingResult, **percents: float) -> CoolingStep:
    wanted = {fan: percents.get(fan, 100.0) for fan in FANS}
    return next(s for s in result.steps if s.percents == wanted)


def messages(seen: Sequence[CoolingProgress]) -> list[str]:
    """Each once, although they are told again as the minutes pass."""
    return [text for text, _ in groupby(progress.message for progress in seen)]


def later(pc: SimulatedPC, seconds: float, action: Callable[[], None]) -> None:
    pc.at[pc.now + seconds] = action


def test_each_fan_is_measured_against_every_temperature() -> None:
    pc = SimulatedPC()
    result = run(pc, replace(PLAN, loads=(("cpu",), ("gpu", "ram"))))
    assert len(result.steps) == 2 * (1 + 2 + 2 + 1 + 1)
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


def test_a_fan_that_changes_nothing_when_slowest_needs_no_other_speed() -> None:
    result = run(SimulatedPC(), replace(PLAN, percents=(75.0, 50.0, 25.0)))
    assert [s.percents["floor"] for s in result.steps] == [100] * 7 + [25, 100]
    assert list(result.left_out) == [
        LeftOutStep(("cpu",), "floor", 50, "no-change"),
        LeftOutStep(("cpu",), "floor", 75, "no-change"),
    ]


@pytest.mark.parametrize(("share", "steps"), [(0.03, 7), (0.06, 8)])
def test_one_degree_is_a_change(share: float, steps: int) -> None:
    """A quarter of the floor intake's air makes the processor 0.56 or 1.13 warmer."""
    cpu = replace(PARTS["cpu"], fans={**PARTS["cpu"].fans, "floor": share})
    result = run(SimulatedPC(parts={**PARTS, "cpu": cpu}))
    assert len(result.steps) == steps


def test_a_step_that_was_not_steady_does_not_tell_that_nothing_changed() -> None:
    pc = SimulatedPC()
    swinging(pc, "cpu", 90, 140, fan="floor")
    assert len(run(pc).steps) == 8


def test_a_speed_the_guard_held_tells_nothing_about_slower_ones() -> None:
    result = run(SimulatedPC(guard_percent=60), replace(PLAN, percents=(25.0, 50, 75)))
    skipped = {(left.fan, left.percent) for left in result.left_out}
    assert skipped == {("floor", 75)}


def test_order_of_a_whole_test() -> None:
    pc = SimulatedPC()
    run(pc)
    assert pc.events == [
        *("begin 100", "end"),
        "begin 100",
        "start cpu",
        *("front 25", "front 50", "front 100"),
        *("rear 25", "rear 50", "rear 100"),
        *("floor 25", "floor 100"),
        "stop",
        "stop",
        "end",
    ]


def test_everyday_use_is_recorded_on_the_users_own_curves() -> None:
    pc = SimulatedPC()
    begun_after: list[bool] = []
    pc.on_read = lambda: begun_after.append(pc.events.count("begin 100") == 2)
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
    assert len(result.steps) == 7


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


def test_a_drive_that_is_seldom_read_keeps_a_step_going() -> None:
    drive = Part("Drive", {}, {"cpu": 6}, {}, guarded=False, read_every_s=120)
    pc = SimulatedPC(parts={**PARTS, "drive": drive})
    for one in run(pc).steps:
        assert one.settled
        assert one.temperatures["drive"] == pytest.approx(
            pc.steady(one.loads, one.percents)["drive"], abs=0.4
        )
    never = SimulatedPC(parts={**PARTS, "drive": replace(drive, read_every_s=3600)})
    assert not any(one.settled for one in run(never).steps)


def test_loads_would_end_by_themselves_only_after_the_test() -> None:
    pc = SimulatedPC(cooler_s=900)
    result = run(pc, replace(PLAN, longest_step_s=200))
    assert len(result.steps) == 8
    assert pc.ends_at > pc.now


def test_a_step_that_gets_too_warm_is_left_out() -> None:
    pc = SimulatedPC(guard_band_c=None)
    warm: list[float] = []

    def watch() -> None:
        if pc.percent["rear"] == 25:
            warm.append(sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = watch
    # 67 degrees with every fan at full speed, 74.5 with the exhaust at 25%.
    result = run(pc, limits={**LIMITS, "cpu": 71.5})
    assert max(warm) == pytest.approx(73, abs=0.3)
    assert len(result.steps) == 6
    assert LeftOutStep(("cpu",), "rear", 25, "too-warm", "cpu") in result.left_out
    assert all(s.percents["rear"] != 25 for s in result.steps)
    (note,) = result.notes
    assert "CPU load, Exhaust at 25%" in note and "left out" in note


QUICK = replace(PLAN, percents=(25.0,))


def test_a_fan_that_gets_a_part_too_warm_is_tried_faster() -> None:
    """The quick test has only one slow speed, so the fan would have to stay at 100%."""
    # 67 degrees with every fan at full speed, 74.5 with the exhaust at 25%.
    result = run(SimulatedPC(guard_band_c=None), QUICK, limits={**LIMITS, "cpu": 71.5})
    assert LeftOutStep(("cpu",), "rear", 25, "too-warm", "cpu") in result.left_out
    (step,) = [s for s in result.steps if s.fan == "rear"]
    assert (step.percents["rear"], step.asked) == (62, 25)
    assert not open_steps(QUICK, result)
    model = CoolingModel(result.steps, result.left_out)
    assert model.slowest_safe("rear") == 62 == model.slowest("rear")


def test_a_fan_that_is_too_slow_halfway_stays_at_full_speed() -> None:
    cpu = replace(PARTS["cpu"], fans={"rear": 0.9})
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, guard_band_c=None)
    result = run(pc, QUICK, limits={**LIMITS, "cpu": 71.5})
    assert [event for event in pc.events if event.startswith("rear")] == [
        "rear 25",
        "rear 100",
        "rear 62",
        "rear 100",
    ]
    assert [one.percent for one in result.left_out if one.fan == "rear"] == [25, 62]
    assert all(s.fan != "rear" for s in result.steps)
    assert not open_steps(QUICK, result)


def test_a_test_stopped_halfway_to_full_speed_tries_that_again() -> None:
    limits = {**LIMITS, "cpu": 71.5}
    pc = SimulatedPC(guard_band_c=None)
    with pytest.raises(CoolingTestError) as caught:
        build(pc, QUICK, limits).run(lambda now: None, lambda: "rear 62" in pc.events)
    earlier = caught.value.result
    assert earlier is not None
    assert open_steps(QUICK, earlier)[("cpu",)]["rear"] == [25]

    again = SimulatedPC(guard_band_c=None)
    result = build(again, QUICK, limits, earlier=earlier).run(
        lambda now: None, lambda: False
    )
    speeds = [event for event in again.events if event.startswith("rear")]
    assert speeds == ["rear 62", "rear 100"], "it is known that 25 is too slow"
    assert not open_steps(QUICK, result)
    assert CoolingModel(result.steps, result.left_out).slowest_safe("rear") == 62


def test_fans_run_at_full_speed_for_a_minute_after_a_warm_step() -> None:
    pc = SimulatedPC(guard_band_c=None)
    changes: list[tuple[float, float, float]] = []

    def watch() -> None:
        now = (pc.percent["rear"], pc.percent["floor"])
        if not changes or changes[-1][1:] != now:
            changes.append((pc.now, *now))

    pc.on_read = watch
    run(pc, replace(PLAN, percents=(25.0,)), limits={**LIMITS, "cpu": 71.5})
    slow = next(i for i, change in enumerate(changes) if change[1] == 25)
    assert changes[slow + 1][1:] == (100, 100)
    assert changes[slow + 2][1:] == (62, 100), "halfway to full speed"
    assert changes[slow + 2][0] - changes[slow + 1][0] == pytest.approx(60, abs=1.5)


def test_too_warm_at_full_speed_stops_the_test() -> None:
    """Once steps were measured. Before that, the load is lowered."""
    pc = SimulatedPC()

    def heat_wave() -> None:
        if pc.events[-1:] == ["floor 100"]:
            pc.room = 50

    pc.on_read = heat_wave
    error = stopped(pc)
    assert "CPU got above its limit" in str(error)
    assert error.result is not None and len(error.result.steps) == 6


def test_still_too_warm_after_the_minute_stops_the_test() -> None:
    pc = SimulatedPC()

    def heat_wave() -> None:
        if pc.percent["rear"] == 25:
            pc.room = 60

    pc.on_read = heat_wave
    assert "CPU" in fails(pc)
    assert pc.events[-3:] == ["rear 100", "stop", "end"]


def test_the_load_stops_when_a_part_still_warms_after_a_warm_step() -> None:
    pc = SimulatedPC()
    slow: list[bool] = []
    warm: list[float] = []

    def heat_wave() -> None:
        if pc.percent["rear"] == 25:
            slow.append(True)
        elif slow and pc.active:
            pc.room += 0.5
            warm.append(sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = heat_wave
    with pytest.raises(CoolingTestError, match="CPU"):
        run(pc, limits={**LIMITS, "cpu": 71.5})
    assert max(warm) < 75.5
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

    def start(shares: object, seconds: float) -> None:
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
    stop = pc.stop
    stops: list[float] = []

    def stick() -> None:
        stops.append(pc.now)
        if len(stops) == 2:
            raise PermissionError("stuck")
        stop()

    monkeypatch.setattr(pc, "stop", stick)
    with pytest.raises(CoolingTestError, match="stuck") as caught:
        run(pc)
    assert pc.events[-1] == "end"
    assert caught.value.result is not None
    assert len(caught.value.result.steps) == 7


@pytest.mark.parametrize("seconds", [20, 75, 300, 700])
def test_cancelling_takes_effect_within_a_second(seconds: float) -> None:
    pc = SimulatedPC()
    stop_at = pc.now + seconds
    with pytest.raises(CoolingTestError, match="You stopped the test"):
        build(pc).run(lambda progress: None, lambda: pc.now >= stop_at)
    assert pc.now - stop_at <= 1
    assert pc.events[-2:] == ["stop", "end"]


def test_a_temperature_that_disappears_stops_the_test() -> None:
    pc = SimulatedPC()
    later(pc, 500, lambda: pc.missing.add("ram"))
    assert "Memory" in fails(pc)


def test_a_short_gap_in_a_temperature_is_bridged() -> None:
    pc = SimulatedPC()
    later(pc, 20, lambda: pc.missing.add("gpu"))
    later(pc, 25, pc.missing.clear)
    result = run(pc)
    assert len(result.everyday.values["gpu"]) == 60
    assert np.all(np.isfinite(result.everyday.values["gpu"]))


def test_a_guarded_temperature_without_a_value_is_known_but_not_measured() -> None:
    result = run(SimulatedPC(missing={"ram"}), limits={"cpu": 90, "gpu": 85})
    assert result.names["ram"] == "Memory" and result.limits["ram"] == 87
    assert all(step.temperatures.keys() == {"cpu", "gpu"} for step in result.steps)
    (note,) = result.notes
    assert note.startswith("Memory ") and "not measured" in note
    assert "limit" in fails(SimulatedPC(missing={"ram"}))


def test_fancontrols_limit_counts_where_the_user_gave_none() -> None:
    pc = SimulatedPC()
    result = run(pc, limits={"cpu": 80})
    # All fans are at 100% at 90 °C, as in the sound test.
    assert result.limits == {"cpu": 80, "gpu": 87, "ram": 87}
    assert pc.guard_limits == result.limits


BOARD = Part("Board", {}, {}, {}, always=75, guarded=False)
"""At 97 degrees, over FanControl's limit of 90."""


def test_a_sensor_that_nobody_guards_is_only_measured() -> None:
    result = run(SimulatedPC(parts={**PARTS, "board": BOARD}))
    assert len(result.steps) == 7
    assert result.names["board"] == "Board"
    assert result.steps[0].temperatures["board"] == pytest.approx(97)
    assert result.limits == LIMITS


def test_a_limit_of_the_user_counts_also_without_a_guard() -> None:
    pc = SimulatedPC(parts={**PARTS, "board": BOARD})
    with pytest.raises(CoolingTestError, match="Board"):
        run(pc, limits={**LIMITS, "board": 95})


def test_a_sensor_that_nobody_guards_may_disappear() -> None:
    pc = SimulatedPC(parts={**PARTS, "board": BOARD})
    later(pc, 500, lambda: pc.missing.add("board"))
    (note,) = run(pc).notes
    assert note.startswith("Board ")


VRM = Part("VRM MOS", {}, {"cpu": 14}, {"front": 0.5}, guarded=False)
ON_BOARD = "/lpc/x/temperature/4"


def test_a_part_of_the_board_with_a_limit_is_protected_like_any_other() -> None:
    parts = {**PARTS, ON_BOARD: VRM}
    result = run(SimulatedPC(parts=parts), limits={**LIMITS, ON_BOARD: 90})
    assert result.limits[ON_BOARD] == 90 and not result.notes
    hot = SimulatedPC(parts=parts)
    result = run(hot, limits={**LIMITS, ON_BOARD: 38})
    assert any(left.sensor == ON_BOARD for left in result.left_out)


def shown_as(pc: SimulatedPC, shows: Callable[[float], float]) -> SimulatedPC:
    """The board's sensor shows this instead of its real temperature, once a second."""
    show = pc._temperature
    at: dict[float, float] = {}

    def temperature(key: str) -> float:
        if key != ON_BOARD:
            return show(key)
        real = show(key)
        if pc.now not in at:
            at.clear()
            at[pc.now] = shows(real)
        return at[pc.now]

    vars(pc)["_temperature"] = temperature
    return pc


def with_vrm() -> SimulatedPC:
    return SimulatedPC(parts={**PARTS, ON_BOARD: VRM})


def ignores(result: CoolingResult) -> list[str]:
    """What the notes say of limits that the test did without."""
    return [note for note in result.notes if note.endswith("ignored its limit.")]


VRM_LIMITS = {**LIMITS, ON_BOARD: 60.0}
"""The real one stays below 44 °C."""


def test_a_board_sensor_that_shows_anything_loses_its_limit() -> None:
    any_number = np.random.default_rng(1)
    pc = shown_as(with_vrm(), lambda real: any_number.uniform(15, 105))
    result = run(pc, limits=VRM_LIMITS)
    assert result.limits == LIMITS and not open_steps(result.plan, result)
    assert ignores(result) == [
        "VRM MOS shows values that cannot be right, so the test ignored its limit."
    ]
    assert wrong_sensors(result) == {ON_BOARD}
    assert not any(ON_BOARD in step.temperatures for step in result.steps)
    # Nor does it come back when the new speeds are checked later.
    test = build(pc, limits=VRM_LIMITS, earlier=result)
    assert test.run(lambda progress: None, lambda: False).limits == LIMITS


@pytest.mark.parametrize("seed", range(6))
def test_wrong_readings_of_a_few_seconds_never_end_a_test(seed: int) -> None:
    chance = np.random.default_rng(seed)
    until = 0.0
    pc = with_vrm()

    def spikes(real: float) -> float:
        nonlocal until
        if pc.now > until and chance.random() < 1 / 300:
            until = pc.now + chance.integers(1, 4)
        return 110.0 if pc.now <= until else real

    result = run(shown_as(pc, spikes), limits=VRM_LIMITS)
    assert result.limits == LIMITS and len(ignores(result)) == 1
    assert not open_steps(result.plan, result)
    assert not any(left.sensor for left in result.left_out)


@pytest.mark.parametrize("ends", ["silent", "wild"])
def test_a_limit_can_go_while_its_sensor_cools_down(ends: str) -> None:
    """The step was already left out for it, and the test goes on without the limit."""
    pc = with_vrm()
    any_number = np.random.default_rng(1)
    hot = False

    def shows(real: float) -> float:
        nonlocal hot
        hot |= min(pc.percent.values()) < 50 and pc.active != ()
        if not hot:
            return real
        if min(pc.percent.values()) >= 100 and ends == "silent":
            pc.missing.add(ON_BOARD)
        elif min(pc.percent.values()) >= 100:
            return any_number.uniform(15, 105)
        return 68.0

    result = run(shown_as(pc, shows), limits=VRM_LIMITS)
    assert result.limits == LIMITS and not open_steps(result.plan, result)
    assert all(math.isfinite(left.reached_c) for left in result.left_out)


def test_a_single_wrong_reading_takes_no_limit_away() -> None:
    pc = with_vrm()
    began = pc.now
    result = run(
        shown_as(pc, lambda real: 110.0 if 900 < pc.now - began < 903 else real),
        limits=VRM_LIMITS,
    )
    assert result.limits == VRM_LIMITS and not result.notes
    assert max(step.temperatures[ON_BOARD] for step in result.steps) < 50


def test_a_board_sensor_that_wanders_loses_its_limit() -> None:
    chance, at = np.random.default_rng(3), 45.0

    def wanders(real: float) -> float:
        nonlocal at
        at = min(max(at + chance.normal(0, 1.0), 20), 58)
        return round(at)

    result = run(shown_as(with_vrm(), wanders), limits=VRM_LIMITS)
    assert result.limits == LIMITS and len(ignores(result)) == 1


def test_a_board_sensor_that_falls_silent_loses_its_limit() -> None:
    pc = with_vrm()
    later(pc, 800, lambda: pc.missing.add(ON_BOARD))
    result = run(pc, limits=VRM_LIMITS)
    assert result.limits == LIMITS and not open_steps(result.plan, result)
    assert result.notes == (
        "VRM MOS stopped showing a value, so the test ignored its limit.",
    )


@pytest.mark.parametrize(("stuck_at", "keeps"), [(82.0, False), (60.0, True)])
def test_a_board_sensor_that_is_stuck_high_does_not_count(
    stuck_at: float, *, keeps: bool
) -> None:
    pc = shown_as(with_vrm(), lambda real: stuck_at)
    result = run(pc, limits={**LIMITS, ON_BOARD: 90})
    assert (ON_BOARD in result.limits) is keeps
    assert wrong_sensors(result) == {ON_BOARD}


def test_only_sensors_of_the_board_are_doubted() -> None:
    pc = SimulatedPC()
    later(pc, 800, lambda: pc.missing.add("cpu"))
    with pytest.raises(CoolingTestError, match="no longer shows a value"):
        run(pc)


@pytest.mark.parametrize("quickly", [2.0, 9.0, 40.0])
def test_a_regulator_that_really_gets_hot_is_protected(quickly: float) -> None:
    """quickly: degrees a second, once a fan runs slower. It cools at full speed."""
    pc = with_vrm()
    extra, most = 0.0, 0.0

    def heats(real: float) -> float:
        nonlocal extra, most
        slow = min(pc.percent.values()) < 50 and pc.active
        extra = min(extra + quickly, 80.0) if slow else max(extra - 9.0, 0.0)
        most = max(most, real + extra)
        return real + extra

    result = run(shown_as(pc, heats), limits=VRM_LIMITS)
    hot = [left for left in result.left_out if left.sensor == ON_BOARD]
    assert result.limits == VRM_LIMITS and len(hot) >= 2
    assert not ignores(result)


def test_a_regulator_that_no_fan_keeps_cool_ends_the_test() -> None:
    pc = with_vrm()
    result = shown_as(pc, lambda real: real + (40 if len(pc.events) > 6 else 0))
    with pytest.raises(CoolingTestError, match="VRM MOS"):
        run(result, limits=VRM_LIMITS)


def test_nobody_waits_for_a_slow_board_sensor_far_below_its_limit() -> None:
    def lasts(limits: Mapping[str, float], *, slow: bool) -> float:
        pc = with_vrm()
        began, shown = pc.now, 25.0

        def creeps(real: float) -> float:
            nonlocal shown
            shown += (real - shown) / 600
            return shown

        run(shown_as(pc, creeps) if slow else pc, limits=limits)
        return pc.now - began

    usual = lasts(LIMITS, slow=False)
    assert lasts(LIMITS, slow=True) == pytest.approx(usual, abs=60)
    far = {**LIMITS, ON_BOARD: 90.0}
    assert lasts(far, slow=True) == pytest.approx(usual, abs=60)


def test_a_board_sensor_without_a_value_never_stops_a_test() -> None:
    pc = SimulatedPC(parts={**PARTS, ON_BOARD: VRM}, missing={ON_BOARD})
    result = run(pc, limits={**LIMITS, ON_BOARD: 90})
    assert result.limits == LIMITS and len(result.steps) == 7


def test_fans_that_would_stay_slow_after_a_restart_are_not_taken_over() -> None:
    pc = SimulatedPC(can_cover_restart=False)
    started = pc.now
    error = stopped(pc)
    assert "restart" in str(error) and error.result is None
    assert pc.now - started < 1
    assert not any(event.startswith("start") for event in pc.events)


def test_a_restart_that_is_no_longer_covered_after_everyday_use() -> None:
    pc = SimulatedPC()

    def fill_up() -> None:
        pc.can_cover_restart = False

    later(pc, 30, fill_up)
    error = stopped(pc)
    assert "restart" in str(error) and error.result is not None
    assert not any(event.startswith("start") for event in pc.events)


def test_a_step_tells_the_speed_the_guard_held() -> None:
    result = run(SimulatedPC(guard_percent=55), replace(PLAN, percents=(25.0,)))
    assert result.steps[1].percents == {
        "front": pytest.approx(55),
        "rear": 100,
        "floor": 100,
    }


def test_a_room_that_warms_is_no_complaint() -> None:
    pc = SimulatedPC()
    assert abs(case_warmed_c(run(pc))) < 1
    pc = SimulatedPC()

    def warmer_room() -> None:
        pc.room = 24

    later(pc, 1000, warmer_room)
    result = run(pc)
    assert not result.notes
    assert case_warmed_c(result) > 1.5


def test_an_early_stop_keeps_the_steps_so_far() -> None:
    pc = SimulatedPC()

    def freeze() -> None:
        if pc.percent["floor"] == 25:
            raise FanControlError("FanControl stopped answering.")

    pc.on_read = freeze
    result = stopped(pc, replace(PLAN, loads=(("cpu",), ("gpu",)))).result
    assert result is not None
    assert len(result.steps) == 5
    assert len(result.load_rises) == 1
    assert len(result.everyday.values["cpu"]) == 60
    assert any("FanControl stopped answering." in note for note in result.notes)


def test_a_finished_everyday_recording_is_kept() -> None:
    pc = SimulatedPC()

    def stall() -> None:
        pc.now += 3600

    later(pc, 80, stall)
    result = stopped(pc).result
    assert result is not None
    assert not result.steps and len(result.everyday.values["cpu"]) == 60


def test_nothing_is_kept_when_nothing_was_finished() -> None:
    pc = SimulatedPC()
    later(pc, 20, lambda: pc.missing.add("ram"))
    assert stopped(pc).result is None
    assert stopped(SimulatedPC(), replace(PLAN, fans=())).result is None


def test_full_speed_is_not_measured_for_each_fan() -> None:
    result = run(SimulatedPC(), replace(PLAN, percents=(25.0, 50.0, 100.0)))
    assert len(result.steps) == 7


def test_power_is_averaged_and_logged() -> None:
    result = run(SimulatedPC())
    assert result.steps[-1].power_w == {
        "cpu": pytest.approx(140),
        "gpu": pytest.approx(15),
    }
    assert result.everyday.power_w["cpu"] == pytest.approx(np.full(60, 40.0))
    rise = result.load_rises[0]
    assert len(rise.power_w["cpu"]) == len(rise.values["cpu"])
    assert rise.power_w["cpu"][[0, -1]] == pytest.approx([40, 140])


def test_nvidia_smi_is_only_asked_when_fancontrol_has_no_graphics_power() -> None:
    meter = FakeMeter()
    build(SimulatedPC(), meter=meter).run(lambda progress: None, lambda: False)
    assert (meter.started, meter.stopped) == (0, 1)

    pc = SimulatedPC(power=lambda source: 140.0 if source == "cpu" else None)
    result = build(pc, meter=meter).run(lambda progress: None, lambda: False)
    assert (meter.started, meter.stopped) == (1, 2)
    assert result.steps[0].power_w["gpu"] == pytest.approx(200)


def test_windows_is_only_asked_when_fancontrol_has_no_processor_power() -> None:
    def tested(pc: SimulatedPC, meter: FakeMeter) -> CoolingResult:
        test = CoolingTest(
            pc,
            pc,
            PLAN,
            LIMITS,
            pc.clock,
            pc.sleep,
            FakeMeter(),
            processor_power=meter,
        )
        return test.run(lambda progress: None, lambda: False)

    meter = FakeMeter(120.0)
    result = tested(SimulatedPC(), meter)
    assert (meter.started, meter.stopped) == (0, 1)
    assert result.steps[-1].power_w["cpu"] == pytest.approx(140)

    pc = SimulatedPC(power=lambda source: 15.0 if source == "gpu" else None)
    result = tested(pc, meter)
    assert (meter.started, meter.stopped) == (1, 2)
    assert result.steps[0].power_w["cpu"] == pytest.approx(120)


def test_unknown_power_is_a_gap_or_left_out() -> None:
    pc = SimulatedPC(power=lambda source: None)
    result = build(pc, meter=FakeMeter(None)).run(lambda progress: None, lambda: False)
    assert result.steps[0].power_w == {} == result.everyday.power_w
    assert all(one.steady for one in result.steps)

    pc = SimulatedPC()
    pc.power = lambda source: None if 1020 < pc.now < 1030 else 50.0
    logged = run(pc).everyday.power_w["cpu"]
    assert len(logged) == 60
    assert 8 <= np.count_nonzero(np.isnan(logged)) <= 10


def swinging(
    pc: SimulatedPC, source: HeatSource, low: float, high: float, fan: str = "rear"
) -> None:
    """While this fan is at 25%, this source changes every 40 seconds."""

    def power(which: HeatSource) -> float:
        if which == source and pc.percent[fan] == 25:
            return low if pc.now % 80 < 40 else high
        return pc.steady_power(which)

    pc.power = power


def test_a_step_with_a_changing_load_is_repeated_once() -> None:
    pc = SimulatedPC()
    swinging(pc, "cpu", 90, 140)
    seen: list[CoolingProgress] = []
    result = build(pc).run(seen.append, lambda: False)
    assert len(result.steps) == 7
    assert [one.percents["rear"] for one in result.steps if not one.steady] == [25]
    assert [text for text in messages(seen) if "again:" in text] == [
        "CPU load, Exhaust at 25% again: the load changed"
    ]
    (note,) = result.notes
    assert note.startswith("CPU load, Exhaust at 25%: ")


def test_a_steady_repeat_takes_the_place_of_the_first_try() -> None:
    pc = SimulatedPC()
    swinging(pc, "cpu", 90, 140)

    def settle(progress: CoolingProgress) -> None:
        if "again:" in progress.message:
            pc.power = None

    result = build(pc).run(settle, lambda: False)
    assert len(result.steps) == 7
    assert all(one.steady for one in result.steps)
    assert not result.notes


def test_an_idle_card_that_wakes_up_does_not_count() -> None:
    pc = SimulatedPC()
    swinging(pc, "gpu", 10, 30)
    assert all(one.steady for one in run(pc).steps)
    pc = SimulatedPC()
    swinging(pc, "gpu", 10, 150)
    assert not all(one.steady for one in run(pc).steps)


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
        if pc.events.count("begin 100") == 2:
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
    assert [stage for stage, _ in groupby(p.stage for p in seen)] == [
        "checking",
        "everyday",
        "cool-down",
        "load-rise",
        "step",
        "repeat",
        "restoring",
    ]
    assert {p.total for p in seen} == {8}
    assert sorted({p.done for p in seen if p.stage == "step"}) == [1, 2, 3, 4, 5]
    assert seen[-1].done == 8
    told = messages(seen)
    assert "CPU load, Exhaust at 25%" in told
    assert len(set(told)) == len(told)


def test_progress_counts_down_everyday_use() -> None:
    pc = SimulatedPC()
    seen: list[CoolingProgress] = []
    build(pc, replace(PLAN, everyday_s=150)).run(seen.append, lambda: False)
    everyday = [text for text in messages(seen) if "as usual" in text]
    assert len(everyday) == 3
    assert "3 minutes" in everyday[0]
    assert "1 minute" in everyday[-1] and "1 minutes" not in everyday[-1]
