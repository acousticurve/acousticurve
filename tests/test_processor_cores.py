from collections.abc import Mapping

from acousticurve.measure.processor_cores import (
    ProcessorCores,
    power_sensors,
    use_sensors,
)
from acousticurve.measure.processor_power import POWER, ReadCounters


def test_watts_of_the_cores_and_of_the_processor() -> None:
    counters = {
        "RAPL_Package0_Core0_CORE": 5200.0,
        "RAPL_Package0_Core11_CORE": 9e9,
        "RAPL_Package0_PKG": 94200.0,
        "RAPL_Package0_DRAM": 3000.0,
        "_Total": 0.0,
    }
    assert {s.identifier: s.value for s in power_sensors(counters)} == {
        "windows/cpu/0/core/0/power": 5.2,
        "windows/cpu/0/core/11/power": None,
        "windows/cpu/0/power": 94.2,
    }


def test_use_of_every_thread() -> None:
    counters = {"0,0": 12.5, "1,63": 130.0, "0,_Total": 50.0, "_Total": 50.0}
    found = use_sensors(counters)
    assert {s.identifier: s.value for s in found} == {
        "windows/cpu/0/thread/0/load": 12.5,
        "windows/cpu/1/thread/63/load": 130.0,
    }
    assert {s.kind for s in found} == {"UsagePercent"}


def test_a_pc_without_one_of_them_has_the_other() -> None:
    answers: list[Mapping[str, float] | None] = [None, {"0,0": 7.0}]

    def read() -> Mapping[str, float]:
        answer = answers.pop(0)
        if answer is None:
            raise OSError("nothing to compare with")
        return answer

    def connect(counter: str) -> ReadCounters:
        if counter == POWER:
            raise OSError("no such counter")
        return read

    cores = ProcessorCores(connect)
    assert cores.sensors() == []
    assert [s.value for s in cores.sensors()] == [7.0]
