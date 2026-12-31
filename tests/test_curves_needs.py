"""How fast each part needs the fans by itself."""

from collections.abc import Mapping, Sequence

import pytest
from test_curves_samples import CPU, FLOOR, FRONT, GPU, RAM, REAR, sound
from test_curves_search import TARGETS, random_pc

from acousticurve.curves.effects import CoolingModel
from acousticurve.curves.needs import Need, Part, find_needs
from acousticurve.curves.search import quietest_speeds
from acousticurve.curves.speeds import Speeds, at_least, total_level, usable_speeds
from acousticurve.measure.cooling_model import CoolingStep

FANS = (FRONT, REAR, FLOOR)
PARTS: tuple[Part, ...] = ((CPU,), (GPU,), (RAM,))


def measured(
    full: Mapping[str, float], at_25: Mapping[str, Mapping[str, float]]
) -> CoolingModel:
    """at_25: by fan, how much warmer each part gets with this one at 25%."""
    everything = dict.fromkeys(at_25, 100.0)
    steps = [CoolingStep(("cpu", "gpu"), everything, full, settled=True)]
    for fan, warmer in at_25.items():
        steps += [
            CoolingStep(
                ("cpu", "gpu"),
                {**everything, fan: percent},
                {
                    s: t + warmer.get(s, 0) * (100 / percent - 1) / 3
                    for s, t in full.items()
                },
                settled=True,
            )
            for percent in (25.0, 50.0, 75.0)
        ]
    return CoolingModel(steps)


def needs(
    model: CoolingModel,
    targets: Mapping[str, float],
    joint: Mapping[str, float] | None = None,
    parts: Sequence[Part] = PARTS,
    speeds: Mapping[str, Speeds] | None = None,
) -> tuple[dict[Part, Need], Mapping[str, float]]:
    speeds = speeds or {fan: usable_speeds(sound(FRONT), 20) for fan in model.fans}
    choices = {fan: at_least(one, 25) for fan, one in speeds.items()}
    joint = joint or quietest_speeds(model, choices, {}, targets)
    quiet = {fan: one.quiet for fan, one in speeds.items()}
    return find_needs(model, choices, quiet, {}, targets, joint, parts), joint


def test_a_fan_speeds_up_only_for_the_part_that_it_cools() -> None:
    model = measured(
        {CPU: 70, RAM: 55}, {FRONT: {CPU: 24, RAM: 0.3}, FLOOR: {CPU: 0.4, RAM: 18}}
    )
    found, joint = needs(model, {CPU: 80, RAM: 60})
    assert min(joint.values()) > 25
    assert found[CPU,].speeds == {FRONT: joint[FRONT]}
    assert found[CPU,].cools == {FRONT}
    assert found[RAM,].speeds == {FLOOR: joint[FLOOR]}
    assert found[RAM,].cools == {FLOOR}


def test_a_part_gets_no_more_than_it_needs() -> None:
    model = measured({CPU: 60, RAM: 55}, {FRONT: {CPU: 24, RAM: 18}})
    found, joint = needs(model, {CPU: 80, RAM: 60})
    assert 25 <= found[CPU,].speeds[FRONT] < found[RAM,].speeds[FRONT] == joint[FRONT]


def test_a_part_that_is_cool_enough_needs_no_faster_fan() -> None:
    model = measured({CPU: 40, RAM: 55}, {FRONT: {CPU: 24, RAM: 18}})
    found, _ = needs(model, {CPU: 80, RAM: 60})
    assert found[CPU,].speeds.get(FRONT, 25) == 25
    # But if it gets too hot all the same, this is the fan that helps.
    assert FRONT in found[CPU,].cools


def test_chance_is_no_cooling_even_if_the_quiet_speed_was_never_tested() -> None:
    model = measured({CPU: 70}, {FRONT: {CPU: 24}, FLOOR: {CPU: 0.9}})
    much_slower = {
        fan: usable_speeds(sound(FRONT, percents=(10, 25, 50, 75, 100)), 10)
        for fan in model.fans
    }
    joint = {FRONT: 100.0, FLOOR: 10.0}
    found, _ = needs(model, {CPU: 80}, joint, speeds=much_slower)
    assert found[CPU,].cools == {FRONT}


def test_many_fans_that_each_cool_a_little_are_still_used_if_nothing_else_is() -> None:
    fans = [f"/chip/control/{number}" for number in range(6)]
    model = measured({CPU: 78}, {fan: {CPU: 0.9} for fan in fans})
    found, _ = needs(model, {CPU: 80})
    faster = found[CPU,].speeds
    assert faster
    assert faster.keys() == found[CPU,].cools
    everything = {**dict.fromkeys(fans, 20.0), **faster}
    assert model.temperature(CPU, everything) <= 80.01


def test_the_fans_left_slow_may_have_cooled_a_part_more_than_was_measured() -> None:
    slow = [f"/chip/control/{number}" for number in range(10, 14)]
    model = measured(
        {CPU: 60, GPU: 60, RAM: 55},
        {FRONT: {CPU: 24, GPU: 60}} | {fan: {CPU: 0.3, RAM: 6} for fan in slow},
    )
    joint = {FRONT: 80.0} | dict.fromkeys(slow, 60.0)
    found, _ = needs(model, {CPU: 80, GPU: 70, RAM: 60}, joint)
    assert found[CPU,].cools == {FRONT}
    alone = {**dict.fromkeys(slow, 20.0), **found[CPU,].speeds}
    # What four fans are off by chance adds up to twice as much as for one.
    most = 80 - 2 * model.noticeable_c(CPU)
    assert most - 3 < model.temperature(CPU, alone) <= most


def test_what_chance_may_hide_calls_no_fan_that_does_not_cool_the_part() -> None:
    model = measured({CPU: 70, RAM: 50}, {FRONT: {CPU: 24}, FLOOR: {CPU: 0.4, RAM: 18}})
    joint = {FRONT: 50.0, FLOOR: 60.0}
    found, _ = needs(model, {CPU: 79, RAM: 60}, joint)
    assert found[CPU,].speeds == {FRONT: 50}
    assert found[CPU,].cools == {FRONT}


def test_above_the_limit_all_fans_that_may_cool_a_part_help() -> None:
    fans = {FRONT: {CPU: 24.0}, REAR: {CPU: 0.5}, FLOOR: {CPU: 0.3}}
    joint = {FRONT: 60.0, REAR: 20.0, FLOOR: 20.0}
    found, _ = needs(measured({CPU: 70}, fans), {CPU: 80}, joint)
    assert found[CPU,].cools == {FRONT} and found[CPU,].helps == {FRONT, REAR}


@pytest.mark.parametrize("degrees", [0.7, 0.1, 0.0])
def test_a_part_that_no_fan_cools_by_itself_has_them_all(degrees: float) -> None:
    fans = {fan: {CPU: degrees} for fan in FANS}
    joint = dict.fromkeys(FANS, 20.0)
    found, _ = needs(measured({CPU: 70}, fans), {CPU: 80}, joint)
    assert not found[CPU,].cools and found[CPU,].helps == {*FANS}


def test_a_part_without_a_target_has_no_answer() -> None:
    model = measured({CPU: 70, RAM: 40}, {FRONT: {CPU: 24}})
    found, _ = needs(model, {CPU: 80})
    assert found.keys() == {(CPU,)}


def test_the_sensors_of_a_part_count_together() -> None:
    model = measured(
        {CPU: 70, RAM: 55}, {FRONT: {CPU: 24, RAM: 0.3}, FLOOR: {CPU: 0.4, RAM: 18}}
    )
    found, joint = needs(model, {CPU: 80, RAM: 60}, parts=[(CPU, RAM)])
    assert found == {(CPU, RAM): Need(joint, frozenset(joint))}


def test_with_every_part_hot_the_fans_run_as_was_confirmed() -> None:
    model = measured(
        {CPU: 70, RAM: 55}, {FRONT: {CPU: 24, RAM: 0.3}, FLOOR: {CPU: 0.4, RAM: 18}}
    )
    confirmed = {FRONT: 90.0, FLOOR: 95.0}
    found, _ = needs(model, {CPU: 80, RAM: 60}, confirmed)
    assert found[CPU,].speeds == {FRONT: 90}
    assert found[RAM,].speeds == {FLOOR: 95}


def test_what_was_confirmed_is_enough_even_if_the_calculation_differs() -> None:
    model = measured({CPU: 70}, {FRONT: {CPU: 24}, FLOOR: {CPU: 12}})
    confirmed = {FRONT: 40.0, FLOOR: 40.0}
    assert model.temperature(CPU, confirmed) > 80
    found, _ = needs(model, {CPU: 80}, confirmed)
    assert found[CPU,].speeds == confirmed


@pytest.mark.parametrize("count", [2, 4, 6])
def test_each_part_is_held_by_its_own_fans_alone(count: int) -> None:
    parts = [(sensor,) for sensor in TARGETS]
    alone_is_quieter = 0
    for seed in range(count * 100, count * 100 + 12):
        model, speeds = random_pc(seed, count)
        found, joint = needs(model, TARGETS, parts=parts, speeds=speeds)
        quiet = {fan: one.quiet for fan, one in speeds.items()}
        highest = dict(quiet)
        for part, need in found.items():
            alone = {**quiet, **need.speeds}
            assert all(alone[fan] <= percent for fan, percent in joint.items())
            assert model.temperature(part[0], alone) <= TARGETS[part[0]] + 0.01
            highest = {fan: max(highest[fan], alone[fan]) for fan in highest}
            alone_is_quieter += loudness(speeds, alone) < loudness(speeds, joint) - 0.5
        # A fan that cools nothing noticeably has no part to speed up for.
        cooling = {fan for need in found.values() for fan in need.cools}
        assert {f: p for f, p in highest.items() if f in cooling} == {
            f: p for f, p in joint.items() if f in cooling
        }
        for sensor, target in TARGETS.items():
            assert model.temperature(sensor, {**joint, **highest}) <= target + 0.01
    assert alone_is_quieter > 12


def loudness(speeds: Mapping[str, Speeds], percents: Mapping[str, float]) -> float:
    return total_level(speeds[fan].levels[p] for fan, p in percents.items())
