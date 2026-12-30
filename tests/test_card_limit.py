"""An NVIDIA card's driver says how warm the card may get."""

import pytest

from acousticurve.fancontrol.card_limit import Card, cards_in, limit_in
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.maximum import find_maximums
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


def card(number: int, name: str, said: str) -> str:
    return f"GPU 00000000:0{number}:00.0\n    Product Name    : {name}\n{said}\n"


def test_every_card_has_its_own_name_and_maximum() -> None:
    said = "Driver Version : 1\nAttached GPUs : 3\n" + "".join(
        (
            card(1, "NVIDIA GeForce RTX 3080 Ti", OLDER),
            card(2, "NVIDIA GeForce RTX 5070", NEWER),
            card(3, "NVIDIA GeForce GTX 1080", ""),
        )
    )
    assert cards_in(said) == (
        Card("NVIDIA GeForce RTX 3080 Ti", 93),
        Card("NVIDIA GeForce RTX 5070", 88),
        Card("NVIDIA GeForce GTX 1080", None),
    )
    assert cards_in("No devices were found") == ()


ONE_NVIDIA = "NVIDIA GeForce GTX 1080"


def maximums_of(
    names: list[str],
    *cards: Card,
    gpu_sensor: str = "",
    others: tuple[Sensor, ...] = (),
) -> list[float | None]:
    """Of the NVIDIA cards that FanControl has under these names, then of others."""
    shown = [
        Sensor(f"/gpu-nvidia/{n}/temperature/0", "Temperature", "GPU Core", name, 40)
        for n, name in enumerate(names)
    ] + [*others]
    found = find_maximums(shown, gpu_sensor, cards)
    return [found.get(sensor.identifier) for sensor in shown]


def test_each_of_two_cards_has_the_maximum_of_its_own_name() -> None:
    first, second = Card("NVIDIA GeForce GTX 1080", 95), Card("NVIDIA TITAN V", 91)
    names = ["NVIDIA GeForce GTX 1080", "NVIDIA TITAN V"]
    assert maximums_of(names, first, second) == [95, 91]
    assert maximums_of(names, second, first) == [95, 91]
    # As NvAPIWrapper names it.
    assert maximums_of(["GeForce GTX 1080"], first, second) == [95]


def test_the_lower_number_of_the_driver_and_the_table_counts() -> None:
    cards = Card("NVIDIA GeForce GTX 1080", 95), Card("NVIDIA GeForce RTX 5070", 95)
    names = [card.name for card in cards]
    assert maximums_of(names, *cards) == [95, 85]
    assert maximums_of([names[1]], Card(names[1], 83)) == [83]
    assert maximums_of([names[1]], Card(names[1], None)) == [85]


def test_two_cards_of_one_name_have_the_lower_number() -> None:
    both = Card(ONE_NVIDIA, 95), Card(ONE_NVIDIA, 91)
    assert maximums_of([ONE_NVIDIA] * 2, *both) == [91, 91]
    assert maximums_of([ONE_NVIDIA], Card(ONE_NVIDIA, 95), Card(ONE_NVIDIA, None)) == [
        None
    ]


def test_a_card_of_another_name_only_counts_if_it_is_the_only_one() -> None:
    one, other = Card("NVIDIA Graphics Device", 95), Card("NVIDIA TITAN V", 91)
    assert maximums_of([ONE_NVIDIA], one) == [95]
    assert maximums_of([ONE_NVIDIA], one, other) == [None]
    assert maximums_of([ONE_NVIDIA, "Another"], one) == [None, None]


def named(identifier: str, origin: str) -> Sensor:
    return Sensor(identifier, "Temperature", "GPU Core", origin, 45)


def test_a_named_sensor_only_has_the_drivers_maximum_if_nothing_else_can_be_meant() -> (
    None
):
    plugin = named(PLUGIN, "Some program")
    radeon = named(RADEON, "AMD Radeon RX 7800 XT")
    in_cpu = named("/gpu-amd/1/temperature/0", "AMD Radeon(TM) Graphics")
    one, other = Card(ONE_NVIDIA, 95), Card("NVIDIA TITAN V", 91)

    def of(sensor: Sensor, *cards: Card, beside: tuple[Sensor, ...] = ()) -> object:
        return maximums_of(
            [], *cards, gpu_sensor=sensor.identifier, others=(sensor, *beside)
        )[0]

    assert of(plugin, one) == of(plugin, one, beside=(in_cpu,)) == 95
    assert of(plugin, Card("NVIDIA GeForce RTX 5070", 95)) == 85
    assert of(plugin, one, other) is None
    assert of(plugin, one, beside=(radeon,)) is None
    assert of(radeon, one) is None


def limits(card_limit_c: float | None, gpu_sensor: str = "") -> dict[str, float]:
    shown = [
        Sensor(CARD, "Temperature", "GPU Core", "Card", 50),
        Sensor(HOT_SPOT, "Temperature", "GPU Hot Spot", "Card", 60),
        Sensor(RADEON, "Temperature", "GPU Core", "AMD Radeon(TM) Graphics", 50),
        Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45),
    ]
    found = list_temperatures({}, shown, gpu_sensor, [Card("Card", card_limit_c)])
    return {t.identifier: t.limit_c for t in found}


def test_the_overheat_protection_stays_5_degrees_below_it() -> None:
    assert limits(93) == {CARD: 88, HOT_SPOT: 100, RADEON: 85, PLUGIN: 80}
    assert limits(88)[CARD] == 83
    assert limits(None)[CARD] == 85


def test_the_protection_of_a_second_card_does_not_follow_the_first() -> None:
    shown = [
        named(CARD, "NVIDIA TITAN V"),
        named("/gpu-nvidia/1/temperature/0", ONE_NVIDIA),
    ]
    cards = [Card("NVIDIA TITAN V", 95), Card(ONE_NVIDIA, None)]
    assert [t.limit_c for t in list_temperatures({}, shown, "", cards)] == [90, 85]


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
    found = list_temperatures({}, shown, "", [Card("Card", most)])
    (row,) = PartLimits().rows(found, None, fahrenheit=False)
    assert (row.degrees, row.highest) == (offered, highest)
