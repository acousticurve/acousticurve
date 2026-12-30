"""Another program that works while the cooling test runs."""

import random
from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial

import pytest
from cooling_pc import FANS, FakeMeter, SimulatedPC
from test_curves_samples import FRONT, profile, sound

from acousticurve.curves.builder import build_plan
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
    HeatSource,
)
from acousticurve.measure.cooling_resume import open_steps

LIMITS = {"cpu": 95.0, "gpu": 90.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), (("cpu",),), everyday_s=60)
EXHAUST = "CPU load, Exhaust at 25%"


def run(
    pc: SimulatedPC,
    on_message: Callable[[str], None] = lambda message: None,
    earlier: CoolingResult | None = None,
    plan: CoolingTestPlan = PLAN,
) -> CoolingResult:
    def tell(progress: CoolingProgress) -> None:
        on_message(progress.message)

    test = CoolingTest(
        pc,
        pc,
        plan,
        LIMITS,
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        has_gpu=False,
    )
    return test.run(tell, lambda: False)


def program(
    pc: SimulatedPC, watts: Mapping[str, float], source: HeatSource = "cpu"
) -> Callable[[str], None]:
    """Uses this much while the step whose message begins like this runs."""

    def follow(message: str) -> None:
        fitting = [w for start, w in watts.items() if message.startswith(start)]
        pc.extra_w = {source: fitting[-1]} if fitting else {}

    return follow


def at(result: CoolingResult, fan: str, percent: float) -> CoolingStep:
    (step,) = [s for s in result.steps if (s.fan, s.asked) == (fan, percent)]
    return step


def effect(result: CoolingResult, fan: str, sensor: str = "cpu") -> float:
    model = CoolingModel(result.steps, result.left_out)
    return model.effect(fan, sensor, 25).degrees


@pytest.fixture(scope="module")
def calm() -> CoolingResult:
    return run(SimulatedPC())


def test_a_calm_pc_repeats_nothing(calm: CoolingResult) -> None:
    messages: list[str] = []
    run(SimulatedPC(), messages.append)
    assert not any("again:" in message for message in messages)
    assert {step.power_change for step in calm.steps} == {"none"}


@pytest.mark.parametrize("seed", [8, 10, 17, 20])
def test_a_program_that_works_now_and_then_does_not_change_a_step(seed: int) -> None:
    """A step that nobody marks as disturbed has to be right."""
    chance, pc = random.Random(seed), SimulatedPC(cooler_s=100)
    at = pc.now + 500
    while at < pc.now + 15000:
        lasts, watts = chance.uniform(30, 150), chance.uniform(40, 80)
        pc.at[at] = partial(pc.extra_w.__setitem__, "cpu", watts)
        pc.at[at + lasts] = partial(pc.extra_w.__setitem__, "cpu", 0.0)
        at += lasts + chance.uniform(300, 900)
    for step in run(pc).steps:
        if step.steady and step.power_change != "disturbed":
            ends = pc.steady(step.loads, step.percents)["cpu"]
            assert step.temperatures["cpu"] == pytest.approx(ends, abs=2)


def test_a_step_with_more_power_is_repeated(calm: CoolingResult) -> None:
    pc = SimulatedPC()
    result = run(pc, program(pc, {EXHAUST: 40, f"{EXHAUST} again": 0}))
    assert at(result, "rear", 25).power_change == "none"
    assert effect(result, "rear") == pytest.approx(effect(calm, "rear"), abs=0.3)
    assert not result.notes


@pytest.fixture
def disturbed() -> CoolingResult:
    pc = SimulatedPC()
    return run(pc, program(pc, {EXHAUST: 40, f"{EXHAUST} again": 80}))


def test_a_step_disturbed_twice_is_no_effect_of_the_fan(
    calm: CoolingResult, disturbed: CoolingResult
) -> None:
    step = at(disturbed, "rear", 25)
    assert step.power_change == "disturbed" and step.power_w["cpu"] > 200
    (note,) = disturbed.notes
    assert note.startswith(EXHAUST) and "does not count" in note
    # The step at 50% still tells what the exhaust does.
    for result in (calm, disturbed):
        model = CoolingModel(result.steps, result.left_out)
        assert model.effect("rear", "cpu", 50).degrees == pytest.approx(5, abs=0.3)


def test_a_disturbed_step_is_measured_when_the_test_goes_on(
    calm: CoolingResult, disturbed: CoolingResult
) -> None:
    assert open_steps(PLAN, disturbed) == {("cpu",): {"rear": [25.0]}}
    result = run(SimulatedPC(), earlier=disturbed)
    assert not open_steps(PLAN, result)
    assert not result.notes
    assert effect(result, "rear") == pytest.approx(effect(calm, "rear"), abs=0.3)


def test_a_fan_with_only_disturbed_steps_gets_no_curve() -> None:
    pc = SimulatedPC()
    watts = {
        "CPU load, Exhaust at 25%": 40,
        "CPU load, Exhaust at 25% again": 80,
        "CPU load, Exhaust at 50%": 40,
        "CPU load, Exhaust at 50% again": 80,
    }
    result = run(pc, program(pc, watts))
    sounds = profile(
        *(replace(sound(FRONT), identifier=f, name=name) for f, name in FANS.items())
    )
    plan = build_plan(sounds, result, {})
    assert [fan.identifier for fan in plan.fans] == ["front", "floor"]
    assert any(note.startswith("Exhaust was not measured") for note in plan.notes)


def test_less_power_twice_and_a_warmer_part_is_the_fans_own_effect(
    calm: CoolingResult,
) -> None:
    pc = SimulatedPC()

    def throttled(source: HeatSource) -> float:
        hot = source == "cpu" and pc.percent["rear"] == 25
        return pc.steady_power(source) - (25 if hot else 0)

    pc.power = throttled
    messages: list[str] = []
    result = run(pc, messages.append)
    assert any(message.startswith(f"{EXHAUST} again:") for message in messages)
    assert at(result, "rear", 25).power_change == "own"
    assert effect(result, "rear") == pytest.approx(effect(calm, "rear"), abs=0.3)
    (note,) = result.notes
    assert note.startswith(EXHAUST) and "18% less power" in note
    assert not open_steps(PLAN, result)


def test_less_power_without_a_warmer_part_is_not_the_fans_doing() -> None:
    pc = SimulatedPC()

    def slower(source: HeatSource) -> float:
        return pc.steady_power(source) - (25 if pc.percent["floor"] == 25 else 0)

    pc.power = slower
    result = run(pc)
    assert at(result, "floor", 25).power_change == "disturbed"
    # Nothing is known about it, so the next speed is measured as well.
    assert at(result, "floor", 50).power_change == "none"


def test_a_program_during_the_first_step_does_not_spoil_the_others(
    calm: CoolingResult,
) -> None:
    pc = SimulatedPC()
    full = "CPU load, all fans at 100%"
    result = run(pc, program(pc, {full: 60, f"{full} again": 0}))
    first, *slower, last = result.steps
    assert first.power_change == "disturbed" and last.power_change == "none"
    assert {step.power_change for step in slower} == {"none"}
    for fan in FANS:
        assert effect(result, fan) == pytest.approx(effect(calm, fan), abs=0.3)


def test_a_program_until_the_middle_spoils_what_it_ran_through() -> None:
    pc = SimulatedPC()
    fans = [f"CPU load, {FANS[fan]}" for fan in ("floor", "rear")]
    busy = {start: 60.0 for start in ("CPU load, all fans at 100%", *fans)}
    busy["CPU load, all fans at 100% again"] = 0
    order = replace(PLAN, fans=("floor", "rear", "front"))
    result = run(pc, program(pc, busy), plan=order)
    assert {fan: at(result, fan, 25).power_change for fan in FANS} == {
        "floor": "disturbed",
        "rear": "disturbed",
        "front": "none",
    }
    assert not result.left_out
    (missing,) = open_steps(order, result).values()
    assert missing == {"floor": [25, 50], "rear": [25, 50]}


SHARED = replace(CoolingTestPlan.quick(tuple(FANS), 60), loads=(("cpu",),))
AT_100 = "CPU load, all fans at 100%"
AT_60 = "CPU load, all fans at 60%"


def unlike_the_pc(result: CoolingResult) -> list[float]:
    """How far the expected processor temperatures are off, with all fans alike."""
    pc = SimulatedPC()
    model = CoolingModel(result.steps, result.left_out)
    return [
        model.temperature("cpu", speeds) - pc.steady(("cpu",), speeds)["cpu"]
        for percent in (40.0, 60.0, 100.0)
        for speeds in (dict.fromkeys(FANS, percent),)
    ]


@pytest.mark.parametrize("watts", [25.0, 40.0, 60.0])
def test_a_program_before_all_fans_were_slowed_is_not_their_doing(watts: float) -> None:
    pc = SimulatedPC(guard_band_c=None)
    result = run(pc, program(pc, {AT_100: watts, f"{AT_100} again": 0}), plan=SHARED)
    assert unlike_the_pc(result) == pytest.approx([0, 0, 0], abs=1)
    first, *others = result.steps
    assert first.power_change == "disturbed"
    assert others[-1].percents == dict.fromkeys(FANS, 100.0)
    assert {step.power_change for step in others} == {"none"}
    (note,) = result.notes
    assert "different at the start and the end" in note
    assert not open_steps(SHARED, result)


def test_a_program_until_the_fans_are_slowed_one_by_one() -> None:
    pc = SimulatedPC(guard_band_c=None)
    busy = {AT_100: 40.0, AT_60: 40.0, f"{AT_60} again": 0.0, f"{AT_100} again": 0.0}
    result = run(pc, program(pc, busy), plan=SHARED)
    assert unlike_the_pc(result) == pytest.approx([0, 0, 0], abs=1)
    first, shared, *others = result.steps
    assert first.power_change == shared.power_change == "disturbed"
    assert {step.power_change for step in others} == {"none"}


def test_what_slower_fans_do_to_the_power_stays_their_doing() -> None:
    pc = SimulatedPC(guard_band_c=None)

    def throttled(source: HeatSource) -> float:
        slowed = source == "cpu" and max(pc.percent.values()) < 100
        return pc.steady_power(source) - (25 if slowed else 0)

    pc.power = throttled
    result = run(pc, plan=SHARED)
    first, shared, *_, last = result.steps
    assert first.power_change == last.power_change == "none"
    assert last.percents == first.percents
    assert shared.power_change == "own"
    assert not result.notes


def test_nothing_is_repeated_at_full_speed_without_a_change() -> None:
    result = run(SimulatedPC(guard_band_c=None), plan=SHARED)
    assert [step.asked for step in result.steps if step.fan is None] == [100, 60, 60]


def test_a_stop_during_the_second_try_leaves_the_step_open() -> None:
    pc = SimulatedPC()
    seen: list[str] = []
    follow = program(pc, {EXHAUST: 40})

    def tell(progress: CoolingProgress) -> None:
        seen.append(progress.message)
        follow(progress.message)

    test = CoolingTest(pc, pc, PLAN, LIMITS, pc.clock, pc.sleep, FakeMeter())
    with pytest.raises(CoolingTestError) as caught:
        test.run(tell, lambda: seen[-1:] != [] and "again:" in seen[-1])
    result = caught.value.result
    assert result is not None
    assert open_steps(PLAN, result)["cpu",]["rear"] == [25, 50]


def test_a_few_watts_of_an_idle_card_do_not_count() -> None:
    pc = SimulatedPC()
    result = run(pc, program(pc, {EXHAUST: 12}, "gpu"))
    assert at(result, "rear", 25).power_change == "none"
    pc = SimulatedPC()
    changing = {EXHAUST: 50.0, f"{EXHAUST} again": 100.0}
    result = run(pc, program(pc, changing, "gpu"))
    assert at(result, "rear", 25).power_change == "disturbed"


@pytest.mark.parametrize(
    ("source", "watts", "name"), [("cpu", 70, "CPU"), ("gpu", 90, "GPU")]
)
def test_a_busy_pc_is_named_before_the_load(
    source: HeatSource, watts: float, name: str
) -> None:
    pc = SimulatedPC(extra_w={source: watts})
    messages: list[tuple[str, tuple[str, ...]]] = []
    result = run(pc, lambda message: messages.append((message, pc.active)))
    named = [active for message, active in messages if "Already under load" in message]
    assert named and not any(named)
    assert any(
        name in message for message, _ in messages if "Already under load" in message
    )
    (note,) = result.notes
    assert name in note and "under load before it started" in note


def test_a_program_that_starts_after_everyday_use_is_named_sooner() -> None:
    pc = SimulatedPC()
    messages: list[str] = []

    def start(message: str) -> None:
        messages.append(message)
        if message.startswith("Letting the PC cool down"):
            pc.extra_w = {"cpu": 35}

    run(pc, start)
    assert any("Already under load" in message for message in messages)


def test_a_program_closed_in_time_leaves_no_note() -> None:
    pc = SimulatedPC(extra_w={"cpu": 90})
    messages: list[str] = []

    def close(message: str) -> None:
        messages.append(message)
        if "Already under load" in message:
            pc.extra_w = {}

    result = run(pc, close)
    assert not result.notes
    named = next(
        i for i, message in enumerate(messages) if "Already under load" in message
    )
    assert "Letting the PC cool down" in messages[named:]
