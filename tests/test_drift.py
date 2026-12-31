"""The room and the case warm while the cooling test runs. No fan did that."""

from collections.abc import Callable, Mapping
from dataclasses import replace

import numpy as np
import pytest

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling_model import CoolingStep, LeftOutStep, TemperatureLog
from acousticurve.measure.drift import Drift

CPU, SSD = "/cpu/0/temperature/0", "/ssd/0/temperature/0"
FANS = ("a", "b", "c", "d")
DOES = {CPU: (6.0, 2.0, 0.0, 1.0), SSD: (0.0, 3.0, 2.0, 0.0)}
"""Degrees that each fan adds at 40%."""
BASE = {CPU: 65.0, SSD: 50.0}
LOAD = ("cpu",)

type Room = Callable[[int], float]
"""Degrees by step."""


def step(fan: str | None, percent: float, part: int = 0) -> CoolingStep:
    percents = dict.fromkeys(FANS, percent if fan is None else 100.0)
    if fan is not None:
        percents[fan] = percent
    slow = [100 / percents[one] - 1 for one in FANS]
    temperatures = {
        sensor: BASE[sensor] + sum(d / 1.5 * s for d, s in zip(does, slow, strict=True))
        for sensor, does in DOES.items()
    }
    return CoolingStep(
        LOAD, percents, temperatures, False, fan=fan, asked=percent, part=part
    )


PLAN = [
    step(None, 100),
    step(None, 80),
    *(step(fan, 40) for fan in FANS),
    step(None, 80),
    step(None, 100),
]


def warmer(steps: list[CoolingStep], room: Room) -> list[CoolingStep]:
    return [
        replace(s, temperatures={k: c + room(at) for k, c in s.temperatures.items()})
        for at, s in enumerate(steps)
    ]


def none(at: int) -> float:
    return 0.0


def even(at: int) -> float:
    return 0.6 * at


def cooling(at: int) -> float:
    return -0.6 * at


def cold_start(at: int) -> float:
    return 0.0 if at else -4.0


def rises(steps: list[CoolingStep], room: Room) -> list[TemperatureLog]:
    """The readings of the first step, whose parts get so much warmer in the end."""
    slowness_s = 300
    seconds = np.arange(630) - 30.0
    left = np.exp(-np.maximum(seconds, 0) / slowness_s)
    left *= (room(1) - room(0) if room is cold_start else 0) / left[-120:].mean()
    left -= left[-120:].mean()
    return [TemperatureLog(1, {k: c - left for k, c in steps[0].temperatures.items()})]


def measured(room: Room) -> CoolingModel:
    steps = warmer(PLAN, room)
    return CoolingModel(steps, (), rises(steps, room))


@pytest.mark.parametrize("room", [none, even, cooling, cold_start])
def test_a_fan_does_the_same_whenever_it_was_tested(room: Room) -> None:
    model = measured(room)
    for sensor, does in DOES.items():
        for fan, degrees in zip(FANS, does, strict=True):
            found = model.effect(fan, sensor, 40).degrees
            assert found == pytest.approx(degrees, abs=0.5), (sensor, fan)


@pytest.mark.parametrize("room", [even, cooling, cold_start])
def test_temperatures_are_those_of_the_warmest_room(room: Room) -> None:
    model = measured(room)
    top = max(map(room, range(len(PLAN))))
    for one in PLAN:
        for sensor, celsius in one.temperatures.items():
            found = model.temperature(sensor, one.percents)
            assert found == pytest.approx(celsius + top, abs=0.6)


@pytest.mark.parametrize("room", [even, cooling, cold_start])
def test_a_change_of_the_room_is_not_chance(room: Room) -> None:
    assert measured(room).noticeable_c(CPU) < 1.1


def test_what_the_same_speeds_differ_by_without_order_stays_chance() -> None:
    steps = [*PLAN, *PLAN[-2:], *PLAN[-2:]]
    jumping = warmer(steps, lambda at: 2.5 * (-1) ** (at // 2))
    assert CoolingModel(jumping).noticeable_c(CPU) > 1.5


def test_two_equal_speeds_do_not_make_the_test_look_more_exact() -> None:
    twice = CoolingModel([*PLAN[:6], PLAN[-1]])
    assert twice.noticeable_c(CPU) >= 1 - 1e-6


def test_without_repeated_speeds_nothing_is_changed() -> None:
    steps = warmer(PLAN[:6], even)
    assert Drift.of(steps).corrected() == steps
    assert Drift.of([]).corrected() == []


def test_a_test_that_went_on_in_a_warmer_room() -> None:
    late = [replace(one, part=1) for one in (PLAN[0], PLAN[1], *PLAN[4:])]
    steps = [*PLAN[:4], *warmer(late, lambda _: 5.0)]
    model = CoolingModel(steps)
    for sensor, does in DOES.items():
        for fan, degrees in zip(FANS, does, strict=True):
            found = model.effect(fan, sensor, 40).degrees
            assert found == pytest.approx(degrees, abs=0.5), (sensor, fan)


def test_fans_that_do_more_together_are_no_change_of_the_room() -> None:
    """On a real PC, all fans at 80% made the CPU 3.7 degrees warmer and the sum of
    each said 1.1."""
    more = [
        replace(one, temperatures={k: c + 2.6 for k, c in one.temperatures.items()})
        if one.fan is None and one.asked == 80
        else one
        for one in PLAN
    ]
    for at, room in enumerate(Drift.of(more).cooler):
        assert max(room.values()) < 0.8, at


def test_a_disturbed_step_says_nothing_about_the_room() -> None:
    steps = warmer(PLAN, even)
    hot = {k: c + 20 for k, c in steps[3].temperatures.items()}
    steps.insert(3, replace(steps[3], temperatures=hot, power_change="disturbed"))
    cooler = Drift.of(steps).cooler
    assert 0 < cooler[4][CPU] <= cooler[3][CPU] < 4


def test_a_temperature_that_some_steps_lack() -> None:
    steps = warmer(PLAN, even)
    steps[2] = replace(steps[2], temperatures={CPU: steps[2].temperatures[CPU]})
    corrected = Drift.of(steps).corrected()
    assert corrected[2].temperatures.keys() == {CPU}
    assert corrected[0].temperatures[SSD] == pytest.approx(
        BASE[SSD] + even(len(PLAN) - 1), abs=0.6
    )


@pytest.mark.parametrize(
    ("room", "degrees"), [(none, 0), (even, 4.2), (cooling, -4.2), (cold_start, 4)]
)
def test_says_by_how_much_most_parts_got_warmer(room: Room, degrees: float) -> None:
    assert measured(room).drift.warmed_c()[CPU] == pytest.approx(degrees, abs=0.6)


def test_a_speed_that_got_too_warm_did_so_in_the_room_of_its_time() -> None:
    at: Mapping[str, float] = {**dict.fromkeys(FANS, 100.0), "c": 30.0}
    left = LeftOutStep(LOAD, "c", 30, "too-warm", SSD, at, reached_c=60)
    steps = warmer(PLAN, cooling)
    model = CoolingModel(steps, [left])
    assert model.temperature(SSD, {**at, "c": 31}) > 55


def test_a_check_in_a_cooler_room_allows_for_the_warmer_one() -> None:
    """The room of the first steps was 4 degrees warmer than that of the check."""
    steps = warmer(PLAN, cooling)
    model = measured(cooling)
    slow = PLAN[1].percents
    check = replace(steps[-2], percents=slow)
    assert model.drift.since_then(CPU) == pytest.approx(4, abs=0.6)
    again = model.corrected([check]).temperature(CPU, slow)
    assert again == pytest.approx(PLAN[1].temperatures[CPU], abs=0.6)
    assert measured(even).drift.since_then(CPU) == 0
    assert Drift.of([]).since_then(CPU) == 0


def test_slower_speeds_are_searched_with_what_fans_do_beyond_the_sum() -> None:
    def expected(more: float) -> tuple[float, float]:
        steps = [
            replace(
                one, temperatures={k: c + more for k, c in one.temperatures.items()}
            )
            if one.fan is None and one.asked == 80
            else one
            for one in PLAN
        ]
        model = CoolingModel(steps)
        slow = dict.fromkeys(FANS, 60.0)
        searched = model.no_cooler_than(())
        return model.temperature(CPU, slow), searched.temperature(CPU, slow)

    plain, searched = expected(0)
    assert searched == pytest.approx(plain, abs=0.1)
    plain, searched = expected(2.6)
    assert searched > plain + 2
