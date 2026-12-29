"""What the app remembers between runs."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from .ui.pages import Colours
from .units import TemperatureUnit


@dataclass(frozen=True)
class Settings:
    temperature_unit: TemperatureUnit = "same"
    calibration_file: str | None = None
    """For a measurement microphone. Whether its input volume is at 100% is asked
    every time, because any program can change that."""
    colours: Colours = "windows"
    water_cooled: bool | None = None
    """What people said of their CPU's cooler. None until they were asked."""
    water_fans: tuple[str, ...] = ()
    """The fans that were there then, by identifier. Another one asks again."""
    has_gpu: bool | None = None
    """What people said of a separate one. None until they had to be asked."""
    gpu_sensor: str = ""
    """The temperature that people named for it, by identifier."""
    assistants: bool = False
    """AI assistants on this PC may connect. The MCP server reads this too, by name."""


def load_settings(path: Path) -> Settings:
    """A missing or damaged file, or value in it, gives the default."""
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    values: dict[object, object] = dict(data)
    calibration = values.get("calibration_file")
    water, fans = values.get("water_cooled"), values.get("water_fans")
    gpu = values.get("has_gpu")
    sensor = values.get("gpu_sensor")
    return Settings(
        _unit(values.get("temperature_unit")),
        calibration if isinstance(calibration, str) else None,
        _colours(values.get("colours")),
        water if isinstance(water, bool) else None,
        tuple(f for f in fans if isinstance(f, str)) if isinstance(fans, list) else (),
        gpu if isinstance(gpu, bool) else None,
        sensor if isinstance(sensor, str) else "",
        values.get("assistants") is True,
    )


def save_settings(settings: Settings, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    os.replace(partial, path)


def _colours(value: object) -> Colours:
    match value:
        case "light":
            return "light"
        case "dark":
            return "dark"
        case _:
            return "windows"


def _unit(value: object) -> TemperatureUnit:
    match value:
        case "celsius":
            return "celsius"
        case "fahrenheit":
            return "fahrenheit"
        case _:
            return "same"
