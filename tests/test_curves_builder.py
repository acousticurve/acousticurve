import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import pairwise

import numpy as np
import pytest
from test_curves_samples import (
    CPU,
    FLOOR,
    FRONT,
    GPU,
    NAMES,
    RAM,
    RAM2,
    REAR,
    chip_rise,
    cooling,
    one_at_a_time,
    profile,
    sound,
    spiky,
    steady,
    warmer,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import CurveCheck
from acousticurve.curves.effects import CoolingModel, Effect
from acousticurve.curves.explain import why
from acousticurve.curves.plan import (
    AveragedSensor,
    CurveError,
    CurvePlan,
    GraphCurve,
    HighestCurve,
    HottestSensor,
)
from acousticurve.curves.speeds import usable_speeds
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
    Load,
    Shares,
    TemperatureLog,
)

ALL = (FRONT, REAR, FLOOR)
LIMITS = {CPU: 85.0, GPU: 80.0, RAM: 55.0}


def heat(percents: Mapping[str, float]) -> dict[str, float]:
    """The front intakes cool the graphics card, the exhaust the memory."""
    front, rear = percents[FRONT], percents[REAR]
    return {
        CPU: 70 + warmer(front, 1.5) + warmer(rear, 4),
        GPU: 70 + warmer(front, 12) + warmer(rear, 0.4),
        RAM: 46 + warmer(front, 0.5) + warmer(rear, 9),
    }


def with_floor(percents: Mapping[str, float]) -> dict[str, float]:
    return {s: t + warmer(percents[FLOOR], 0.3) for s, t in heat(percents).items()}


STEPS = one_at_a_time(with_floor, ALL)


def plan(
    limits: Mapping[str, float] = LIMITS, bad: tuple[tuple[float, float], ...] = ()
) -> CurvePlan:
    fans = profile(sound(FRONT, bad=bad), sound(REAR), sound(FLOOR))
    return build_plan(fans, cooling(STEPS, limits), {})


def curves(plan: CurvePlan) -> dict[str, GraphCurve | HighestCurve]:
    return {curve.name: curve for curve in plan.curves}


def graph(plan: CurvePlan, name: str) -> GraphCurve:
    curve = curves(plan)[name]
    assert isinstance(curve, GraphCurve)
    return curve


def value(curve: GraphCurve, degrees: float) -> float:
    for (x1, y1), (x2, y2) in pairwise(curve.points):
        if x1 <= degrees <= x2:
            return y1 + (y2 - y1) * (degrees - x1) / (x2 - x1)
    return curve.points[0][1] if degrees < curve.points[0][0] else curve.points[-1][1]


def test_one_curve_for_each_part_that_a_fan_cools_joined_by_the_highest() -> None:
    """The front hardly cools the RAM, and the exhaust the GPU. But they may."""
    made = curves(plan())
    for fan, names in (
        ("Front intakes", ("from CPU", "from GPU", "from DIMM #1")),
        ("Exhaust", ("from CPU", "from GPU", "from DIMM #1")),
    ):
        joined = made[f"{fan} (highest)"]
        assert isinstance(joined, HighestCurve)
        assert joined.curves == tuple(f"{fan} {name}" for name in names)


def test_every_fan_gets_its_curve() -> None:
    used = {fan.identifier: fan.curve for fan in plan().fans}
    assert used == {
        FRONT: "Front intakes (highest)",
        REAR: "Exhaust (highest)",
        FLOOR: "Floor intake (highest)",
    }


def test_a_single_curve_needs_no_highest() -> None:
    made = plan({GPU: 80})
    assert [f.curve for f in made.fans if f.identifier == FRONT] == [
        "Front intakes from GPU"
    ]


def test_a_fan_that_cools_nothing_is_quiet_until_the_others_are_not_enough() -> None:
    made = plan()
    names = [name for name in curves(made) if name.startswith("Floor intake ")]
    names.remove("Floor intake (highest)")
    parts = {"CPU": 85, "GPU": 80, "DIMM #1": 55}
    assert names == [f"Floor intake if {part} stays too hot" for part in parts]
    for name, limit in zip(names, parts.values(), strict=True):
        points = graph(made, name).points
        assert points == ((20, 20), (limit + 4, 20), (limit + 5, 100))
    (floor,) = [fan for fan in made.fans if fan.identifier == FLOOR]
    assert floor.quiet_percent == floor.needed_percent == 20
    assert floor.why == (
        "Hardly cooled anything in the test, so it stays at 20% until a part gets "
        "above its limit."
    )


def test_a_part_gets_no_faster_fan_than_it_needs_by_itself() -> None:
    """At its limit it needs less from a fan than another part does."""
    made = plan({CPU: 74, GPU: 74, RAM: 90})
    (front,) = [fan for fan in made.fans if fan.identifier == FRONT]
    for_cpu = value(graph(made, "Front intakes from CPU"), 74)
    for_gpu = value(graph(made, "Front intakes from GPU"), 74)
    assert for_cpu < for_gpu == front.needed_percent


def test_speeds_let_no_temperature_settle_above_its_limit() -> None:
    made = plan()
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    for sensor, degrees in with_floor(needed).items():
        assert degrees <= LIMITS[sensor] + 0.01
    predicted = [(t.predicted_c or 0) - t.limit_c for t in made.temperatures]
    assert -2 < max(predicted) <= 0.01, "nothing is kept cooler than people asked for"


def test_every_degree_of_a_limit_counts() -> None:
    """Who sets 65 wants 65, and not what 60 would give."""
    louder = [plan({**LIMITS, GPU: float(limit)}).change_db for limit in range(72, 86)]
    assert louder == sorted(louder, reverse=True) and len({*louder}) > 5


def test_no_quieter_measured_speeds_would_do() -> None:
    made = plan()
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert needed[FRONT] > 20 or needed[REAR] > 20
    model = CoolingModel(STEPS)
    for fan in (FRONT, REAR):
        if needed[fan] > 20:
            slower = {**needed, fan: needed[fan] - 5}
            assert any(model.temperature(s, slower) > LIMITS[s] for s in LIMITS)


def test_spends_noise_on_the_quieter_fan() -> None:
    def both(percents: Mapping[str, float]) -> dict[str, float]:
        return {CPU: 60 + warmer(percents[FRONT], 15) + warmer(percents[REAR], 15)}

    steps = one_at_a_time(both, (FRONT, REAR))
    fans = profile(sound(FRONT, loud=-30), sound(REAR, loud=-45))
    made = build_plan(fans, cooling(steps, {CPU: 78}), {})
    front, rear = made.fans
    assert front.needed_percent < rear.needed_percent


def test_untested_combinations_are_called_estimates() -> None:
    assert all(t.estimate for t in plan({**LIMITS, GPU: 78}).temperatures)
    steps = one_at_a_time(lambda p: {CPU: 50 + warmer(p[FRONT], 9)}, (FRONT,))
    fans = profile(sound(FRONT, percents=(25, 50, 100)))
    (cpu,) = build_plan(fans, cooling(steps, {CPU: 85}), {}).temperatures
    assert not cpu.estimate and cpu.predicted_c == pytest.approx(59)


def test_a_curve_is_quiet_then_rises_to_the_needed_speed_and_to_full() -> None:
    made = plan()
    (front,) = [fan for fan in made.fans if fan.identifier == FRONT]
    curve = graph(made, "Front intakes from GPU")
    assert value(curve, 40) == front.quiet_percent
    assert value(curve, 80) == pytest.approx(front.needed_percent)
    assert curve.points[-1] == (83, 100)
    speeds = [y for _, y in curve.points]
    degrees = [x for x, _ in curve.points]
    assert speeds == sorted(speeds)
    assert all(b > a for a, b in pairwise(degrees))


def test_curves_jump_across_humming_ranges() -> None:
    made = plan(bad=((35, 45), (70, 75)))
    for name in ("Front intakes from GPU", "Front intakes from CPU"):
        points = graph(made, name).points
        for low, high in ((30, 50), (65, 80)):
            assert not any(low < y < high for _, y in points)
            crossing = [
                (x1, x2)
                for (x1, y1), (x2, y2) in pairwise(points)
                if y1 <= low and y2 >= high
            ]
            assert len(crossing) == 1
            assert crossing[0][1] - crossing[0][0] == pytest.approx(0.001)
    (front,) = [fan for fan in made.fans if fan.identifier == FRONT]
    assert front.needed_percent not in (35, 40, 45, 70, 75)


def test_jumping_never_makes_a_fan_slower() -> None:
    plain, jumping = plan(), plan(bad=((70, 75),))
    before = graph(plain, "Front intakes from GPU")
    after = graph(jumping, "Front intakes from GPU")
    assert before.points[2] == next(p for p in after.points if p[0] == 80)
    for degrees in range(20, 84):
        assert value(after, degrees) >= value(before, degrees) - 0.6


def test_limits_that_cannot_be_met_give_no_curve() -> None:
    with pytest.raises(CurveError, match=r"every fan at full speed.*GPU"):
        plan({**LIMITS, GPU: 65})


def test_a_part_that_no_fan_cools_costs_no_noise() -> None:
    def fixed_cpu(percents: Mapping[str, float]) -> dict[str, float]:
        return {CPU: 84 + warmer(percents[FRONT], 0.5), GPU: heat(percents)[GPU]}

    steps = one_at_a_time(fixed_cpu, (FRONT, REAR))
    fans = profile(sound(FRONT), sound(REAR))
    made = build_plan(fans, cooling(steps, {CPU: 85, GPU: 95}), {})
    assert {fan.needed_percent for fan in made.fans} == {20, 25}
    assert any("CPU" in note for note in made.notes)
    # If it gets too hot all the same, they all have to try.
    for name in ("Front intakes", "Exhaust"):
        curve = graph(made, f"{name} from CPU")
        assert value(curve, 85) == value(curve, 20) and curve.points[-1] == (88, 100)


def test_close_to_a_limit_at_full_speed_still_gives_curves() -> None:
    made = plan({**LIMITS, GPU: 71})
    (front,) = [fan for fan in made.fans if fan.identifier == FRONT]
    assert front.needed_percent > 60
    assert any("GPU" in note for note in made.notes)


def test_ranks_changes_by_what_they_save_for_a_degree() -> None:
    savings = plan().savings
    assert {s.fan for s in savings} == set(ALL)
    assert savings[0].fan == FLOOR and savings[0].costs_c < 1
    rates = [s.saves_db / max(1, s.costs_c) for s in savings]
    assert rates == sorted(rates, reverse=True)
    (front,) = [s for s in savings if s.fan == FRONT]
    assert front.sensor == GPU and front.saves_db > 0
    assert front.costs_c == pytest.approx(16, abs=0.5)  # 25% measured 12 warmer


def test_quick_up_and_slow_down() -> None:
    made = plan()
    chip = graph(made, "Exhaust from CPU")
    assert (chip.response_up_s, chip.response_down_s) == (0, 10)  # averaged instead
    memory = graph(made, "Exhaust from DIMM #1")
    assert (memory.response_up_s, memory.response_down_s) == (5, 30)


def averaged_from(made: CurvePlan, source: str) -> AveragedSensor:
    (found,) = [
        s for s in made.sensors if isinstance(s, AveragedSensor) and s.source == source
    ]
    return found


def test_a_chip_that_warms_too_quickly_to_average_gets_a_short_delay() -> None:
    result = cooling(STEPS, LIMITS)
    rises = {**result.load_rises[0].values, CPU: chip_rise(45, slow=500)}
    result = replace(result, load_rises=[TemperatureLog(1, rises)])
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    chip = graph(build_plan(fans, result, {}), "Exhaust from CPU")
    assert chip.sensor == CPU
    assert (chip.response_up_s, chip.response_down_s) == (2, 10)


def test_a_chip_near_its_limit_at_full_speed_is_not_averaged() -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    full = with_floor(dict.fromkeys(ALL, 100.0))[CPU]
    for room, averaged in ((3, False), (25, True)):
        made = build_plan(fans, cooling(STEPS, {**LIMITS, CPU: full + room}), {})
        (cpu,) = [t for t in made.temperatures if t.sensors == (CPU,)]
        assert (cpu.averaging.seconds is not None) == averaged


def seconds_of(made: CurvePlan, sensor: str) -> int | None:
    (one,) = [t for t in made.temperatures if sensor in t.sensors]
    return one.averaging.seconds


@pytest.mark.parametrize(
    ("shares", "still_averaged"),
    [
        ({"cpu": 1.0, "gpu": 1.0, "ram": 0.0}, {CPU, GPU}),
        ({"cpu": 0.7, "gpu": 1.0, "ram": 1.0}, {GPU}),
        ({"cpu": 0.0, "gpu": 1.0, "ram": 1.0}, {GPU}),
        ({"cpu": 1.0, "gpu": 0.5, "ram": 1.0}, {CPU}),
    ],
)
def test_no_average_for_a_part_whose_own_load_was_lowered(
    shares: Shares, still_averaged: set[str]
) -> None:
    """Under a full load it gets hotter than the test shows."""
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, replace(cooling(STEPS, LIMITS), load_shares=shares), {})
    assert {s for s in (CPU, GPU) if seconds_of(made, s) is not None} == still_averaged


@pytest.mark.parametrize(
    ("loads", "averaged"),
    [(("cpu",), {CPU}), (("gpu",), {GPU}), (("gpu", "ram"), {GPU}), (("ram",), set())],
)
def test_no_average_for_a_part_whose_own_load_never_ran(
    loads: tuple[Load, ...], averaged: set[str]
) -> None:
    """Even the least of it was too much. Other loads may still warm the part."""
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling([replace(step, loads=loads) for step in STEPS], LIMITS)
    made = build_plan(fans, result, {})
    assert {s for s in (CPU, GPU) if seconds_of(made, s) is not None} == averaged


@pytest.mark.parametrize(
    ("room", "text"),
    [
        (8, "of GPU over {0} seconds, of Hot Spot over {1} seconds and"),
        (1, "of GPU over {0} seconds"),
    ],
)
def test_two_sensors_of_a_card_say_their_own_times(room: float, text: str) -> None:
    spot = "/gpu/0/temperature/2"

    def two(percents: Mapping[str, float]) -> dict[str, float]:
        warm = heat(percents)
        return {**warm, spot: warm[GPU] + 12}

    steps = one_at_a_time(two, (FRONT, REAR))
    fastest = heat({FRONT: 100.0, REAR: 100.0})[GPU] + 12
    limits = {CPU: 85.0, GPU: 90.0, spot: fastest + room}
    result = cooling(steps, limits, names={**NAMES, spot: "Hot Spot"})
    rises = {**result.load_rises[0].values, spot: chip_rise(52)}
    result = replace(result, load_rises=[TemperatureLog(1, rises)])
    made = build_plan(profile(sound(FRONT), sound(REAR)), result, {})
    seconds = seconds_of(made, GPU), seconds_of(made, spot)
    assert (seconds[1] is None) == (room == 1)
    assert text.format(*seconds) in made.fans[0].why


def test_a_drive_that_is_read_once_a_minute_is_not_averaged() -> None:
    """Its temperature then goes up in steps, as if it were a chip."""
    drive = "/nvme/0/temperature/0"
    slow = chip_rise(38, sudden=0, slow=25)
    steps = one_at_a_time(lambda p: {**with_floor(p), drive: 55.0}, ALL)
    names = {**NAMES, drive: "SSD"}
    unrecorded: dict[str, Floats] = {}
    for everyday in (unrecorded, {drive: spiky(38)}):
        result = cooling(steps, {**LIMITS, drive: 80}, everyday, names=names)
        rises = {**result.load_rises[0].values, drive: np.repeat(slow[::60], 60)}
        result = replace(result, load_rises=[TemperatureLog(1, rises)])
        fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
        assert seconds_of(build_plan(fans, result, {}), drive) is None


def test_spiky_temperatures_are_averaged_instead_of_delayed() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    result = cooling(one_at_a_time(heat, (FRONT, REAR)), LIMITS, {CPU: spiky(45)})
    made = build_plan(fans, result, {})
    averaged = averaged_from(made, CPU)
    assert averaged.name == "CPU (averaged)"
    curve = graph(made, "Exhaust from CPU")
    assert curve.sensor == averaged.identifier == "Time/CPU (averaged)"
    assert curve.response_up_s == 0 and curve.response_down_s == 10
    (cpu,) = [t for t in made.temperatures if t.sensors == (CPU,)]
    assert cpu.averaging.seconds == averaged.seconds


def test_reuses_the_averaged_sensor_of_the_user() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    result = cooling(one_at_a_time(heat, (FRONT, REAR)), LIMITS, {CPU: spiky(45)})
    made = averaged_from(build_plan(fans, result, {}), CPU)
    own = {
        "NickName": "Mine",
        "Identifier": "Time/Mine",
        "SelectedTime": made.seconds,
        "SelectedTempSource": {"Identifier": CPU},
    }
    reused = build_plan(fans, result, {"FanControl": {"CustomSensors": [own]}})
    assert [s.name for s in reused.sensors] == ["GPU (averaged)"]
    assert graph(reused, "Exhaust from CPU").sensor == "Time/Mine"
    own["SelectedTime"] = made.seconds - 5
    reused = build_plan(fans, result, {"FanControl": {"CustomSensors": [own]}})
    assert any(f"CPU over {made.seconds - 5} seconds" in f.why for f in reused.fans)


def two_sticks(percents: Mapping[str, float]) -> dict[str, float]:
    warm = heat(percents)
    return {**warm, RAM2: warm[RAM] + 1.5}


def test_like_sensors_share_one_hottest_sensor() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    steps = one_at_a_time(two_sticks, (FRONT, REAR))
    made = build_plan(fans, cooling(steps, {**LIMITS, RAM2: 55}), {})
    (hottest,) = [s for s in made.sensors if isinstance(s, HottestSensor)]
    assert hottest == HottestSensor("DIMM (hottest)", (RAM, RAM2))
    assert graph(made, "Exhaust from DIMM (hottest)").sensor == "Mix/DIMM (hottest)"
    assert (RAM, RAM2) in [t.sensors for t in made.temperatures]


def test_sensors_that_differ_keep_their_own_curves() -> None:
    fans = profile(sound(FRONT), sound(REAR))

    def far_apart(percents: Mapping[str, float]) -> dict[str, float]:
        warm = heat(percents)
        return {**warm, RAM2: warm[RAM] - 6}

    for differ, limit in ((far_apart, 55), (two_sticks, 60)):
        steps = one_at_a_time(differ, (FRONT, REAR))
        made = build_plan(fans, cooling(steps, {**LIMITS, RAM2: limit}), {})
        assert not any(isinstance(s, HottestSensor) for s in made.sensors)


def test_like_sensors_are_averaged_before_they_are_joined() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    core = "/cpu/0/temperature/1"

    def two_cores(percents: Mapping[str, float]) -> dict[str, float]:
        warm = heat(percents)
        return {**warm, core: warm[CPU] + 1}

    steps = one_at_a_time(two_cores, (FRONT, REAR))
    result = cooling(steps, {**LIMITS, core: 85}, names={**NAMES, core: "Core"})
    rises = {**result.load_rises[0].values, core: chip_rise(46)}
    result = replace(result, load_rises=[TemperatureLog(1, rises)])
    made = build_plan(fans, result, {})
    first, second = averaged_from(made, CPU), averaged_from(made, core)
    (hottest,) = [s for s in made.sensors if isinstance(s, HottestSensor)]
    assert hottest.sources == (first.identifier, second.identifier)


def test_same_names_are_kept_apart() -> None:
    result = cooling(
        STEPS, LIMITS, names={**NAMES, CPU: "Temperature", RAM: "Temperature"}
    )
    made = build_plan(profile(sound(FRONT), sound(REAR), sound(FLOOR)), result, {})
    names = [curve.name for curve in made.curves]
    assert len(set(names)) == len(names)
    assert "Exhaust from Temperature 2" in names


def test_fans_missing_from_a_test_stay_on_the_users_curve() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    made = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert [fan.identifier for fan in made.fans] == [FRONT, REAR]
    steps = one_at_a_time(heat, (FRONT, REAR))
    more = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(more, cooling(steps, LIMITS), {})
    assert [fan.identifier for fan in made.fans] == [FRONT, REAR]
    assert any("Floor intake" in note for note in made.notes)


CARD_FAN = "/gpu-nvidia/0/control/1"


@pytest.mark.parametrize("fan", [CARD_FAN, "NVApiWrapper/0-AD104-A/control/0"])
@pytest.mark.parametrize("override", [True, False])
def test_a_graphics_cards_fan_never_runs_below_30_percent(
    fan: str, override: bool
) -> None:
    def warm(percents: Mapping[str, float]) -> dict[str, float]:
        return {GPU: 60 + warmer(percents[fan], 10)}

    percents = (0, *range(20, 101, 5))
    heard = replace(sound(FRONT, percents=percents[1:]), identifier=fan)
    stopped = replace(heard.steps[0], percent=0, rpm=None, level_db=-90)
    heard = replace(heard, steps=[stopped, *heard.steps])
    sources = {
        name: {"ZeroRPMOverride": override}
        for name in ("LibreHardwareMonitorSettings", "NvAPIWrapperSettings")
    }
    result = cooling(one_at_a_time(warm, (fan,)), {GPU: 85})
    made = build_plan(profile(heard), result, {"Sensors": sources})
    (planned,) = made.fans
    assert planned.quiet_percent == 30
    speeds = [y for c in made.curves if isinstance(c, GraphCurve) for _, y in c.points]
    assert min(speeds) == 30


def test_a_graphics_cards_fan_heard_only_below_30_percent() -> None:
    heard = replace(sound(FRONT, percents=(20, 25)), identifier=CARD_FAN)
    steps = one_at_a_time(lambda p: {GPU: 60.0}, (CARD_FAN, REAR))
    made = build_plan(profile(heard, sound(REAR)), cooling(steps, {GPU: 85}), {})
    assert [fan.identifier for fan in made.fans] == [REAR]
    assert any("Front intakes" in note for note in made.notes)


EVERYTHING: tuple[Load, ...] = ("cpu", "gpu", "ram")


def test_a_speed_left_out_for_heat_counts_although_faster_ones_change_little() -> None:
    """As with fans that stand still at 25%."""
    steps = [s for s in STEPS if s.percents[FLOOR] != 25]
    left_out = [LeftOutStep(EVERYTHING, FLOOR, 25, "too-warm", GPU)]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(steps, LIMITS, left_out=left_out), {})
    (floor,) = [fan for fan in made.fans if fan.identifier == FLOOR]
    assert floor.needed_percent >= 50
    assert graph(made, "Floor intake from GPU").points[-1] == (83, 100)


def too_hot_when_slow(fan: str) -> CoolingResult:
    """Every slower speed of this fan got the graphics card too hot."""
    full = dict.fromkeys((FRONT, REAR, FLOOR), 100.0)
    settings = [full, *({**full, one: 40.0} for one in full if one != fan)]
    steps = [CoolingStep(EVERYTHING, s, with_floor(s), settled=True) for s in settings]
    left_out = [LeftOutStep(EVERYTHING, fan, 40, "too-warm", GPU)]
    return cooling(steps, LIMITS, left_out=left_out)


def test_a_fan_that_was_too_hot_at_every_slower_speed_gets_full_speed_under_load() -> (
    None
):
    """Its old curve may be just as slow. It can still be quiet while the PC is cool."""
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, too_hot_when_slow(FRONT), {})
    front = next(fan for fan in made.fans if fan.identifier == FRONT)
    assert front.needed_percent == 100
    assert front.quiet_percent < 50
    assert value(graph(made, "Front intakes from GPU"), LIMITS[GPU]) == 100
    assert not any("keeps its current curve" in note for note in made.notes)


def test_a_fan_held_at_a_high_speed_is_not_known() -> None:
    held = [
        replace(s, percents={**s.percents, FLOOR: max(s.percents[FLOOR], 78)})
        for s in STEPS
    ]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(held, LIMITS), {})
    assert [fan.identifier for fan in made.fans] == [FRONT, REAR]
    (note,) = made.notes
    assert note.startswith("Floor intake was not measured at enough speeds")


def test_what_the_sound_test_could_not_tell_is_passed_on() -> None:
    unsure = replace(sound(REAR), notes=["Not enough speeds to look for hums"])
    fans = profile(sound(FRONT), unsure, sound(FLOOR))
    made = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert "Exhaust: Not enough speeds to look for hums." in made.notes


def test_unsettled_measurements_are_reported() -> None:
    unsettled = [
        CoolingStep(s.loads, s.percents, s.temperatures, settled=False) for s in STEPS
    ]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(unsettled, LIMITS), {})
    assert not any(t.settled for t in made.temperatures)
    assert not any(s.settled for s in made.savings)


@pytest.mark.parametrize("has_gpu", [True, None])
def test_no_curves_without_the_heat_of_the_gpu(has_gpu: bool | None) -> None:
    fans = profile(sound(FRONT), sound(REAR))
    seen = cooling(STEPS, LIMITS, has_gpu=has_gpu)
    assert build_plan(fans, seen, {}).fans
    unlimited = {sensor: limit for sensor, limit in LIMITS.items() if sensor != GPU}
    unseen = [
        cooling(STEPS, unlimited, has_gpu=has_gpu),
        replace(heated_only(STEPS, CPU, RAM), has_gpu=has_gpu),
        cooling(
            [replace(step, loads=("cpu", "ram")) for step in STEPS],
            LIMITS,
            has_gpu=has_gpu,
        ),
    ]
    for result in unseen:
        with pytest.raises(CurveError, match=r"GPU.*Run a new cooling test") as caught:
            build_plan(fans, result, {})
        assert ("cannot tell" in str(caught.value)) is (has_gpu is None)
        with pytest.raises(CurveError, match="GPU"):
            CurveCheck(fans, result)
        assert build_plan(fans, replace(result, has_gpu=False), {}).fans


def test_two_graphics_cards_keep_their_own_curves() -> None:
    """If FanControl no longer shows one, the hottest of both would not tell."""
    cards = ("/gpu-nvidia/0/temperature/0", "/gpu-nvidia/1/temperature/0")
    spot = "/gpu-nvidia/0/temperature/2"

    def alike(percents: Mapping[str, float]) -> dict[str, float]:
        return dict.fromkeys((*cards, spot), heat(percents)[GPU])

    names = {cards[0]: "Card 1", cards[1]: "Card 2", spot: "Card 1 Hot Spot"}
    result = cooling(
        one_at_a_time(alike, (FRONT, REAR)), dict.fromkeys(names, 80.0), names=names
    )
    made = build_plan(profile(sound(FRONT), sound(REAR)), result, {})
    # Both readings of one card come and go together.
    assert [t.sensors for t in made.temperatures] == [(cards[0], spot), (cards[1],)]


def test_nothing_measured_gives_a_plain_message() -> None:
    with pytest.raises(CurveError, match="cooling test"):
        build_plan(profile(sound(FRONT)), cooling([], LIMITS), {})
    with pytest.raises(CurveError, match="limit"):
        build_plan(profile(sound(FRONT)), cooling(STEPS, {}), {})


def test_many_fans_are_solved_quickly() -> None:
    fans = [f"/chip/control/{i}" for i in range(6)]

    def shared(percents: Mapping[str, float]) -> dict[str, float]:
        return {
            CPU: 60 + sum(warmer(percents[f], 2 + i) for i, f in enumerate(fans)),
            GPU: 55 + sum(warmer(percents[f], 7 - i) for i, f in enumerate(fans)),
        }

    sounds = [
        replace(sound(FRONT, loud=-40 - 3 * (i % 4)), identifier=f, name=f"Fan {i}")
        for i, f in enumerate(fans)
    ]
    steps = one_at_a_time(shared, fans)
    names = {one.identifier or "": one.name for one in sounds}
    result = replace(cooling(steps, {CPU: 80, GPU: 72}), fans=names)
    made = build_plan(profile(*sounds), result, {})
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert shared(needed)[CPU] <= 80.01 and shared(needed)[GPU] <= 72.01


def fan_settings(**settings: object) -> dict[str, object]:
    """FanControl's own of the front intakes."""
    control = {"Identifier": FRONT, "Enable": True, **settings}
    return {"FanControl": {"Controls": [control]}}


def percents_of(plan: CurvePlan, fan: str) -> list[float]:
    """Every speed that a curve of this fan has a point at."""
    (name,) = [one.name for one in plan.fans if one.identifier == fan]
    return [
        percent
        for curve in plan.curves
        if isinstance(curve, GraphCurve) and curve.name.startswith(f"{name} ")
        for _, percent in curve.points
    ]


def test_no_speed_is_slower_than_fancontrols_start_percent() -> None:
    """A fan that is stopped after Windows starts may not start below it."""
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling(STEPS, LIMITS)
    made = build_plan(fans, result, fan_settings(SelectedStart=35))
    assert min(percents_of(made, FRONT)) == 35
    assert min(percents_of(made, REAR)) == 20
    assert any("Front intakes" in n and "Start %" in n for n in made.notes)
    usual = build_plan(fans, result, fan_settings(SelectedStart=16))
    assert not any("Start %" in note for note in usual.notes)


def test_the_speeds_that_the_user_skips_are_skipped() -> None:
    points = [[p, p * 15, p in (50, 60)] for p in range(0, 101, 10)]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    config = fan_settings(Calibration=points)
    made = build_plan(fans, cooling(STEPS, LIMITS), config)
    (front, rear, _) = made.fans
    assert front.skips == ((50, 60),) and front.why.endswith(" Skips 50 to 60%.")
    assert rear.skips == () and "Skips" not in rear.why
    crossings = [
        x2 - x1
        for curve in made.curves
        if isinstance(curve, GraphCurve) and curve.name.startswith("Front intakes from")
        for (x1, y1), (x2, y2) in pairwise(curve.points)
        if y1 < 50 and y2 > 60
    ]
    assert crossings == pytest.approx([0.001] * 3)


def test_a_fan_with_another_name_in_each_test_keeps_its_curve() -> None:
    """FanControl can give an identifier to another fan in an update."""
    fans = profile(sound(FRONT), replace(sound(REAR), name="Side fan"), sound(FLOOR))
    limits = dict.fromkeys(LIMITS, 95.0)
    made = build_plan(fans, cooling(STEPS, limits), {})
    assert [fan.identifier for fan in made.fans] == [FRONT, FLOOR]
    (note,) = [note for note in made.notes if "Side fan" in note]
    assert '"Exhaust"' in note and "keeps its current curve" in note


def test_too_hot_a_part_gets_full_speed_from_every_fan_that_cools_it() -> None:
    made = plan()
    for fan, part, limit in (
        ("Front intakes", "CPU", 85),
        ("Front intakes", "GPU", 80),
        ("Exhaust", "CPU", 85),
        ("Exhaust", "DIMM #1", 55),
    ):
        assert graph(made, f"{fan} from {part}").points[-1] == (limit + 3, 100)


def heated_only(steps: Sequence[CoolingStep], *parts: str) -> CoolingResult:
    """The load was too short, or not there, for the others."""
    result = cooling(steps, LIMITS)
    (rises,) = result.load_rises
    values = {s: v if s in parts else steady(40) for s, v in rises.values.items()}
    return replace(result, load_rises=[TemperatureLog(1, values)])


def test_a_part_that_no_load_heated_is_named_and_protected_earlier() -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, heated_only(STEPS, CPU), {})
    (note,) = [note for note in made.notes if "did not heat" in note]
    assert "GPU and DIMM #1" in note and "CPU" not in note
    assert {t.name: t.heated for t in made.temperatures} == {
        "CPU": True,
        "GPU": False,
        "DIMM #1": False,
    }
    for fan in ("Front intakes", "Exhaust", "Floor intake"):
        curve = graph(made, f"{fan} from GPU")
        assert value(curve, 70) == 20, "normal use does not get louder"
        assert value(curve, 75) > 30 and value(curve, 80) >= 45


def test_fans_speed_up_early_for_a_part_that_stayed_cool_in_the_test() -> None:
    """Nobody knows how well they cool it, so they get more degrees for that. But the
    load that the test did have must not get louder by it."""

    def with_gpu(degrees: float) -> CurvePlan:
        steps = [
            replace(step, temperatures={**step.temperatures, GPU: degrees})
            for step in STEPS
        ]
        fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
        return build_plan(fans, heated_only(steps, CPU, RAM), {})

    for degrees, starts in ((45, 65), (67, 67), (74, 70)):
        curve = graph(with_gpu(degrees), "Floor intake from GPU")
        assert value(curve, starts) == 20 < value(curve, starts + 1)
        assert value(curve, 80) >= 40 and curve.points[-1] == (83, 100)
        assert curve.slower_after_c == 10
    assert graph(with_gpu(45), "Front intakes from CPU").slower_after_c == 7


def test_a_part_that_other_parts_warmed_speeds_up_only_the_fans_that_cool_it() -> None:
    """The test shows which those are, but not how hot its own load makes it."""
    steps = [replace(step, loads=("cpu", "gpu")) for step in STEPS]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(steps, LIMITS), {})
    (ram,) = [t for t in made.temperatures if t.sensors == (RAM,)]
    assert not ram.heated
    names = {name for name in curves(made) if "DIMM" in name}
    others = {"Front intakes from DIMM #1", "Floor intake if DIMM #1 stays too hot"}
    assert names == {"Exhaust from DIMM #1"} | others
    for name in others:
        assert value(graph(made, name), 55) == 20
    assert value(graph(made, "Exhaust from DIMM #1"), 55) == made.fans[1].needed_percent
    assert made.fans[1].why.startswith("Follows the RAM and the CPU.")


def test_a_gpu_that_only_warmed_with_the_case_was_not_heated() -> None:
    steps = [replace(step, loads=("cpu", "ram")) for step in STEPS]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(steps, LIMITS), {})
    (note,) = [note for note in made.notes if "no load for GPU, only the heat" in note]
    assert "DIMM" not in note and "it can get hotter" in note
    assert not any("did not heat" in note for note in made.notes)
    assert "The new speeds keep it" not in note and "not confirmed" in note
    result = replace(
        cooling(steps, LIMITS), checked=dict.fromkeys((FRONT, REAR, FLOOR), 100.0)
    )
    made = build_plan(fans, result, {})
    (note,) = [note for note in made.notes if "no load for GPU" in note]
    assert (
        made.checked
        and "The new speeds keep it from getting warmer than its limit" in note
    )


def test_many_sensors_of_one_part_are_not_listed_one_by_one() -> None:
    cores = [f"/amdcpu/0/temperature/{i}" for i in range(5)]
    parts = dict.fromkeys(cores, "the CPU")
    effects = [Effect(FRONT, core, 5.0, settled=True) for core in cores]
    speeds = usable_speeds(sound(FRONT), 20)
    names = {core: f"Core {i}" for i, core in enumerate(cores)}

    def text(seconds: Sequence[int]) -> str:
        averaged = dict(zip(cores, seconds, strict=False))
        chosen = effects[: len(seconds)]
        return why(chosen, cores, parts, speeds, 50, None, averaged, names, until="")

    assert "of the CPU's sensors over 18 to 35 seconds, to" in text(
        (24, 18, 35, 20, 18)
    )
    assert "of Core 0 over 24 seconds and of Core 1 over 18 seconds" in text((24, 18))
    assert "of the CPU over 18 seconds" in text((18,) * 5)


def test_a_part_without_any_temperature_in_the_test_is_protected_too() -> None:
    drive = "/nvme/0/temperature/0"
    result = cooling(STEPS, {**LIMITS, drive: 70}, names={**NAMES, drive: "SSD"})
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, result, {})
    for fan in ("Front intakes", "Exhaust", "Floor intake"):
        assert graph(made, f"{fan} from SSD").points[-1] == (73, 100)
    (ssd,) = [t for t in made.temperatures if t.name == "SSD"]
    assert ssd.predicted_c is None and not ssd.heated
    assert any("did not heat SSD" in note for note in made.notes)
    (floor,) = [fan for fan in made.fans if fan.identifier == FLOOR]
    assert floor.why == (
        "Hardly cooled anything in the test, so it stays at 20% until a part that the "
        "test did not heat gets warmer."
    )
    assert made.names[drive] == "SSD"


def test_drives_that_no_fan_cools_share_one_curve() -> None:
    drives = {f"/nvme/{i}/temperature/0": 35.0 + 9 * i for i in range(3)}
    steps = one_at_a_time(lambda p: {**with_floor(p), **drives}, ALL)
    names = {**NAMES, **{drive: f"SSD {i}" for i, drive in enumerate(drives)}}
    result = cooling(steps, {**LIMITS, **dict.fromkeys(drives, 70.0)}, names=names)
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, result, {})
    assert HottestSensor("SSD (hottest)", tuple(drives)) in made.sensors
    assert len([curve for curve in made.curves if "SSD" in curve.name]) == 3


CHECKED = {FRONT: 70.0, REAR: 60.0, FLOOR: 45.0}


def checked_result(speeds: Mapping[str, float] = CHECKED) -> CoolingResult:
    """Together, slower fans warmed everything by 2 degrees more than calculated."""
    model = CoolingModel(STEPS)
    heat = {s: model.temperature(s, speeds) + 2 for s in LIMITS}
    check = CoolingStep(STEPS[0].loads, speeds, heat, settled=True)
    return replace(cooling(STEPS, LIMITS), checks=[check], checked=speeds)


def test_no_fan_is_planned_slower_than_it_was_checked() -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = checked_result()
    made = build_plan(fans, result, {})
    assert made.checked and not plan().checked
    assert {f.identifier: f.needed_percent for f in made.fans} == CHECKED
    for fan in made.fans:
        reached = [
            value(graph(made, name), limit)
            for part, limit in (("CPU", 85), ("GPU", 80), ("DIMM #1", 55))
            if (name := f"{fan.name} from {part}") in curves(made)
        ]
        assert max(reached) == pytest.approx(CHECKED[fan.identifier])
    expected = {t.name: t.predicted_c for t in made.temperatures}
    measured = {NAMES[s]: t for s, t in result.checks[0].temperatures.items()}
    assert expected == pytest.approx(measured)
    assert not any(t.estimate for t in made.temperatures), "measured together"


def test_a_checked_speed_that_hums_is_replaced_by_a_faster_one() -> None:
    """The sound test was run again since."""
    fans = profile(sound(FRONT, bad=[(65, 75)]), sound(REAR), sound(FLOOR))
    made = build_plan(fans, checked_result(), {})
    assert made.checked and made.fans[0].needed_percent == 80


def test_a_check_counts_only_for_all_fans_together() -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = checked_result()
    part = replace(result, checked={FRONT: 70.0, REAR: 60.0})
    assert not build_plan(fans, part, {}).checked
    # The floor intake is back on the user's curve, and may be slower than at the check.
    assert not build_plan(profile(sound(FRONT), sound(REAR)), result, {}).checked


def test_the_change_is_that_of_all_fans_together() -> None:
    full, quiet = -40.0, -40 + 50 * math.log10(0.2)
    steps = one_at_a_time(lambda p: {CPU: 50.0}, (FRONT, REAR))
    made = build_plan(profile(sound(FRONT), sound(REAR)), cooling(steps, {CPU: 85}), {})
    assert made.change_db == pytest.approx(quiet - full)


def test_a_fan_says_what_it_follows_and_shows_that_curve() -> None:
    made = plan(bad=((45, 55),))
    front, rear, floor = made.fans
    cpu, gpu = seconds_of(made, CPU), seconds_of(made, GPU)
    assert front.why == (
        "Follows the GPU and the CPU. Uses the average temperature of the GPU over "
        f"{gpu} seconds and of the CPU over {cpu} seconds, to smooth out short "
        "spikes. Skips 45 to 55%."
    )
    assert rear.why == (
        "Follows the RAM and the CPU. Uses the average temperature of the CPU over "
        f"{cpu} seconds, to smooth out short spikes."
    )
    without = replace(cooling(STEPS, LIMITS), load_shares={"cpu": 0.5, "gpu": 0.5})
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    assert build_plan(fans, without, {}).fans[1].why == "Follows the RAM and the CPU."
    assert front.over == (GPU,) and rear.over == (RAM,)
    assert front.points == graph(made, "Front intakes from GPU").points
    assert front.skips == ((45, 55),) and rear.skips == ()
    assert floor.over in {(CPU,), (GPU,), (RAM,)}


def test_a_test_with_less_than_a_full_load_says_so() -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    less = replace(cooling(STEPS, LIMITS), load_shares={"cpu": 1.0, "gpu": 0.7})
    made = build_plan(fans, less, {})
    assert any("used 70% of the GPU load, because" in note for note in made.notes)
    assert not any("full load" in note for note in plan().notes)


def test_a_fan_without_rpm_that_was_never_heard_runs_at_full_speed() -> None:
    masked = [replace(s, at_background=True) for s in sound(FLOOR, signal=False).steps]
    fans = profile(sound(FRONT), sound(REAR), replace(sound(FLOOR), steps=masked))
    made = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert min(percents_of(made, FLOOR)) == 100
    assert any("no RPM reading" in note for note in made.notes)
    assert made.fans[2].why == "Always runs at 100%."


def test_the_last_part_of_a_curve_rises_slowly_at_first() -> None:
    """A slow fan gains most from more speed, and would hunt on a straight line."""
    for curve in plan().curves:
        if isinstance(curve, GraphCurve) and "constant" not in curve.name:
            end = curve.points[-1][0]
            speeds = [value(curve, end - left) for left in (3, 2.4, 1.8, 1.2, 0.6, 0)]
            rises = [after - before for before, after in pairwise(speeds)]
            assert rises == sorted(rises)
            assert rises[-1] > 2 * rises[0] or speeds[0] > 60


def test_a_board_that_shows_more_than_full_speed_did_no_damage() -> None:
    steps = [
        replace(
            step,
            percents={f: 100.4 if p == 100 else p for f, p in step.percents.items()},
        )
        for step in STEPS
    ]
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    made = build_plan(fans, cooling(steps, LIMITS), {})
    assert [f.needed_percent for f in made.fans] == [
        f.needed_percent for f in plan().fans
    ]


@pytest.mark.parametrize(
    "damage",
    [
        {"plan": replace(CoolingTestPlan(ALL), loads=((),))},
        {"steps": [replace(STEPS[0], percents={**STEPS[0].percents, FRONT: math.nan})]},
        {"steps": [replace(STEPS[0], percents=dict.fromkeys(ALL, 1e9))]},
        {"steps": [replace(STEPS[0], temperatures={CPU: math.inf})]},
        {"checks": [replace(STEPS[0], temperatures={CPU: math.nan})]},
        {"checked": {FRONT: -5.0}},
        {"limits": {CPU: math.nan}},
        {"load_rises": [TemperatureLog(0, {CPU: steady(40)})]},
        {"everyday": TemperatureLog(1e9, {CPU: steady(40)})},
        {"left_out": [LeftOutStep((), FRONT, 40, "too-warm")]},
    ],
    ids=str,
)
def test_a_damaged_result_gives_a_plain_message(damage: dict[str, object]) -> None:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling(STEPS, LIMITS)
    for name, value in damage.items():
        if name == "steps":
            assert isinstance(value, list)
            value = [*STEPS, *value]
        # Frozen, as nothing in the app changes it.
        object.__setattr__(result, name, value)
    with pytest.raises(CurveError, match=r"damaged.*cooling test again"):
        build_plan(fans, result, {})


VRM, CASE = "/lpc/x/temperature/4", "/lpc/x/temperature/0"


def board_heat(percents: Mapping[str, float]) -> dict[str, float]:
    """The floor intake cools nothing but the motherboard."""
    floor = percents[FLOOR]
    return {
        **heat(percents),
        VRM: 48 + warmer(floor, 8),
        CASE: 38 + warmer(floor, 5),
    }


def board_plan(limits: Mapping[str, float]) -> CurvePlan:
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling(one_at_a_time(board_heat, ALL), limits)
    names = {**result.names, VRM: "VRM MOS", CASE: "System #1"}
    return build_plan(fans, replace(result, names=names), {})


def needed(plan: CurvePlan) -> dict[str, float]:
    return {fan.identifier: fan.needed_percent for fan in plan.fans}


def text_of(plan: CurvePlan, fan: str) -> str:
    return next(one.why for one in plan.fans if one.identifier == fan)


def test_a_limit_far_away_makes_no_fan_louder() -> None:
    without, with_limit = board_plan(LIMITS), board_plan({**LIMITS, VRM: 90.0})
    # 25% is the slowest speed under load of any fan that cools something.
    assert needed(with_limit) == {**needed(without), FLOOR: 25}
    assert "Follows the VRM" in text_of(with_limit, FLOOR)
    # The chart of a fan that cools the CPU or GPU as well shows those.
    shown = {one.identifier: one.over for one in with_limit.fans}
    assert VRM not in shown[FRONT] and VRM in shown[FLOOR]


def test_a_fan_waits_longer_before_it_slows_down_for_the_board() -> None:
    """One fan can cool a voltage regulator by a lot, and with less the fans hunt."""
    made = board_plan({**LIMITS, VRM: 90.0})
    after = {
        curve.slower_after_c
        for curve in made.curves
        if isinstance(curve, GraphCurve) and curve.sensor == VRM
    }
    assert after == {10}


def test_only_the_fan_that_cools_the_board_gets_faster_for_it() -> None:
    before, after = (
        needed(board_plan(LIMITS)),
        needed(board_plan({**LIMITS, VRM: 51.0})),
    )
    assert after[FLOOR] > before[FLOOR]
    assert (after[FRONT], after[REAR]) == (before[FRONT], before[REAR])


def test_a_fan_that_only_cools_the_board_says_so() -> None:
    text = text_of(board_plan(LIMITS), FLOOR)
    assert text.startswith(
        "Only cooled parts of your motherboard that have no limit (VRM and System #1)"
    )


def test_a_board_sensor_that_never_changes_gets_no_curve() -> None:
    def stuck(percents: Mapping[str, float]) -> dict[str, float]:
        return {**heat(percents), VRM: 48.0}

    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling(one_at_a_time(stuck, ALL), {**LIMITS, VRM: 90.0})
    result = replace(result, names={**result.names, VRM: "VRM MOS"})
    made = build_plan(fans, result, {})
    assert not any(VRM in one.sensors for one in made.temperatures)
