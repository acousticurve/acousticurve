import copy
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from running_pc import RunningPC
from typical_pcs import TYPICAL_PCS, TypicalPC, entry, saved

from acousticurve.fancontrol.config import as_object, section
from acousticurve.fancontrol.findings import Finding
from acousticurve.fancontrol.rpc import Sensor

RYZEN, WATER, _, ONE_FAN, NO_SIGNAL, EIGHT, LAPTOP, FRESH, ASLEEP, *_ = TYPICAL_PCS
MONITOR = "LibreHardwareMonitorSettings"


@pytest.fixture
def find(tmp_path: Path) -> Callable[[TypicalPC], list[Finding]]:
    return lambda pc: RunningPC(pc, tmp_path).link.findings()


type Find = Callable[[TypicalPC], list[Finding]]


def about(findings: list[Finding]) -> list[str]:
    return [finding.about for finding in findings]


def with_sources(pc: TypicalPC, **changes: object) -> TypicalPC:
    """Changes for LibreHardwareMonitor; the graphics cards' own go off with it."""
    config = dict(copy.deepcopy(pc.config))
    sources = section(config, "Sensors")
    sources[MONITOR] = {**section(sources, MONITOR), **changes}
    if changes.get("GPU") is False:
        for own in ("NvAPIWrapperSettings", "AdlxWrapperSettings"):
            sources[own] = {**section(sources, own), "Enabled": False}
    return replace(pc, config={**config, "Sensors": sources})


def without(pc: TypicalPC, *kinds: str) -> TypicalPC:
    """As FanControl shows it when it does not read these."""
    left = [s for s in pc.sensors if not s.identifier.startswith(kinds)]
    return replace(pc, sensors=left)


def test_an_ordinary_pc_has_little_to_say(find: Find) -> None:
    assert find(WATER) == []
    assert find(ONE_FAN) == []
    assert find(LAPTOP) == []
    assert about(find(RYZEN)) == ["card-stop"]
    assert about(find(EIGHT)) == ["card-stop"]
    assert about(find(ASLEEP)) == ["card-stop"]


def test_graphics_sources_that_are_off(find: Find) -> None:
    off = without(with_sources(RYZEN, GPU=False), "/gpu")
    fans, temperature = find(off)
    assert fans.text == (
        "Your GPU fans are not listed because FanControl does not control them. All of "
        "its GPU sources are turned off."
    )
    assert (fans.about, fans.cannot) == ("card-fans", "test")
    assert fans.settings == ("GPU", "NvAPI", "ADLX")
    assert (temperature.about, temperature.cannot) == ("card-temperature", "protect")


def test_one_graphics_source_is_enough(find: Find) -> None:
    config = dict(with_sources(ONE_FAN, GPU=False).config)
    sources = section(config, "Sensors")
    sources["AdlxWrapperSettings"] = {"Enabled": True}
    one = replace(ONE_FAN, config={**config, "Sensors": sources})
    assert find(without(one, "/gpu")) == []


@pytest.mark.parametrize(
    ("source", "device", "subject", "cannot"),
    [
        ("CPU", "/intelcpu", "processor", "test"),
        ("Memory", "/memory", "memory", "protect"),
        ("Storage", "/nvme", "drives", "protect"),
        ("Motherboard", "/lpc", "board-fans", "test"),
        ("Controller", "/none", "board-fans", "test"),
        ("EmbeddedEC", "/none", "board-fans", "test"),
    ],
)
def test_a_source_that_is_off(
    find: Find, source: str, device: str, subject: str, cannot: str
) -> None:
    (finding,) = find(without(with_sources(WATER, **{source: False}), device))
    assert (finding.about, finding.cannot) == (subject, cannot)
    assert finding.settings == (source,)
    assert finding.text.endswith(".")


def test_drives_that_are_seldom_read(find: Find) -> None:
    rare = with_sources(WATER, StorageUpdateInterval="00:05:00")
    (finding,) = find(rare)
    assert finding.about == "drives" and finding.cannot == "judge"
    assert "every 5 minutes" in finding.text
    assert find(without(rare, "/nvme")) == []


def test_fans_without_a_speed_sensor(find: Find) -> None:
    (finding,) = find(NO_SIGNAL)
    assert finding.about == "speed-sensor" and finding.cannot == "judge"
    assert finding.fans == tuple(NO_SIGNAL.fans)
    assert "Fan #1" in finding.text and "Case" in finding.text
    # Neither sensor shows a turning fan, so pairing would not help.
    assert "unpaired speed sensors" not in finding.text


def test_free_speed_sensors_are_worth_pairing(find: Find) -> None:
    finding = next(f for f in find(FRESH) if f.about == "speed-sensor")
    assert "has unpaired speed sensors" in finding.text
    # Those of the graphics card are of no use to a fan on the mainboard.
    blind, *others = [fan for fan in RYZEN.fans if fan.startswith("/lpc/")]
    own = blind.replace("/control/", "/fan/")
    taken = [entry(fan, speed=fan.replace("/control/", "/fan/")) for fan in others]
    loose = Sensor("/gpu-nvidia/0/fan/9", "Rpm", "GPU Fan 9", "", 900.0)
    sensors = [s for s in FRESH.sensors if s.identifier != own]
    pc = replace(
        FRESH,
        config=saved([entry(blind, curve="Flat"), *taken]),
        sensors=[*sensors, loose],
    )
    finding = next(f for f in find(pc) if f.about == "speed-sensor")
    assert finding.fans == (blind,)
    assert "unpaired speed sensors" not in finding.text


def test_an_nvidia_card_that_cannot_be_stopped(find: Find) -> None:
    (finding,) = find(RYZEN)
    assert finding.fans == tuple(RYZEN.fans[-2:])
    assert "GPU Fan 1" in finding.text
    assert find(with_sources(RYZEN, ZeroRPMOverride=True)) == []


def test_what_is_unknown_is_never_reported(find: Find) -> None:
    older = {k: v for k, v in WATER.config.items() if k != "Sensors"}
    odd = {"Sensors": {MONITOR: ["?"], "NvAPIWrapperSettings": 1, "New": None}}
    for config in (older, {**older, **odd}, {**older, "Sensors": None}):
        assert find(replace(WATER, config=config)) == []
        bare = replace(without(WATER, "/gpu", "/memory"), config=config)
        assert find(bare) == []


def test_the_config_stays_as_it_is(find: Find) -> None:
    before = copy.deepcopy(as_object(RYZEN.config))
    find(RYZEN)
    assert as_object(RYZEN.config) == before
