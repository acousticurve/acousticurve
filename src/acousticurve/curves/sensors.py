"""Which readings the curves follow: like parts together, spiky ones averaged."""

import os.path
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from ..dsp.arrays import Floats
from ..measure.cooling_model import CoolingResult, TemperatureLog
from .averaging import (
    Averaging,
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


def group_alike(sensors: Sequence[str], result: CoolingResult) -> list[tuple[str, ...]]:
    """Those of one kind and limit that stayed close together in every step."""
    groups: list[list[str]] = []
    for sensor in sensors:
        for group in groups:
            if _alike(group[0], sensor, result):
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
) -> Followed:
    """taken: names of new sensors so far, in lower case. The new names are added."""
    key = group[0]
    everyday = _hottest(result.everyday, group)
    rises = [_hottest(rise, group) for rise in result.load_rises]
    averaging = choose_averaging(key, everyday, rises)
    new: list[Sensor] = []
    sources: list[str] = []
    for sensor in group:
        own = find_averaged_sensor(config, sensor, averaging)
        if averaging.seconds is None:
            sources.append(sensor)
        elif own is not None:
            sources.append(own.identifier)
        else:
            name = _new_name(f"{result.names[sensor]} (averaged)", taken)
            new.append(AveragedSensor(name, sensor, averaging.seconds))
            sources.append(new[-1].identifier)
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
    )


def _alike(one: str, other: str, result: CoolingResult) -> bool:
    if _kind(one) != _kind(other) or result.limits[one] != result.limits[other]:
        return False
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
