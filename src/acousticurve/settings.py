"""What the app remembers between runs."""

import json
import math
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from .fancontrol.model import NotPump
from .ui.pages import Colours, Level
from .units import TemperatureUnit


@dataclass(frozen=True)
class UpdateState:
    """Whether the app may look for a newer version, and what it found."""

    allowed: bool | None = None
    """None until people were asked. Only with a yes does it go online by itself."""
    tried: str = ""
    """When it asked GitHub last, in ISO format and local time. Empty if never."""
    looked: str = ""
    """The same for the last time that GitHub answered."""
    version: str = ""
    """The newest one then, if it was newer than the app."""
    url: str = ""
    """Its page."""
    by: str = ""
    """The version of the app that looked then."""


@dataclass(frozen=True)
class Settings:
    temperature_unit: TemperatureUnit = "same"
    calibration_file: str | None = None
    """For a measurement microphone. Whether its input volume is at 100% is asked
    every time, because any program can change that."""
    colours: Colours = "windows"
    water_cooled: bool | None = None
    """Whether there is water cooling in the PC. None until people were asked."""
    water_fans: tuple[str, ...] = ()
    """The fans that were there then, by identifier. Another one asks again."""
    not_pumps: tuple[NotPump, ...] = ()
    """What a "no" was about although its name speaks of a pump. Anything else with such
    a name asks again, also after a "no" of 0.1.2, which was only about the CPU. After a
    "yes", what people have selected themselves."""
    has_gpu: bool | None = None
    """What people said of a separate one. None until they had to be asked."""
    gpu_sensor: str = ""
    """The temperature that people named for it, by identifier."""
    assistants: bool = False
    """AI assistants on this PC may connect. The MCP server reads this too, by name."""
    level: Level | Literal[""] = ""
    """How warm the PC may get. Empty until people have chosen."""
    part_limits: Mapping[str, int] = field(default_factory=dict)
    """The limits in Celsius that they changed besides, by part."""
    maximums: Mapping[str, float] = field(default_factory=dict)
    """How hot a CPU or GPU may get, as they entered it, by Temperature.entered_for."""
    recording: bool = False
    """Record all sensors while the app is open."""
    updates: UpdateState = field(default_factory=UpdateState)


def load_settings(path: Path) -> Settings:
    """A missing or damaged file, or value in it, gives the default."""
    try:
        text = path.read_text(encoding="utf-8")
        data: object = json.loads(text, parse_int=_integer)
    except OSError, ValueError:
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    values: dict[object, object] = dict(data)
    calibration = values.get("calibration_file")
    water = values.get("water_cooled")
    gpu = values.get("has_gpu")
    sensor = values.get("gpu_sensor")
    return Settings(
        _unit(values.get("temperature_unit")),
        calibration if isinstance(calibration, str) else None,
        _colours(values.get("colours")),
        water if isinstance(water, bool) else None,
        _identifiers(values.get("water_fans")),
        _not_pumps(values.get("not_pumps")),
        gpu if isinstance(gpu, bool) else None,
        sensor if isinstance(sensor, str) else "",
        values.get("assistants") is True,
        _level(values.get("level")),
        {
            part: int(limit)
            for part, limit in _numbers(values.get("part_limits")).items()
            if limit == int(limit)
        },
        _numbers(values.get("maximums")),
        values.get("recording") is True,
        _updates(values.get("updates")),
    )


def save_settings(settings: Settings, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    os.replace(partial, path)


def _integer(digits: str) -> int | float:
    """Python refuses to read or to convert one that is absurdly long."""
    return int(digits) if len(digits) < 20 else math.inf


def _identifiers(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    entries: list[object] = list(value)
    return tuple(entry for entry in entries if isinstance(entry, str))


def _not_pumps(value: object) -> tuple[NotPump, ...]:
    if not isinstance(value, list):
        return ()
    entries: list[object] = list(value)
    found: list[NotPump] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        one: dict[object, object] = dict(entry)
        identifier, name, turned = (
            one.get(k) for k in ("identifier", "name", "turned")
        )
        if (
            isinstance(identifier, str)
            and isinstance(name, str)
            and isinstance(turned, bool)
        ):
            found.append(NotPump(identifier, name, turned))
    return tuple(found)


def _colours(value: object) -> Colours:
    match value:
        case "light":
            return "light"
        case "dark":
            return "dark"
        case _:
            return "windows"


def _level(value: object) -> Level | Literal[""]:
    match value:
        case "low":
            return "low"
        case "medium":
            return "medium"
        case "high":
            return "high"
        case _:
            return ""


def _numbers(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    entries: dict[object, object] = dict(value)
    return {
        name: number
        for name, number in entries.items()
        if isinstance(name, str)
        and isinstance(number, int | float)
        and not isinstance(number, bool)
        and math.isfinite(number)
    }


def _updates(value: object) -> UpdateState:
    if not isinstance(value, dict):
        return UpdateState()
    values: dict[object, object] = dict(value)
    allowed = values.get("allowed")
    texts = {
        key: text if isinstance(text := values.get(key), str) else ""
        for key in ("tried", "looked", "version", "url", "by")
    }
    return UpdateState(allowed if isinstance(allowed, bool) else None, **texts)


def _unit(value: object) -> TemperatureUnit:
    match value:
        case "celsius":
            return "celsius"
        case "fahrenheit":
            return "fahrenheit"
        case _:
            return "same"
