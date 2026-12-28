"""Turn the user's config into one in which files set the speed of the chosen fans."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .config import objects, section
from .guards import GUARD_BAND_C
from .model import Temperature

_PREFIX = "AcoustiCurve"


@dataclass(frozen=True)
class Takeover:
    config: dict[str, object]
    files: dict[str, Path]
    """Where FanControl reads the speed of each taken fan, in percent."""


def make_test_config(
    config: Mapping[str, object],
    fans: Sequence[str],
    guards: Sequence[Temperature],
    folder: Path,
) -> Takeover:
    """Each fan gets the highest of its own speed file and all the guards.

    Everything else stays as it was. The folder must be an absolute path.
    """
    inner = section(config, "FanControl")
    prefix = _free_prefix(inner)
    curves = [
        _graph(
            f"{prefix} guard {number}",
            guard.identifier,
            f"{guard.limit_c - GUARD_BAND_C:g},0",
            f"{guard.limit_c:g},100",
        )
        for number, guard in enumerate(guards, start=1)
    ]
    guard_names = [{"Name": curve["Name"]} for curve in curves]
    files: dict[str, Path] = {}
    sensors: list[dict[str, object]] = []
    chosen: dict[object, str] = {}
    for number, fan in enumerate(fans, start=1):
        speed = f"{prefix} speed {number}"
        files[fan] = folder / f"fan-{number}.sensor"
        sensors.append(
            {
                "NickName": speed,
                "Identifier": f"File/{speed}",
                "IsHidden": False,
                "FileFullName": str(files[fan]),
            }
        )
        curves.append(_graph(speed, f"File/{speed}", "0,0", "100,100"))
        chosen[fan] = f"{prefix} fan {number}"
        curves.append(
            {
                "Name": chosen[fan],
                "IsHidden": False,
                "CommandMode": 0,
                "SelectedFanCurves": [{"Name": speed}, *guard_names],
                "SelectedMixFunction": 0,
            }
        )
    controls = [
        _take(control, chosen[control["Identifier"]])
        if control.get("Identifier") in chosen
        else control
        for control in objects(inner.get("Controls"))
    ]
    changed = {
        **inner,
        "Controls": controls,
        "FanCurves": [*objects(inner.get("FanCurves")), *curves],
        "CustomSensors": [*objects(inner.get("CustomSensors")), *sensors],
    }
    return Takeover({**config, "FanControl": changed}, files)


def _free_prefix(inner: Mapping[str, object]) -> str:
    used = [
        str(entry.get(field))
        for key, field in (("FanCurves", "Name"), ("CustomSensors", "NickName"))
        for entry in objects(inner.get(key))
    ]
    prefix, number = _PREFIX, 1
    while any(name.startswith(f"{prefix} ") for name in used):
        number += 1
        prefix = f"{_PREFIX}-{number}"
    return prefix


def _graph(name: str, source: str, *points: str) -> dict[str, object]:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedTempSource": {"Identifier": source},
        "Points": list(points),
        "MaximumTemperature": 100,
        "MinimumTemperature": 0,
        "MaximumCommand": 100,
        "HysteresisConfig": {
            "ResponseTimeUp": 0,
            "ResponseTimeDown": 0,
            "HysteresisValueUp": 0,
            "HysteresisValueDown": 0,
            "IgnoreHysteresisAtLimits": True,
        },
    }


def _take(control: Mapping[str, object], curve: str) -> dict[str, object]:
    calibration = control.get("Calibration")
    points = calibration if isinstance(calibration, list) else []
    return {
        **control,
        "Enable": True,
        "ManualControl": False,
        "SelectedFanCurve": {"Name": curve},
        "SelectedOffset": 0,
        "SelectedStart": 0,
        "SelectedStop": 0,
        "MinimumPercent": 0,
        "MaximumPercent": 100,
        "SelectedCommandStepUp": 100,
        "SelectedCommandStepDown": 100,
        # The third value marks a speed that FanControl should skip.
        "Calibration": [
            [*p[:2], False] if isinstance(p, list) and len(p) == 3 else p
            for p in points
        ],
    }
