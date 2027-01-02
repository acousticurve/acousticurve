"""An NVIDIA card's driver says how warm the card may get."""

import subprocess

import pytest

from acousticurve.fancontrol import card_limit
from acousticurve.fancontrol.card_limit import Card, cards_in, limit_in, nvidia_cards
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.maximum import entered_for, find_maximums
from acousticurve.fancontrol.model import Temperature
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
        (OLDER.replace(": 93 C", ": 105 C"), 105),
        (OLDER.replace(": 93 C", ": 106 C"), None),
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


@pytest.mark.parametrize(("code", "names"), [(0, ["NVIDIA TITAN V"]), (9, [])])
def test_a_driver_that_reports_an_error_has_no_answer(
    monkeypatch: pytest.MonkeyPatch, code: int, names: list[str]
) -> None:
    def which(_: str) -> str:
        return "nvidia-smi"

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        said = card(1, "NVIDIA TITAN V", OLDER)
        return subprocess.CompletedProcess(command, code, said, "")

    monkeypatch.setattr(card_limit.shutil, "which", which)
    monkeypatch.setattr(card_limit.subprocess, "run", run)
    assert [card.name for card in nvidia_cards()] == names


ONE_NVIDIA = "NVIDIA GeForce GTX 1080"


def maximums_of(
    names: list[str],
    *cards: Card,
    gpu_sensor: str = "",
    others: tuple[Sensor, ...] = (),
    only_nvidia: bool = False,
) -> list[float | None]:
    """Of the NVIDIA cards that FanControl has under these names, then of others."""
    shown = [
        Sensor(f"/gpu-nvidia/{n}/temperature/0", "Temperature", "GPU Core", name, 40)
        for n, name in enumerate(names)
    ] + [*others]
    found = find_maximums(shown, gpu_sensor, cards, only_nvidia=only_nvidia)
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


IN_TABLE = "NVIDIA GeForce RTX 5070"


@pytest.mark.parametrize(
    ("name", "says", "counts"),
    [
        (ONE_NVIDIA, 83, 83),
        # Higher than what the usual limits are made for, so it could raise them.
        (ONE_NVIDIA, 95, None),
        (IN_TABLE, 83, 83),
        (IN_TABLE, 95, 85),
    ],
)
def test_the_lower_number_still_counts_if_the_other_card_of_its_name_has_none(
    name: str, says: float, counts: float | None
) -> None:
    cards = Card(name, says), Card(name, None)
    assert maximums_of([name] * 2, *cards) == [counts] * 2


def test_a_number_needs_a_card_for_each_that_fancontrol_shows() -> None:
    one, other = Card(ONE_NVIDIA, 95), Card("NVIDIA Graphics Device", 83)
    assert maximums_of([ONE_NVIDIA] * 2, one, other) == [83, 83]
    assert maximums_of([ONE_NVIDIA] * 2, one) == [None, None]
    assert maximums_of([ONE_NVIDIA] * 2, Card("NVIDIA TITAN V", 95)) == [None, None]
    # Two sources of FanControl show the same card.
    again = named("NvAPIWrapper/0/temperature/0", "GeForce GTX 1080")
    assert maximums_of([ONE_NVIDIA], one, others=(again,)) == [95, 95]


def test_a_card_of_another_name_only_counts_if_it_is_the_only_one() -> None:
    one, other = Card("NVIDIA Graphics Device", 95), Card("NVIDIA TITAN V", 91)
    assert maximums_of([ONE_NVIDIA], one) == [95]
    assert maximums_of([ONE_NVIDIA], one, other) == [None]
    assert maximums_of([ONE_NVIDIA, "Another"], one) == [None, None]


def test_an_empty_name_is_not_the_name_of_a_card() -> None:
    nameless, other = Card("", 95), Card("NVIDIA TITAN V", 91)
    assert maximums_of([""], nameless, other) == [None]
    assert maximums_of(["", ""], nameless) == [None, None]
    assert maximums_of([""], nameless) == [95]
    # It can be the second of two cards with this name.
    assert maximums_of(["NVIDIA TITAN V"] * 2, Card("", 83), other) == [83, 83]


def guard_of(sensors: list[Sensor], *cards: Card, gpu_sensor: str = "") -> Temperature:
    first, *_ = list_temperatures({}, sensors, gpu_sensor, cards)
    return first


def test_the_lowest_number_of_all_cards_that_it_can_be_only_lowers() -> None:
    card = named(CARD, ONE_NVIDIA)
    second = named("/gpu-nvidia/1/temperature/0", "Another")
    unlike = Card("NVIDIA Graphics Device", 95), Card("NVIDIA TITAN V", 83)
    lowered = guard_of([card, second], *unlike)
    assert (lowered.limit_c, lowered.maximum_c) == (78, 83)
    # Between the two, only the protection has to be lower than usual.
    between = guard_of([card, second], unlike[0], Card("NVIDIA TITAN V", 88))
    assert (between.limit_c, between.maximum_c) == (83, None)
    usual = guard_of([card, second], unlike[0], Card("NVIDIA TITAN V", 95))
    assert (usual.limit_c, usual.maximum_c) == (85, None)
    # The table knows it by the name that the driver gives.
    listed = guard_of([card, second], unlike[0], Card(IN_TABLE, None))
    assert (listed.limit_c, listed.maximum_c) == (80, 85)


def test_what_people_enter_does_not_get_above_it_either() -> None:
    sensors = [named(CARD, ONE_NVIDIA)]
    cards = Card(ONE_NVIDIA, 88), Card(ONE_NVIDIA, None)
    key = entered_for(sensors[0], sensors, cards)
    for entered, counts in ((95.0, 88), (75.0, 75)):
        first, *_ = list_temperatures({}, sensors, "", cards, {key: entered})
        assert (first.maximum_c, first.entered_c) == (counts, entered)
        assert first.limit_c == counts - 5


def named(identifier: str, origin: str) -> Sensor:
    return Sensor(identifier, "Temperature", "GPU Core", origin, 45)


def test_a_named_sensor_only_has_the_drivers_maximum_if_windows_has_no_other_gpu() -> (
    None
):
    plugin = named(PLUGIN, "Some program")
    radeon = named(RADEON, "AMD Radeon RX 7800 XT")
    in_cpu = named("/gpu-amd/1/temperature/0", "AMD Radeon(TM) Graphics")
    one, other = Card(ONE_NVIDIA, 95), Card("NVIDIA TITAN V", 91)

    def of(
        sensor: Sensor,
        *cards: Card,
        beside: tuple[Sensor, ...] = (),
        only_nvidia: bool = True,
    ) -> object:
        return maximums_of(
            [],
            *cards,
            gpu_sensor=sensor.identifier,
            others=(sensor, *beside),
            only_nvidia=only_nvidia,
        )[0]

    assert of(plugin, one) == of(plugin, one, beside=(in_cpu,)) == 95
    assert of(plugin, Card("NVIDIA GeForce RTX 5070", 95)) == 85
    assert of(plugin, one, other) is None
    assert of(plugin, one, beside=(radeon,)) is None
    assert of(radeon, one) is None
    # A separate GPU whose source is off in FanControl, or Windows does not tell.
    assert of(plugin, one, only_nvidia=False) is None
    assert of(plugin, Card(ONE_NVIDIA, 83), only_nvidia=False) == 83
    assert of(plugin, Card("NVIDIA GeForce RTX 5070", 95), only_nvidia=False) == 85
    assert of(plugin, one, Card(ONE_NVIDIA, 83), beside=(radeon,)) == 83
    assert of(radeon, Card(ONE_NVIDIA, 83), only_nvidia=False) is None


def limits(
    card_limit_c: float | None, gpu_sensor: str = "", *, only_nvidia: bool = False
) -> dict[str, float]:
    shown = [
        Sensor(CARD, "Temperature", "GPU Core", "Card", 50),
        Sensor(HOT_SPOT, "Temperature", "GPU Hot Spot", "Card", 60),
        Sensor(RADEON, "Temperature", "GPU Core", "AMD Radeon(TM) Graphics", 50),
        Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45),
    ]
    cards = [Card("Card", card_limit_c)]
    found = list_temperatures({}, shown, gpu_sensor, cards, only_nvidia=only_nvidia)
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
    assert limits(93, PLUGIN, only_nvidia=True)[PLUGIN] == 88
    assert limits(93, PLUGIN)[PLUGIN] == 85
    assert limits(88, PLUGIN)[PLUGIN] == 83
    assert limits(None, PLUGIN, only_nvidia=True)[PLUGIN] == 85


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


def test_an_unusual_identifier_does_not_break_the_connection() -> None:
    sensors = [
        Sensor(f"NvAPI/{n}", "Temperature", "GPU", f"GeForce RTX {n}", 50.0)
        for n in (5070, 5080)
    ]
    cards = [Card("GeForce RTX 5070", 85.0), Card("GeForce RTX 5080", 88.0)]
    found = find_maximums(sensors, cards=cards)
    assert all(found[s.identifier] <= 88 for s in sensors if s.identifier in found)
    assert list_temperatures({}, sensors, cards=cards)
