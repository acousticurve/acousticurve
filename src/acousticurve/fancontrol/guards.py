"""Which temperatures keep the fans from being too slow during a test."""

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
_NOT_A_CORE = re.compile(r"distance|average", re.IGNORECASE)


def limit_for(identifier: str) -> float:
    for pattern, limit in _LIMITS_C:
        if pattern.search(identifier):
            return limit
    return _OTHER_LIMIT_C


def watched_temperatures(
    config: Mapping[str, object], sensors: Sequence[Sensor]
) -> list[Temperature]:
    """The hardware sensors under the user's curves, and the processor's.

    A sensor FanControl no longer has is left out: an old curve may still name it.
    """
    known = {s.identifier: s for s in sensors if s.kind == "Temperature"}
    found = [*_cpu_sensors(known.values()), *_curve_sensors(config)]
    nicknames = {
        text(entry, "Identifier"): text(entry, "NickName")
        for entry in objects(section(config, "FanControl").get("TemperatureSensors"))
    }
    return [
        Temperature(
            i,
            nicknames.get(i) or f"{known[i].origin} {known[i].name}".strip(),
            limit_for(i),
        )
        for i in dict.fromkeys(found)
        if i in known
    ]


def _curve_sensors(config: Mapping[str, object]) -> list[str]:
    inner = section(config, "FanControl")
    custom = {
        identifier: _sources(entry)
        for entry in objects(inner.get("CustomSensors"))
        if (identifier := text(entry, "Identifier")) is not None
    }
    waiting = [s for c in objects(inner.get("FanCurves")) for s in _sources(c)]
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
    """One for each processor if it has one for the whole, else each of its cores."""
    processors: dict[str, list[Sensor]] = {}
    for sensor in sensors:
        if (match := _CPU.match(sensor.identifier)) is not None:
            processors.setdefault(match[0], []).append(sensor)
    chosen: list[str] = []
    for own in processors.values():
        whole = [s for s in own if _WHOLE_CPU.match(s.name)][:1]
        cores = [s for s in own if not _NOT_A_CORE.search(s.name)]
        chosen += [s.identifier for s in whole or cores]
    return chosen
