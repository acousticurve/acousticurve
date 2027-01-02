"""The overheat protection stays between every limit and the maximum of the part."""

import math
from pathlib import Path

import pytest
from fake_fancontrol import EXHAUST, Clock
from test_fancontrol_link import Setup

from acousticurve.fancontrol import restore
from acousticurve.fancontrol.config import objects, section
from acousticurve.fancontrol.guards import (
    LONG_TEST_BAND_C,
    full_speed_at,
    highest_limit,
    with_limits,
)
from acousticurve.fancontrol.model import Temperature, TooWarmError
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.fancontrol.testconfig import make_test_config

RYZEN = "/amdcpu/7/temperature/2"
CPU_95 = Temperature(RYZEN, "Tctl", 90, maximum_c=95)
CPU_89 = Temperature("cpu", "Tctl", 84, maximum_c=89)
CPU_100 = Temperature("cpu", "Package", 90, maximum_c=100)
CPU_105 = Temperature("cpu", "Package", 90, maximum_c=105)
CARD_93 = Temperature("gpu", "GPU Core", 88, maximum_c=93)
CARD_85 = Temperature("gpu", "GPU Core", 80, maximum_c=85)
KNOWN = [CPU_95, CPU_89, CPU_100, CPU_105, CARD_93, CARD_85]
UNKNOWN = [
    Temperature("cpu", "Package", 90),
    Temperature("gpu", "GPU Core", 85),
    Temperature("ram", "DIMM", 70),
    Temperature("drive", "Drive", 79),
]


@pytest.mark.parametrize("part", KNOWN, ids=lambda t: f"{t.maximum_c:g}")
def test_a_limit_can_come_as_close_as_5_degrees_to_a_known_maximum(
    part: Temperature,
) -> None:
    assert part.maximum_c is not None
    highest = highest_limit(part)
    assert highest == min(part.maximum_c - 5, 97)
    for degrees in range(40, int(highest) + 1):
        (guard,) = with_limits([part], {part.identifier: degrees})
        assert guard.limit_c == full_speed_at(part, degrees) == degrees + 3
        assert guard.limit_c - LONG_TEST_BAND_C > degrees, "none acts at the limit"
        assert guard.limit_c <= part.maximum_c - 2


@pytest.mark.parametrize("part", KNOWN, ids=lambda t: f"{t.maximum_c:g}")
def test_no_limit_brings_the_protection_close_to_the_maximum(
    part: Temperature,
) -> None:
    assert part.maximum_c is not None
    for degrees in (part.maximum_c - 4, part.maximum_c, part.maximum_c + 9):
        assert full_speed_at(part, degrees) == part.maximum_c - 2
    # As in the sound test, which has no limits of people's own.
    assert with_limits([part], {}) == [part]


@pytest.mark.parametrize("part", UNKNOWN, ids=lambda t: t.identifier)
def test_without_a_known_maximum_nothing_comes_closer_than_before(
    part: Temperature,
) -> None:
    assert highest_limit(part) == part.limit_c - 5
    for degrees in (part.limit_c - 5, part.limit_c, 95.0, 1000.0, math.inf):
        assert full_speed_at(part, degrees) <= part.limit_c
        (guard,) = with_limits([part], {part.identifier: degrees})
        assert guard.limit_c <= part.limit_c


@pytest.mark.parametrize("wrong", [96.0, 1000.0, math.inf, math.nan])
def test_a_limit_that_the_page_never_gives_still_ends_below_the_maximum(
    wrong: float,
) -> None:
    (guard,) = with_limits([CPU_95], {RYZEN: wrong})
    assert guard.limit_c <= 93


def test_the_tests_own_config_lets_a_part_stay_at_its_limit(
    tmp_path: Path,
) -> None:
    guards = with_limits([CPU_100], {"cpu": 85.0})
    made = make_test_config({}, ["fan"], guards, tmp_path, band_c=LONG_TEST_BAND_C)
    curves = objects(section(made.config, "FanControl")["FanCurves"])
    assert curves[0]["Points"] == ["86,0", "88,100"]


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    setup = Setup(tmp_path)
    for number, name, value in (
        (2, "Core (Tctl/Tdie)", 50.0),
        (4, "CPU Temperature Limit", 100.0),
    ):
        sensor = f"/amdcpu/7/temperature/{number}"
        setup.fake.add(Sensor(sensor, "Temperature", name, "A CPU", value))
    return setup


def speed_at(setup: Setup, celsius: float) -> float | None:
    setup.fake.set_value(RYZEN, celsius)
    return setup.link.read().percent[EXHAUST]


def test_only_a_cooling_test_that_asks_for_it_lets_a_part_get_closer(
    setup: Setup,
) -> None:
    setup.link.begin([EXHAUST], 0, {RYZEN: 95.0})
    assert [speed_at(setup, c) for c in (95, 96, 97, 98)] == [0, 0, 50, 100]
    setup.link.end()
    speed_at(setup, 50)
    setup.link.begin([EXHAUST], 0, {RYZEN: 85.0})
    assert [speed_at(setup, c) for c in (85, 86, 87, 88)] == [0, 0, 50, 100]
    setup.link.end()
    speed_at(setup, 50)
    # Fans stand still in a sound test.
    setup.link.begin([EXHAUST], 0)
    assert [speed_at(setup, c) for c in (80, 85, 90)] == [0, 50, 100]


def test_a_test_starts_10_degrees_below_a_higher_limit_too(setup: Setup) -> None:
    setup.fake.set_value(RYZEN, 84.0)
    setup.link.begin([EXHAUST], 100, {RYZEN: 95.0})
    setup.link.end()
    setup.fake.set_value(RYZEN, 85.0)
    with pytest.raises(TooWarmError, match="too hot to slow the fans down"):
        setup.link.begin([EXHAUST], 100, {RYZEN: 95.0})
    setup.fake.set_value(RYZEN, 80.0)
    with pytest.raises(TooWarmError):
        setup.link.begin([EXHAUST], 100)
