from collections.abc import Mapping
from dataclasses import replace
from itertools import pairwise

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
    warmer,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.effects import CoolingModel
from acousticurve.curves.plan import (
    AveragedSensor,
    CurveError,
    CurvePlan,
    FlatCurve,
    GraphCurve,
    HighestCurve,
    HottestSensor,
)
from acousticurve.measure.cooling_model import (
    CoolingStep,
    LeftOutStep,
    Load,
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


def curves(plan: CurvePlan) -> dict[str, GraphCurve | FlatCurve | HighestCurve]:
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


def test_one_curve_per_affected_temperature_joined_by_the_highest() -> None:
    made = curves(plan())
    assert set(made) == {
        "Front intakes from CPU",
        "Front intakes from GPU",
        "Front intakes (highest)",
        "Exhaust from CPU",
        "Exhaust from DIMM #1",
        "Exhaust (highest)",
        "Floor intake (quiet)",
    }
    joined = made["Front intakes (highest)"]
    assert isinstance(joined, HighestCurve)
    assert joined.curves == ("Front intakes from CPU", "Front intakes from GPU")


def test_every_fan_gets_its_curve() -> None:
    used = {fan.identifier: fan.curve for fan in plan().fans}
    assert used == {
        FRONT: "Front intakes (highest)",
        REAR: "Exhaust (highest)",
        FLOOR: "Floor intake (quiet)",
    }


def test_a_single_curve_needs_no_highest() -> None:
    made = plan({GPU: 80})
    assert [f.curve for f in made.fans if f.identifier == FRONT] == [
        "Front intakes from GPU"
    ]


def test_a_fan_that_cools_nothing_runs_quietly() -> None:
    flat = curves(plan())["Floor intake (quiet)"]
    assert flat == FlatCurve("Floor intake (quiet)", 20)


def test_speeds_keep_every_temperature_three_degrees_under_its_limit() -> None:
    made = plan()
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    for sensor, degrees in with_floor(needed).items():
        assert degrees <= LIMITS[sensor] - 3 + 0.01
    for prediction in made.temperatures:
        assert prediction.predicted_c <= prediction.limit_c - 3 + 0.01


def test_no_quieter_measured_speeds_would_do() -> None:
    made = plan()
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert needed[FRONT] > 20 or needed[REAR] > 20
    model = CoolingModel(STEPS)
    for fan in (FRONT, REAR):
        if needed[fan] > 20:
            slower = {**needed, fan: needed[fan] - 5}
            assert any(model.temperature(s, slower) > LIMITS[s] - 3 for s in LIMITS)


def test_spends_noise_on_the_quieter_fan() -> None:
    def both(percents: Mapping[str, float]) -> dict[str, float]:
        return {CPU: 60 + warmer(percents[FRONT], 15) + warmer(percents[REAR], 15)}

    steps = one_at_a_time(both, (FRONT, REAR))
    fans = profile(sound(FRONT, loud=-30), sound(REAR, loud=-45))
    made = build_plan(fans, cooling(steps, {CPU: 78}), {})
    front, rear = made.fans
    assert front.needed_percent < rear.needed_percent


def test_untested_combinations_are_called_estimates() -> None:
    assert any(t.estimate for t in plan().temperatures)
    steps = one_at_a_time(lambda p: {CPU: 50 + warmer(p[FRONT], 9)}, (FRONT,))
    fans = profile(sound(FRONT, percents=(25, 50, 100)))
    (cpu,) = build_plan(fans, cooling(steps, {CPU: 85}), {}).temperatures
    assert not cpu.estimate and cpu.predicted_c == pytest.approx(59)


def test_a_curve_is_quiet_then_rises_to_the_needed_speed_and_to_full() -> None:
    made = plan()
    (front,) = [fan for fan in made.fans if fan.identifier == FRONT]
    curve = graph(made, "Front intakes from GPU")
    assert value(curve, 40) == front.quiet_percent
    assert value(curve, 77) == pytest.approx(front.needed_percent)
    assert curve.points[-1] == (80, 100)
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
    assert before.points[2] == next(p for p in after.points if p[0] == 77)
    for degrees in range(20, 81):
        assert value(after, degrees) >= value(before, degrees) - 0.6


def test_limits_that_cannot_be_met_give_no_curve() -> None:
    with pytest.raises(CurveError, match=r"every fan at full speed.*GPU"):
        plan({**LIMITS, GPU: 65})


def test_a_part_that_no_fan_cools_costs_no_noise() -> None:
    def fixed_cpu(percents: Mapping[str, float]) -> dict[str, float]:
        return {CPU: 83 + warmer(percents[FRONT], 0.5), GPU: heat(percents)[GPU]}

    steps = one_at_a_time(fixed_cpu, (FRONT, REAR))
    fans = profile(sound(FRONT), sound(REAR))
    made = build_plan(fans, cooling(steps, {CPU: 85, GPU: 95}), {})
    assert {fan.needed_percent for fan in made.fans} == {20}
    assert any("CPU" in note for note in made.notes)


def test_close_to_a_limit_at_full_speed_still_gives_curves() -> None:
    made = plan({**LIMITS, GPU: 72})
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
    assert (chip.response_up_s, chip.response_down_s) == (2, 10)
    memory = graph(made, "Exhaust from DIMM #1")
    assert (memory.response_up_s, memory.response_down_s) == (5, 30)


def test_spiky_temperatures_are_averaged_instead_of_delayed() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    result = cooling(one_at_a_time(heat, (FRONT, REAR)), LIMITS, {CPU: spiky(45)})
    made = build_plan(fans, result, {})
    (averaged,) = made.sensors
    assert isinstance(averaged, AveragedSensor)
    assert averaged.name == "CPU (averaged)" and averaged.source == CPU
    curve = graph(made, "Exhaust from CPU")
    assert curve.sensor == averaged.identifier == "Time/CPU (averaged)"
    assert curve.response_up_s == 0 and curve.response_down_s == 10
    (cpu,) = [t for t in made.temperatures if t.sensors == (CPU,)]
    assert cpu.averaging.seconds == averaged.seconds
    assert cpu.averaging.averaged_turns_per_hour < cpu.averaging.turns_per_hour


def test_reuses_the_averaged_sensor_of_the_user() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    result = cooling(one_at_a_time(heat, (FRONT, REAR)), LIMITS, {CPU: spiky(45)})
    (made,) = build_plan(fans, result, {}).sensors
    assert isinstance(made, AveragedSensor)
    own = {
        "NickName": "Mine",
        "Identifier": "Time/Mine",
        "SelectedTime": made.seconds,
        "SelectedTempSource": {"Identifier": CPU},
    }
    reused = build_plan(fans, result, {"FanControl": {"CustomSensors": [own]}})
    assert reused.sensors == ()
    assert graph(reused, "Exhaust from CPU").sensor == "Time/Mine"


def two_sticks(percents: Mapping[str, float]) -> dict[str, float]:
    warm = heat(percents)
    return {**warm, RAM2: warm[RAM] + 1.5}


def test_like_sensors_share_one_hottest_sensor() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    steps = one_at_a_time(two_sticks, (FRONT, REAR))
    made = build_plan(fans, cooling(steps, {**LIMITS, RAM2: 55}), {})
    (hottest,) = made.sensors
    assert hottest == HottestSensor("DIMM (hottest)", (RAM, RAM2))
    assert graph(made, "Exhaust from DIMM (hottest)").sensor == "Mix/DIMM (hottest)"
    assert (RAM, RAM2) in [t.sensors for t in made.temperatures]


def test_sensors_that_differ_keep_their_own_curves() -> None:
    fans = profile(sound(FRONT), sound(REAR))

    def far_apart(percents: Mapping[str, float]) -> dict[str, float]:
        warm = heat(percents)
        return {**warm, RAM2: warm[RAM] - 6}

    steps = one_at_a_time(far_apart, (FRONT, REAR))
    assert not build_plan(fans, cooling(steps, {**LIMITS, RAM2: 55}), {}).sensors
    steps = one_at_a_time(two_sticks, (FRONT, REAR))
    assert not build_plan(fans, cooling(steps, {**LIMITS, RAM2: 60}), {}).sensors


def test_like_sensors_are_averaged_before_they_are_joined() -> None:
    fans = profile(sound(FRONT), sound(REAR))
    steps = one_at_a_time(two_sticks, (FRONT, REAR))
    everyday = {RAM: spiky(38), RAM2: spiky(39)}
    result = cooling(steps, {**LIMITS, RAM2: 55}, everyday)
    rises = {**result.load_rises[0].values, RAM: chip_rise(38), RAM2: chip_rise(38)}
    result = replace(result, load_rises=[TemperatureLog(1, rises)])
    first, second, hottest = build_plan(fans, result, {}).sensors
    assert isinstance(first, AveragedSensor) and isinstance(second, AveragedSensor)
    assert isinstance(hottest, HottestSensor)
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
    assert graph(made, "Floor intake from GPU").points[-1] == (80, 100)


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
    made = build_plan(profile(*sounds), cooling(steps, {CPU: 80, GPU: 72}), {})
    needed = {fan.identifier: fan.needed_percent for fan in made.fans}
    assert shared(needed)[CPU] <= 77.01 and shared(needed)[GPU] <= 69.01
