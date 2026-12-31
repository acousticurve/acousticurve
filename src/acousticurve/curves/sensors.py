"""Which readings the curves follow: like parts together, spiky ones averaged."""

import os.path
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from ..dsp.arrays import Floats
from ..fancontrol.options import device_of, is_graphics
from ..fancontrol.warmth import Part, part_of, separate_gpus
from ..measure.cooling_model import CoolingResult, Load, TemperatureLog
from ..measure.cooling_step import loads_that_ran
from .averaging import (
    Averaging,
    FullLoad,
    choose_averaging,
    find_averaged_sensor,
    heats_suddenly,
    moving_average,
)
from .plan import AveragedSensor, HottestSensor, Sensor, unique_name

_ALIKE_C = 3.0
_ALIKE_CHANGE_C = 1.5
_EVERYDAY_SHARE = 95
"""Percent of everyday use during which the fans stay quiet."""
_HEATED_C = 5.0
"""The heat of other parts warms a part by less than this."""
_MINUTE_S, _NEARLY_A_MINUTE_S = 60, 45
_HEATED_BY: Mapping[str, Collection[Load]] = {
    "CPU": ("cpu", "ram"),
    "GPU": ("gpu",),
    "RAM": ("ram",),
    "SSD": (),
    "Drive": (),
    "VRM": ("cpu", "ram"),
}


@dataclass(frozen=True)
class Followed:
    """What the curves of one temperature, or of several like ones, are based on."""

    name: str
    sensors: tuple[str, ...]
    source: str
    """The identifier that the curves use."""
    new: tuple[Sensor, ...]
    averaging: Averaging
    sudden: bool
    everyday_c: float | None
    """Seldom warmer than this in everyday use."""
    heated: bool
    """By a load of the test, all of them."""
    chip: bool
    """A CPU or GPU, which its own load can heat in seconds. All others are slow."""
    hard_disk: bool
    """Or a drive that may be one. Its limit is only a little above what it has without
    any work."""


def part_name(sensor: str, result: CoolingResult) -> Part:
    """What people call the part that this measures."""
    return part_of(result.temperature(sensor))


def was_heated(sensor: str, result: CoolingResult) -> bool:
    """Whether the test shows how warm it gets under a load of its own."""
    ran = {load for step in result.steps for load in loads_that_ran(step)}
    own = _HEATED_BY.get(part_name(sensor, result).name, ran)
    return not ran.isdisjoint(own) and _got_warm(sensor, result)


def warmed_by_others(sensor: str, result: CoolingResult) -> bool:
    """Whether the test shows how warm it gets from the heat of other parts, but not
    under a load of its own."""
    return not was_heated(sensor, result) and _got_warm(sensor, result)


def _got_warm(sensor: str, result: CoolingResult) -> bool:
    rises = [
        float(values[-1] - values[0])
        for log in result.load_rises
        if sensor in log.values
        and len(values := log.values[sensor][np.isfinite(log.values[sensor])])
    ]
    return max(rises, default=0.0) >= _HEATED_C


def gpu_was_seen(result: CoolingResult) -> bool:
    """Whether curves may be made from this. They have to know the heat of a separate
    GPU: it needs a limit, and its load must have warmed it in this test.

    Only a PC that is known to have none does without. Results from before the test
    asked for that do not tell, so they need a GPU as well.
    """
    if result.has_gpu is False:
        return True
    limited = [
        result.temperature(sensor, limit)
        for sensor, limit in result.limits.items()
        if sensor in result.names
    ]
    return any(was_heated(t.identifier, result) for t in separate_gpus(limited))


def group_alike(
    sensors: Sequence[str], result: CoolingResult, cooled: set[str]
) -> list[tuple[str, ...]]:
    """Those of one kind and limit that stayed close together in every step.

    cooled: those that a fan makes a difference to. The others only need a curve that
    starts close to the limit, so for them the kind and the limit are enough.
    """
    groups: list[list[str]] = []
    for sensor in sensors:
        for group in groups:
            both = (group[0], sensor)
            if _one_kind(*both, result) and (
                cooled.isdisjoint(both) or _close(*both, result)
            ):
                group.append(sensor)
                break
        else:
            groups.append([sensor])
    return [tuple(group) for group in groups]


def follow(
    group: tuple[str, ...],
    result: CoolingResult,
    config: Mapping[str, object],
    taken: set[str],
    full_load: FullLoad | None = None,
) -> Followed:
    """taken: names of new sensors so far, in lower case. The new names are added.
    full_load: of the warmest in the group, None if the test did not heat it."""
    key = group[0]
    everyday = _hottest(result.everyday, group)
    rises = [_hottest(rise, group) for rise in result.load_rises]
    if part_name(key, result).source is None:
        averaging = Averaging(None, "no chip")
    elif not _had_its_full_load(key, result):
        averaging = Averaging(None, "less load")
    else:
        limit = result.limits[key]
        averaging = choose_averaging(key, everyday, rises, limit, full_load)
    new: list[Sensor] = []
    sources: list[str] = []
    seconds: list[int] = []
    for sensor in group:
        own = find_averaged_sensor(config, sensor, averaging)
        if averaging.seconds is None:
            sources.append(sensor)
        elif own is not None:
            sources.append(own.identifier)
            seconds.append(round(own.seconds))
        else:
            name = _new_name(f"{result.names[sensor]} (averaged)", taken)
            new.append(AveragedSensor(name, sensor, averaging.seconds))
            sources.append(new[-1].identifier)
            seconds.append(averaging.seconds)
    if seconds:
        averaging = replace(averaging, seconds=max(seconds))
    name = result.names[key]
    if len(group) > 1:
        name = _new_name(_shared_name([result.names[s] for s in group]), taken)
        new.append(HottestSensor(name, tuple(sources)))
        sources = [new[-1].identifier]
    return Followed(
        name,
        group,
        sources[0],
        tuple(new),
        averaging,
        heats_suddenly(key, rises),
        _usual(everyday, key, averaging),
        all(was_heated(sensor, result) for sensor in group),
        part_name(key, result).source is not None,
        part_name(key, result).name == "Drive",
    )


def over_a_minute(
    one: Followed, result: CoolingResult, taken: set[str]
) -> tuple[str, tuple[Sensor, ...]]:
    """What to follow if a jump of some seconds must not count, and the sensors that it
    needs beside those of its own."""
    if not one.chip or (one.averaging.seconds or 0) >= _NEARLY_A_MINUTE_S:
        return one.source, ()
    names = [_new_name(f"{result.names[s]} (minute)", taken) for s in one.sensors]
    averages = [
        AveragedSensor(name, sensor, _MINUTE_S)
        for name, sensor in zip(names, one.sensors, strict=True)
    ]
    if len(averages) == 1:
        return averages[0].identifier, tuple(averages)
    sources = tuple(average.identifier for average in averages)
    hottest = HottestSensor(_new_name(f"{one.name}, minute", taken), sources)
    return hottest.identifier, (*averages, hottest)


def _had_its_full_load(sensor: str, result: CoolingResult) -> bool:
    """Whether the load that heats it ran, and was never lowered as something got too
    hot. Else it has less room below its limit than the test shows."""
    own = part_name(sensor, result).source
    if own == "gpu" and not separate_gpus([result.temperature(sensor)]):
        # The one in a CPU gets its heat from there.
        own = "cpu"
    ran = {load for step in result.steps for load in loads_that_ran(step)}
    return own in ran and result.load_shares.get(own, 1.0) >= 1


def _one_kind(one: str, other: str, result: CoolingResult) -> bool:
    if is_graphics(one) and device_of(one) != device_of(other):
        # The hottest of two cards would hide that FanControl no longer shows one.
        return False
    if result.gpu_sensor in (one, other):
        return False
    return _kind(one) == _kind(other) and result.limits[one] == result.limits[other]


def _close(one: str, other: str, result: CoolingResult) -> bool:
    apart = [
        step.temperatures[one] - step.temperatures[other]
        for step in result.steps
        if one in step.temperatures and other in step.temperatures
    ]
    if not apart:
        return False
    return (
        max(abs(difference) for difference in apart) <= _ALIKE_C
        and max(apart) - min(apart) <= _ALIKE_CHANGE_C
    )


def _kind(identifier: str) -> str:
    return re.sub(r"\d+", "#", identifier)


def _hottest(log: TemperatureLog, group: tuple[str, ...]) -> TemperatureLog:
    known = [log.values[sensor] for sensor in group if sensor in log.values]
    if not known:
        return TemperatureLog(log.interval_s, {})
    hottest: Floats = np.maximum.reduce(known)
    return TemperatureLog(log.interval_s, {group[0]: hottest})


def _usual(log: TemperatureLog, sensor: str, averaging: Averaging) -> float | None:
    if sensor not in log.values:
        return None
    values = log.values[sensor]
    values = values[np.isfinite(values)]
    if not len(values):
        return None
    window = max(1, round((averaging.seconds or 0) / log.interval_s))
    return float(np.percentile(moving_average(values, window), _EVERYDAY_SHARE))


def _shared_name(names: Sequence[str]) -> str:
    shared = os.path.commonprefix(names).rstrip(" #-_/([0123456789")
    return f"{shared or f'{names[0]} and others'} (hottest)"


def _new_name(wanted: str, taken: set[str]) -> str:
    name = unique_name(wanted, taken)
    taken.add(name.lower())
    return name
