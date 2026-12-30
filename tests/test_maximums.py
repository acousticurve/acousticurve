"""How hot a CPU or GPU may get by its manufacturer, and who says so."""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest
import typical_pcs
from typical_pcs import NVIDIA, PACKAGE, TCTL, device

from acousticurve.fancontrol import maximum
from acousticurve.fancontrol.card_limit import Card
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.maximum import (
    entered_for,
    find_maximums,
    listed_maximum,
    maker_of,
    without_entry,
)
from acousticurve.fancontrol.rpc import Sensor

RADEON = "/gpu-amd/0/temperature/0"
PLUGIN = "Plugin/some-program/1"
SIBLINGS = ("P-Core #1", "E-Core #1")


def intel(
    cores: Mapping[str, tuple[float | None, float | None]], name: str = "Intel Core"
) -> list[Sensor]:
    """Of each core its temperature and its distance to the maximum."""
    shown = [(core, value) for core, (value, _) in cores.items()]
    left = [(f"{core} Distance to TjMax", value) for core, (_, value) in cores.items()]
    every = [*shown, ("Core Max", 44.0), ("CPU Package", 45.0), *left]
    numbered = [(n, name, value) for n, (name, value) in enumerate(every)]
    return device("/intelcpu/0", name, temperatures=numbered)


def ryzen(name: str, *shown: tuple[str, float | None]) -> list[Sensor]:
    numbered = [(n, sensor, value) for n, (sensor, value) in enumerate(shown)]
    return device("/amdcpu/0", name, temperatures=numbered)


def by_name(sensors: list[Sensor]) -> dict[str, float]:
    found = find_maximums(sensors)
    return {s.name: found[s.identifier] for s in sensors if s.identifier in found}


def test_an_amd_cpu_can_say_it_itself() -> None:
    found = find_maximums(typical_pcs.amd_processor())
    # Nobody knows how hot the SoC of a Ryzen may get.
    assert found == {TCTL: 95, "/amdcpu/0/temperature/3": 95}


def test_what_the_hardware_says_counts_before_the_table() -> None:
    limited = ryzen(
        "AMD Ryzen 7 7700X",
        ("Core (Tctl/Tdie)", 48.0),
        ("CPU Temperature Limit", 85.0),
    )
    assert by_name(limited) == {"Core (Tctl/Tdie)": 85}


@pytest.mark.parametrize(
    ("name", "says", "counts"),
    [
        ("AMD Ryzen 7 7800X3D", 95.0, 89),
        ("AMD Ryzen 7 7800X3D", 80.0, 80),
        ("AMD Ryzen 9 9950X", 115.0, 95),
        ("AMD Ryzen 7 5800H", 105.0, 105),
        ("AMD Ryzen 7 5800H", 55.0, 55),
        ("AMD Ryzen 7 5800H", 45.0, None),
    ],
)
def test_the_lower_number_of_the_cpu_and_the_table_counts(
    name: str, says: float, counts: float | None
) -> None:
    core = "Core (Tctl/Tdie)"
    shown = ryzen(name, (core, 40.0), ("CPU Temperature Limit", says))
    assert by_name(shown).get(core) == counts


def test_an_intel_core_and_its_distance_add_up_to_the_maximum() -> None:
    found = by_name(intel({"P-Core #1": (44.0, 56.0), "E-Core #1": (37.0, 63.0)}))
    assert found == {
        "P-Core #1": 100,
        "E-Core #1": 100,
        "Core Max": 100,
        "CPU Package": 100,
    }
    assert find_maximums(typical_pcs.intel_processor())[PACKAGE] == 100


@pytest.mark.parametrize(
    ("first", "second", "said"),
    [
        ((40.0, 45.0), (41.0, 44.0), 85),
        ((40.0, 65.0), (41.0, 64.0), 105),
        ((40.0, 60.0), (None, None), 100),
        # Above 100 °C there is no room on FanControl's curves.
        ((40.0, 75.0), (41.0, 74.0), 105),
        # The register could not be read, or the values are not from the same moment.
        ((-56.0, 56.0), (-63.0, 63.0), None),
        ((40.0, 60.0), (41.0, 44.0), None),
        ((40.0, 25.0), (41.0, 24.0), 65),
        ((40.0, 9.0), (41.0, 8.0), None),
        ((40.0, 100.0), (41.0, 99.0), None),
        ((None, 56.0), (44.0, None), None),
        ((None, None), (None, None), None),
    ],
)
def test_only_sensible_sums_count(
    first: tuple[float | None, float | None],
    second: tuple[float | None, float | None],
    said: float | None,
) -> None:
    cores = dict(zip(SIBLINGS, (first, second), strict=True))
    assert by_name(intel(cores)).get("CPU Package") == said


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("AMD Ryzen 7 7800X3D", 89),
        ("AMD Ryzen 7 7800X3D 8-Core Processor", 89),
        ("AMD Ryzen 9 5950X 16-Core Processor", 90),
        ("AMD Ryzen 7 5700G with Radeon Graphics", 95),
        ("AMD Ryzen 7 8700G w/ Radeon 780M Graphics", 95),
        ("AMD Ryzen Threadripper 7980X 64-Cores", 95),
        ("AMD Ryzen 5 1600 Six-Core Processor", 95),
        ("NVIDIA GeForce RTX 3080 Ti", 93),
        ("GeForce RTX 3080 Ti", 93),
        ("NVIDIA GeForce GTX 1660 SUPER", 93),
        # A laptop chip has exactly the same name.
        ("NVIDIA GeForce GTX 1650", None),
        ("NVIDIA GeForce GTX 1660 Ti", None),
        ("NVIDIA GeForce RTX 2060", None),
        ("NVIDIA GeForce RTX 2070", None),
        ("NVIDIA GeForce RTX 2070 Super", None),
        ("NVIDIA GeForce RTX 2080", None),
        ("NVIDIA GeForce RTX 2080 Super", None),
        ("NVIDIA GeForce RTX 2080 Ti", 89),
        ("AMD Ryzen 7 7800X3", None),
        ("AMD Ryzen 7 7800X3D2", None),
        ("AMD Ryzen 7 5800H with Radeon Graphics", None),
        ("AMD Ryzen 7", None),
        ("Ryzen 7 7800X3D", None),
        ("AMD Eng Sample: 100-000000910-10_Y", None),
        ("NVIDIA GeForce RTX 3080 Ti Laptop GPU", None),
        ("NVIDIA GeForce RTX 3080 Ti D", None),
        ("NVIDIA RTX A4000", None),
        ("AMD Radeon RX 7800 XT", None),
        ("Intel Core i5-13600K", None),
        ("", None),
    ],
)
def test_the_table_only_knows_whole_names(name: str, said: float | None) -> None:
    assert listed_maximum(name) == said


def test_every_number_in_the_table_has_its_makers_page() -> None:
    path = Path(maximum.__file__).with_name("maximums.json")
    table = json.loads(path.read_text(encoding="utf-8"))
    makers = {"cpu": "https://www.amd.com/", "gpu": "https://www.nvidia.com/"}
    for kind, maker in makers.items():
        names = [entry["name"] for entry in table[kind]]
        assert len(names) == len({name.casefold() for name in names}) > 30
        for entry in table[kind]:
            assert entry["source"].startswith(maker), entry
            assert listed_maximum(entry["name"]) == entry["maximum_c"], entry
            assert "Radeon" not in entry["name"]
            assert 60 <= entry["maximum_c"] <= 100, entry


def test_the_table_is_used_for_a_cpu_that_does_not_say_it() -> None:
    shown = ryzen("AMD Ryzen 7 5800X3D", ("Core (Tctl/Tdie)", 48.0), ("SoC", 40.0))
    assert by_name(shown) == {"Core (Tctl/Tdie)": 90}
    assert by_name(ryzen("AMD Ryzen 7 5800H", ("Core (Tctl/Tdie)", 48.0))) == {}


@pytest.mark.parametrize(
    ("name", "offset", "tctl", "tdie"),
    [
        ("AMD Ryzen 7 2700X", 10, 95, 85),
        ("AMD Ryzen Threadripper 1950X", 27, 95, 68),
        # AMD's 95 °C may be of either scale here, so the lower meaning counts.
        ("AMD Ryzen 7 1800X", 20, 95, 75),
        # No known offset: nobody can tell what these show.
        ("AMD Ryzen 7 2700X", 13, None, None),
    ],
)
def test_a_first_generation_sensor_that_reads_too_high(
    name: str, offset: float, tctl: float | None, tdie: float | None
) -> None:
    shown = ryzen(name, ("Core (Tctl)", 40.0 + offset), ("Core (Tdie)", 40.0))
    found = by_name(shown)
    assert (found.get("Core (Tctl)"), found.get("Core (Tdie)")) == (tctl, tdie)
    asleep = ryzen(name, ("Core (Tctl)", None), ("Core (Tdie)", None))
    assert by_name(asleep) == {}


def test_a_card_has_the_drivers_maximum_and_else_the_one_in_the_table() -> None:
    card = f"{NVIDIA}/temperature/0"
    shown = typical_pcs.nvidia_card()
    assert find_maximums(shown) == {card: 85}
    # Not its hot spot and memory, which run hotter than the chip as a whole.
    said = Card("NVIDIA GeForce RTX 5070", 83)
    assert find_maximums(shown, cards=[said]) == {card: 83}


def test_people_can_say_it_where_nothing_else_does() -> None:
    radeon = device(
        "/gpu-amd/0",
        "AMD Radeon RX 7800 XT",
        temperatures=[(0, "GPU Core", 44.0), (7, "GPU Hot Spot", 49.0)],
    )
    shown = [*radeon, *typical_pcs.amd_processor()]
    said = {entered_for(s, shown): 90.0 for s in shown}
    assert find_maximums(shown) == {TCTL: 95, "/amdcpu/0/temperature/3": 95}
    assert find_maximums(shown, said=said) == {
        TCTL: 95,
        "/amdcpu/0/temperature/3": 95,
        RADEON: 90,
    }


@pytest.mark.parametrize("wrong", [110.0, 96.0, 69.0, 0.0, -5.0, float("nan")])
def test_a_number_that_no_card_can_have_does_not_count(wrong: float) -> None:
    """AMD's 110 °C are for the hot spot of a Radeon, not for this sensor."""
    shown = [Sensor(RADEON, "Temperature", "GPU Core", "Radeon", 50)]
    key = entered_for(shown[0], shown)
    assert find_maximums(shown, said={key: 90}) == {RADEON: 90}
    assert find_maximums(shown, said={key: wrong}) == {}


@pytest.mark.parametrize(("said", "counts"), [(61, 61), (50, 50), (49, None)])
def test_older_cpus_may_get_less_hot(said: float, counts: float | None) -> None:
    """AMD lists 61 °C for the FX-8350, whose only temperature has this name."""
    shown = ryzen("AMD FX(tm)-8350 Eight-Core Processor", ("CPU Cores", 40.0))
    found = find_maximums(shown, said={entered_for(shown[0], shown): said})
    assert found.get(shown[0].identifier) == counts


def test_the_sensor_that_people_name_for_their_card_can_have_one_too() -> None:
    shown = [Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45)]
    said = {entered_for(shown[0], shown): 88.0}
    assert find_maximums(shown, PLUGIN) == {}
    assert find_maximums(shown, PLUGIN, said=said) == {PLUGIN: 88}
    assert find_maximums(shown, said=said) == {}


def test_an_entered_maximum_is_not_for_other_hardware() -> None:
    def shown(identifier: str, name: str, origin: str) -> Sensor:
        return Sensor(identifier, "Temperature", name, origin, 45)

    def counts(before: list[Sensor], now: list[Sensor], *cards: Card) -> bool:
        key = entered_for(before[0], before)
        sensor = now[0].identifier
        return sensor in find_maximums(now, sensor, cards, {key: 90})

    radeon = shown(RADEON, "GPU Core", "AMD Radeon RX 7800 XT")
    assert counts([radeon], [radeon])
    assert not counts([radeon], [shown(RADEON, "GPU Core", "AMD Radeon RX 6600")])
    moved = shown("/gpu-amd/1/temperature/0", "GPU Core", radeon.origin)
    assert not counts([radeon], [moved])

    # Behind the sensor of another program, only the other hardware can tell.
    plugin = shown(PLUGIN, "Virtual 1", "Some program")
    second = shown("Plugin/some-program/2", "Virtual 1", "Some program")
    assert counts([plugin], [plugin])
    assert not counts([plugin], [second])
    assert not counts([plugin], [plugin, radeon])
    assert not counts([plugin], [plugin], Card("NVIDIA GeForce GTX 1080", None))


def test_a_sensor_is_forgotten_with_all_the_gpus_that_were_beside_it() -> None:
    plugin = Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45)
    second = Sensor(f"{PLUGIN}2", "Temperature", "Virtual 1", "Some program", 45)
    card = Card("NVIDIA GeForce GTX 1080", None)
    alone, beside = entered_for(plugin, [plugin]), entered_for(plugin, [plugin], [card])
    other = entered_for(second, [second])
    said = {alone: 90.0, beside: 95.0, other: 88.0}
    assert len(said) == 3
    assert without_entry(said, alone) == without_entry(said, beside) == {other: 88}
    assert without_entry(said, "") == said


def test_a_known_maximum_only_lowers_the_protection_of_a_sound_test() -> None:
    """The driver's raised it before, and still does."""

    def limit(sensors: list[Sensor], *cards: Card) -> float:
        first, *_ = list_temperatures({}, sensors, "", cards)
        assert first.maximum_c is not None
        return first.limit_c

    tctl = ("Core (Tctl/Tdie)", 48.0)
    assert limit(ryzen("AMD Ryzen 7 7800X3D", tctl)) == 84
    assert limit(typical_pcs.intel_processor()) == 90
    assert limit(intel({"CPU Core #1": (40.0, 45.0)})) == 80
    card = Sensor(f"{NVIDIA}/temperature/0", "Temperature", "GPU Core", "", 40)
    in_table = [Sensor(card.identifier, card.kind, card.name, "GeForce RTX 3090", 40)]
    assert limit(in_table) == 85
    assert limit(in_table, Card("GeForce RTX 3090", 93)) == 88


@pytest.mark.parametrize(
    ("identifier", "name", "maker"),
    [
        (TCTL, "AMD Ryzen 7 5800H", "AMD"),
        (PACKAGE, "Intel Core", "Intel"),
        (RADEON, "AMD Radeon RX 7800 XT", "AMD"),
        ("/gpu-intel/1/temperature/0", "Intel Arc A770", "Intel"),
        ("NvAPIWrapper/0/temperature/0", "GeForce GTX 1080", "NVIDIA"),
        (PLUGIN, "Some program", ""),
    ],
)
def test_the_makers_page_says_nothing_about_the_pc(
    identifier: str, name: str, maker: str
) -> None:
    said, page = maker_of(identifier)
    assert said == maker
    assert page.startswith(f"https://www.{maker.lower()}.com/") if maker else not page
    assert name.split()[-1] not in page and "?" not in page
