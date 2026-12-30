"""How a cooling test ends, and what must not end it."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import override

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.fancontrol.model import (
    FanControlError,
    FansStandStillError,
    Readings,
    StoppedFan,
)
from acousticurve.measure import system
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    ENDED_EARLY,
    CoolingResult,
    CoolingTestPlan,
    Load,
    less_load,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.loads import LoadStuckError

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), (("cpu",),), (25.0,), everyday_s=60)
AT_ONCE = replace(PLAN, everyday_s=0)
LOST = FanControlError("Your fans are still using the test config.")
FAULTY = FansStandStillError(["Exhaust"])
RESTING = FansStandStillError([], [StoppedFan("Exhaust", 20)])


def never() -> bool:
    return False


def ignore(progress: CoolingProgress) -> None:
    pass


def build(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
    *,
    air_cooled: bool = False,
) -> CoolingTest:
    return CoolingTest(
        pc,
        pc,
        plan,
        limits,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        air_cooled=air_cooled,
        has_gpu=False,
    )


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingResult:
    return build(pc, plan, limits).run(ignore, never)


def ends(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    limits: Mapping[str, float] = LIMITS,
) -> CoolingTestError:
    with pytest.raises(CoolingTestError) as caught:
        run(pc, plan, limits)
    return caught.value


def later(pc: SimulatedPC, seconds: float, action: Callable[[], None]) -> None:
    pc.at[pc.now + seconds] = action


# What giving the fans back can bring


def test_a_finished_test_stays_finished_if_a_fan_stays_stopped() -> None:
    error = ends(SimulatedPC(end_fails=[None, FAULTY]))
    assert str(error) == error.still == str(FAULTY)
    assert error.fans_back, "they are on the user's own config again"
    assert (error.ended, error.ended_by) == ("", None)
    assert error.result is not None
    assert not open_steps(error.result.plan, error.result)
    assert not any(note.startswith(ENDED_EARLY) for note in error.result.notes)


def test_a_finished_test_whose_fans_are_not_back() -> None:
    error = ends(SimulatedPC(end_fails=[None, LOST]))
    assert not error.fans_back and str(LOST) in str(error)
    assert error.ended_by is None and error.result is not None


def test_a_failed_restore_does_not_hide_the_heat() -> None:
    pc = SimulatedPC(end_fails=[LOST])

    def heat_wave() -> None:
        if pc.percent["rear"] == 25:
            pc.room = 60

    pc.on_read = heat_wave
    error = ends(pc, AT_ONCE)
    assert not error.fans_back
    assert str(LOST) in str(error) and error.ended in str(error)
    assert error.ended_by == "heat" and "CPU" in error.ended
    hot = next(one for one in error.heat if one.identifier == "cpu")
    assert (hot.name, hot.limit_c) == ("CPU", 90) and hot.celsius > 88
    assert error.result is not None
    assert error.ended in error.result.notes[-1]


def test_trouble_with_the_fans_is_told_while_it_lasts() -> None:
    seen: list[CoolingProgress] = []
    with pytest.raises(CoolingTestError):
        build(SimulatedPC(end_fails=[LOST]), AT_ONCE).run(seen.append, never)
    assert (seen[-1].stage, seen[-1].lost) == ("restoring", True)
    assert "may be stopped" in seen[-1].message
    assert not any(now.lost for now in seen[:-1])


def test_a_fan_that_may_rest_does_not_end_the_test_before_it_starts() -> None:
    result = run(SimulatedPC(end_fails=[RESTING]))
    assert len(result.steps) == 5
    (note,) = result.notes
    assert str(RESTING) in note


def test_a_fan_that_should_spin_ends_the_test_before_everyday_use() -> None:
    pc = SimulatedPC(end_fails=[FAULTY])
    error = ends(pc)
    assert str(FAULTY) in str(error) and error.fans_back
    assert error.result is None and pc.now < 1010


def test_a_stop_reads_like_that_of_the_sound_test() -> None:
    pc = SimulatedPC()
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(ignore, lambda: pc.now > 1500)
    assert str(caught.value) == "You stopped the test."
    assert caught.value.ended_by == "stop" and caught.value.fans_back


def test_a_stop_while_the_fans_are_taken_over() -> None:
    pc = SimulatedPC()
    pressed: list[bool] = []
    pc.begin_asks = lambda: pressed.append(True)
    with pytest.raises(CoolingTestError, match="You stopped the test"):
        build(pc).run(ignore, lambda: bool(pressed))
    assert not any(event.startswith("begin") for event in pc.events)


@pytest.mark.parametrize("air_cooled", [True, False])
def test_the_link_hears_whether_water_cools_the_cpu(air_cooled: bool) -> None:
    pc = SimulatedPC()
    build(pc, air_cooled=air_cooled).run(ignore, never)
    assert pc.air_cooled is air_cooled


# What the PC does meanwhile


def test_windows_stays_awake_for_the_whole_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc = SimulatedPC(end_fails=[None, LOST])
    monkeypatch.setattr(system, "keep_awake", lambda: pc.events.append("awake"))
    monkeypatch.setattr(system, "let_sleep", lambda: pc.events.append("may sleep"))
    ends(pc)
    assert pc.events[0] == "awake"
    assert pc.events[-2:] == ["end", "may sleep"]
    assert pc.events.count("awake") == 1


@pytest.mark.parametrize("at", [20, 200, 700])
def test_a_few_missed_answers_end_nothing(at: float) -> None:
    pc = SimulatedPC()

    def fall_silent() -> None:
        pc.silent = True
        later(pc, 7, speak)

    def speak() -> None:
        pc.silent = False

    later(pc, at, fall_silent)
    result = run(pc)
    assert len(result.steps) == 5 and not result.notes


def test_no_answer_for_longer_ends_the_test() -> None:
    pc = SimulatedPC()
    fell_silent: list[float] = []

    def fall_silent() -> None:
        fell_silent.append(pc.now)
        pc.silent = True

    later(pc, 700, fall_silent)
    error = ends(pc)
    assert "not responding" in str(error) and error.ended_by == "fault"
    assert 10 <= pc.now - fell_silent[0] <= 14


def test_a_changed_config_ends_the_test_at_once() -> None:
    pc = SimulatedPC()
    changed: list[float] = []

    def change() -> None:
        if pc.percent["rear"] == 25:
            changed.append(pc.now)
            raise FanControlError("a different config was loaded")

    pc.on_read = change
    assert "different config" in str(ends(pc))
    assert len(changed) == 1


# Readings that cannot be right


@pytest.mark.parametrize("celsius", [127.0, 0.0, 98.0])
@pytest.mark.parametrize("at", [50, 200, 700, 1000])
def test_one_wrong_reading_changes_nothing(at: float, celsius: float) -> None:
    """While the PC cools down, while the load starts, and with a slower fan. A sensor
    shows a number like 127 when it could not be read, and anything can show a peak."""
    pc = SimulatedPC()
    later(pc, at, lambda: pc.stuck.update(cpu=celsius))
    later(pc, at + 1, pc.stuck.clear)
    result = run(pc, AT_ONCE)
    assert [step.fan for step in result.steps] == [None, "front", "rear", "floor", None]
    assert not less_load(result.load_shares)
    assert not result.left_out and not result.notes


@pytest.mark.parametrize("at", [200, 700, 1000])
def test_a_wrong_reading_before_a_missed_answer_changes_nothing(at: float) -> None:
    """What was read before then stays in use for a while."""
    pc = SimulatedPC()

    def go_wrong() -> None:
        pc.stuck["cpu"] = 98.0

    def fall_silent() -> None:
        pc.stuck.clear()
        pc.silent = True

    later(pc, at, go_wrong)
    later(pc, at + 1, fall_silent)
    later(pc, at + 5, lambda: setattr(pc, "silent", False))
    result = run(pc, AT_ONCE)
    assert len(result.steps) == 5 and not less_load(result.load_shares)
    assert not result.left_out and not result.notes


DRIVE = Part("Drive", {}, {"cpu": 3}, {}, always=20, read_every_s=60)


@pytest.mark.parametrize("at", [500, 900, 1300])
def test_a_wrong_reading_that_stays_for_a_minute_changes_nothing(at: float) -> None:
    """Drives are read seldom, and show their last value until then."""
    pc = SimulatedPC(parts={**PARTS, "drive": DRIVE})
    later(pc, at, lambda: pc.stuck.update(drive=88.0))
    later(pc, at + 60, pc.stuck.clear)
    result = run(pc, AT_ONCE, {**LIMITS, "drive": 70})
    assert len(result.steps) == 5 and not less_load(result.load_shares)
    assert not result.left_out


def test_a_drive_that_stays_hot_makes_the_fans_faster() -> None:
    """Also if it shows the same whole degree twice."""
    pc = SimulatedPC(parts={**PARTS, "drive": DRIVE}, guard_band_c=None)
    hot: list[float] = []

    def heat() -> None:
        if pc.percent["rear"] == 25 and not hot:
            hot.append(pc.now)
            pc.stuck["drive"] = 69.0
        elif hot and pc.percent["rear"] == 100 and pc.stuck:
            hot.append(pc.now)
            pc.stuck.clear()

    pc.on_read = heat
    result = run(pc, AT_ONCE, {**LIMITS, "drive": 70})
    assert [(left.fan, left.sensor) for left in result.left_out] == [("rear", "drive")]
    assert hot[1] - hot[0] < 80


def test_the_first_high_reading_of_a_drive_counts() -> None:
    """The next one comes a minute later, and until then it gets hotter."""
    drive = replace(DRIVE, cooler={"cpu": 20}, fans={"rear": 1.0})
    pc = SimulatedPC(parts={**PARTS, "drive": drive}, guard_band_c=None)
    seen: list[float] = []

    def watch() -> None:
        if pc.percent["rear"] == 25 and pc.active:
            shown = pc.read_last("drive")
            seen.extend([shown] if shown >= 68 else [])

    pc.on_read = watch
    result = run(pc, AT_ONCE, {**LIMITS, "drive": 70})
    assert ("rear", "drive") in [(left.fan, left.sensor) for left in result.left_out]
    assert len(seen) < 5


# A cooler that takes long


NEARLY_TOO_WARM = replace(
    PARTS["cpu"], cooler={"cpu": 27}, fans={"front": 0.42, "rear": 0.42, "floor": 0.42}
)
"""69 degrees at full speed, 77.5 with one fan at 25%."""


@pytest.mark.parametrize(
    ("cooler_s", "cpu_limit", "matters", "jumps_c"),
    [
        (600.0, 77.2, 0.9, 1.0),
        (600.0, 77.2, 0.42, 1.5),
        (600.0, 79.0, 0.6, 1.5),
        (600.0, 80.0, 0.9, 2.5),
        (1200.0, 77.5, 0.9, 1.5),
        (1200.0, 79.0, 0.9, 2.5),
    ],
)
def test_a_slow_cooler_with_a_jumpy_reading_ends_nothing(
    cooler_s: float, cpu_limit: float, matters: float, jumps_c: float
) -> None:
    """After a minute at full speed, the next fan began just below the threshold."""
    cpu = replace(NEARLY_TOO_WARM, fans=dict.fromkeys(FANS, matters))
    pc = SimulatedPC(parts={**PARTS, "cpu": cpu}, cooler_s=cooler_s, jumps_c=jumps_c)
    result = run(pc, AT_ONCE, {**LIMITS, "cpu": cpu_limit})
    assert not open_steps(AT_ONCE, result)


@pytest.mark.parametrize("cooler_s", [600.0, 1200.0])
def test_the_next_fan_gets_slower_only_when_there_is_room(cooler_s: float) -> None:
    pc = SimulatedPC(
        parts={**PARTS, "cpu": NEARLY_TOO_WARM}, cooler_s=cooler_s, guard_band_c=None
    )
    begins: dict[str, float] = {}

    def watch() -> None:
        for fan, percent in pc.percent.items():
            if pc.active and percent < 100:
                begins.setdefault(fan, sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = watch
    run(pc, AT_ONCE, {**LIMITS, "cpu": 79})
    assert begins.keys() == FANS.keys() and max(begins.values()) < 74.1


def test_a_part_that_full_speed_cannot_cool_that_far_is_not_waited_for() -> None:
    board = Part("Board", {}, {}, {}, always=30)
    pc = SimulatedPC(parts={**PARTS, "board": board})
    later(pc, 700, lambda: pc.stuck.update(board=78.5))
    result = run(pc, AT_ONCE, {**LIMITS, "board": 82})
    assert not open_steps(AT_ONCE, result) and not result.left_out
    calm = SimulatedPC(parts={**PARTS, "board": board})
    run(calm, AT_ONCE, {**LIMITS, "board": 82})
    assert pc.now - calm.now < 3 * 300


# A load that does not end


class StuckLoad(SimulatedPC):
    @override
    def stop(self) -> None:
        super().stop()
        if self.now > 1700:
            raise LoadStuckError("the GPU load is still running")


@pytest.mark.parametrize("loads", [(("cpu",),), (("cpu",), ("gpu",))])
def test_a_load_that_does_not_end_is_told(loads: tuple[tuple[Load, ...], ...]) -> None:
    """The fans cannot wait for it."""
    pc = StuckLoad()
    error = ends(pc, replace(AT_ONCE, loads=loads))
    assert "The heat load did not stop: the GPU load is still running." in str(error)
    assert "Restart the PC" in str(error) and "went wrong" not in str(error)
    assert error.fans_back and pc.events[-1] == "end"
    assert error.result is not None
    assert {step.loads for step in error.result.steps} == {("cpu",)}


def test_a_temperature_that_stays_wrong_ends_the_test() -> None:
    pc = SimulatedPC()
    later(pc, 700, lambda: pc.stuck.update(cpu=127.0))
    error = ends(pc, AT_ONCE)
    assert "no longer shows a value for CPU" in str(error)
    assert error.ended_by == "fault" and pc.now - 1700 < 15


def test_a_wrong_reading_is_in_no_average() -> None:
    pc = SimulatedPC()
    second = iter(range(10**9))
    pc.on_read = lambda: (
        pc.stuck.update(cpu=127.0) if next(second) % 9 == 5 else pc.stuck.clear()
    )
    steps = run(pc, AT_ONCE).steps
    assert steps[0].temperatures["cpu"] == pytest.approx(
        pc.steady(("cpu",), dict.fromkeys(FANS, 100.0))["cpu"], abs=0.5
    )


# A graphics card that sleeps


def test_a_sleeping_card_is_woken_before_the_loads_are_chosen() -> None:
    pc = SimulatedPC(card_sleeps=True)
    result = run(pc, replace(PLAN, loads=(("cpu",), ("gpu",))))
    assert result.plan.loads == (("cpu",), ("gpu",))
    assert result.names.keys() == PARTS.keys()
    assert {step.loads for step in result.steps} == {("cpu",), ("gpu",)}
    # FanControl can only protect what shows a temperature when the test begins.
    assert pc.guarded_at_begin == [set(PARTS)] * 2
    (note,) = result.notes
    assert "Graphics card" in note and "asleep" in note


def test_a_card_without_a_load_may_sleep() -> None:
    pc = SimulatedPC(card_sleeps=True)
    result = run(pc)
    assert len(result.steps) == 5
    assert "start gpu" not in pc.events
    never_measured(result)


def never_measured(result: CoolingResult) -> None:
    """But known all the same, so that the new curves can protect it."""
    assert result.names["gpu"] == "Graphics card" and result.limits["gpu"] > 0
    assert not any("gpu" in step.temperatures for step in result.steps)
    (note,) = [note for note in result.notes if "not measured" in note]
    assert note.startswith("Graphics card")


@pytest.mark.parametrize("still_sleeps", [True, False])
def test_a_test_goes_on_whether_the_card_still_sleeps_or_not(
    still_sleeps: bool,
) -> None:
    pc = SimulatedPC(card_sleeps=True)
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(ignore, lambda: pc.percent["rear"] == 25)
    earlier = caught.value.result
    assert earlier is not None
    never_measured(earlier)
    pc = SimulatedPC(card_sleeps=still_sleeps)
    test = CoolingTest(
        pc,
        pc,
        PLAN,
        LIMITS,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        has_gpu=False,
    )
    result = test.run(ignore, never)
    assert not open_steps(PLAN, result)
    never_measured(result)


def test_a_card_that_does_not_wake_up_is_left_out() -> None:
    pc = SimulatedPC(missing={"gpu"})
    result = run(pc, replace(PLAN, loads=(("cpu",), ("gpu",))), {"cpu": 90})
    assert result.plan.loads == (("cpu",),)
    assert "GPU load was skipped" in result.notes[0]
    never_measured(result)


BOTH = replace(AT_ONCE, loads=(("cpu",), ("gpu",)))


def test_a_card_that_vanishes_under_its_own_load_ends_the_test() -> None:
    """It cannot be asleep then."""
    pc = SimulatedPC()
    vanished: list[float] = []

    def vanish() -> None:
        if "gpu" in pc.active and pc.percent["rear"] == 25 and not vanished:
            vanished.append(pc.now)
            pc.missing.add("gpu")

    pc.on_read = vanish
    error = ends(pc, BOTH)
    assert "Graphics card" in str(error) and "GPU load" in str(error)
    assert error.gpu == "lost" and pc.now - vanished[0] < 15


def test_a_card_that_vanishes_as_its_load_starts_ends_the_test_too() -> None:
    pc = SimulatedPC()
    pc.on_read = lambda: pc.missing.add("gpu") if "gpu" in pc.active else None
    error = ends(pc, BOTH)
    assert "Graphics card" in str(error) and error.ended_by == "gpu"


def test_a_second_card_may_sleep_while_the_first_works() -> None:
    """The load runs on one of them only."""
    second = Part("Second card", {}, {}, {}, always=20)
    pc = SimulatedPC(parts={**PARTS, "gpu2": second})

    def sleep() -> None:
        if "gpu" in pc.active and pc.percent["rear"] == 25:
            pc.missing.add("gpu2")

    pc.on_read = sleep
    result = run(pc, BOTH)
    assert not open_steps(BOTH, result)
    (note,) = result.notes
    assert note.startswith("Second card") and "asleep" in note


# The heat after a load that was too much


def test_a_part_that_is_still_too_hot_when_the_load_has_stopped() -> None:
    """A chip can jump far above its limit, and FanControl shows it a little later."""
    hot = replace(PARTS["cpu"], chip={"cpu": 70}, cooler={"cpu": 6})
    pc = LateReadings(parts={**PARTS, "cpu": hot}, chip_s=1)
    result = run(pc, AT_ONCE)
    assert result.load_shares["cpu"] == 0.7
    assert not open_steps(AT_ONCE, result)


class LateReadings(SimulatedPC):
    """Temperatures of three seconds ago."""

    @override
    def read(self) -> Readings:
        readings = super().read()
        self.kept = [*self.kept[-3:], readings.temperatures]
        return replace(readings, temperatures=self.kept[0])

    kept: Sequence[Mapping[str, float | None]] = ()


def test_a_part_that_goes_on_heating_up_still_ends_the_test() -> None:
    pc = SimulatedPC()

    def burn() -> None:
        if pc.percent["rear"] == 25:
            pc.stuck["cpu"] = 91
        elif pc.stuck:
            pc.stuck["cpu"] += 0.1

    pc.on_read = burn
    error = ends(pc, AT_ONCE)
    assert (
        "close to its limit and kept heating up" in str(error)
        and error.ended_by == "heat"
    )
    assert pc.stuck["cpu"] < 93


# Heat from before


def test_a_pc_that_is_warm_from_everyday_use_cools_down_first() -> None:
    pc = SimulatedPC()

    def play() -> None:
        pc.heat["gpu"] = [0, 56]

    later(pc, 59, play)
    seen: list[CoolingProgress] = []
    result = build(pc).run(seen.append, never)
    assert len(result.steps) == 5
    refused = pc.events.index("refused")
    assert pc.events[refused - 1 : refused + 2] == ["end", "refused", "begin 100"]
    assert any(now.stage == "cool-down" and not now.loads for now in seen)


def test_a_pc_that_stays_warm_after_everyday_use_is_not_waited_for_all_day() -> None:
    pc = SimulatedPC()

    def play() -> None:
        pc.stuck["gpu"] = 78

    later(pc, 59, play)
    error = ends(pc)
    assert "too hot to slow the fans down" in str(error)
    assert error.ended_by == "heat" and error.result is not None
    assert pc.now < 1000 + 60 + 700


def test_a_pc_that_is_warm_at_first_is_refused_at_once() -> None:
    pc = SimulatedPC(stuck={"gpu": 78})
    assert "too hot" in str(ends(pc)) and pc.now < 1010


# Another fan that has stopped


class StoppedOther(SimulatedPC):
    """A fan that is not in the test stops when the exhaust gets slower, and the link
    does not find out why."""

    @override
    def read(self) -> Readings:
        readings = super().read()
        slow = self.percent["rear"] == 25 or self.looked_into
        self.looked_into = slow
        return replace(readings, standing=("Side fan",) if slow else ())

    looked_into = False


def test_a_look_at_another_fan_ends_with_stop() -> None:
    pc = StoppedOther()
    with pytest.raises(CoolingTestError, match="You stopped the test"):
        build(pc, AT_ONCE).run(ignore, lambda: pc.looked_into)


def test_a_look_at_another_fan_ends_with_the_load() -> None:
    pc = StoppedOther()

    def die() -> None:
        if pc.looked_into:
            pc.active = ()

    pc.on_read = die
    assert "load ended" in str(ends(pc, AT_ONCE))


def test_a_look_at_another_fan_minds_the_heat() -> None:
    pc = StoppedOther()

    def warm() -> None:
        if pc.looked_into:
            pc.room += 1

    pc.on_read = warm
    error = ends(pc, AT_ONCE)
    assert error.ended_by == "heat" and pc.room < 60
