"""Which temperatures keep the fans from being too slow during a test."""

import math
import re
from collections.abc import Iterable, Mapping, Sequence

from .config import objects, section, text
from .model import Temperature
from .rpc import Sensor

GUARD_BAND_C = 10.0
"""A guard starts this far below its limit."""

_LIMITS_C = (
    (re.compile(r"gpu|nvapi|adlx", re.IGNORECASE), 85.0),
    (re.compile(r"(amd|intel)cpu", re.IGNORECASE), 90.0),
    (re.compile(r"memory|dimm", re.IGNORECASE), 70.0),
)
_OTHER_LIMIT_C = 80.0
_CPU = re.compile(r"/(?:amd|intel)cpu/\d+/")
_WHOLE_CPU = re.compile(r"CPU Package|Core \(T")
_NOT_MEASURED = re.compile(
    r"\blimit\b|warning temperature|critical temperature|resolution|distance to",
    re.IGNORECASE,
)
"""FanControl lists a device's fixed values among its temperatures. A distance falls as
the device heats up."""
_DEVICE_LIMIT = re.compile(r"CPU Temperature Limit|Warning Temperature", re.IGNORECASE)
_BELOW_DEVICE_LIMIT_C = 5.0


def limit_for(identifier: str) -> float:
    for pattern, limit in _LIMITS_C:
        if pattern.search(identifier):
            return limit
    return _OTHER_LIMIT_C


def watched_temperatures(
    config: Mapping[str, object], sensors: Sequence[Sensor]
) -> list[Temperature]:
    """The hardware sensors under the user's curves, and the processor's.

    One that FanControl does not have is left out if only a curve that drives no fan
    names it: that is often hardware long gone.
    """
    inner = section(config, "FanControl")
    curves = objects(inner.get("FanCurves"))
    driving = _driving(inner, curves)
    needed = set(_beneath(inner, [c for c in curves if text(c, "Name") in driving]))
    everything = {s.identifier for s in sensors}
    temperatures = [s for s in sensors if s.kind == "Temperature"]
    known = {s.identifier: s for s in temperatures if not _NOT_MEASURED.search(s.name)}
    device_limits = _device_limits(temperatures)
    found = [*_cpu_sensors(known.values()), *_beneath(inner, curves)]
    nicknames = {
        text(entry, "Identifier"): text(entry, "NickName")
        for entry in objects(inner.get("TemperatureSensors"))
    }
    return [
        Temperature(
            i,
            nicknames.get(i)
            or (f"{known[i].origin} {known[i].name}".strip() if i in known else i),
            min(limit_for(i), device_limits.get(_device(i), math.inf)),
        )
        for i in dict.fromkeys(found)
        if i in known or (i in needed and i not in everything)
    ]


def _driving(
    inner: Mapping[str, object], curves: Iterable[Mapping[str, object]]
) -> set[str]:
    """The names of the curves that set a fan now, also through another curve."""
    parts = {
        text(curve, "Name"): [
            text(part, "Name") for part in objects(curve.get("SelectedFanCurves"))
        ]
        for curve in curves
    }
    waiting = [
        text(section(control, "SelectedFanCurve"), "Name")
        for control in objects(inner.get("Controls"))
        if control.get("Enable") is True and control.get("ManualControl") is not True
    ]
    driving: set[str] = set()
    while waiting:
        name = waiting.pop()
        if name is not None and name not in driving:
            driving.add(name)
            waiting += parts.get(name, [])
    return driving


def _beneath(
    inner: Mapping[str, object], curves: Iterable[Mapping[str, object]]
) -> list[str]:
    """The hardware sensors these curves read."""
    custom = {
        identifier: _sources(entry)
        for entry in objects(inner.get("CustomSensors"))
        if (identifier := text(entry, "Identifier")) is not None
    }
    waiting = [s for c in curves for s in _sources(c)]
    seen: set[str] = set()
    hardware: list[str] = []
    while waiting:
        identifier = waiting.pop(0)
        if identifier in seen:
            continue
        seen.add(identifier)
        # A custom sensor with nothing beneath it, such as a file, is watched itself.
        beneath = custom.get(identifier)
        if beneath:
            waiting += beneath
        else:
            hardware.append(identifier)
    return hardware


def _sources(entry: Mapping[str, object]) -> list[str]:
    """What a curve or custom sensor reads; the field's name differs between kinds."""
    named = [
        source
        for key, value in entry.items()
        for source in (objects(value) or [section(entry, key)])
    ]
    return [i for source in named if (i := text(source, "Identifier")) is not None]


def _cpu_sensors(sensors: Iterable[Sensor]) -> list[str]:
    """One for each processor: the one for all of it, else the hottest."""
    processors: dict[str, list[Sensor]] = {}
    for sensor in sensors:
        if (match := _CPU.match(sensor.identifier)) is not None:
            processors.setdefault(match[0], []).append(sensor)
    chosen: list[str] = []
    for own in processors.values():
        whole = [s for s in own if _WHOLE_CPU.match(s.name)]
        hottest = max(own, key=lambda s: -math.inf if s.value is None else s.value)
        chosen.append((whole or [hottest])[0].identifier)
    return chosen


def _device(identifier: str) -> str:
    return identifier.rpartition("/temperature/")[0]


def _device_limits(temperatures: Iterable[Sensor]) -> dict[str, float]:
    return {
        device: sensor.value - _BELOW_DEVICE_LIMIT_C
        for sensor in temperatures
        if _DEVICE_LIMIT.fullmatch(sensor.name)
        and sensor.value  # 0 when the device does not say
        and (device := _device(sensor.identifier))
    }
