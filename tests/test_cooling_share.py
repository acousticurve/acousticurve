"""A load that is too much for a PC, even with all of its fans at full speed."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import override

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC
from test_cooling_checked import Script

from acousticurve.curves.sensors import was_heated
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    Load,
    Shares,
    less_load,
)
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_step import LessLoad
from acousticurve.measure.cooling_store import load_cooling, save_cooling

DRIVE = "/nvme/0/temperature/0"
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
    [(50, [1]), (66, [1, 0.5]), (90, [1, 0.5])],
)
def test_a_load_that_gets_too_hot_is_lowered(
    degrees: float, shares: Sequence[float]
) -> None:
    pc = pc_with(degrees)
    result = run(pc)
    # The load that fits runs again, from cold. Then comes the GPU load.
    again = shares[-1:] if len(shares) > 1 else []
    assert pc.shares == [*shares, *again, 1]
    assert result.load_shares == {"cpu": shares[-1], "gpu": 1}
    assert not open_steps(result.plan, result)
    steps = [step for step in result.steps if step.loads == ("cpu",)]
    assert len(steps) == 5, "none of a load that was too much"
    # At 100%, and so with room for what slower fans do.
    assert steps[0].temperatures["cpu"] == pytest.approx(
        22 + degrees * shares[-1], abs=0.4
    )
    assert len(result.load_rises) == 2
    notes = [note for note in result.notes if ", so the test used " in note]
    assert len(notes) == (len(shares) > 1)
    if notes:
        assert notes[0].startswith("CPU load") and f"{shares[-1]:.0%}" in notes[0]


AT_ONCE = replace(PLAN, loads=(("cpu", "gpu", "ram"),))
DIMM = "/memory/dimm/1/temperature/0"


def run_with_ram(
    ram: Part,
    plan: CoolingTestPlan,
    gpu: Part = PARTS["gpu"],
    ram_limit: float = 57.0,
) -> tuple[SimulatedPC, CoolingResult]:
    parts = {"cpu": PARTS["cpu"], "gpu": gpu, DIMM: ram}
    pc = SimulatedPC(parts=parts, cooler_s=120)
    limits = {"cpu": 80.0, "gpu": 78.0, DIMM: ram_limit}
    result = build(pc, plan, limits=limits).run(lambda now: None, lambda: False)
    for step in result.steps:
        assert all(step.temperatures[s] < limit + 1.5 for s, limit in limits.items())
    return pc, result


def test_each_part_gets_only_as_much_less_load_as_it_needs() -> None:
    """The RAM and the GPU get too warm at different times, and the CPU has room."""
    gpu = Part("GPU", {"gpu": 40}, {"gpu": 25}, {"front": 0.3})
    ram = Part("RAM", {"ram": 2}, {"ram": 55, "cpu": 6, "gpu": 8}, {"rear": 0.5})
    pc, result = run_with_ram(ram, AT_ONCE, gpu)
    assert result.load_shares == {"cpu": 1, "gpu": 0.7, "ram": 0.35}
    assert pc.started[-1] == result.load_shares, "from cold, and until the end"
    assert not open_steps(result.plan, result)
    (note,) = [note for note in result.notes if ", so the test used " in note]
    assert "RAM and GPU each got above its limit" in note
    assert f"{result.load_shares['gpu']:.0%} of the GPU load" in note
    # One cooldown in all, not one for each try.
    longest = 60 * 15 * (len(AT_ONCE.fans) + 2)
    assert pc.now - 1000 < longest + 60 * 25


def test_a_card_keeps_its_full_load_unless_it_gets_above_its_limit() -> None:
    """It has fans of its own, which get faster as it warms. As on a real PC, where a
    card with a limit of 80 °C had to run at 35% because it reached 72 °C."""
    ram = Part("RAM", {"ram": 2}, {"ram": 10, "cpu": 6}, {"rear": 0.5})
    near = Part("GPU", {"gpu": 22}, {"gpu": 30}, {"front": 0.05})
    _, result = run_with_ram(ram, AT_ONCE, near)
    assert result.load_shares == {"cpu": 1, "gpu": 1, "ram": 1}
    too_near = Part("GPU", {"gpu": 22}, {"gpu": 40}, {"front": 0.05})
    _, result = run_with_ram(ram, AT_ONCE, too_near)
    assert result.load_shares == {"cpu": 1, "gpu": 0.7, "ram": 1}


@pytest.mark.parametrize(("degrees", "share"), [(62.8, 1), (63.6, 0.5)])
def test_with_all_fans_at_full_speed_a_part_may_get_to_its_limit(
    degrees: float, share: float
) -> None:
    """That is 85 °C, or 63 warmer than the room. People chose it, so the test leaves
    no room below it."""
    assert run(pc_with(degrees)).load_shares["cpu"] == share


def test_ram_without_a_load_of_its_own_may_get_to_its_limit() -> None:
    """The others are what a game does, so they do not get less for it."""
    ram = Part("RAM", {"ram": 2}, {"ram": 20, "cpu": 20, "gpu": 19}, {"rear": 0.01})
    _, result = run_with_ram(ram, AT_ONCE, ram_limit=63)
    assert result.load_shares == {"cpu": 1, "gpu": 1, "ram": 0}
    hotter = Part("RAM", {"ram": 2}, {"ram": 20, "cpu": 20, "gpu": 23}, {"rear": 0.01})
    _, result = run_with_ram(hotter, AT_ONCE, ram_limit=63)
    assert result.load_shares == {"cpu": 0.5, "gpu": 1, "ram": 0}


@pytest.mark.parametrize(
    ("cpu", "gpu", "shares"),
    [
        (45, 2, {"cpu": 0.5, "gpu": 1, "ram": 0}),
        (2, 45, {"cpu": 1, "gpu": 0.7, "ram": 0}),
        (24, 40, {"cpu": 0, "gpu": 1, "ram": 0}),
    ],
)
def test_the_load_that_warms_the_ram_is_lowered(
    cpu: float, gpu: float, shares: Shares
) -> None:
    """Which one that is differs from PC to PC, so the test tries it. On a real one, the
    memory was at 57 °C with the CPU load and at 39 °C with the GPU load."""
    ram = Part("RAM", {"ram": 2}, {"ram": 20, "cpu": cpu, "gpu": gpu}, {"rear": 0.01})
    _, result = run_with_ram(ram, AT_ONCE, ram_limit=63)
    assert result.load_shares == shares


class HotterWithLess(Part):
    """A processor that does half the work with fewer cores or at a higher clock."""

    @override
    def aims(self, shares: Shares, percent: Mapping[str, float]) -> list[float]:
        much = shares.get("cpu", 0.0)
        return super().aims({**shares, "cpu": 1.1 if 0 < much < 1 else much}, percent)


HOTTER = HotterWithLess("CPU", {"cpu": 33}, {"cpu": 33, "gpu": 4}, {"rear": 0.4})


def test_a_processor_that_half_a_load_does_not_cool_gets_none() -> None:
    pc = SimulatedPC(parts={**PARTS, "cpu": HOTTER})
    result = build(pc, AT_ONCE).run(lambda now: None, lambda: False)
    assert [one["cpu"] for one in pc.started] == [1, 0.5, 0, 0]
    assert result.load_shares == {"cpu": 0, "gpu": 1, "ram": 1}
    assert not open_steps(result.plan, result)
    (note,) = [note for note in result.notes if ", so the test used " in note]
    assert "so the test used no CPU load. Half of the CPU load was still" in note


def test_a_cpu_load_alone_that_half_of_does_not_help_is_left_out() -> None:
    pc = SimulatedPC(parts={**PARTS, "cpu": HOTTER})
    result = run(pc)
    assert pc.shares == [1, 0.5, 1]
    assert result.plan.loads == (("gpu",),)
    (note,) = result.notes
    assert note.startswith("CPU load: left out") and "50% of the CPU load" in note


def test_a_processor_without_a_load_does_not_have_to_get_warm() -> None:
    """Then only the graphics card works."""
    ram = Part("RAM", {"ram": 2}, {"ram": 20, "cpu": 60, "gpu": 4}, {"rear": 0.01})
    _, result = run_with_ram(ram, replace(AT_ONCE, loads=(("cpu", "gpu"),)))
    assert result.load_shares == {"cpu": 0.5, "gpu": 1}
    hotter = replace(ram, cooler={"cpu": 90, "gpu": 4})
    _, result = run_with_ram(hotter, replace(AT_ONCE, loads=(("cpu", "gpu"),)))
    assert result.load_shares == {"cpu": 0, "gpu": 1}
    assert was_heated("gpu", result) and not was_heated("cpu", result)


def test_ram_that_the_others_warm_needs_no_load_of_its_own() -> None:
    ram = Part("RAM", {"ram": 2}, {"ram": 110, "cpu": 6}, {"rear": 0.5})
    _, result = run_with_ram(ram, AT_ONCE)
    assert result.load_shares == {"cpu": 1, "gpu": 1, "ram": 0}
    assert any("used no RAM load." in note for note in result.notes)
    alone = replace(PLAN, loads=(("gpu",), ("ram",)))
    _, result = run_with_ram(ram, alone)
    assert result.plan.loads == (("gpu",),), "nothing is left of a RAM load alone"


def test_a_drive_that_is_read_once_a_minute_gets_time_to_cool_down() -> None:
    """One old reading must not take the load down to the least."""
    drive = Part("SSD", {}, {"cpu": 30, "gpu": 20}, {"front": 0.2}, read_every_s=60)
    pc = SimulatedPC(parts={**PARTS, "/nvme/0/temperature/0": drive}, cooler_s=120)
    limits = {"cpu": 85.0, "gpu": 80.0, "/nvme/0/temperature/0": 70.0}
    result = build(pc, AT_ONCE, limits=limits).run(lambda now: None, lambda: False)
    assert result.load_shares == {"cpu": 0.5, "gpu": 1, "ram": 1}


def pc_with_drive(degrees: float, cooler_s: float) -> SimulatedPC:
    """Whose drive the CPU load and the GPU load warm, half of that each."""
    drive = Part("SSD", {}, {"cpu": degrees / 2, "gpu": degrees / 2}, {"front": 0.2})
    return SimulatedPC(parts={**PARTS, DRIVE: drive}, cooler_s=cooler_s)


def test_a_part_that_gets_too_hot_without_a_load_ends_the_test() -> None:
    """Also while another one cools down, before the next load is tried."""
    pc = pc_with_drive(51, cooler_s=200)
    broke_at: list[float] = []

    def breaks(now: CoolingProgress) -> None:
        if now.stage == "find-load" and not broke_at:
            broke_at.append(pc.now)
            pc.at[pc.now + 15] = lambda: pc.stuck.update(ram=95.0)

    test = build(pc, AT_ONCE, limits={**LIMITS, "ram": 80.0, DRIVE: 70.0})
    with pytest.raises(CoolingTestError, match="Memory got above") as caught:
        test.run(breaks, lambda: False)
    assert caught.value.ended_by == "heat"
    assert pc.now - broke_at[0] < 30
    assert len(pc.started) == 1, "no load starts with a part that is too hot"


@pytest.mark.parametrize("cooler_s", [200, 300])
def test_a_processor_that_still_cools_down_without_a_load_is_not_broken(
    cooler_s: float,
) -> None:
    """The RAM load hardly warms it, and it got warm under its own load before."""
    pc = pc_with_drive(60, cooler_s)
    limits = {"cpu": 90.0, "gpu": 88.0, "ram": 80.0, DRIVE: 65.0}
    test = CoolingTest(
        pc, pc, AT_ONCE, limits, pc.clock, pc.sleep, FakeMeter(), has_gpu=True
    )
    assert test.run(lambda now: None, lambda: False).load_shares["cpu"] == 0


@pytest.mark.parametrize("warmer", [0, 1])
@pytest.mark.parametrize("steps", [3, None])
def test_a_processor_without_a_load_need_not_warm_on_another_day(
    warmer: float, steps: int | None
) -> None:
    """The RAM load can warm it by hardly a degree. steps: None if only the new speeds
    are left to check."""
    cooler: Shares = {"cpu": 25, "gpu": 1}
    cpu = Part("CPU", {"cpu": 20, "ram": warmer}, cooler, {"front": 0.2, "rear": 0.4})
    limits = {"cpu": 90.0, "gpu": 88.0, "ram": 80.0, DRIVE: 65.0}

    def another_day() -> SimulatedPC:
        pc = pc_with_drive(60, cooler_s=200)
        pc.parts = {**pc.parts, "cpu": cpu}
        return pc

    earlier = build(another_day(), AT_ONCE, limits=limits).run(
        lambda now: None, lambda: False
    )
    assert earlier.load_shares["cpu"] == 0
    if steps is not None:
        earlier = replace(earlier, steps=earlier.steps[:steps])
    check = Script(dict.fromkeys(FANS, 60.0), limits=limits)
    result = build(another_day(), earlier.plan, earlier, limits).run(
        lambda now: None, lambda: False, None, check.make
    )
    assert result.checked


def test_a_processor_whose_reading_stands_still_ends_the_test() -> None:
    """Also without a load of its own: nothing would protect it."""
    pc = pc_with_drive(60, cooler_s=200)
    limits = {"cpu": 90.0, "gpu": 88.0, "ram": 80.0, DRIVE: 65.0}
    earlier = build(pc, AT_ONCE, limits=limits).run(lambda now: None, lambda: False)
    assert earlier.load_shares["cpu"] == 0
    pc = pc_with_drive(60, cooler_s=200)
    pc.stuck["cpu"] = 40.0
    check = Script(dict.fromkeys(FANS, 60.0), limits=limits)
    with pytest.raises(CoolingTestError, match="CPU did not heat up"):
        build(pc, earlier.plan, earlier, limits).run(
            lambda now: None, lambda: False, None, check.make
        )


def test_the_gpu_in_the_cpu_is_not_the_cards_doing() -> None:
    inside = "/gpu-amd/0/temperature/0"
    chip = Part("AMD Radeon(TM) Graphics GPU Core", {"cpu": 30}, {"cpu": 32}, {})
    pc = SimulatedPC(parts={**PARTS, inside: chip})
    test = CoolingTest(
        pc,
        pc,
        AT_ONCE,
        {"cpu": 90.0, "gpu": 80.0, inside: 80.0},
        pc.clock,
        pc.sleep,
        FakeMeter(),
        has_gpu=True,
    )
    result = test.run(lambda now: None, lambda: False)
    assert result.load_shares == {"cpu": 0.5, "gpu": 1, "ram": 1}


def test_a_stop_while_the_load_is_being_found() -> None:
    pc = pc_with(90)
    seen: list[CoolingProgress] = []
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(seen.append, lambda: "find-load" in [one.stage for one in seen])
    assert caught.value.ended_by == "stop" and caught.value.fans_back
    assert pc.events[-2:] == ["stop", "end"] and not pc.active


def test_ram_that_had_no_load_of_its_own_counts_as_not_heated() -> None:
    ram = Part("RAM", {"ram": 2}, {"ram": 110, "cpu": 10, "gpu": 4}, {"rear": 0.5})
    _, result = run_with_ram(ram, AT_ONCE)
    assert result.load_shares["ram"] == 0
    assert was_heated("cpu", result) and not was_heated(DIMM, result)


def test_the_load_on_a_hot_part_is_lowered_first() -> None:
    search = LessLoad({"cpu": 1, "gpu": 1, "ram": 1})
    assert search.lower("gpu", "gpu", None) == {"cpu": 1, "gpu": 0.7, "ram": 1}
    assert search.lower("cpu", "cpu", None) == {"cpu": 0.5, "gpu": 0.7, "ram": 1}
    assert search.lower("cpu", "cpu", None) == {"cpu": 0, "gpu": 0.7, "ram": 1}


def test_one_load_always_runs() -> None:
    assert LessLoad({"cpu": 0.5}).lower("cpu", "cpu", None) is None
    assert LessLoad({"ram": 0.35}).lower("ram", "ram", None) is None
    assert LessLoad({"cpu": 0.5, "ram": 0}).lower("cpu", "cpu", None) is None
    search = LessLoad({"cpu": 0, "ram": 0.5})
    assert search.lower("ram", "ram", None) == {"cpu": 0, "ram": 0.35}
    assert search.lower("ram", "ram", None) is None


def test_what_the_other_loads_do_is_measured() -> None:
    """Also what the part does before the first of them gets lower."""
    search = LessLoad({"cpu": 1, "gpu": 1, "ram": 0.5})
    search.lower("ram", "ram", None)
    assert not search.compares("ram"), "its own load can still get lower"
    search.lower("ram", "ram", None)
    assert search.compares("ram") and search.compares(None)
    assert not LessLoad({"cpu": 0.5}).compares("cpu"), "there is no other"


def test_a_load_that_did_not_help_gets_back_what_it_had() -> None:
    search = LessLoad({"cpu": 1, "gpu": 1})
    assert search.lower("drive", None, 72) == {"cpu": 0.5, "gpu": 1}
    assert search.lower("drive", None, 71) == {"cpu": 0, "gpu": 1}
    assert search.lower("drive", None, 70) == {"cpu": 1, "gpu": 0.7}
    assert search.lower("drive", None, 69) == {"cpu": 1, "gpu": 0.5}


def test_a_load_that_helped_too_little_stays_low() -> None:
    search = LessLoad({"cpu": 0.5, "gpu": 1})
    assert search.lower("drive", None, 80) == {"cpu": 0, "gpu": 1}
    assert search.lower("drive", None, 75) == {"cpu": 0, "gpu": 0.7}


def test_without_knowing_the_end_no_load_is_raised_again() -> None:
    search = LessLoad({"cpu": 0.5, "gpu": 1})
    assert search.lower("drive", None, None) == {"cpu": 0, "gpu": 1}
    assert search.lower("drive", None, 75) == {"cpu": 0, "gpu": 0.7}


def test_loads_that_only_help_together_are_lowered_together() -> None:
    search = LessLoad({"cpu": 0.5, "gpu": 0.5})
    seen: list[Shares | None] = []
    while not seen or seen[-1] is not None:
        seen.append(search.lower("drive", None, 72))
    assert seen == [
        {"cpu": 0, "gpu": 0.5},
        {"cpu": 0.5, "gpu": 0.35},
        {"cpu": 0, "gpu": 0.35},
        None,
    ]


def test_the_pc_cools_down_before_the_load_starts_again() -> None:
    pc = pc_with(66)
    stops: list[float] = []

    def watch() -> None:
        if not pc.active:
            stops.append(sum(pc.heat["cpu"]) + pc.room)

    pc.on_read = watch
    result = run(pc)
    tries = ["start cpu", "stop"] * 2
    assert pc.events[:7] == ["begin 100", *tries, "start cpu", "front 40"]
    rise = result.load_rises[0].values["cpu"]
    assert rise[:30].max() < 26
    assert max(stops) < 85


def test_the_page_and_the_log_say_why_the_load_starts_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    pc = pc_with(66)
    seen: list[str] = []
    build(pc).run(lambda now: seen.append(now.message), lambda: False)
    name = PARTS["cpu"].name
    finds = (
        f"Finding a load that your PC can cool. {name} got above its limit even "
        "with all fans at 100%"
    )
    why = (
        f"Letting the PC cool down. {name} got above its limit even with all fans "
        "at 100%, so there is less load now"
    )
    assert why in seen and why in caplog.messages
    assert seen.index("Letting the PC cool down") < seen.index(finds) < seen.index(why)
    assert "Letting the PC cool down" in seen[seen.index(why) :], "not the next load"
    steps = [m for m in caplog.messages if "ettled, " in m]
    assert len(steps) == 2 * (len(FANS) + 2)
    assert "settled, 50% of the CPU load; " in steps[0] and " °C" in steps[0]
    assert "settled, full load; " in steps[-1]


def test_a_load_that_is_always_too_much_is_left_out() -> None:
    pc = pc_with(200)
    seen: list[CoolingProgress] = []
    result = build(pc).run(seen.append, lambda: False)
    assert pc.shares == [1, 0.5, 1]
    assert result.plan.loads == (("gpu",),)
    assert {step.loads for step in result.steps} == {("gpu",)}
    assert result.load_shares == {"gpu": 1}, "of what was measured"
    assert not open_steps(result.plan, result)
    (note,) = result.notes
    assert note.startswith("CPU load: left out") and "50%" in note
    assert (seen[-1].done, seen[-1].total) == (5, 5)


def test_nothing_is_left_when_every_load_is_too_much() -> None:
    pc = pc_with(200)
    with pytest.raises(CoolingTestError, match="50%") as caught:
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
    assert not less_load(result.load_shares) and not result.notes


def stopped_at(message: str, pc: SimulatedPC) -> CoolingResult:
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        build(pc).run(lambda now: seen.append(now.message), lambda: message in seen)
    assert caught.value.result is not None
    return caught.value.result


def test_a_test_goes_on_with_the_share_it_had(tmp_path: Path) -> None:
    save_cooling(stopped_at("CPU load, Exhaust at 40%", pc_with(66)), tmp_path / "a")
    earlier = load_cooling(tmp_path / "a")
    assert earlier.load_shares == {"cpu": 0.5}
    pc = pc_with(66)
    result = run(pc, earlier.plan, earlier)
    assert pc.shares == [0.5, 1]
    assert result.load_shares == {"cpu": 0.5, "gpu": 1}
    assert not open_steps(result.plan, result)


def test_a_share_that_has_become_too_much_begins_that_load_afresh() -> None:
    """Steps under different loads do not compare."""
    earlier = stopped_at("CPU load, Exhaust at 40%", pc_with(50))
    pc = pc_with(50, room=39)
    seen: list[CoolingProgress] = []
    result = build(pc, earlier.plan, earlier).run(seen.append, lambda: False)
    assert seen[-1].done == seen[-1].total == 10
    assert pc.shares[:2] == [1, 0.5]
    steps = [step for step in result.steps if step.loads == ("cpu",)]
    assert {step.part for step in steps} == {1}
    assert [step.fan for step in steps] == [None, "front", "rear", "floor", None]
    assert result.load_shares["cpu"] == 0.5
    (note,) = [note for note in result.notes if "before the test was stopped" in note]
    assert note.startswith("CPU load: ") and "CPU got above its limit" in note


def test_notes_on_steps_that_no_longer_count_are_gone() -> None:
    earlier = stopped_at("CPU load, Exhaust at 40%", pc_with(50))
    old = "CPU load, Front intakes at 40%: the load kept changing."
    kept = "GPU load, Front intakes at 40%: the load kept changing."
    earlier = replace(earlier, notes=(*earlier.notes, old, kept))
    pc = pc_with(50, room=39)
    result = run(pc, earlier.plan, earlier)
    assert kept in result.notes and old not in result.notes


def test_a_test_in_one_go_measures_nothing_again() -> None:
    assert not any("measured again" in note for note in run(pc_with(66)).notes)
