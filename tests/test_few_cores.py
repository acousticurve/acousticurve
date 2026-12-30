"""The CPU load on only a few cores, which can heat a CPU more than on all of them."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import override

import numpy as np
import pytest
from cooling_pc import FANS, PARTS, Cores, FakeMeter, SimulatedPC
from test_cooling_checked import Script

from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    FewCores,
    HeatSource,
    Load,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.measure.cooling_time import estimate_range, estimate_seconds
from acousticurve.measure.few_cores import (
    REST_S,
    TRY_S,
    ends_at,
    in_which,
    slowness_s,
    whole_load,
)

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
EVERYTHING: tuple[Load, ...] = ("cpu", "gpu", "ram")
PLAN = CoolingTestPlan.quick(tuple(FANS))
SPEEDS = {"front": 50.0, "rear": 50.0, "floor": 50.0}


def hot_cores(spot_c: float = 2.0, cores: Cores | None = None) -> SimulatedPC:
    """Four of its eight cores draw 80 W and not 100, but 20 W each and not 12.5. With
    all fans at 100% that makes it 5 degrees hotter, and two cores make it cooler."""
    parts = {**PARTS, "cpu": replace(PARTS["cpu"], spot_c=spot_c)}
    return SimulatedPC(parts=parts, cores=cores or Cores(8))


def run(
    pc: SimulatedPC,
    cpu: float = 90.0,
    plan: CoolingTestPlan = PLAN,
    *,
    earlier: CoolingResult | None = None,
    check: Script | None = None,
    seen: list[CoolingProgress] | None = None,
    until: str = "never",
) -> CoolingResult:
    """cpu: its limit. until: the test is stopped when it gets to this stage."""
    told: list[CoolingProgress] = [] if seen is None else seen
    test = CoolingTest(
        pc,
        pc,
        plan,
        {**LIMITS, "cpu": cpu},
        pc.clock,
        pc.sleep,
        FakeMeter(None),
        earlier=earlier,
        has_gpu="gpu" in pc.can,
    )
    return test.run(
        told.append,
        lambda: bool(told) and told[-1].stage == until,
        make_check=None if check is None else check.make,
    )


def no_power(source: HeatSource) -> None:
    """Neither FanControl nor Windows shows it."""


def few_of(result: CoolingResult) -> FewCores:
    assert result.few_cores is not None
    return result.few_cores


def at_the_end(pc: SimulatedPC, percents: Mapping[str, float], cores: int) -> float:
    """Of the CPU, without the RAM load."""
    part = pc.parts["cpu"]
    shares = pc.cores.heats({"cpu": 1.0, "gpu": 1.0}, cores)
    more_w = pc.cores.more_w({"cpu": 1.0}, cores)
    return pc.room + sum(part.aims(shares, percents)) + part.spot_c * more_w


def test_the_cores_that_heat_the_cpu_most_are_found_and_measured_twice() -> None:
    pc = hot_cores()
    few = few_of(run(pc))
    assert pc.tried_cores == [4, 2, 4]
    assert (few.loads, few.cores, few.sensors) == (EVERYTHING, 4, ("cpu",))
    assert [step.asked for step in few.steps] == [100, 60]
    for step in few.steps:
        assert step.temperatures["cpu"] == pytest.approx(
            at_the_end(pc, step.percents, 4), abs=0.5
        )
    assert not few.too_hot and few.check is None


def test_each_is_compared_with_the_step_on_all_cores_at_the_same_speeds() -> None:
    result = run(hot_cores())
    fast, slow = few_of(result).steps
    whole = whole_load(result.steps, fast)
    assert whole is result.steps[0]
    assert whole_load(result.steps, slow) is result.steps[-1]
    assert fast.temperatures["cpu"] - whole.temperatures["cpu"] > 4


def test_only_the_cpu_load_changes_and_the_ram_load_rests_meanwhile() -> None:
    """It would keep more cores busy."""
    pc = hot_cores()
    run(pc)
    loads = [event for event in pc.events if event.startswith("start")]
    assert loads[1:] == [
        "start cpu+gpu+ram",
        "start gpu",
        "start cpu+gpu on 4 cores",
        "start gpu",
        "start cpu+gpu on 2 cores",
        "start cpu+gpu+ram",
        "start gpu",
        "start cpu+gpu on 4 cores",
        "start cpu+gpu+ram",
    ]
    assert {**pc.started[-1]} == dict.fromkeys(EVERYTHING, 1.0)


@pytest.mark.parametrize("power", [True, False])
def test_a_cpu_without_the_effect_goes_on_as_before(power: bool) -> None:
    pc, without = hot_cores(0.0), SimulatedPC()
    if not power:
        pc.power = without.power = no_power
    result, plain = run(pc), run(without)
    assert pc.tried_cores == [4, 2]
    assert few_of(result) == FewCores(EVERYTHING)
    for one, other in zip(result.steps, plain.steps, strict=True):
        assert (one.fan, one.percents) == (other.fan, other.percents)
        assert one.temperatures == pytest.approx(other.temperatures, abs=0.5)
    assert result.notes == plain.notes


@pytest.mark.parametrize("cores", [1, 2, 3, 6, 14, 64])
def test_every_number_of_cores(cores: int) -> None:
    pc = hot_cores(1.0, Cores(cores, alone_w=130 / cores))
    result = run(pc)
    assert not open_steps(result.plan, result)
    assert set(pc.tried_cores) == set(pc.few_cores())


def test_without_a_reading_of_the_power() -> None:
    pc = hot_cores()
    pc.power = no_power
    few = few_of(run(pc))
    assert few.cores == 4 and len(few.steps) == 2


def test_a_cpu_that_the_test_does_not_heat_has_nothing_to_compare_with() -> None:
    """Too hot under half a load as well, so there is none."""
    hot = replace(PARTS["cpu"], cooler={"cpu": 60, "gpu": 4}, spot_c=2.0)
    pc = SimulatedPC(parts={**PARTS, "cpu": hot}, cores=Cores(8))
    result = run(pc, 70)
    assert result.load_shares["cpu"] == 0
    assert pc.tried_cores == [] and few_of(result) == FewCores(EVERYTHING)


def test_half_a_cpu_load_is_compared_with_whole_threads() -> None:
    pc = hot_cores()
    result = run(pc, 71)
    assert result.load_shares["cpu"] == 0.5
    few = few_of(result)
    assert few.too_hot == "cpu" and pc.tried_cores == [4, 4]


def test_without_a_temperature_of_the_cpu_no_core_is_loaded() -> None:
    pc = hot_cores()
    pc.missing = {"cpu"}
    test = CoolingTest(
        pc,
        pc,
        PLAN,
        {"gpu": 85.0, "ram": 80.0},
        pc.clock,
        pc.sleep,
        FakeMeter(None),
        has_gpu=True,
    )
    result = test.run(lambda now: None, lambda: False)
    assert not any("cpu" in loads for loads in result.plan.loads)
    assert pc.tried_cores == [] and result.few_cores is None


def watch(pc: SimulatedPC) -> list[tuple[float, float]]:
    """When, and how hot the CPU was, while only a few cores were busy."""
    seen: list[tuple[float, float]] = []

    def look() -> None:
        if pc.busy:
            seen.append((pc.now, pc.room + sum(pc.heat["cpu"])))

    pc.on_read = look
    return seen


def test_too_hot_with_all_fans_at_full_speed_ends_it_at_once() -> None:
    pc = hot_cores(3.0)
    seen = watch(pc)
    result = run(pc, 79)
    few = few_of(result)
    assert (few.cores, few.steps, few.too_hot) == (4, (), "cpu")
    assert few.reached_c >= 77
    assert max(celsius for _, celsius in seen) < 80
    assert len(seen) < 2 * TRY_S
    assert pc.tried_cores == [4], "no other number of cores would do better"
    assert not open_steps(result.plan, result), "the test goes on without it"
    assert len(result.steps) == len(run(SimulatedPC(), 79).steps)


def test_a_very_hot_core_passes_its_limit_by_little() -> None:
    """It gets hotter by some degrees a second, so nobody waits for a second reading."""
    pc = hot_cores(8.0)
    seen = watch(pc)
    few = few_of(run(pc, 75))
    assert few.too_hot == "cpu"
    assert max(celsius for _, celsius in seen) < 75 + 6
    assert pc.tried_cores == [4], "it would do the same from a cool PC"


def test_too_hot_only_with_slower_fans_leaves_what_is_known() -> None:
    pc = hot_cores(2.5)
    seen = watch(pc)
    result = run(pc, 82)
    few = few_of(result)
    assert few.cores == 4 and not few.too_hot
    assert [step.asked for step in few.steps] == [100]
    at = len(pc.events) - 1 - pc.events[::-1].index("start cpu+gpu on 4 cores")
    after = pc.events[at + 1 :]
    assert after[0] == "stop" and "front 100" in after[:4]
    assert max(celsius for _, celsius in seen) < 82


def test_heat_that_all_cores_left_in_the_cooler_does_not_count() -> None:
    pc = hot_cores()
    few = few_of(run(pc, 78))
    assert pc.tried_cores[:3] == [4, 4, 2], "once more from a cool PC"
    assert not few.too_hot and len(few.steps) == 1


def test_a_part_that_got_too_hot_while_it_ran_still_stops_the_test() -> None:
    """The GPU, with every fan at 100%: no rule is another one here."""
    pc = hot_cores()

    def burn() -> None:
        if pc.busy:
            pc.extra_w["gpu"] = 400.0

    pc.on_read = burn
    with pytest.raises(CoolingTestError, match="close to its limit") as caught:
        run(pc)
    assert caught.value.ended_by == "heat"
    assert pc.events[-2:] == ["stop", "end"]


@pytest.mark.parametrize("which", [1, 2, 3])
def test_stopping_it_ends_the_load_and_keeps_the_steps(which: int) -> None:
    pc, seen = hot_cores(), list[CoolingProgress]()
    test = CoolingTest(
        pc, pc, PLAN, LIMITS, pc.clock, pc.sleep, FakeMeter(None), has_gpu=True
    )
    with pytest.raises(CoolingTestError) as caught:
        test.run(seen.append, lambda: len(pc.tried_cores) == which)
    assert caught.value.fans_back and not pc.active
    assert seen[-2].stage == "few-cores" and seen[-2].cores
    stopped = caught.value.result
    assert stopped is not None
    assert (stopped.few_cores is None) == (which < 3)

    pc.tried_cores.clear()
    result = run(pc, earlier=stopped)
    assert pc.tried_cores == ([4, 2, 4] if which < 3 else [])
    assert len(few_of(result).steps) == (2 if which < 3 else 1)


def test_going_on_measures_only_what_is_missing() -> None:
    pc, seen = hot_cores(), list[CoolingProgress]()
    with pytest.raises(CoolingTestError) as caught:
        run(pc, seen=seen, until="step")
    stopped = caught.value.result
    assert stopped is not None and few_of(stopped).cores == 4
    pc.tried_cores.clear()
    pc.room += 4
    result = run(pc, earlier=stopped)
    assert pc.tried_cores == [4]
    fast, slow = few_of(result).steps
    assert (fast.part, slow.part) == (0, 1)
    whole = [whole_load(result.steps, step) for step in (fast, slow)]
    assert [step.part for step in whole if step is not None] == [0, 1]


def test_a_higher_limit_makes_it_try_again() -> None:
    pc = hot_cores(3.0)
    with pytest.raises(CoolingTestError) as caught:
        run(pc, 79, until="step")
    stopped = caught.value.result
    assert stopped is not None and few_of(stopped).too_hot
    pc.tried_cores.clear()
    run(pc, 79.5, earlier=stopped)
    assert pc.tried_cores == []
    result = run(pc, 95, earlier=stopped)
    assert pc.tried_cores[:2] == [4, 2]
    assert not few_of(result).too_hot and few_of(result).steps


def test_an_older_result_goes_on_without_it(tmp_path: Path) -> None:
    whole = replace(run(SimulatedPC()), few_cores=None)
    pc, check = hot_cores(), Script(SPEEDS)
    result = run(pc, earlier=whole, check=check)
    assert result.checked == SPEEDS
    assert pc.tried_cores == [] and result.few_cores is None
    path = tmp_path / "Cooling.json"
    save_cooling(whole, path)
    text = path.read_text(encoding="utf-8")
    assert '"few_cores": null' in text
    path.write_text(text.replace(', "few_cores": null', ""), encoding="utf-8")
    assert load_cooling(path).few_cores is None


def test_it_is_saved_with_the_result(tmp_path: Path) -> None:
    check = Script(SPEEDS)
    check.tries_few_cores = True
    path = tmp_path / "Cooling.json"
    for result in (run(hot_cores(), check=check), run(hot_cores(3.0), 79)):
        save_cooling(result, path)
        assert load_cooling(path).few_cores == result.few_cores


def test_the_check_ends_with_a_few_busy_cores() -> None:
    pc, check = hot_cores(), Script(SPEEDS)
    check.tries_few_cores = True
    seen: list[CoolingProgress] = []
    result = run(pc, check=check, seen=seen)
    few = few_of(result)
    assert few.check is not None and few.check.percents == SPEEDS
    assert few.check.temperatures["cpu"] == pytest.approx(
        at_the_end(pc, SPEEDS, 4), abs=0.7
    )
    assert check.on_few == [few.check.temperatures]
    assert result.checked == SPEEDS
    assert all(step.percents == SPEEDS for step in result.checks)
    last = [now for now in seen if now.stage == "check"][-1]
    assert (last.cores, last.round) == (4, 1)


def test_speeds_that_are_too_slow_for_it_are_not_tried_when_not_meant_to_be() -> None:
    pc, check = hot_cores(), Script(SPEEDS)
    result = run(pc, check=check)
    assert few_of(result).check is None and check.on_few == []
    assert pc.tried_cores == [4, 2, 4]


class Faster(Script):
    """Has faster speeds if a few cores got the CPU too hot."""

    @override
    def on_few_cores(self, temperatures: Mapping[str, float] | None) -> bool:
        super().on_few_cores(temperatures)
        hot = temperatures is None or temperatures["cpu"] > 85 - 2
        if hot:
            self.speeds = dict.fromkeys(FANS, 80.0)
        return not hot


def test_a_few_cores_that_get_too_hot_in_the_check_get_faster_fans() -> None:
    pc, check = hot_cores(), Faster(dict.fromkeys(FANS, 40.0))
    check.tries_few_cores = True
    seen = watch(pc)
    result = run(pc, 85, check=check)
    assert len(check.on_few) == 2
    assert result.checked == dict.fromkeys(FANS, 80.0)
    few = few_of(result)
    assert few.check is not None and few.check.asked == 100
    assert few.check.percents == dict.fromkeys(FANS, 80.0)
    assert max(celsius for _, celsius in seen) < 85


def minutes(seen: Sequence[tuple[float, CoolingProgress]], stage: str) -> float:
    ends = [*(at for at, _ in seen[1:]), seen[-1][0]]
    return (
        sum(
            end - at
            for (at, now), end in zip(seen, ends, strict=True)
            if now.cores and stage in ("", now.stage)
        )
        / 60
    )


def test_it_takes_six_minutes_of_a_quick_test() -> None:
    pc, check = hot_cores(), Script(SPEEDS)
    check.tries_few_cores = True
    seen: list[tuple[float, CoolingProgress]] = []
    test = CoolingTest(
        pc, pc, PLAN, LIMITS, pc.clock, pc.sleep, FakeMeter(None), has_gpu=True
    )
    test.run(
        lambda now: seen.append((pc.now, now)), lambda: False, make_check=check.make
    )
    assert 5 < minutes(seen, "") <= 6.2
    assert 4 * (REST_S + TRY_S) == 360
    left = [now.seconds_left for _, now in seen]
    assert all(seconds is not None for seconds in left)


def test_the_time_to_expect_has_it() -> None:
    drive_only = replace(PLAN, loads=(("gpu",),))
    assert estimate_seconds(drive_only) == estimate_seconds(PLAN) - 180
    shortest, longest = estimate_range(PLAN)
    assert (shortest, longest) == (
        estimate_range(drive_only)[0] + 180,
        estimate_range(drive_only)[1] + 360,
    )
    whole = run(hot_cores())
    left = estimate_seconds(PLAN, whole)
    assert left == estimate_seconds(PLAN, replace(whole, few_cores=None)) + 90
    assert estimate_seconds(PLAN, replace(whole, checked=SPEEDS)) == 0


def test_the_set_of_loads_that_heats_the_cpu_most() -> None:
    assert in_which(CoolingTestPlan(("a",)).loads) == EVERYTHING
    assert in_which((("cpu",), ("gpu",))) == ("cpu",)
    assert in_which((("gpu",), ("ram",))) is None


@pytest.mark.parametrize("slowness", [60.0, 120.0, 250.0])
@pytest.mark.parametrize("jumps_c", [0.0, 1.0])
def test_where_a_cooler_ends_up_shows_before_it_is_there(
    slowness: float, jumps_c: float
) -> None:
    rng = np.random.default_rng(4)

    def after(seconds: int, start: float, end: float) -> np.ndarray:
        at = np.arange(seconds)
        chip = 10 * np.exp(-at / 3)
        cooler = end + (start - end) * np.exp(-at / slowness)
        return cooler - chip + rng.normal(0, jumps_c, seconds)

    found = slowness_s(after(1500, 40, 70))
    assert found == pytest.approx(slowness, rel=0.25)
    for start, end in ((68, 74), (74, 68)):
        assert ends_at(after(70, start, end), found) == pytest.approx(end, abs=2.5)
