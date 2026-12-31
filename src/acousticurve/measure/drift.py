"""How the PC and its room got warmer or cooler while the cooling test went on.

A fan that was tested late would otherwise look better than one that was tested early.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Self

import numpy as np

from ..dsp.arrays import Floats
from .cooling_model import MATTERS_C, CoolingStep, Load, TemperatureLog
from .cooling_time import BEFORE_LOAD_S
from .settling import WINDOW, left_to_rise

_FULL = 100.0
_SLOWEST = 10.0
"""Percent that a fan which stood still counts as: some air passes it all the same."""
_ALIKE = 0.5
"""Percent. Speeds that differ by less are the same."""
_EACH_STEP = 1.0
"""How much the same change in every step counts against it, compared with a difference
that nothing explains. These did best on simulated PCs: design, 9.21."""
_UNEVEN = 1.0
"""The same for what a single step changed more or less than that."""
_AFTER_A_STOP = 0.1
"""The same for a test that went on later: the room can be any other one then."""
_AT_THE_START = 1.0
"""The same for how much was still cold in the first step, other than its own readings
say."""
_LESS_SURE = 2.0
"""How much less that counts for each degree that they say, as such a guess is rough."""
_LIKELY = 0.7
"""Of what these say, which is rather too much than too little."""
_SAME_C = 0.05
_UNLIKE_THE_SUM = 0.2
"""The same for what fans do together beyond the sum of each."""
_ANY_FAN = 0.01
"""The same for what a fan does. Only settles what the test cannot tell."""


@dataclass(frozen=True)
class Drift:
    """Of each step, in degrees by temperature. Compared with a PC that is warm all
    through, in the room when it was warmest."""

    steps: Sequence[CoolingStep]
    cooler: Sequence[Mapping[str, float]]
    """How much cooler the room and the case were."""
    still_cold: Sequence[Mapping[str, float]]
    """How much each part had left to warm. Only the first step under a load has that:
    its time can be over before a drive or a voltage regulator is warm."""
    uneven: Mapping[tuple[tuple[Load, ...], str], float]
    """Under each load: the squares of what may be chance rather than a change of the
    room, summed up."""

    @classmethod
    def of(
        cls, steps: Sequence[CoolingStep], rises: Sequence[TemperatureLog] = ()
    ) -> Self:
        """rises: the readings of the first steps."""
        cooler: list[dict[str, float]] = [{} for _ in steps]
        still_cold: list[dict[str, float]] = [{} for _ in steps]
        uneven: dict[tuple[tuple[Load, ...], str], float] = {}
        for load in dict.fromkeys(step.loads for step in steps):
            places = [at for at, step in enumerate(steps) if step.loads == load]
            for sensors, counted in _measured(steps, places):
                starts = _starts(steps, places)
                rooms, cold, squares = _found(
                    [steps[at] for at in counted],
                    [at in starts for at in counted],
                    sensors,
                    _still_rising([steps[at] for at in starts], sensors, rises),
                )
                for at in places:
                    # One that does not count had about the room of the one before it.
                    before = sum(one <= at for one in counted)
                    room = rooms[max(before - 1, 0)]
                    cooler[at] |= dict(zip(sensors, room.tolist(), strict=True))
                for at in starts:
                    still_cold[at] |= dict(zip(sensors, cold.tolist(), strict=True))
                for sensor, square in zip(sensors, squares.tolist(), strict=True):
                    uneven[load, sensor] = square
        return cls(steps, cooler, still_cold, uneven)

    def corrected(self) -> list[CoolingStep]:
        """The steps as if the PC had been warm all through, in the warmest room."""
        return [
            _warmer(step, room, cold)
            for step, room, cold in zip(
                self.steps, self.cooler, self.still_cold, strict=True
            )
        ]

    def right_after(self, step: CoolingStep, other: CoolingStep) -> CoolingStep:
        """The same for another one that ran right after this step."""
        at = next((at for at, one in enumerate(self.steps) if one is step), None)
        return other if at is None else _warmer(other, self.cooler[at])

    def least(self, load: tuple[Load, ...], part: int, sensor: str) -> float:
        """How much cooler this surely was in any step of a part of the test."""
        return min(
            (
                room.get(sensor, 0.0)
                for step, room in zip(self.steps, self.cooler, strict=True)
                if (step.loads, step.part) == (load, part)
            ),
            default=0.0,
        )

    def since_then(self, sensor: str) -> float:
        """How much cooler the room is after the last step than it once was. 0 if that
        may be chance."""
        cooler = self.cooler[-1].get(sensor, 0.0) if self.cooler else 0.0
        return cooler if cooler >= MATTERS_C else 0.0

    def warmed_c(self) -> dict[str, float]:
        """How much warmer each part was at the end than at the start, under the same
        load with the same fan speeds. Below 0 is cooler."""
        found: dict[str, float] = {}
        for load in dict.fromkeys(step.loads for step in self.steps):
            places = [at for at, step in enumerate(self.steps) if step.loads == load]
            first, last = places[0], places[-1]
            for sensor, cooler in self.cooler[first].items():
                if sensor in self.cooler[last]:
                    change = cooler + self.still_cold[first].get(sensor, 0.0)
                    change -= self.cooler[last][sensor]
                    found[sensor] = max(change, found.get(sensor, 0.0), key=abs)
        return found


def _warmer(step: CoolingStep, *degrees: Mapping[str, float]) -> CoolingStep:
    temperatures = {
        sensor: celsius + sum(one.get(sensor, 0.0) for one in degrees)
        for sensor, celsius in step.temperatures.items()
    }
    return replace(step, temperatures=temperatures)


def _measured(
    steps: Sequence[CoolingStep], places: Sequence[int]
) -> list[tuple[list[str], list[int]]]:
    """The temperatures that the same steps have, with those steps."""
    counted = [
        at
        for at in places
        if steps[at].percents and steps[at].power_change != "disturbed"
    ]
    groups: dict[tuple[int, ...], list[str]] = {}
    for sensor in dict.fromkeys(s for at in counted for s in steps[at].temperatures):
        those = tuple(at for at in counted if sensor in steps[at].temperatures)
        groups.setdefault(those, []).append(sensor)
    return [(sensors, [*those]) for those, sensors in groups.items()]


def _starts(steps: Sequence[CoolingStep], places: Sequence[int]) -> list[int]:
    """The first step of each part of the test."""
    parts: dict[int, int] = {}
    for at in places:
        parts.setdefault(steps[at].part, at)
    return [*parts.values()]


def _still_rising(
    starts: Sequence[CoolingStep],
    sensors: Sequence[str],
    rises: Sequence[TemperatureLog],
) -> Floats:
    """How much warmer each part would probably have got after the first step."""
    found = np.zeros(len(sensors))
    for rise in rises:
        for step in starts:
            if not _ends_as(rise, step):
                continue
            for place, sensor in enumerate(sensors):
                seen = rise.values.get(sensor, np.empty(0))
                seen = seen[round(BEFORE_LOAD_S / rise.interval_s) :]
                third = len(seen) // 3
                if third:
                    ends = (len(seen) - 2 * third, len(seen) - third, len(seen))
                    width = min(third, round(WINDOW / rise.interval_s))
                    means = [float(seen[end - width : end].mean()) for end in ends]
                    left = _LIKELY * left_to_rise(*means)
                    found[place] = max(found[place], left)
    return found


def _ends_as(rise: TemperatureLog, step: CoolingStep) -> bool:
    """Whether these are the readings of this step."""
    last = round(WINDOW / rise.interval_s)
    return bool(rise.values) and all(
        sensor in step.temperatures
        and abs(float(seen[-last:].mean()) - step.temperatures[sensor]) < _SAME_C
        for sensor, seen in rise.values.items()
        if len(seen)
    )


def _found(
    steps: Sequence[CoolingStep],
    starts: Sequence[bool],
    sensors: Sequence[str],
    rising: Floats,
) -> tuple[Floats, Floats, Floats]:
    """How much cooler the room was in each step, by sensor, how much was still cold
    in those that start a load, and the squares of the uneven changes.

    Nothing without speeds that the test repeated. Two of them never prove a change, as
    a line through two points always fits. So all changes are as small as they can be,
    and as even, for what was measured.
    """
    fans = [f for f in steps[0].percents if all(f in s.percents for s in steps)]
    percents = np.array([[s.percents[fan] for fan in fans] for s in steps], float)
    same = [
        next(
            at for at, one in enumerate(percents) if np.all(np.abs(one - row) < _ALIKE)
        )
        for row in percents
    ]
    count = len(steps)
    if len(set(same)) == count and len({step.part for step in steps}) == 1:
        nothing = np.zeros(len(sensors))
        return np.zeros((count, len(sensors))), nothing, nothing
    slowness = _FULL / np.maximum(percents, _SLOWEST) - 1
    unlike = sorted({at for at in same if percents[at].min() < _FULL - _ALIKE})
    sets = np.array([[float(at == one) for one in unlike] for at in same])
    sets = sets.reshape(count, len(unlike))
    start = np.array(starts, float)[:, None]
    goes_on = np.array([one.part == other.part for one, other in pairwise(steps)])
    changes = (np.eye(count)[1:] - np.eye(count)[:-1]) * np.where(
        goes_on, _UNEVEN, _AFTER_A_STOP
    )[:, None]
    each_step = np.where(goes_on, -_UNEVEN, 0.0)[:, None]
    measured = np.array([[s.temperatures[one] for one in sensors] for s in steps])
    mean = measured.mean(axis=0)

    sure = _AT_THE_START / (1 + _LESS_SURE * rising)

    def solved(first: Floats) -> Floats:
        """first: which steps may have been cold, or no column."""
        weights = [_EACH_STEP] + [_ANY_FAN] * len(fans)
        weights += [_UNLIKE_THE_SUM] * len(unlike) + [0.0] * first.shape[1]
        others = np.diag(weights)
        known = [np.eye(count), np.zeros((count, 1)), slowness, sets, first]
        even = np.zeros((count - 1, len(others) - 1))
        table = np.vstack(
            [
                np.hstack(known),
                np.hstack([changes, each_step, even]),
                np.hstack([np.zeros((len(others), count)), others]),
            ]
        )
        # Least squares for all temperatures at once.
        squares = np.repeat((table.T @ table)[None], len(sensors), axis=0)
        wanted = (measured - mean).T @ table[:count]
        if first.shape[1]:
            squares[:, -1, -1] += sure**2
            wanted[:, -1] -= sure**2 * rising
        found: Floats = np.linalg.solve(squares, wanted[:, :, None])[:, :, 0].T
        return found

    found = solved(start)
    cold = np.maximum(-found[-1], 0.0)
    # No part is too warm because the PC has only just started.
    without = solved(start[:, :0])
    found = np.where(cold > 0, found[: count + 1], without[: count + 1])
    rooms = found[:count]
    uneven = np.hstack([changes, each_step])[goes_on] @ found
    return rooms.max(axis=0) - rooms, cold, (uneven**2).sum(axis=0)
