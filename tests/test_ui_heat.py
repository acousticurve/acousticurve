from collections.abc import Mapping

from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.ui.heat import heat_rows, heat_text, obstacle

CPU = Temperature("/amdcpu/0/temperature/2", "Some CPU Core (Tctl/Tdie)", 85)
CPU_2 = Temperature("/amdcpu/1/temperature/2", "Other CPU Core (Tctl/Tdie)", 85)
CARD = Temperature("/gpu-nvidia/0/temperature/0", "Some Card GPU Core", 80)
RAM = Temperature("/memory/dimm/0/temperature/0", "Module 1", 70)
RAM_2 = Temperature("/memory/dimm/1/temperature/0", "Module 2", 70)
BOARD = Temperature("/lpc/it8689e/0/temperature/3", "PCIe x16", 80)


def readings(values: Mapping[str, float | None]) -> Readings:
    return Readings({}, {}, values)


def at(*pairs: tuple[Temperature, float | None]) -> Readings:
    return readings({t.identifier: value for t, value in pairs})


def test_sensors_of_one_kind_are_one_row_with_the_hottest() -> None:
    now = at((CPU, 45), (CPU_2, 52), (CARD, 40), (RAM, 42), (RAM_2, 41), (BOARD, 38))
    sensors = [BOARD, CPU, CPU_2, CARD, RAM, RAM_2]
    rows = heat_rows(sensors, now, fahrenheit=False)
    assert [(r.name, r.reading, r.group) for r in rows] == [
        ("CPU", "52 °C", ""),
        ("Graphics card", "40 °C", ""),
        ("Memory", "42 °C", ""),
        ("PCIe x16", "38 °C", "Others"),
    ]
    assert rows[0].limit_text == "Fans at full speed from 85 °C"
    assert (rows[0].filled, rows[0].limit) == (0.52, 0.85)
    assert rows[0].full_names == f"{CPU.name}, {CPU_2.name}"
    assert not rows[0].warm


def test_rows_before_the_first_reading() -> None:
    (row,) = heat_rows([CPU], None, fahrenheit=True)
    assert (row.reading, row.filled) == ("no reading", 0)
    assert row.limit_text == "Fans at full speed from 185 °F"
    assert heat_text([CPU], None, fahrenheit=False) == ""


def test_the_corner_shows_two_temperatures() -> None:
    now = at((CPU, 45.4), (CARD, 40), (RAM, 42))
    text = heat_text([RAM, CPU, CARD], now, fahrenheit=False)
    assert text == "CPU 45 °C · Graphics 40 °C"


def test_nothing_is_in_the_way_of_a_cool_pc() -> None:
    assert obstacle([CPU, CARD], at((CPU, 74.9), (CARD, 40)), False, 0) is None
    assert obstacle([CPU], None, False, 0) is None, "nothing is known yet"


def test_too_warm_follows_the_rule_of_the_test() -> None:
    now = at((CPU, 84), (CARD, 71))
    found = obstacle([CPU, CARD], now, False, 0)
    assert found is not None
    assert found.short == "CPU too warm to test"
    assert found.fact == "The CPU is at 84 °C."
    assert found.text == "The test starts below 75 °C."
    assert found.help == (
        "Close games and other heavy programs, then wait a few minutes."
    )
    assert found.note == "You can start once the CPU is below 75 °C."
    assert heat_rows([CPU], now, fahrenheit=False)[0].warm


def test_after_ten_minutes_it_says_where_to_look() -> None:
    found = obstacle([CPU, CARD], at((CPU, 45), (CARD, 75)), True, 601)
    assert found is not None
    assert found.fact == "The graphics card is at 167 °F."
    assert found.help.endswith("Something keeps the PC busy. Task Manager shows what.")


def test_a_card_that_sleeps_is_in_nobodys_way() -> None:
    now = at((CPU, 45), (CARD, None))
    assert obstacle([CPU, CARD], now, False, 0) is None
    assert heat_rows([CPU, CARD], now, fahrenheit=False)[1].reading == "no reading"


def test_a_test_needs_the_processors_temperature() -> None:
    for sensors in ([CARD], [CPU, CARD]):
        found = obstacle(sensors, at((CARD, 40)), False, 0)
        assert found is not None and found.can_retry
        assert found.short == "No CPU temperature"
        assert found.fact == "FanControl shows no CPU temperature."
        assert "the source CPU is switched on" in found.text
        assert found.note == "The test needs the CPU's temperature."
    zero = obstacle([CPU], at((CPU, 0)), False, 0)
    assert zero is not None
    assert zero.fact == "FanControl shows a CPU temperature that cannot be right."
