"""An NVIDIA card's driver says how warm the card may get."""

import pytest

from acousticurve.fancontrol.card_limit import limit_in
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.ui.cooling_limits import PartLimits

OLDER = """
    Temperature
        GPU Current Temp                               : 53 C
        GPU Current Max Temp                           : N/A
        GPU Current T.Limit Temp                       : N/A
        GPU Shutdown Temp                              : 98 C
        GPU Slowdown Temp                              : 95 C
        GPU Max Operating Temp                         : 93 C
        GPU Target Temperature Specification           : 83 C
        Memory Current Temp                            : N/A
"""
NEWER = """
    Temperature
        GPU Current Temp                  : 40 C
        GPU T.Limit Temp                  : 48 C
        GPU Shutdown T.Limit Temp         : -7 C
        GPU Slowdown T.Limit Temp         : -2 C
        GPU Max Operating T.Limit Temp    : 0 C
        GPU Target Temperature            : 83 C
"""
CARD = "/gpu-nvidia/0/temperature/0"
HOT_SPOT = "/gpu-nvidia/0/temperature/2"
RADEON = "/gpu-amd/0/temperature/0"
PLUGIN = "Plugin/some-program/1"


@pytest.mark.parametrize(
    ("said", "limit"),
    [
        (OLDER, 93),
        (OLDER.replace(": 53 C", ": 53.09 C"), 93),
        (NEWER, 88),
        (NEWER.replace("GPU T.Limit", "GPU Current T.Limit"), 88),
        (NEWER.replace(": 40 C", ": 40.23 C"), 88),
        (NEWER.replace(": 48 C", ": N/A"), None),
        (NEWER.replace(": 48 C", ": 480 C"), None),
        (OLDER.replace(": 93 C", ": 0 C"), None),
        ("No devices were found", None),
        ("", None),
    ],
)
def test_what_the_driver_says(said: str, limit: float | None) -> None:
    assert limit_in(said) == limit


def limits(card_limit_c: float | None, gpu_sensor: str = "") -> dict[str, float]:
    shown = [
        Sensor(CARD, "Temperature", "GPU Core", "Card", 50),
        Sensor(HOT_SPOT, "Temperature", "GPU Hot Spot", "Card", 60),
        Sensor(RADEON, "Temperature", "GPU Core", "Radeon", 50),
        Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45),
    ]
    found = list_temperatures({}, shown, gpu_sensor, card_limit_c)
    return {t.identifier: t.limit_c for t in found}


def test_the_overheat_protection_stays_5_degrees_below_it() -> None:
    assert limits(93) == {CARD: 88, HOT_SPOT: 100, RADEON: 85, PLUGIN: 80}
    assert limits(88)[CARD] == 83
    assert limits(None)[CARD] == 85


def test_it_counts_for_the_sensor_that_people_name_too() -> None:
    assert limits(93, PLUGIN)[PLUGIN] == 88
    assert limits(None, PLUGIN)[PLUGIN] == 85


@pytest.mark.parametrize(
    ("most", "offered", "highest"), [(93, 83, 88), (88, 78, 83), (None, 80, 80)]
)
def test_the_limit_of_the_cooling_test_follows(
    most: int | None, offered: int, highest: int
) -> None:
    shown = [Sensor(CARD, "Temperature", "GPU Core", "Card", 50)]
    found = list_temperatures({}, shown, "", most)
    (row,) = PartLimits().rows(found, None, fahrenheit=False)
    assert (row.degrees, row.highest) == (offered, highest)
