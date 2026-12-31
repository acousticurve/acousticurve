"""Which temperatures there are, and which keep fans from being too slow in a test."""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from types import MappingProxyType

from ..limits import FASTER_FROM_C, FULL_SPEED_C
from .board import board_kind, is_board
from .card_limit import Card
from .config import objects, section, text
from .maximum import by_cards, entered_for, find_maximums, name_of
from .model import FanControlError, Temperature
from .options import (
    DRIVE,
    device_of,
    drives_read_every_s,
    is_drive,
    is_nvidia,
    is_ssd,
)
from .rpc import Sensor

GUARD_BAND_C = 10.0
"""A guard starts this far below where it has every fan at 100%."""
LONG_TEST_BAND_C = FULL_SPEED_C - FASTER_FROM_C
"""In the cooling test, which measures slow fans under load. There it only starts above
the limit, as a part may stay at that."""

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
HARD_DISK_MAXIMUM_C = 60.0
"""By the data sheets of Seagate, Western Digital and Toshiba for those of a PC."""
BOARD_MAXIMUM_C = 105.0
"""Of voltage regulators, by the capacitors beside them, and of Intel's chipsets. The
design has the data sheets. AMD tells nothing about its chipsets."""
_HOTTEST_POSSIBLE_C = 120.0
_NOT_MEASURED = re.compile(
    r"\blimit\b|warning temperature|critical temperature|resolution|distance to",
    re.IGNORECASE,
)
"""FanControl lists a device's fixed values among its temperatures. A distance falls as
the device heats up."""
_DEVICE_LIMIT = re.compile(r"CPU Temperature Limit|Warning Temperature", re.IGNORECASE)
_BELOW_DEVICE_LIMIT_C = 5.0
_NEAREST_C = 2.0
"""Every fan is at 100% at least this far below the maximum."""
_HIGHEST_C = 100.0 - FULL_SPEED_C
"""No limit is higher, as the curves of FanControl end at 100 degrees."""
LIMIT_BELOW_C = 5.0
"""The highest limit is this far below a known maximum, or else below the limit of the
overheat protection in the sound test."""
_NOTHING: Mapping[str, float] = MappingProxyType({})


def highest_limit(temperature: Temperature) -> float:
    """The highest one that people can set for the cooling test and the curves."""
    known = temperature.maximum_c
    if known is None and is_board(temperature.identifier):
        # It had no limit before, so any is safer.
        return _HIGHEST_C
    top = temperature.limit_c if known is None else max(temperature.limit_c, known)
    return min(float(math.floor(top - LIMIT_BELOW_C)), _HIGHEST_C)


def full_speed_at(temperature: Temperature, limit_c: float) -> float:
    """Where the overheat protection of a cooling test has every fan at 100%, for a part
    with this limit: a little above it, as the part may stay at the limit itself.

    Never close to the maximum, and never higher than in the sound test if nobody knows
    that one."""
    maximum = temperature.maximum_c
    if maximum is None and is_board(temperature.identifier):
        return limit_c + FULL_SPEED_C
    most = temperature.limit_c if maximum is None else maximum - _NEAREST_C
    return min(most, limit_c + FULL_SPEED_C)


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


def _board_maximum(sensor: Sensor, *, by_intel: bool) -> float | None:
    """None if nobody says how hot this part may get. Or if it shows nothing, or more
    than that before any test: then nothing is connected there."""
    kind = board_kind(sensor.name)
    known = kind == "VRM" or (kind == "chipset" and by_intel)
    if not known or sensor.value is None or sensor.value >= BOARD_MAXIMUM_C:
        return None
    return BOARD_MAXIMUM_C


def limit_for(identifier: str, name: str = "", device: str = "") -> float:
    """name: of the temperature. device: of the hardware that it is in."""
    if is_drive(identifier) and not is_ssd(identifier, device):
        return HARD_DISK_MAXIMUM_C - _BELOW_DEVICE_LIMIT_C
    for pattern, limit in _LIMITS_C:
        if pattern.search(f"{identifier} {name}"):
            return limit
    return _OTHER_LIMIT_C


def list_temperatures(
    config: Mapping[str, object],
    sensors: Sequence[Sensor],
    gpu_sensor: str = "",
    cards: Sequence[Card] = (),
    said: Mapping[str, float] = _NOTHING,
    *,
    only_nvidia: bool = False,
) -> list[Temperature]:
    """The guarded ones first: the whole processor's, the graphics card's, those under
    the user's curves, and the memory's and drives' where they can be right. Then all
    others, only to be measured, such as those of the board.

    One that FanControl does not have is left out if only a curve that drives no fan
    names it: that is often hardware long gone.

    gpu_sensor: the one that people say shows their separate GPU.
    cards: how warm each NVIDIA card may get by its driver.
    said: the maximums that people have entered, as in Told.
    only_nvidia: Windows has one separate GPU, and that is an NVIDIA card.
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
    find = partial(
        find_maximums, temperatures, gpu_sensor, cards, only_nvidia=only_nvidia
    )
    maximums, without = find(said), find()
    of_cards = by_cards(temperatures, gpu_sensor, cards, only_nvidia=only_nvidia)
    by_intel = any(s.identifier.startswith("/intelcpu/") for s in temperatures)

    def usual_limit(identifier: str, name: str, device: str) -> float:
        limit = limit_for(identifier, name, device)
        is_card = is_nvidia(identifier) and limit == _GPU_LIMIT_C
        if not is_card and identifier != gpu_sensor:
            return limit
        card = of_cards.get(identifier)
        if card is None:
            return _GPU_LIMIT_C
        if card.limit_c is not None:
            limit = card.limit_c - _BELOW_DEVICE_LIMIT_C
        else:
            limit = _GPU_LIMIT_C
        return min(limit, card.cap_c - _BELOW_DEVICE_LIMIT_C)

    def describe(identifier: str) -> Temperature:
        sensor = known.get(identifier)
        name = sensor.name if sensor else ""
        full_name = f"{sensor.origin} {name}".strip() if sensor else identifier
        is_said = sensor is not None and identifier == gpu_sensor
        device = name_of(sensor) if sensor else ""
        by_device = device_limits.get(device_of(identifier), math.inf)
        maximum = maximums.get(identifier)
        kept_for = entered_for(sensor, temperatures, cards) if sensor else ""
        counts = maximum != without.get(identifier)
        if is_drive(identifier) and not is_ssd(identifier, device):
            maximum = min(HARD_DISK_MAXIMUM_C, by_device + _BELOW_DEVICE_LIMIT_C)
        own_name = ""
        if sensor is not None and is_board(identifier):
            own_name, maximum = name, _board_maximum(sensor, by_intel=by_intel)
        return Temperature(
            identifier,
            nicknames.get(identifier) or full_name,
            min(
                usual_limit(identifier, name, device),
                by_device,
                math.inf if maximum is None else maximum - _BELOW_DEVICE_LIMIT_C,
            ),
            identifier in guarded,
            drives_s if is_drive(identifier) else 1.0,
            device,
            is_said,
            maximum,
            said.get(kept_for) if counts else None,
            kept_for,
            own_name,
        )

    return [describe(i) for i in dict.fromkeys([*guarded, *measured])]


def with_limits(
    temperatures: Sequence[Temperature], limits: Mapping[str, float]
) -> list[Temperature]:
    """The guards of a test, which have every fan at 100% a little above the user's own
    limits. One that is higher than the guard's counts as far as the maximum of the part
    allows it.

    A lower limit also adds a guard. One that is not lower adds none, as the cooling
    test can pass one for every temperature. But it heats the memory, so that gets one.

    A sensor of the board gets none, unless the user's own curves follow it. It can be
    one that shows anything, and FanControl would act on that. The cooling test looks at
    its limit itself.
    """
    if limits.keys() - {t.identifier for t in temperatures}:
        raise FanControlError(
            "FanControl no longer shows one of the temperatures that you "
            "set a limit for."
        )
    lowered = [
        t
        if (limit := limits.get(t.identifier)) is None
        else replace(t, limit_c=full_speed_at(t, limit))
        for t in temperatures
    ]
    return [
        replace(new, guarded=True)
        for old, new in zip(temperatures, lowered, strict=True)
        if old.guarded
        or (new.limit_c < old.limit_c and not is_board(old.identifier))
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


def _device_limits(temperatures: Iterable[Sensor]) -> dict[str, float]:
    return {
        device: sensor.value - _BELOW_DEVICE_LIMIT_C
        for sensor in temperatures
        if _DEVICE_LIMIT.fullmatch(sensor.name)
        and sensor.value  # 0 when the device does not say
        and (device := device_of(sensor.identifier))
    }
