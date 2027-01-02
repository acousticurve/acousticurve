from dataclasses import replace

import pytest

from acousticurve.fancontrol.guards import full_speed_at
from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.ui.cooling_limits import Level, PartLimits, too_high

CPU = Temperature("/amdcpu/0/temperature/0", "CPU Package", 90)
GPU = Temperature("/gpu-nvidia/0/temperature/0", "GPU Core", 85)
HOT_SPOT = Temperature("/gpu-nvidia/0/temperature/2", "GPU Hot Spot", 100)
RAM = Temperature("/memory/dimm/0", "DIMM #1", 70)
DRIVE = Temperature("/nvme/0/temperature/0", "Composite Temperature", 80)
HARD_DISK = Temperature("/hdd/0/temperature/0", "Temperature", 55, maximum_c=60)
WATER = Temperature("Plugin/water", "Water", 80)
ALL = [CPU, GPU, HOT_SPOT, RAM, DRIVE, WATER]
NOW = Readings({}, {}, {CPU.identifier: 45.0, GPU.identifier: 40.0})


def test_each_part_has_a_row_with_its_usual_limit() -> None:
    rows = PartLimits().rows(ALL, NOW, fahrenheit=False)
    assert [(r.part, r.text, r.highest, r.reading) for r in rows] == [
        ("CPU", "85 °C", 85, "Now 45 °C"),
        ("GPU", "80 °C", 80, "Now 40 °C"),
        ("RAM", "65 °C", 65, "No reading now"),
        ("SSD", "70 °C", 75, "No reading now"),
    ]
    assert PartLimits().rows(ALL, NOW, fahrenheit=True)[0].text == "185 °F"


@pytest.mark.parametrize("wanted", [90, 1000])
def test_no_limit_comes_closer_than_5_degrees_to_the_overheat_protection(
    wanted: int,
) -> None:
    limits = PartLimits()
    for part in ("CPU", "GPU", "RAM", "SSD"):
        limits.choose(part, wanted)
    found = limits.by_sensor(ALL)
    assert set(found) == {t.identifier for t in ALL if t is not WATER}
    assert all(found[t.identifier] <= t.limit_c - 5 for t in ALL if t is not WATER)
    # A device that says that it gets damaged earlier.
    fragile = [Temperature(CPU.identifier, CPU.name, 72.5)]
    assert limits.by_sensor(fragile) == {CPU.identifier: 67}


def test_a_lower_limit_counts_for_every_sensor_of_the_part() -> None:
    limits = PartLimits()
    limits.choose("GPU", 74)
    found = limits.by_sensor(ALL)
    assert (found[GPU.identifier], found[HOT_SPOT.identifier]) == (74, 89)
    assert found[CPU.identifier] == 85
    limits.choose("GPU", 0)
    assert limits.rows(ALL, NOW, fahrenheit=False)[1].degrees == 40


def test_the_limits_of_an_earlier_test_are_offered_again() -> None:
    limits = PartLimits()
    limits.choose("CPU", 78)
    limits.choose("GPU", 71)
    again = PartLimits()
    again.remember(limits.by_sensor(ALL))
    assert again.by_sensor(ALL) == limits.by_sensor(ALL)
    again.choose("CPU", 80)
    assert again.rows(ALL, NOW, fahrenheit=False)[0].degrees == 80


CPU_95 = replace(CPU, maximum_c=95)
CARD_93 = replace(GPU, limit_c=88, maximum_c=93)
KNOWN = [CPU_95, CARD_93, HOT_SPOT, RAM, DRIVE, WATER]
OWN_GRAPHICS = Temperature(
    "/gpu-amd/0/temperature/0", "GPU Core", 85, device="AMD Radeon(TM) Graphics"
)
LEVELS: tuple[Level, ...] = ("low", "medium", "high")


def degrees(limits: PartLimits, temperatures: list[Temperature]) -> list[int]:
    return [r.degrees for r in limits.rows(temperatures, NOW, fahrenheit=False)]


@pytest.mark.parametrize(
    ("level", "cpu", "gpu"), [("low", 80, 78), ("medium", 85, 83), ("high", 90, 88)]
)
def test_each_level_is_measured_from_the_maximum(
    level: Level, cpu: int, gpu: int
) -> None:
    limits = PartLimits(level)
    # RAM and drives are the same in all of them.
    assert degrees(limits, KNOWN) == [cpu, gpu, 65, 70]
    rows = limits.rows(KNOWN, NOW, fahrenheit=False)
    assert [row.highest for row in rows] == [90, 88, 65, 75]
    assert [row.maximum_c for row in rows] == [95, 93, None, None]
    assert rows[0].reading == "Now 45 °C, maximum 95 °C"
    assert limits.by_sensor(KNOWN)[HOT_SPOT.identifier] == min(95 + gpu - 83, 95)


@pytest.mark.parametrize(
    ("level", "expected"),
    [("low", [80, 75]), ("medium", [85, 80]), ("high", [85, 80])],
)
def test_nothing_goes_higher_than_before_without_a_known_maximum(
    level: Level, expected: list[int]
) -> None:
    limits = PartLimits(level)
    assert degrees(limits, ALL)[:2] == expected
    limits.choose("CPU", 100)
    limits.choose("GPU", 100)
    assert degrees(limits, ALL)[:2] == [85, 80]
    assert all(
        limit <= t.limit_c - 5
        for t in ALL
        if (limit := limits.by_sensor(ALL).get(t.identifier)) is not None
    )


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("more", [0, 1, 100])
def test_the_protection_is_always_above_a_limit_and_below_the_maximum(
    level: Level, more: int
) -> None:
    limits = PartLimits(level)
    for part, now in zip(("CPU", "GPU"), degrees(limits, KNOWN), strict=False):
        limits.choose(part, now + more)
    found = limits.by_sensor(KNOWN)
    for one in KNOWN:
        if one is WATER:
            continue
        limit = found[one.identifier]
        protection = full_speed_at(one, limit)
        assert protection == limit + 3
        assert protection <= one.limit_c or protection <= (one.maximum_c or 0) - 2


def test_the_sensors_of_an_intel_cpu_share_its_limit() -> None:
    package = Temperature("/intelcpu/0/temperature/4", "Package", 90, maximum_c=100)
    core = replace(package, identifier="/intelcpu/0/temperature/2")
    # Nobody knows how hot this one may get.
    other = replace(package, identifier="/intelcpu/0/temperature/9", maximum_c=None)
    found = PartLimits("high").by_sensor([other, package, core])
    assert [*found.values()] == [85, 95, 95]
    assert [*PartLimits("medium").by_sensor([package]).values()] == [90]


def test_the_separate_gpu_decides_and_not_the_one_in_the_cpu() -> None:
    both = [CPU_95, OWN_GRAPHICS, CARD_93]
    assert degrees(PartLimits("high"), both) == [90, 88]
    found = PartLimits("high").by_sensor(both)
    assert found[OWN_GRAPHICS.identifier] == 80
    assert degrees(PartLimits(), [CPU_95, OWN_GRAPHICS]) == [85, 80]


def test_the_options_show_the_temperatures_of_this_pc() -> None:
    options = PartLimits().options(KNOWN, fahrenheit=False)
    assert [(o.key, o.name, o.tag, o.chosen, o.facts) for o in options] == [
        ("low", "Low limits", "", False, ("CPU 80 °C, GPU 78 °C",)),
        ("medium", "Medium limits", "Recommended", True, ("CPU 85 °C, GPU 83 °C",)),
        ("high", "High limits", "", False, ("CPU 90 °C, GPU 88 °C",)),
    ]
    assert options[2].text == (
        "5 °C below the maximum. Warmer parts allow slower, quieter fans."
    )
    in_fahrenheit = PartLimits().options(KNOWN, fahrenheit=True)
    assert in_fahrenheit[2].text.startswith("9 °F below the maximum.")
    assert in_fahrenheit[2].facts == ("CPU 194 °F, GPU 190 °F",)
    assert PartLimits().options([RAM, DRIVE], fahrenheit=False) == ()


def test_the_options_say_of_which_part_no_maximum_is_known() -> None:
    of_cpu = PartLimits().options([CPU_95, GPU], fahrenheit=False)
    others = "below the maximum of the CPU. That of the GPU is not known."
    assert [o.text for o in of_cpu] == [
        f"15 °C {others} Cooler parts, faster fans.",
        f"10 °C {others} Moderate temperatures and fan speeds.",
        f"5 °C {others} Warmer parts allow slower, quieter fans.",
    ]
    assert of_cpu[2].facts == ("CPU 90 °C, GPU 80 °C",)
    of_gpu = PartLimits().options([CPU, CARD_93], fahrenheit=False)
    assert "below the maximum of the GPU. That of the CPU is not" in of_gpu[2].text
    alone = PartLimits().options([CPU_95], fahrenheit=False)
    assert alone[0].text == "15 °C below the maximum. Cooler parts, faster fans."


@pytest.mark.parametrize(
    ("maximum", "expected"), [(61, [46, 51, 56]), (50, [40, 40, 45])]
)
def test_a_cpu_that_may_not_get_hot_has_sensible_limits(
    maximum: float, expected: list[int]
) -> None:
    old = replace(CPU, limit_c=maximum - 5, maximum_c=maximum)
    for level, degrees_c in zip(LEVELS, expected, strict=True):
        limits = PartLimits(level)
        (row,) = limits.rows([old], NOW, fahrenheit=False)
        assert (row.degrees, row.lowest, row.highest) == (degrees_c, 40, maximum - 5)
        chosen = next(o for o in limits.options([old], fahrenheit=False) if o.chosen)
        assert chosen.facts == (f"CPU {degrees_c} °C",), "nothing was changed"
        says = "below the maximum" in chosen.text
        assert says == (
            degrees_c == maximum - {"low": 15, "medium": 10, "high": 5}[level]
        )
        assert full_speed_at(old, degrees_c) == degrees_c + 3 <= maximum - 2


def test_the_options_do_not_promise_more_where_no_maximum_is_known() -> None:
    low, medium, high = PartLimits().options(ALL, fahrenheit=False)
    assert high.facts == medium.facts == ("CPU 85 °C, GPU 80 °C",)
    assert low.facts == ("CPU 80 °C, GPU 75 °C",)
    assert not any("maximum." in o.text and "below" in o.text for o in (low, high))


def test_a_changed_limit_shows_until_another_level_is_chosen() -> None:
    limits = PartLimits()
    limits.choose("CPU", 88)
    limits.choose("RAM", 60)
    limits.settle(KNOWN)
    chosen = limits.options(KNOWN, fahrenheit=False)[1]
    assert chosen.chosen
    assert chosen.facts == ("CPU 85 °C, GPU 83 °C", "Changed: CPU 88 °C")
    limits.choose("CPU", 85)
    limits.settle(KNOWN)
    assert len(limits.options(KNOWN, fahrenheit=False)[1].facts) == 1
    limits.choose("CPU", 88)
    limits.choose_level("medium", KNOWN)
    assert degrees(limits, KNOWN) == [85, 83, 60, 70], "RAM is not a part of it"


def test_what_was_chosen_can_be_kept() -> None:
    limits = PartLimits()
    assert not limits.is_chosen
    limits.choose("GPU", 80)
    limits.choose_level("high", KNOWN)
    limits.choose("CPU", 87)
    limits.choose("GPU", 88)
    limits.settle(KNOWN)
    assert limits.is_chosen and limits.kept == {"CPU": 87}
    again = PartLimits(limits.level, limits.kept)
    assert again.is_chosen
    assert again.by_sensor(KNOWN) == limits.by_sensor(KNOWN)


def test_limits_of_an_earlier_test_that_differ_count_as_changed() -> None:
    before = {CPU.identifier: 85.0, GPU.identifier: 80.0, RAM.identifier: 60.0}
    limits = PartLimits()
    limits.remember(before)
    assert degrees(limits, KNOWN) == [85, 80, 60, 70]
    facts = limits.options(KNOWN, fahrenheit=False)[1].facts
    assert facts[1:] == ("Changed: GPU 80 °C",)
    limits.choose_level("high", KNOWN)
    assert degrees(limits, KNOWN) == [90, 88, 60, 70]


def test_a_copy_for_somebody_else_can_only_be_lower() -> None:
    limits = PartLimits("medium")
    copy = limits.lowered({"CPU": 90, "GPU": 70}, KNOWN)
    assert degrees(copy, KNOWN)[:2] == [85, 70]
    assert degrees(limits, KNOWN)[:2] == [85, 83]


def test_a_saved_limit_may_be_too_high_for_a_maximum_that_is_known_now() -> None:
    # From before the maximum was known. There is still some room in between.
    now = [replace(CPU, maximum_c=89)]
    assert too_high({CPU.identifier: 85.0}, now).maximum_is_lower == ()
    assert too_high({CPU.identifier: 87.0}, now).maximum_is_lower == ("CPU",)
    assert too_high({"gone": 99.0}, [CPU]) == ((), ())


def test_side_sensors_without_a_maximum_do_not_hide_that_of_the_cpu() -> None:
    """With the new curves in use, the app sees every sensor that they read. The cache
    and the voltage regulators in a CPU have no known maximum, now or in the test."""
    core = replace(CPU, maximum_c=95)
    cache = replace(CPU, identifier="/amdcpu/0/temperature/5", name="L3 (CCD1)")
    limits = {core.identifier: 90.0, cache.identifier: 90.0}
    then = {core.identifier: 95.0}
    assert too_high(limits, [core, cache], then) == ((), ())
    # Once that of the CPU itself is gone, or was never there, it is as before.
    assert too_high(limits, [CPU, cache], then).maximum_is_unknown == ("CPU",)
    assert too_high(limits, [CPU, cache], {}).maximum_is_unknown == ("CPU",)
    both = {**then, cache.identifier: 95.0}
    assert too_high(limits, [core, cache], both).maximum_is_unknown == ("CPU",)
    # Another processor says nothing about this one.
    other = replace(cache, identifier="/amdcpu/1/temperature/5")
    found = too_high({other.identifier: 90.0}, [core, other], then)
    assert found.maximum_is_unknown == ("CPU",)


def test_a_hard_disk_has_lower_limits_than_an_ssd() -> None:
    limits = PartLimits()
    now = Readings({}, {}, {DRIVE.identifier: 60.0, HARD_DISK.identifier: 38.0})
    rows = limits.rows([DRIVE, HARD_DISK], now, fahrenheit=False)
    assert [(r.part, r.degrees, r.highest, r.reading) for r in rows] == [
        ("SSD", 70, 75, "Now 60 °C"),
        # It may be an SSD, so this is not its own maximum.
        ("Drive", 50, 55, "Now 38 °C, hard disks allow up to 60 °C"),
    ]
    assert rows[1].maximum_c is None
    limits.choose("Drive", 75)
    found = limits.by_sensor([DRIVE, HARD_DISK])
    assert found == {DRIVE.identifier: 70, HARD_DISK.identifier: 55}
    assert full_speed_at(HARD_DISK, 55) == 58


def test_the_usual_limit_of_an_older_test_is_not_that_of_a_hard_disk() -> None:
    limits = PartLimits()
    limits.remember({HARD_DISK.identifier: 70.0})
    assert limits.by_sensor([HARD_DISK]) == {HARD_DISK.identifier: 50}
    limits.remember({HARD_DISK.identifier: 45.0})
    assert limits.by_sensor([HARD_DISK]) == {HARD_DISK.identifier: 45}


def test_an_older_limit_for_a_hard_disk_needs_a_new_check() -> None:
    saved = {HARD_DISK.identifier: 70.0, DRIVE.identifier: 70.0}
    found = too_high(saved, [HARD_DISK, DRIVE])
    assert found.maximum_is_lower == ("Drive",)
    assert too_high({HARD_DISK.identifier: 55.0}, [HARD_DISK]) == ((), ())


VRM = Temperature("/lpc/x/temperature/4", "A Board VRM MOS", 80, guarded=False)
VRM = replace(VRM, maximum_c=105, own_name="VRM MOS")
CASE = replace(
    VRM, identifier="/lpc/x/temperature/0", name="A Board System #1", maximum_c=None
)
CASE = replace(CASE, own_name="System #1")
SOCKET = replace(
    CASE, identifier="/lpc/x/temperature/2", name="A Board CPU", own_name="CPU"
)
WITH_BOARD = [CPU, VRM, CASE, SOCKET]


def test_a_board_sensor_only_has_a_limit_if_its_maximum_is_known() -> None:
    now = Readings({}, {}, {CASE.identifier: 38.0, VRM.identifier: 45.0})
    rows = PartLimits().rows(WITH_BOARD, now, fahrenheit=False)
    assert [(r.part, r.text, r.degrees, r.highest, r.reading) for r in rows] == [
        ("CPU", "85 °C", 85, 85, "No reading now"),
        ("VRM", "90 °C", 90, 97, "Now 45 °C"),
        ("System #1 (board sensor)", "No limit", 0, 97, "Now 38 °C"),
    ]
    assert [r.on_board for r in rows] == [False, True, True]
    assert PartLimits().by_sensor(WITH_BOARD) == {
        CPU.identifier: 85,
        VRM.identifier: 90,
    }


def test_people_can_set_and_remove_the_limit_of_a_board_sensor() -> None:
    limits = PartLimits()
    (_, vrm, case) = limits.rows(WITH_BOARD, None, fahrenheit=False)
    assert vrm.can_be_removed and case.first == 80
    limits.choose(case.part, case.first)
    limits.choose(vrm.part, 0)
    limits.settle(WITH_BOARD)
    assert limits.by_sensor(WITH_BOARD) == {CPU.identifier: 85, CASE.identifier: 80}
    # Also in the next session.
    again = PartLimits("medium", limits.kept)
    assert again.by_sensor(WITH_BOARD) == limits.by_sensor(WITH_BOARD)
    again.choose(case.part, 0)
    assert again.by_sensor(WITH_BOARD) == {CPU.identifier: 85}


def test_a_first_limit_leaves_room_above_what_the_sensor_shows() -> None:
    hot = Readings({}, {}, {CASE.identifier: 72.4})
    row = PartLimits().rows([CASE], hot, fahrenheit=False)[0]
    assert row.first == 88


def test_the_limit_of_a_sensor_under_a_curve_of_the_user_cannot_be_removed() -> None:
    limits = PartLimits()
    guarded = replace(CASE, guarded=True)
    (row,) = limits.rows([guarded], None, fahrenheit=False)
    assert (row.degrees, row.can_be_removed) == (77, False)


def test_a_request_can_set_a_limit_where_there_is_none() -> None:
    asked = {"System #1 (board sensor)": 70, "VRM": 95}
    lowered = PartLimits().lowered(asked, WITH_BOARD)
    found = lowered.by_sensor(WITH_BOARD)
    assert (found[CASE.identifier], found[VRM.identifier]) == (70, 90)
