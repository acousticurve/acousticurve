import sys
import time
from collections.abc import Callable, Mapping

import pytest

from acousticurve.measure.processor_power import (
    ProcessorPower,
    ReadCounters,
    whole_watts,
)

RYZEN = {
    "RAPL_Package0_Core0_CORE": 5200.0,
    "RAPL_Package0_Core1_CORE": 4100.0,
    "RAPL_Package0_PKG": 94200.0,
    "_Total": 0.0,
}


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def wait_for(condition: Callable[[], bool]) -> None:
    until = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < until
        time.sleep(0.005)


@pytest.mark.parametrize(
    ("counters", "watts"),
    [
        (RYZEN, 94.2),
        ({"RAPL_Package0_PKG": 60000.0, "RAPL_Package1_PKG": 70000.0}, 130.0),
        ({"RAPL_Package0_PKG": 40000.0, "RAPL_Package0_DRAM": 9000.0}, 40.0),
        ({"RAPL_Package0_PKG": 0.0}, None),
        ({"RAPL_Package0_PKG": 9e9}, None),
        ({"Battery": 12000.0, "_Total": 12000.0}, None),
        ({}, None),
    ],
)
def test_only_whole_processors_count(
    counters: Mapping[str, float], watts: float | None
) -> None:
    assert whole_watts(counters) == (watts and pytest.approx(watts))


def test_latest_value_until_it_is_ten_seconds_old() -> None:
    clock = Clock()
    answers: list[Mapping[str, float] | None] = [None, RYZEN]

    def read() -> Mapping[str, float]:
        answer = answers.pop(0) if answers else None
        if answer is None:
            raise OSError("no data now")
        return answer

    meter = ProcessorPower(clock, lambda: read, every_s=0.001)
    assert meter.watts() is None
    meter.start()
    wait_for(lambda: meter.watts() is not None)
    assert meter.watts() == pytest.approx(94.2)
    clock.now += 11
    assert meter.watts() is None
    meter.stop()
    meter.stop()


def test_a_pc_without_these_counters_has_no_value() -> None:
    asked: list[int] = []

    def connect() -> ReadCounters:
        asked.append(1)
        raise OSError("no such counter")

    meter = ProcessorPower(Clock(), connect, every_s=0.001)
    meter.start()
    wait_for(lambda: bool(asked))
    assert meter.watts() is None
    meter.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own counters")
def test_windows_gives_a_sensible_value_or_none() -> None:
    meter = ProcessorPower(every_s=0.2)
    meter.start()
    time.sleep(2)
    watts = meter.watts()
    meter.stop()
    assert watts is None or 1 <= watts <= 2000
