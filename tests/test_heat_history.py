import math
from collections.abc import Mapping
from dataclasses import replace

import pytest

from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.measure.heat_history import (
    HeatHistory,
    HeatLog,
    HeatPhase,
    PartHeat,
    joined,
)

CPU = Temperature("/amdcpu/0/temperature/2", "Some CPU Core (Tctl/Tdie)", 85)
CARD = Temperature("/gpu-nvidia/0/temperature/0", "Some Card GPU Core", 80)
RAM = Temperature("/memory/dimm/0/temperature/0", "Module 1", 70)
RAM_2 = Temperature("/memory/dimm/1/temperature/0", "Module 2", 70)
BOARD = Temperature("/lpc/it8689e/0/temperature/3", "PCIe x16", 80)


class Run:
    """A test that reads twice a second, as the real one does."""

    def __init__(self, *temperatures: Temperature) -> None:
        self.now = 500.0
        self.log = HeatLog(temperatures or (CPU,), lambda: self.now)

    def read(self, values: Mapping[Temperature, float | None]) -> bool:
        shown = {t.identifier: celsius for t, celsius in values.items()}
        return self.log.add(Readings({}, {}, shown))

    def cpu(self, celsius: float | None, seconds: float = 1) -> None:
        for _ in range(round(2 * seconds)):
            self.now += 0.5
            self.read({CPU: celsius})

    def values(self, part: int = 0) -> tuple[float | None, ...]:
        return self.log.history().parts[part].celsius


def test_each_part_is_one_line_with_its_hottest_sensor() -> None:
    run = Run(BOARD, RAM, RAM_2, CARD, CPU)
    run.read({CPU: 45.04, CARD: 40, RAM: 41, RAM_2: 42, BOARD: 60})
    assert run.log.history() == HeatHistory(
        (0.0,),
        (
            PartHeat("CPU", 75, (45.0,)),
            PartHeat("Graphics", 70, (40,)),
            PartHeat("Memory", 60, (42,)),
        ),
    )


def test_at_most_one_reading_a_second_is_kept() -> None:
    run = Run()
    taken = [run.read({CPU: 45})]
    for _ in range(20):
        run.now += 0.5
        taken.append(run.read({CPU: 45}))
    assert taken == [True, False] * 10 + [True]
    assert run.log.history().at_s == tuple(float(s) for s in range(11))


def test_a_long_test_stays_small_and_keeps_its_peaks() -> None:
    run = Run()
    for second in range(3 * 3600):
        peak = second in (1001, 7004)
        run.cpu(79.5 if peak else 50 + second % 3)
    history = run.log.history()
    assert 300 <= len(history.at_s) <= 601
    gaps = [b - a for a, b in zip(history.at_s, history.at_s[1:], strict=False)]
    assert min(gaps[:-1]) > 0 and max(gaps) < 100
    assert run.values().count(79.5) == 2


def test_the_latest_reading_is_always_there() -> None:
    run = Run()
    for second in range(2000):
        run.cpu(40 + second % 7)
        assert run.values()[-1] == 40 + second % 7


@pytest.mark.parametrize("value", [None, 0, 255, -55, math.nan])
def test_a_reading_that_cannot_be_right_is_a_gap(value: float | None) -> None:
    run = Run()
    for celsius in (45, value, 46):
        run.cpu(celsius)
    assert run.values() == (45, None, 46)


def test_a_sensor_that_vanishes_leaves_the_other_of_its_part() -> None:
    run = Run(CPU, RAM, RAM_2)
    run.read({CPU: 45, RAM: 41, RAM_2: 44})
    run.now += 1
    run.read({CPU: 45, RAM: 41})
    assert run.values(1) == (44, 41)


def test_phases_follow_each_other_and_the_last_goes_on() -> None:
    run = Run()
    run.now += 5
    assert run.log.phase("full speed")
    run.now += 20
    assert not run.log.phase("full speed")
    run.now += 10
    run.log.phase("off")
    run.now += 10
    run.log.phase("fan", "Exhaust")
    run.now += 7
    phases = (
        HeatPhase("full speed", 5, 35),
        HeatPhase("off", 35, 45),
        HeatPhase("fan", 45, 52, "Exhaust"),
    )
    assert run.log.history().phases == phases
    run.log.phase("fan", "Intake")
    run.now += 3
    run.log.end_phase()
    run.now += 30
    last = run.log.history().phases[2:]
    assert last == (phases[2], HeatPhase("fan", 52, 55, "Intake"))


def test_the_moments_of_a_guard_are_kept() -> None:
    run = Run()
    run.now += 61.25
    run.log.guard_acted()
    assert run.log.history().guards_s == (61.2,)


EARLIER = HeatHistory(
    (0, 1),
    (PartHeat("CPU", 75, (45, 50)), PartHeat("Memory", 60, (40, 41))),
    (HeatPhase("full speed", 0, 2),),
    (1.5,),
)
LATER = HeatHistory(
    (0, 1),
    (PartHeat("CPU", 70, (44, 43)), PartHeat("Graphics", 70, (38, 39))),
    (HeatPhase("fan", 0.5, 1, "Intake"),),
    (0.7,),
)


def test_two_parts_of_a_test_follow_each_other_with_a_break() -> None:
    assert joined(EARLIER, LATER) == HeatHistory(
        (0, 1, 2, 2, 3),
        (
            PartHeat("CPU", 70, (45, 50, None, 44, 43)),
            PartHeat("Memory", 60, (40, 41, None, None, None)),
            PartHeat("Graphics", 70, (None, None, None, 38, 39)),
        ),
        (
            HeatPhase("full speed", 0, 2),
            HeatPhase("break", 2, 2),
            HeatPhase("fan", 2.5, 3, "Intake"),
        ),
        (1.5, 2.7),
    )


def test_a_part_from_before_temperatures_were_kept_adds_nothing() -> None:
    assert joined(None, LATER) is LATER
    assert joined(EARLIER, None) is EARLIER
    assert joined(None, None) is None


def test_nothing_was_read_yet() -> None:
    assert Run().log.history() == HeatHistory((), (PartHeat("CPU", 75, ()),))
    assert replace(EARLIER, at_s=(), phases=()).end_s == 0
