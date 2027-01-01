"""What a config asks for, and whether all that it names is there."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from fake_fancontrol import FakeFanControl

from acousticurve.curves.config import as_object, identifier, objects, section_of, text
from acousticurve.fancontrol.rpc import Sensor

type Speeds = dict[str, list[float | None]]


def curves_of(config: Mapping[str, object]) -> dict[str, dict[str, object]]:
    return {text(c, "Name"): c for c in objects(section_of(config), "FanCurves")}


def sensors_of(config: Mapping[str, object]) -> dict[str, dict[str, object]]:
    return {identifier(s): s for s in objects(section_of(config), "CustomSensors")}


def speeds(
    folder: Path, config: Mapping[str, object], shown: Sequence[Sensor]
) -> Speeds:
    """Of every fan that FanControl controls: with all temperatures alike, and with each
    one alone warmer than the others."""
    fake = FakeFanControl.with_config(folder, config, shown)
    fans = [identifier(c) for c in objects(section_of(config), "Controls")]
    warm = [s.identifier for s in shown if s.kind == "Temperature"]
    found: Speeds = {fan: [] for fan in fans}

    def look() -> None:
        for fan, percent in fake.values(fans).items():
            found[fan].append(percent)

    for degrees in range(20, 111, 3):
        for sensor in warm:
            fake.set_value(sensor, degrees)
        look()
    for sensor in warm:
        fake.set_value(sensor, 30)
    for sensor in warm:
        for degrees in range(40, 111, 7):
            fake.set_value(sensor, degrees)
            look()
        fake.set_value(sensor, 30)
    return found


def missing(config: Mapping[str, object], shown: Sequence[Sensor]) -> set[str]:
    """Curves and sensors that something names, but that are not there."""
    section = section_of(config)
    curves, customs = curves_of(config), sensors_of(config)
    named = {
        text(part, "Name")
        for curve in curves.values()
        for part in objects(curve, "SelectedFanCurves")
    }
    named |= {
        text(as_object(control.get("SelectedFanCurve")), "Name")
        for control in objects(section, "Controls")
        if control.get("SelectedFanCurve")
    }
    sources = {
        identifier(one)
        for entry in (*curves.values(), *customs.values())
        for one in (entry.get("SelectedTempSource"), *objects(entry, "SelectedSensors"))
        if one
    }
    there = {*customs, *(s.identifier for s in shown)}
    return (named - curves.keys()) | (sources - there)
