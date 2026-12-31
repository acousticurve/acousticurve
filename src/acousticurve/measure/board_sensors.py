"""What a test shows of the motherboard's own sensors, and of the case as a whole."""

from collections.abc import Iterator, Sequence

import numpy as np

from ..fancontrol.board import is_board
from ..fancontrol.warmth import part_of
from .cooling_model import CoolingResult, CoolingStep

MATTERS_ON_BOARD_C = 2.0
"""What a fan does to such a sensor counts from here on. Most of them only show whole
degrees, and there are several, so one that changes by 1 °C tells nothing."""
_NEVER_CHANGES_C = 0.25
"""Less than any reading changes from a cool PC to one under load."""
_COLDEST_C, _HOTTEST_C = 5.0, 115.0
JUMPS_C = 10.0
"""From one second to the next. Metal and a circuit board take far longer for that."""
_LONG_ENOUGH = 60
"""Readings from the start of a load on."""


def wrong_sensors(result: CoolingResult) -> frozenset[str]:
    """Those of the board that cannot be right. Many boards list a sensor to which
    nothing is connected: it shows one number for ever, or any number."""
    return frozenset(s for s in result.names if is_board(s) and _is_wrong(s, result))


def _is_wrong(sensor: str, result: CoolingResult) -> bool:
    steps = [*result.steps, *result.checks]
    shown = [s.temperatures[sensor] for s in steps if sensor in s.temperatures]
    if steps and not shown:
        # It showed nothing, or the test itself left it out.
        return True
    if any(not _COLDEST_C < celsius < _HOTTEST_C for celsius in shown):
        return True
    rises = [
        values[np.isfinite(values)]
        for rise in result.load_rises
        if (values := rise.values.get(sensor)) is not None
    ]
    if any(len(v) > 1 and np.abs(np.diff(v)).max() > JUMPS_C for v in rises):
        return True
    if len(shown) < 2 and not any(len(v) >= _LONG_ENOUGH for v in rises):
        return False
    lowest = min([*shown, *(float(v.min()) for v in rises if len(v))])
    highest = max([*shown, *(float(v.max()) for v in rises if len(v))])
    return highest - lowest < _NEVER_CHANGES_C


def case_warmed_c(result: CoolingResult) -> float:
    """How much warmer everything was at the end than at the start, with the same loads
    and fan speeds. By the median of the parts, as one can change for its own reasons
    and a CPU has many sensors."""
    changes = [_changed(result, *pair) for pair in _repeated(result.steps)]
    return max(changes, key=abs, default=0.0)


def _changed(result: CoolingResult, first: CoolingStep, last: CoolingStep) -> float:
    wrong = wrong_sensors(result)
    changes: dict[str, list[float]] = {}
    for sensor, celsius in first.temperatures.items():
        part = part_of(result.temperature(sensor))
        if sensor in last.temperatures and sensor not in wrong and not part.is_hidden:
            change = last.temperatures[sensor] - celsius
            changes.setdefault(part.name, []).append(change)
    return float(np.median([np.median(one) for one in changes.values()] or [0.0]))


def _repeated(
    steps: Sequence[CoolingStep],
) -> Iterator[tuple[CoolingStep, CoolingStep]]:
    """The first and the last of those with the same loads and speeds. A test that was
    stopped goes on in the same PC, so its parts count together."""
    alike: dict[tuple[object, ...], list[CoolingStep]] = {}
    for step in steps:
        if step.fan is None and step.power_change != "disturbed":
            speeds = tuple((fan, round(p)) for fan, p in sorted(step.percents.items()))
            alike.setdefault((step.loads, speeds), []).append(step)
    for several in alike.values():
        if len(several) > 1:
            yield several[0], several[-1]
