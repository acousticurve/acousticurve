"""The calculated speeds, tried together before anything is saved."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import override

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC
from test_curves_samples import FRONT, profile, sound

from acousticurve.curves.check import CurveCheck
from acousticurve.curves.plan import CurveError
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    ENDED_EARLY,
    CoolingResult,
    CoolingTestPlan,
    HeatSource,
    Load,
    SpeedCheck,
    less_load,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.measure.cooling_time import estimate_range, estimate_seconds

VRM = "/lpc/x/temperature/4"
LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
LOADS: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
PLAN = CoolingTestPlan(tuple(FANS), LOADS, (40.0,), everyday_s=0)
SLOW = {"front": 40.0, "rear": 30.0, "floor": 25.0}
MEDIUM = {"front": 60.0, "rear": 70.0, "floor": 25.0}
FAST = dict.fromkeys(FANS, 100.0)

type MakeCheck = Callable[[CoolingResult], SpeedCheck]


class Script:
    """A check that goes through these speeds until one keeps the limits."""

    def __init__(
        self, *rounds: Mapping[str, float], limits: Mapping[str, float] = LIMITS
    ) -> None:
        self._limits = limits
        self._rounds = [*rounds]
        self.speeds = self._rounds.pop(0)
        self.over = False
        self.confirmed = False
        self.seen: list[Mapping[str, float] | str] = []
        self.at_full = 0
        self.ran: list[Mapping[str, float]] = []
        self.held: list[float] = []
        self.tries_few_cores = False
        self.on_few: list[Mapping[str, float] | None] = []
        self.made_from: list[CoolingResult] = []
        self.too_warm: tuple[str, ...] = ()

    def make(self, result: CoolingResult) -> SpeedCheck:
        self.made_from.append(result)
        return self

    def measured(
        self,
        temperatures: Mapping[str, float],
        percents: Mapping[str, float],
        held: float = 0.0,
    ) -> None:
        self.seen.append(temperatures)
        self.ran.append(percents)
        self.held.append(held)
        if all(temperatures[s] <= limit + 0.5 for s, limit in self._limits.items()):
            self.speeds = {fan: max(p, held) for fan, p in percents.items()}
            self.confirmed = self.over = True
        else:
            self.too_warm = tuple(
                s for s, limit in self._limits.items() if temperatures[s] > limit + 0.5
            )
            self._next()

    def too_hot(self, sensor: str) -> None:
        self.seen.append(sensor)
        self.too_warm = (sensor,)
        self._next()

    def on_few_cores(self, temperatures: Mapping[str, float] | None) -> bool:
        self.on_few.append(temperatures)
        return temperatures is not None

    def _next(self) -> None:
        if self._rounds:
            self.speeds = self._rounds.pop(0)
        else:
            self.over = True


def run(
    pc: SimulatedPC,
    make_check: MakeCheck | None,
    *,
    earlier: CoolingResult | None = None,
    limits: Mapping[str, float] = LIMITS,
    plan: CoolingTestPlan = PLAN,
    tell: Callable[[CoolingProgress], None] = lambda progress: None,
    cancelled: Callable[[], bool] = lambda: False,
    save: Callable[[CoolingResult], None] | None = None,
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
        has_gpu=False,
    )
    return test.run(tell, cancelled, save, make_check)


@pytest.fixture(scope="module")
def tested() -> CoolingResult:
    return run(SimulatedPC(), None)


def test_the_speeds_are_tried_after_the_last_step(tested: CoolingResult) -> None:
    pc, check = SimulatedPC(), Script(SLOW)
    result = run(pc, check.make)
    (made_from,) = check.made_from
    assert not open_steps(made_from.plan, made_from)
    assert result.steps == tested.steps
    assert result.checked == SLOW
    assert [(s.loads, s.percents) for s in result.checks] == [
        (("cpu",), SLOW),
        (("gpu",), SLOW),
    ]
    for step in result.checks:
        assert step.settled
        assert step.temperatures == pytest.approx(pc.steady(step.loads, SLOW), abs=0.4)
    # Each part as warm as under the load that warms it most.
    (seen,) = check.seen
    assert seen == {
        sensor: max(step.temperatures[sensor] for step in result.checks)
        for sensor in PARTS
    }
    assert not result.notes


@pytest.mark.parametrize("cooler_s", [600, 900, 1500])
def test_a_jumpy_reading_does_not_hide_that_a_slow_part_still_warms(
    cooler_s: float, tested: CoolingResult
) -> None:
    """Such as a processor on a big water loop, whose limit would be passed later."""
    pc = SimulatedPC(cooler_s=cooler_s, jumps_c=1.0)
    check = Script(SLOW)
    run(pc, check.make, earlier=tested, limits={**LIMITS, "cpu": 78.0})
    (seen,) = check.seen
    assert not isinstance(seen, str)
    assert seen["cpu"] > pc.steady(("cpu",), SLOW)["cpu"] - 6


def test_what_the_overheat_protection_made_of_the_speeds_is_what_counts() -> None:
    """It can hold every fan above the speed that the check asked for."""
    pc = SimulatedPC(guard_percent=35.0)
    result = run(pc, Script(SLOW).make)
    assert result.checked == {"front": 40.0, "rear": 35.0, "floor": 35.0}


@pytest.mark.parametrize("above_c", [0.0, 0.5, 1.2])
def test_the_protection_leaves_a_part_alone_that_sits_at_its_limit(
    above_c: float,
) -> None:
    """Below what ends a round, it asks for less than any speed that is tried."""
    end = SimulatedPC().steady(("cpu",), SLOW)["cpu"]
    limits = {**LIMITS, "cpu": end - above_c}
    result = run(SimulatedPC(), Script(SLOW).make, limits=limits)
    assert result.checked == SLOW
    assert result.checks[0].temperatures["cpu"] == pytest.approx(end, abs=0.4)


@pytest.mark.parametrize("jumps_c", [1.0, 2.0])
def test_a_jumpy_reading_at_the_limit_ends_no_round(jumps_c: float) -> None:
    end = SimulatedPC().steady(("cpu",), SLOW)["cpu"]
    pc, check = SimulatedPC(jumps_c=jumps_c), Script(SLOW)
    result = run(pc, check.make, limits={**LIMITS, "cpu": end})
    assert "cpu" not in check.seen and result.checked["front"] < 45


def test_the_protection_does_not_hide_that_fans_are_too_slow() -> None:
    """It would hold the processor a little above its limit, with faster fans."""
    check = Script(SLOW)
    result = run(SimulatedPC(), check.make, limits=HOT)
    assert check.seen == ["cpu"] and not result.checked


def test_the_protection_of_the_test_follows_a_high_limit() -> None:
    """With a maximum of 100 °C it does nothing yet at 88 °C, so the fans ran as slowly
    as they were asked to."""
    pc = SimulatedPC(room=33.5, maximums={"cpu": 100.0})
    result = run(pc, Script(SLOW).make, limits={**LIMITS, "cpu": 95.0}, plan=CPU_ONLY)
    assert 87 < result.checks[0].temperatures["cpu"] < 90
    assert result.checked == SLOW
    assert result.maximums == {"cpu": 100.0}


def test_a_warming_loop_that_the_protection_will_hold() -> None:
    """The fans get faster until it is warm, so the speeds at the end count. Nobody
    knows this processor's maximum, so the protection starts 2 °C below its limit."""
    cpu = replace(LOOP, cooler={"cpu": 27}, fans=dict.fromkeys(FANS, 0.33))
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, cooler_s=1500)
    speeds = dict.fromkeys(FANS, 25.0)
    end = pc.steady(("cpu",), speeds)["cpu"]
    result = run(pc, Script(speeds).make, plan=CPU_ONLY)
    (step,) = result.checks
    assert 88.7 < end < 89.3 and not step.settled and step.percents == speeds
    assert min(result.checked.values()) > 35
    assert pc.steady(("cpu",), result.checked)["cpu"] < 88.7


def test_all_fans_run_at_full_speed_for_a_minute_first() -> None:
    pc, check = SimulatedPC(), Script(SLOW)
    speeds: list[tuple[tuple[Load, ...], bool]] = []

    def watch() -> None:
        if check.made_from:
            speeds.append((pc.active, min(pc.percent.values()) == 100))

    pc.on_read = watch
    run(pc, check.make)
    for loads in LOADS:
        assert speeds.index((loads, False)) - speeds.index((loads, True)) == 60
    # The fastest first, so that no two fans are slow before the others are in place.
    last = pc.events[-7:]
    assert last[:4] == ["start gpu", "front 40", "rear 30", "floor 25"]
    assert last[4:] == ["stop", "stop", "end"]


def test_a_finished_test_goes_straight_to_the_check(tested: CoolingResult) -> None:
    pc, check = SimulatedPC(), Script(SLOW)
    saved: list[CoolingResult] = []
    plan = replace(PLAN, everyday_s=1800)
    result = run(pc, check.make, earlier=tested, plan=plan, save=saved.append)
    assert result.checked == saved[-1].checked == SLOW
    assert result.steps == tested.steps
    assert pc.now - 1000 < 1400
    assert pc.events[:2] == ["begin 100", "start cpu"]


def test_a_result_says_whether_its_speeds_use_the_limits(
    tested: CoolingResult,
) -> None:
    """Those of an earlier version kept every part some degrees cooler."""
    assert run(SimulatedPC(), Script(SLOW).make, earlier=tested).up_to_limits
    old = replace(tested, checked=SLOW, up_to_limits=False)
    assert not run(SimulatedPC(), Script(SLOW).make, earlier=old).up_to_limits


def test_a_checked_test_needs_nothing(tested: CoolingResult) -> None:
    pc, check = SimulatedPC(), Script(SLOW)
    result = run(pc, check.make, earlier=replace(tested, checked=SLOW))
    assert result.checked == SLOW
    assert not check.made_from
    assert not any(event.startswith("begin") for event in pc.events)


HOT = {**LIMITS, "cpu": 73.5}
"""The processor gets to 77 at the slow speeds, and to 67 at full speed."""


def test_a_part_that_comes_close_to_its_limit_ends_the_round() -> None:
    """Also if FanControl's protection does not help in time."""
    pc, check = SimulatedPC(guard_band_c=None), Script(SLOW, MEDIUM)
    warm: list[float] = []
    full: list[float] = []

    def watch() -> None:
        if check.made_from:
            warm.append(sum(pc.heat["cpu"]) + pc.room)
        if len(check.seen) == 0 and warm and max(warm) >= 75 and pc.active:
            full.append(min(pc.percent.values()))

    pc.on_read = watch
    result = run(pc, check.make, limits=HOT)
    first, second = check.seen
    assert first == "cpu" and not isinstance(second, str)
    assert max(warm) < 75.5
    assert full.count(100) >= 59, "a minute at full speed before the next round"
    assert result.checked == MEDIUM
    assert [step.percents for step in result.checks] == [MEDIUM, MEDIUM]


def test_a_round_that_was_not_good_enough_is_followed_by_another() -> None:
    check = Script(SLOW, MEDIUM, limits=HOT)
    result = run(SimulatedPC(), check.make)
    assert len(result.checks) == 4 and result.checked == MEDIUM


def test_speeds_that_are_never_confirmed_are_not_called_checked() -> None:
    check = Script(SLOW)
    result = run(SimulatedPC(guard_band_c=None), check.make, limits=HOT)
    assert check.over and not result.checked and not result.checks
    (note,) = result.notes
    assert note == (
        "The new speeds are not confirmed: with them, CPU still got above its "
        "limit under load."
    )


def test_all_fans_at_full_speed_is_said_with_the_part_that_needs_it() -> None:
    result = run(SimulatedPC(guard_band_c=None), Script(SLOW, FAST).make, limits=HOT)
    assert result.checked == FAST
    (note,) = result.notes
    assert note == (
        "Under the load of this test, all fans have to run at 100%. With slower fans, "
        "the CPU got above its limit."
    )
    at_once = Script(FAST)
    at_once.too_warm = ("ram", "cpu")
    (note,) = run(SimulatedPC(), at_once.make).notes
    assert note.endswith(
        "With slower fans, Memory and the CPU would get above their limits."
    )
    assert not run(SimulatedPC(), Script(SLOW).make).notes


def test_the_part_that_forced_full_speed_need_not_be_the_closest_to_its_limit() -> None:
    """The check knows it. The GPU is closer to its limit here, and may be."""

    class OnlyCpu(Script):
        @override
        def measured(
            self,
            temperatures: Mapping[str, float],
            percents: Mapping[str, float],
            held: float = 0.0,
        ) -> None:
            super().measured(temperatures, percents, held)
            self.too_warm = ("cpu",)

    slow = SimulatedPC().steady(("gpu",), SLOW)["gpu"]
    limits = {**LIMITS, "gpu": slow - 1}
    pc = SimulatedPC(guard_band_c=None)
    (note,) = run(pc, OnlyCpu(SLOW, FAST, limits=limits).make).notes
    assert "the CPU got above" in note and "GPU" not in note


LOOP = replace(PARTS["cpu"], cooler={"cpu": 27}, fans=dict.fromkeys(FANS, 0.9))
"""On a water cooler whose fans all matter: 69 degrees at full speed, 98 at 60%."""
CPU_ONLY = replace(PLAN, loads=(("cpu",),))


@pytest.mark.parametrize("cooler_s", [900.0, 1500.0])
def test_a_big_water_loop_is_not_confirmed_before_it_is_warm(cooler_s: float) -> None:
    pc = SimulatedPC(parts={**PARTS, "cpu": LOOP}, cooler_s=cooler_s)
    speeds = dict.fromkeys(FANS, 70.0)
    end = pc.steady(("cpu",), speeds)["cpu"]
    assert 90.6 < end < 91.4
    check = Script(speeds, FAST)
    result = run(pc, check.make, plan=CPU_ONLY)
    first = check.seen[0]
    assert not isinstance(first, str)
    assert end - 0.3 < first["cpu"] < end + 3
    assert result.checked == FAST
    assert 80 < result.checks[0].temperatures["cpu"] < end, "what was measured"
    (note,) = [note for note in result.notes if "round 1" in note]
    assert "30 minutes" in note and "CPU" in note and "estimate" in note


class WholeDegrees(SimulatedPC):
    """Its board shows no fractions."""

    @override
    def _temperature(self, key: str) -> float:
        shown = super()._temperature(key)
        return float(round(shown)) if key == VRM else shown


@pytest.mark.parametrize("above_c", [1.5, 3.0])
@pytest.mark.parametrize("cooler_s", [600.0, 900.0, 1300.0])
def test_a_slow_part_with_whole_degrees_is_not_taken_for_steady(
    cooler_s: float, above_c: float
) -> None:
    """It stays at the same number for many minutes and still gets warmer."""
    vrm = Part("VRM MOS", {}, {"cpu": 22}, dict.fromkeys(FANS, 0.5), guarded=False)
    pc = WholeDegrees(parts={**PARTS, VRM: vrm}, cooler_s=cooler_s)
    speeds = dict.fromkeys(FANS, 60.0)
    end = pc.steady(("cpu",), speeds)[VRM]
    limits = {**LIMITS, VRM: end - above_c}
    check = Script(speeds, FAST, limits=limits)
    run(pc, check.make, plan=CPU_ONLY, limits=limits)
    first = check.seen[0]
    assert first == VRM or (not isinstance(first, str) and first[VRM] > end - 1)


def test_the_note_about_a_slow_round_names_three_parts_and_no_sensors() -> None:
    """On a real PC, it had 19 of them, 12 of one processor."""
    slow = replace(LOOP, chip={"cpu": 5})
    names = [
        *(f"/amdcpu/0/temperature/{n}" for n in range(12)),
        "/memory/dimm/0/temperature/0",
        "/memory/dimm/1/temperature/0",
        "/nvme/0/temperature/0",
        "/gpu-nvidia/0/temperature/0",
    ]
    parts = {key: replace(slow, name=f"Sensor {n}") for n, key in enumerate(names)}
    pc = SimulatedPC(parts=parts, cooler_s=1500)
    speeds = dict.fromkeys(FANS, 70.0)
    end = pc.steady(("cpu",), speeds)[names[0]]
    limits = dict.fromkeys(names, end + 1)
    result = run(pc, Script(speeds, limits=limits).make, plan=CPU_ONLY, limits=limits)
    (note,) = [note for note in result.notes if "round 1" in note]
    assert note == (
        "Checking the new speeds together (round 1): the CPU, the RAM and the SSD "
        "still got warmer after 30 minutes. The check used an estimate of the final "
        "temperature."
    )


def test_only_real_speeds_count_when_a_warming_part_is_expected_over_its_limit() -> (
    None
):
    """The protection would hold every fan at some speed then, but it never did."""
    pc = SimulatedPC(parts={**PARTS, "cpu": LOOP}, cooler_s=1500)
    speeds = dict.fromkeys(FANS, 70.0)
    limits = {**LIMITS, "cpu": pc.steady(("cpu",), speeds)["cpu"] - 1.9}
    check = Script(speeds, FAST, limits=limits)
    run(pc, check.make, limits=limits, plan=CPU_ONLY)
    assert check.ran[0] == speeds and check.held[0] > 40


def test_a_loop_that_would_end_over_its_limit_gets_another_round() -> None:
    """The protection would then have every fan at 100%, but it does not yet, and slower
    speeds than that can be enough."""
    pc = SimulatedPC(parts={**PARTS, "cpu": LOOP}, cooler_s=2400)
    check = Script(dict.fromkeys(FANS, 60.0), dict.fromkeys(FANS, 85.0))
    result = run(pc, check.make, plan=CPU_ONLY)
    first = check.seen[0]
    assert not isinstance(first, str) and first["cpu"] > LIMITS["cpu"]
    assert max(check.ran[0].values()) < 80
    assert result.checks[0].percents == pytest.approx(check.ran[0], abs=3)
    assert result.checked and max(result.checked.values()) < 90


@pytest.mark.parametrize("part", ["cpu", "gpu"])
@pytest.mark.parametrize("plan", [PLAN, CoolingTestPlan.quick(tuple(FANS))])
def test_a_check_alone_notices_a_temperature_that_is_stuck(
    part: str, plan: CoolingTestPlan
) -> None:
    earlier = run(SimulatedPC(), None, plan=plan)
    pc = SimulatedPC(stuck={part: 41.0})
    slowest: list[float] = []

    def watch() -> None:
        if part in pc.active:
            slowest.append(min(pc.percent.values()))

    pc.on_read = watch
    with pytest.raises(CoolingTestError, match="did not heat up") as caught:
        run(pc, Script(SLOW).make, plan=plan, earlier=earlier)
    assert caught.value.ended_by == "fault"
    assert min(slowest) == 100, "nothing was slowed before that"
    result = caught.value.result
    assert result is not None and result.steps == earlier.steps and not result.checked


def test_a_check_looks_only_once_whether_the_loads_warm_the_pc() -> None:
    """The steps of this run have shown it."""
    for earlier, extra_s in ((None, 0), (run(SimulatedPC(), None), 60)):
        pc, check = SimulatedPC(), Script(SLOW)

        def watch(pc: SimulatedPC = pc, check: Script = check) -> None:
            begun = bool(check.made_from)
            check.at_full += (
                begun and bool(pc.active) and min(pc.percent.values()) == 100
            )

        pc.on_read = watch
        run(pc, check.make, earlier=earlier)
        assert check.at_full == pytest.approx(len(LOADS) * (60 + extra_s), abs=3)


def test_a_loop_that_settles_within_half_an_hour_is_waited_for() -> None:
    pc = SimulatedPC(parts={**PARTS, "cpu": LOOP}, cooler_s=180)
    speeds = dict.fromkeys(FANS, 80.0)
    limits = {**LIMITS, "cpu": 85.0}
    result = run(pc, Script(speeds).make, plan=CPU_ONLY, limits=limits)
    (step,) = result.checks
    assert step.settled and result.checked == speeds
    assert step.temperatures["cpu"] == pytest.approx(
        pc.steady(("cpu",), speeds)["cpu"], abs=0.8
    )


class JumpingCores(SimulatedPC):
    """Its processor has a sensor for each core, as real ones have."""

    @override
    def _temperature(self, key: str) -> float:
        jumps = self._random.gauss(0, 1) if key.startswith("/amdcpu/") else 0
        return super()._temperature(key) + jumps


def test_cores_that_jump_do_not_keep_a_test_or_its_check_waiting() -> None:
    """On a real PC, every step and every round took as long as it may."""
    core = replace(PARTS["cpu"], chip={"cpu": 14})
    cores = {f"/amdcpu/0/temperature/{n}": core for n in range(2, 14)}
    pc = JumpingCores(parts={**PARTS, **cores})
    limits = {**LIMITS, **dict.fromkeys(cores, 90.0)}
    result = run(pc, Script(SLOW).make, limits=limits)
    assert all(step.settled for step in [*result.steps, *result.checks])
    assert result.checked == SLOW
    for step in result.checks:
        assert step.temperatures == pytest.approx(pc.steady(step.loads, SLOW), abs=0.5)


@pytest.mark.parametrize("cooler_s", [600.0, 1500.0])
def test_a_round_only_waits_for_the_parts_near_their_limit(cooler_s: float) -> None:
    """Both ways the processor gets to 77 °C."""
    earlier = run(SimulatedPC(), None, plan=CPU_ONLY)
    took_s: list[float] = []
    for limit in (78.0, 95.0):
        pc = SimulatedPC(cooler_s=cooler_s, maximums={"cpu": 105.0})
        began = pc.now
        limits = {**LIMITS, "cpu": limit}
        check = Script(SLOW, limits=limits)
        result = run(pc, check.make, earlier=earlier, limits=limits, plan=CPU_ONLY)
        assert result.checked == SLOW
        took_s.append(pc.now - began)
    near, far = took_s
    assert far < near - 480


def test_a_calculation_that_fails_leaves_the_test_finished(
    tested: CoolingResult,
) -> None:
    class Fails(Script):
        @override
        def _next(self) -> None:
            raise CurveError("The search took too long.")

    check = Fails(SLOW, limits=dict.fromkeys(LIMITS, 50.0))
    result = run(SimulatedPC(), check.make)
    assert result.steps == tested.steps and not result.checked
    (note,) = result.notes
    assert "not checked" in note and note.endswith("The search took too long.")


def test_a_slow_calculation_is_not_taken_for_sleep() -> None:
    class Slow(Script):
        @override
        def _next(self) -> None:
            pc.sleep(40)
            super()._next()

    pc = SimulatedPC(guard_band_c=None)
    check = Slow(SLOW, {**SLOW, "front": 45.0}, MEDIUM, limits=HOT)
    assert run(pc, check.make).checked == MEDIUM
    pc = SimulatedPC(guard_band_c=None)
    check = Slow(SLOW, MEDIUM, limits=HOT)
    assert run(pc, check.make, limits=HOT).checked == MEDIUM


def test_a_check_that_cannot_be_made_leaves_the_test_finished(
    tested: CoolingResult,
) -> None:
    def fail(result: CoolingResult) -> SpeedCheck:
        raise CurveError("No fan was measured at enough speeds.")

    result = run(SimulatedPC(), fail)
    assert result.steps == tested.steps and not result.checked
    (note,) = result.notes
    assert note.endswith("No fan was measured at enough speeds.")
    pc = SimulatedPC()
    again = run(pc, fail, earlier=result)
    assert again.notes == result.notes, "once, not once for each try"
    assert not any(event.startswith("begin") for event in pc.events)


def test_a_stop_during_the_check_keeps_the_test(tested: CoolingResult) -> None:
    check, seen = Script(SLOW), list[CoolingProgress]()
    with pytest.raises(CoolingTestError, match="You stopped the test") as caught:
        run(
            SimulatedPC(),
            check.make,
            tell=seen.append,
            cancelled=lambda: bool(seen) and seen[-1].stage == "check",
        )
    result = caught.value.result
    assert result is not None and result.steps == tested.steps
    assert not result.checked
    pc, check = SimulatedPC(), Script(SLOW)
    result = run(pc, check.make, earlier=result)
    assert result.checked == SLOW
    assert not any(note.startswith(ENDED_EARLY) for note in result.notes)


def test_the_check_runs_under_the_same_share_of_a_load() -> None:
    cpu = replace(PARTS["cpu"], chip={"cpu": 30}, cooler={"cpu": 30})
    pc, check = SimulatedPC(parts={**PARTS, "cpu": cpu}), Script(SLOW)
    result = run(pc, check.make, limits={**LIMITS, "cpu": 81})
    assert pc.shares == [1, 0.5, 0.5, 1, 0.5, 1]
    assert result.checked == SLOW and result.load_shares["cpu"] == 0.5


def test_a_load_that_had_less_power_confirms_nothing() -> None:
    """Such as when the PC was set to save power: it was not the same load."""
    pc, check = SimulatedPC(), Script(SLOW)

    def power(source: HeatSource) -> float:
        lower = 40 if check.made_from and "cpu" in pc.active else 0
        return pc.steady_power(source) - (lower if source == "cpu" else 0)

    pc.power = power
    # So little that its slower fans do not make it warmer.
    pc.on_read = lambda: pc.stuck.update(cpu=60) if check.made_from else None
    result = run(pc, check.make)
    assert not check.seen and not result.checked
    (note,) = result.notes
    assert "less power" in note


def test_a_warm_processor_that_uses_less_power_is_a_fair_check() -> None:
    pc, check = SimulatedPC(), Script(SLOW)

    def power(source: HeatSource) -> float:
        slow = pc.percent["rear"] == 30 and "cpu" in pc.active
        return pc.steady_power(source) - (25 if slow and source == "cpu" else 0)

    pc.power = power
    assert run(pc, check.make).checked == SLOW


def test_the_time_left_includes_the_check(tested: CoolingResult) -> None:
    whole = estimate_seconds(PLAN)
    only_steps = estimate_seconds(PLAN, check=False)
    assert whole - only_steps == estimate_seconds(PLAN, tested)
    assert estimate_seconds(PLAN, tested) == pytest.approx(2 * 2 * 622, abs=5)
    assert estimate_seconds(PLAN, tested, check=False) == 0
    assert estimate_seconds(PLAN, replace(tested, checked=SLOW)) == 0

    pc, check = SimulatedPC(guard_band_c=None), Script(SLOW, MEDIUM)
    seen: list[tuple[float, CoolingProgress]] = []
    run(pc, check.make, limits=HOT, tell=lambda now: seen.append((pc.now, now)))
    left = [now.seconds_left or 0 for _, now in seen]
    assert left[0] == pytest.approx(whole, abs=1)
    assert left == sorted(left, reverse=True)
    checking = [now for _, now in seen if now.stage == "check" and now.loads]
    assert [now.round for now in checking] == sorted(now.round for now in checking)
    assert {now.round for now in checking} == {1, 2}
    assert "round 1" in checking[0].message and (checking[0].seconds_left or 0) > 600
    assert all(now.done == now.total == 10 for now in checking)


def test_the_longest_time_covers_what_the_first_real_pc_needed() -> None:
    """Six fans: 21 minutes until the load was found, 10 for every step, and a check
    that takes all of its time."""
    shortest, longest = estimate_range(CoolingTestPlan.quick(list("abcdef")))
    assert shortest == estimate_seconds(CoolingTestPlan.quick(list("abcdef")))
    assert longest / 60 >= 21 + 10 * 10 + 31
    assert longest / 60 == pytest.approx(188, abs=2)


def test_a_finished_test_takes_no_more_time() -> None:
    result = run(SimulatedPC(), Script(SLOW).make)
    assert estimate_range(result.plan, result) == (0, 0)


def test_quick_takes_over_an_hour_and_a_half_with_its_check() -> None:
    plan = CoolingTestPlan.quick(["a", "b", "c", "d"])
    assert estimate_seconds(plan, check=False) / 60 == pytest.approx(74, abs=2)
    assert estimate_seconds(plan) / 60 == pytest.approx(95, abs=2)


SOUNDS = profile(
    *(replace(sound(FRONT), identifier=fan, name=name) for fan, name in FANS.items())
)


@pytest.mark.parametrize(
    "limits",
    [{"cpu": 90, "gpu": 85, "ram": 80}, {"cpu": 80, "gpu": 78, "ram": 80}],
)
@pytest.mark.parametrize("plan", [PLAN, CoolingTestPlan.quick(tuple(FANS))])
def test_the_real_check_confirms_speeds_that_keep_the_limits(
    limits: Mapping[str, float], plan: CoolingTestPlan, tmp_path: Path
) -> None:
    pc = SimulatedPC()
    result = run(
        pc, lambda result: CurveCheck(SOUNDS, result), limits=limits, plan=plan
    )
    assert not less_load(result.load_shares)
    assert result.checked.keys() == FANS.keys()
    assert result.checked and min(result.checked.values()) < 100
    for loads in result.plan.loads:
        for sensor, degrees in pc.steady(loads, result.checked).items():
            assert degrees <= limits[sensor] + 0.9
    save_cooling(result, tmp_path / "result")
    loaded = load_cooling(tmp_path / "result")
    assert loaded.checks == list(result.checks) and loaded.checked == result.checked
    assert estimate_seconds(loaded.plan, loaded) == 0


@pytest.mark.parametrize("goes_after", [30, 200])
def test_a_check_begins_again_without_a_limit_that_was_wrong(goes_after: int) -> None:
    vrm = Part("VRM MOS", {}, {"cpu": 14}, {"front": 0.5}, guarded=False)
    pc = SimulatedPC(parts={**PARTS, VRM: vrm})
    seen: list[CoolingResult] = []

    def make(result: CoolingResult) -> SpeedCheck:
        seen.append(result)
        if len(seen) == 1:
            pc.at[pc.now + goes_after] = lambda: pc.missing.add(VRM)
        return CurveCheck(SOUNDS, result)

    result = run(pc, make, limits={**LIMITS, VRM: 60.0})
    assert [VRM in one.limits for one in seen] == [True, False]
    assert result.checked and result.limits == LIMITS


def test_speeds() -> None:
    """What the names above promise."""
    pc = SimulatedPC()
    speeds: Sequence[tuple[Mapping[str, float], float]] = (
        (FAST, 67),
        (MEDIUM, 72),
        (SLOW, 77),
    )
    for percents, degrees in speeds:
        assert pc.steady(("cpu",), percents)["cpu"] == pytest.approx(degrees, abs=1)
