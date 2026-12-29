import pytest

from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.ui.cooling_limits import PartLimits

CPU = Temperature("/amdcpu/0/temperature/0", "CPU Package", 90)
GPU = Temperature("/gpu-nvidia/0/temperature/0", "GPU Core", 85)
HOT_SPOT = Temperature("/gpu-nvidia/0/temperature/2", "GPU Hot Spot", 100)
RAM = Temperature("/memory/dimm/0", "DIMM #1", 70)
DRIVE = Temperature("/nvme/0/temperature/0", "Composite Temperature", 80)
WATER = Temperature("/lpc/x/temperature/3", "Water", 80)
ALL = [CPU, GPU, HOT_SPOT, RAM, DRIVE, WATER]
NOW = Readings({}, {}, {CPU.identifier: 45.0, GPU.identifier: 40.0})


def test_each_part_has_a_row_with_its_usual_limit() -> None:
    rows = PartLimits().rows(ALL, NOW, fahrenheit=False)
    assert [(r.part, r.text, r.highest, r.reading) for r in rows] == [
        ("CPU", "85 °C", 85, "Now 45 °C"),
        ("GPU", "80 °C", 80, "Now 40 °C"),
        ("RAM", "65 °C", 65, "No reading now"),
        ("Drive", "70 °C", 75, "No reading now"),
    ]
    assert PartLimits().rows(ALL, NOW, fahrenheit=True)[0].text == "185 °F"


@pytest.mark.parametrize("wanted", [90, 1000])
def test_no_limit_comes_closer_than_5_degrees_to_the_overheat_protection(
    wanted: int,
) -> None:
    limits = PartLimits()
    for part in ("CPU", "GPU", "RAM", "Drive"):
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
