"""Which temperatures there are, and which keep fans from being too slow in a test."""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from .config import objects, section, text
from .model import FanControlError, Temperature
from .options import DRIVE, drives_read_every_s, is_drive, is_nvidia
from .rpc import Sensor

GUARD_BAND_C = 10.0
"""A guard starts this far below its limit."""
LONG_TEST_BAND_C = 4.0
"""In the cooling test, which measures slow fans under load. A guard that starts further
from the limit would speed them up in most of its steps."""

_CPU = re.compile(r"(amd|intel)cpu", re.IGNORECASE)
_WHOLE_CPU = re.compile(r"CPU Package|Core \(T")
_GPU = re.compile(r"gpu|nvapi|adlx", re.IGNORECASE)
_MEMORY = re.compile(r"memory|dimm", re.IGNORECASE)
_WHOLE_GPU = re.compile(r"GPU( Core| Temperature)?$", re.IGNORECASE)
_WHOLE_MODULE = re.compile("")
_WHOLE_DRIVE = re.compile(r"(Composite )?Temperature$", re.IGNORECASE)
"""Its numbered ones are of single chips, and hotter."""
_GPU_LIMIT_C = 85.0
_LIMITS_C = (
    # These parts of a graphics card run hotter than the chip as a whole.
    (re.compile(r"gpu.*(hot ?spot|junction|memory)", re.IGNORECASE), 100.0),
    (_GPU, _GPU_LIMIT_C),
    (_CPU, 90.0),
    (_MEMORY, 70.0),
)
_OTHER_LIMIT_C = 80.0
_HOTTEST_POSSIBLE_C = 120.0
_NOT_MEASURED = re.compile(
    r"\blimit\b|warning temperature|critical temperature|resolution|distance to",
    re.IGNORECASE,
)
"""FanControl lists a device's fixed values among its temperatures. A distance falls as
the device heats up."""
_DEVICE_LIMIT = re.compile(r"CPU Temperature Limit|Warning Temperature", re.IGNORECASE)
_BELOW_DEVICE_LIMIT_C = 5.0


def guard_percent(celsius: float, limit_c: float, band_c: float) -> float:
    """What a guard asks for at this temperature."""
    return min(max(100 * (1 - (limit_c - celsius) / band_c), 0.0), 100.0)


def is_believable(value: float | None) -> bool:
    """A header without a sensor often shows a number like 127 or -55, and a processor
    that FanControl may not read shows 0."""
    return value is not None and 0 < value < _HOTTEST_POSSIBLE_C


def is_memory(identifier: str) -> bool:
    """The PC's own, not that of a graphics card."""
    return bool(_MEMORY.search(identifier)) and not _GPU.search(identifier)


def limit_for(identifier: str, name: str = "") -> float:
    for pattern, limit in _LIMITS_C:
        if pattern.search(f"{identifier} {name}"):
            return limit
    return _OTHER_LIMIT_C


def list_temperatures(
    config: Mapping[str, object],
    sensors: Sequence[Sensor],
    gpu_sensor: str = "",
    card_limit_c: float | None = None,
) -> list[Temperature]:
    """The guarded ones first: the whole processor's, the graphics card's, those under
    the user's curves, and the memory's and drives' where they can be right. Then all
    others, only to be measured: nobody knows what a board's own sensors stand for.

    One that FanControl does not have is left out if only a curve that drives no fan
    names it: that is often hardware long gone.

    gpu_sensor: the one that people say shows their separate GPU.
    card_limit_c: how warm an NVIDIA card may get by its driver.
    """
    inner = section(config, "FanControl")
    curves = objects(inner.get("FanCurves"))
    driving = _driving(inner, curves)
    needed = set(_beneath(inner, [c for c in curves if text(c, "Name") in driving]))
    everything = {s.identifier for s in sensors}
    temperatures = [s for s in sensors if s.kind == "Temperature"]
    known = {s.identifier: s for s in temperatures if not _NOT_MEASURED.search(s.name)}
    device_limits = _device_limits(temperatures)
    custom = {
        text(entry, "Identifier") for entry in objects(inner.get("CustomSensors"))
    }
    hardware = [s for s in known.values() if s.identifier not in custom]
    believable = [s for s in hardware if is_believable(s.value)]
    modules = [s for s in believable if is_memory(s.identifier)]
    found = [
        *_whole_devices(hardware, _CPU, _WHOLE_CPU),
        *_whole_devices(hardware, _GPU, _WHOLE_GPU),
        *([gpu_sensor] if gpu_sensor in known else []),
        *_beneath(inner, curves),
        *_whole_devices(modules, _MEMORY, _WHOLE_MODULE),
        *_whole_devices(believable, DRIVE, _WHOLE_DRIVE),
    ]
    guarded = dict.fromkeys(
        i for i in found if i in known or (i in needed and i not in everything)
    )
    measured = [s.identifier for s in hardware if _is_possible(s.value)]
    nicknames = {
        text(entry, "Identifier"): text(entry, "NickName")
        for entry in objects(inner.get("TemperatureSensors"))
    }

    drives_s = drives_read_every_s(config)
    card_c = (
        _GPU_LIMIT_C if card_limit_c is None else card_limit_c - _BELOW_DEVICE_LIMIT_C
    )

    def usual_limit(identifier: str, name: str) -> float:
        limit = limit_for(identifier, name)
        is_card = is_nvidia(identifier) and limit == _GPU_LIMIT_C
        return card_c if is_card or identifier == gpu_sensor else limit

    def describe(identifier: str) -> Temperature:
        sensor = known.get(identifier)
        name = sensor.name if sensor else ""
        full_name = f"{sensor.origin} {name}".strip() if sensor else identifier
        is_said = sensor is not None and identifier == gpu_sensor
        return Temperature(
            identifier,
            nicknames.get(identifier) or full_name,
            min(
                usual_limit(identifier, name),
                device_limits.get(device_of(identifier), math.inf),
            ),
            identifier in guarded,
            drives_s if is_drive(identifier) else 1.0,
            sensor.origin if sensor else "",
            is_said,
        )

    return [describe(i) for i in dict.fromkeys([*guarded, *measured])]


def with_limits(
    temperatures: Sequence[Temperature], limits: Mapping[str, float]
) -> list[Temperature]:
    """The guards of a test, with the user's own limits where those are lower.

    A lower limit also adds a guard. One that is not lower adds none, as the cooling
    test can pass one for every temperature. But it heats the memory, so that gets one.
    """
    if limits.keys() - {t.identifier for t in temperatures}:
        raise FanControlError(
            "FanControl no longer shows one of the temperatures that you "
            "set a limit for."
        )
    lowered = [
        replace(t, limit_c=min(t.limit_c, limits.get(t.identifier, t.limit_c)))
        for t in temperatures
    ]
    return [
        replace(new, guarded=True)
        for old, new in zip(temperatures, lowered, strict=True)
        if old.guarded
        or new.limit_c < old.limit_c
        or (is_memory(old.identifier) and old.identifier in limits)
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
        identifier: sources(entry)
        for entry in objects(inner.get("CustomSensors"))
        if (identifier := text(entry, "Identifier")) is not None
    }
    waiting = [s for c in curves for s in sources(c)]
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


def sources(entry: Mapping[str, object]) -> list[str]:
    """What a curve or custom sensor reads or follows. The field's name differs."""
    named = [
        source
        for key, value in entry.items()
        for source in (objects(value) or [section(entry, key)])
    ]
    return [i for source in named if (i := text(source, "Identifier")) is not None]


def _whole_devices(
    sensors: Iterable[Sensor], kind: re.Pattern[str], whole: re.Pattern[str]
) -> list[str]:
    """One for each device of this kind: the one for all of it, else the hottest."""
    devices: dict[tuple[str, str], list[Sensor]] = {}
    for sensor in sensors:
        if kind.search(f"{sensor.identifier} {sensor.name}"):
            device = device_of(sensor.identifier), sensor.origin
            devices.setdefault(device, []).append(sensor)
    chosen: list[str] = []
    for own in devices.values():
        own = [s for s in own if _is_possible(s.value)] or own
        first = next((s for s in own if whole.match(s.name)), None)
        hottest = max(own, key=lambda s: -math.inf if s.value is None else s.value)
        chosen.append((first or hottest).identifier)
    return chosen


def _is_possible(value: float | None) -> bool:
    return value is None or is_believable(value)


def device_of(identifier: str) -> str:
    return identifier.rpartition("/temperature/")[0]


def _device_limits(temperatures: Iterable[Sensor]) -> dict[str, float]:
    return {
        device: sensor.value - _BELOW_DEVICE_LIMIT_C
        for sensor in temperatures
        if _DEVICE_LIMIT.fullmatch(sensor.name)
        and sensor.value  # 0 when the device does not say
        and (device := device_of(sensor.identifier))
    }
