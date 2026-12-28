"""Turn the user's config into one in which files set the speed of the chosen fans."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .config import objects, section, text
from .guards import GUARD_BAND_C, sources
from .model import Temperature

_PREFIX = "AcoustiCurve"


@dataclass(frozen=True)
class Takeover:
    config: dict[str, object]
    files: dict[str, Path]
    """Where FanControl reads the speed of each taken fan, in percent."""
    floors: dict[str, Path]
    """Where it reads the slowest speed of each held fan."""


def make_test_config(
    config: Mapping[str, object],
    fans: Sequence[str],
    guards: Sequence[Temperature],
    folder: Path,
    held: Iterable[str] = (),
) -> Takeover:
    """Each fan gets the highest of its own speed file and all the guards.

    held: other fans, which get the higher of the user's own curve and a floor.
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
    floors: dict[str, Path] = {}
    sensors: list[dict[str, object]] = []
    chosen: dict[str, str] = {}
    for number, fan in enumerate(fans, start=1):
        speed = f"{prefix} speed {number}"
        files[fan] = folder / f"fan-{number}.sensor"
        sensors.append(_file_sensor(speed, files[fan]))
        curves.append(_graph(speed, f"File/{speed}", "0,0", "100,100"))
        chosen[fan] = f"{prefix} fan {number}"
        curves.append(_highest(chosen[fan], [{"Name": speed}, *guard_names]))
    controls: list[dict[str, object]] = []
    for control in objects(inner.get("Controls")):
        fan = text(control, "Identifier") or ""
        if fan in chosen:
            control = _take(control, chosen[fan])
        elif fan in held:
            number = len(floors) + 1
            floor = f"{prefix} floor {number}"
            floors[fan] = folder / f"floor-{number}.sensor"
            sensors.append(_file_sensor(floor, floors[fan]))
            curves.append(_graph(floor, f"File/{floor}", "0,0", "100,100"))
            own = {"Name": text(section(control, "SelectedFanCurve"), "Name")}
            mix = f"{prefix} held fan {number}"
            curves.append(_highest(mix, [own, {"Name": floor}]))
            control = {**control, "SelectedFanCurve": {"Name": mix}}
        controls.append(control)
    changed = {
        **inner,
        "Controls": controls,
        "FanCurves": [*objects(inner.get("FanCurves")), *curves],
        "CustomSensors": [*objects(inner.get("CustomSensors")), *sensors],
    }
    return Takeover({**config, "FanControl": changed}, files, floors)


def offsets_of_holdable(
    config: Mapping[str, object], fans: Iterable[str], taken: Iterable[str]
) -> dict[str, float]:
    """Those of the fans that can get a floor, with the offset that FanControl adds.

    Not one without a curve or set by hand. Nor one whose curve gives rpm, or follows a
    taken fan: its floor would rise to full speed with that fan, and stay there.
    """
    inner = section(config, "FanControl")
    curves = {text(c, "Name"): c for c in objects(inner.get("FanCurves"))}
    found: dict[str, float] = {}
    for control in objects(inner.get("Controls")):
        fan = text(control, "Identifier")
        own = text(section(control, "SelectedFanCurve"), "Name")
        if fan is None or fan not in fans or own not in curves:
            continue
        if control.get("Enable") is not True or control.get("ManualControl") is True:
            continue
        parts = _with_parts(own, curves)
        if any(c.get("CommandMode") not in (None, 0) for c in parts):
            continue
        if any(source in taken for c in parts for source in sources(c)):
            continue
        offset = control.get("SelectedOffset")
        found[fan] = float(offset) if isinstance(offset, int | float) else 0.0
    return found


def _with_parts(
    name: str | None, curves: Mapping[str | None, dict[str, object]]
) -> list[dict[str, object]]:
    """This curve and those that it mixes."""
    waiting, seen = [name], set[str | None]()
    while waiting:
        name = waiting.pop()
        if name in curves and name not in seen:
            seen.add(name)
            mixed = objects(curves[name].get("SelectedFanCurves"))
            waiting += [text(part, "Name") for part in mixed]
    return [curves[name] for name in seen]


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


def _file_sensor(name: str, file: Path) -> dict[str, object]:
    return {
        "NickName": name,
        "Identifier": f"File/{name}",
        "IsHidden": False,
        "FileFullName": str(file),
    }


def _highest(name: str, parts: Sequence[Mapping[str, object]]) -> dict[str, object]:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedFanCurves": [*parts],
        "SelectedMixFunction": 0,
    }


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
