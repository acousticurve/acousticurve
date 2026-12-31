"""How warm each part gets at any speeds of the fans, from the cooling test's steps."""

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import lsq_linear

from ..dsp.arrays import Floats
from ..measure.cooling_model import (
    MATTERS_C,
    CoolingStep,
    LeftOutStep,
    Load,
    TemperatureLog,
)
from ..measure.cooling_together import compared_with, is_shared, still_known
from ..measure.drift import Drift
from .speeds import FULL

_UNSETTLED_WEIGHT = 0.25
_SLOW_ENOUGH = 60.0
"""Percent. Faster steps alone do not tell what a fan does at a quiet speed."""
FEW_CORES: tuple[Load, ...] = ()
"""In place of a set of loads of the test: the CPU load on only a few cores."""
_USUAL_REPEATS = 4
"""What is known about chance without this test, as if so many steps had been repeated:
two of them then differ by MATTERS_C."""
_EXPLAINED = 2
"""So many repeated steps say nothing about chance: the drift of the test was found from
them, and what was still cold at its start."""
_STOPPED = 10.0
"""Percent that a fan which stood still counts as: some air passes it all the same."""


@dataclass(frozen=True)
class Effect:
    fan: str
    sensor: str
    degrees: float
    """How much warmer with this fan at its quiet speed than at full speed, under the
    load where that is most."""
    settled: bool
    """False: the temperature was still changing in the steps this rests on."""
    too_warm: bool = False
    """The quiet speed is slower than any that kept this cool enough in the test."""
    times_noticeable: float = math.inf
    """The difference at the speeds of the test. From 1 on it is more than chance."""

    @property
    def matters(self) -> bool:
        return self.too_warm or self.times_noticeable >= 1


@dataclass(frozen=True, eq=False)
class _Response:
    """What one fan adds to a temperature at each measured speed."""

    percents: Floats
    degrees: Floats

    def at(self, percent: float) -> float:
        # Straight lines between the measured speeds lie above the true curve, as a fan
        # gains most when slow. Below the slowest a line would be too cool instead.
        slow = self.percents[:2].tolist()
        if len(slow) == 2 and 0 < percent < slow[0]:
            warmer = float(self.degrees[0] - self.degrees[1])
            per_inverse = warmer / (1 / slow[0] - 1 / slow[1])
            extra = per_inverse * (1 / percent - 1 / slow[0])
            return float(self.degrees[0]) + max(0.0, extra)
        return float(np.interp(percent, self.percents, self.degrees))


@dataclass(frozen=True)
class _PerSpeed:
    """The same for fans that were slowed together: in proportion to 1/speed."""

    degrees: float

    def at(self, percent: float) -> float:
        return self.degrees * _slowness(percent)


@dataclass(frozen=True, eq=False)
class _Part:
    """Only a share of what a fan does under another load."""

    whole: _Response | _PerSpeed | _Part
    share: float

    def at(self, percent: float) -> float:
        return self.share * (self.whole.at(percent) - self.whole.at(FULL))


@dataclass(frozen=True, eq=False)
class _Fit:
    base: float
    responses: Mapping[str, _Response | _PerSpeed | _Part]


class CoolingModel:
    """Adds up what each fan does. Exact where a combination was tested.

    All of it is for the warmest that the room and the case were during the test.
    """

    def __init__(
        self,
        steps: Sequence[CoolingStep],
        left_out: Sequence[LeftOutStep] = (),
        rises: Sequence[TemperatureLog] = (),
    ) -> None:
        """rises: the readings of the steps in which a load began."""
        self.drift = Drift.of(steps, rises)
        self._steps = [
            step
            for step in self.drift.corrected()
            if step.percents and step.power_change != "disturbed"
        ]
        self._too_warm = [left for left in left_out if left.why == "too-warm"]
        everywhere = [set(step.percents) for step in self._steps]
        known = set.intersection(*everywhere) if everywhere else set[str]()
        self.fans = tuple(f for f in _in_order(self._steps) if f in known)
        self.loads = tuple(dict.fromkeys(step.loads for step in self._steps))
        self._together = {step.loads for step in self._steps if is_shared(step)}
        """The loads under which all fans were slowed at once."""
        self.sensors = tuple(
            dict.fromkeys(s for step in self._steps for s in step.temperatures)
        )
        self._fits = {
            (load, sensor): self._fit_together(chosen, sensor)
            if load in self._together
            else self._fit(chosen, sensor)
            for load in self.loads
            for sensor in self.sensors
            if (chosen := self._with(load, sensor))
        }
        self._checked: Mapping[str, float] = {}
        self._missing: Mapping[str, float] = {}
        """Degrees for each percent that a fan is below full speed."""

    def corrected(self, checks: Sequence[CoolingStep]) -> CoolingModel:
        """For speeds between those of the last check and full speed.

        Fans that share an airflow do more together than the sum says. The difference
        is spread over them by how much each was slowed. Never search slower speeds with
        this: it makes them look good.
        """
        if not checks or not checks[-1].percents.keys() >= {*self.fans}:
            return self
        speeds = checks[-1].percents
        missing = self._missing_at(speeds, checks)
        if not missing:
            return self
        model = copy.copy(self)
        model._checked = speeds
        model._missing = missing
        return model

    def no_cooler_than(self, checks: Sequence[CoolingStep]) -> CoolingModel:
        """To search slower speeds than those of the checks. Where any of them was
        warmer than the sum says, also of those that were not enough. The same counts
        for the steps of the test with all fans slower."""
        model = copy.copy(self)
        model._missing = self._beyond_the_sum()
        for step in checks:
            if step.percents.keys() >= {*self.fans}:
                for sensor, degrees in self._missing_at(step.percents, checks).items():
                    most = max(degrees, model._missing.get(sensor, 0.0))
                    model._missing = {**model._missing, sensor: most}
        return model

    def _beyond_the_sum(self) -> dict[str, float]:
        """Degrees for each percent below full speed, by how much warmer all fans
        together made it in the test than what each does by itself."""
        found: dict[str, float] = {}
        for step in filter(is_shared, self._steps):
            slowed = sum(FULL - step.percents[fan] for fan in self.fans)
            for sensor in step.temperatures:
                if slowed <= 0 or step.loads not in self._together:
                    continue
                fit = self._fits[step.loads, sensor]
                each = [r.at(step.percents[fan]) for fan, r in fit.responses.items()]
                warm = self.under_load(step.loads, sensor, step.percents)
                more = (warm - fit.base - sum(each)) / slowed
                found[sensor] = max(more, found.get(sensor, 0.0))
        return found

    def _missing_at(
        self, speeds: Mapping[str, float], checks: Sequence[CoolingStep]
    ) -> dict[str, float]:
        """Degrees for each percent below full speed, by the checks at these speeds.
        They ran right after the test, in the room of its last step."""
        there = [step for step in checks if step.percents == speeds]
        slowed = sum(FULL - speeds[fan] for fan in self.fans)
        if slowed <= 0:
            return {}
        return {
            sensor: (
                measured
                + self.drift.since_then(sensor)
                - self.temperature(sensor, speeds)
            )
            / slowed
            for sensor in self.sensors
            if (measured := max(_values(there, sensor), default=None)) is not None
        }

    def with_few_cores(
        self,
        loads: tuple[Load, ...],
        hotter_c: Mapping[str, float],
        share: float,
    ) -> CoolingModel:
        """Also with the CPU load on a few cores, for a search of speeds.

        loads: those with which that is compared. hotter_c: by how much each of these
        gets hotter then, with all fans at 100%. share: of what fans do."""
        model = copy.copy(self)
        model._fits = dict(self._fits)
        model.loads = (*self.loads, FEW_CORES)
        for sensor, hotter in hotter_c.items():
            whole = self._fits[loads, sensor]
            fastest = whole.base + sum(r.at(FULL) for r in whole.responses.values())
            parts = {fan: _Part(r, share) for fan, r in whole.responses.items()}
            model._fits[FEW_CORES, sensor] = _Fit(fastest + hotter, parts)
        return model

    def slowest(self, fan: str) -> float:
        """The slowest speed about which the cooling test tells enough."""
        return min(self._tells_from(step, fan) for step in self._steps)

    def slowest_measured(self, fan: str) -> float:
        """The slowest speed at which it really ran."""
        return min(step.percents[fan] for step in self._steps)

    def _tells_from(self, step: CoolingStep, fan: str) -> float:
        percent = step.percents[fan]
        before = compared_with(self._steps, step) if step.fan == fan else None
        if before is None or not is_shared(before):
            return percent
        if percent < (before.percents[fan] + FULL) / 2:
            return percent
        # It ran at 100% in place of a speed that hardly differs from the others'.
        return still_known(before.asked)

    def knows(self, fan: str, loads: tuple[Load, ...]) -> bool:
        """Whether enough of its speeds were measured under these loads."""
        if loads in self._together and not any(
            step.fan == fan and step.loads == loads for step in self._steps
        ):
            return False
        speeds = {round(percent) for percent in self._speeds(fan, loads)}
        return len(speeds) > 1 and min(speeds) <= _SLOW_ENOUGH

    def got_too_warm(self, fan: str, loads: tuple[Load, ...]) -> bool:
        return any(s.fan == fan and s.loads == loads for s in self._too_warm)

    def slowest_safe(self, fan: str, sensor: str | None = None) -> float:
        """The slowest speed above those that got this, or anything, too warm while the
        others ran at 100%."""
        return max(
            (
                min(p for p in self._speeds(fan, left.loads) if p > left.percent)
                for left in self._too_warm
                if left.fan == fan and sensor in (None, left.sensor) and _alone(left)
            ),
            default=0.0,
        )

    def shown(self, sensor: str, percents: Mapping[str, float]) -> float | None:
        """What it showed at these speeds on average, whatever the room was then. None
        if they were not tested."""
        tested = [
            step
            for step in self.drift.steps
            if step.power_change != "disturbed"
            and sensor in step.temperatures
            and step.percents.keys() >= {*self.fans}
            and self._same(step, percents)
        ]
        return float(np.mean(_values(tested, sensor))) if tested else None

    def was_tested(self, percents: Mapping[str, float]) -> bool:
        """Under every load, so that nothing has to be estimated."""
        if self._checked and self._equal(self._checked, percents):
            return True
        return bool(self.loads) and all(
            any(s.loads == load and self._same(s, percents) for s in self._steps)
            for load in self.loads
        )

    def was_settled(self, sensor: str, percents: Mapping[str, float]) -> bool:
        """Whether the steps nearest to these speeds had settled."""
        return all(self._settled_near(fan, sensor, percents[fan]) for fan in self.fans)

    def constraints(self, sensor: str) -> list[tuple[Load, ...]]:
        """The loads under which it was measured."""
        return [load for load in self.loads if (load, sensor) in self._fits]

    def tested_speeds(self) -> list[Mapping[str, float]]:
        return [step.percents for step in self._steps]

    def base(self, load: tuple[Load, ...], sensor: str) -> float:
        """What an estimate starts from, before any fan's part."""
        return self._fits[load, sensor].base

    def temperature(self, sensor: str, percents: Mapping[str, float]) -> float:
        """Under the load that warms it most."""
        return max(
            self.under_load(load, sensor, percents) for load in self.constraints(sensor)
        )

    def under_load(
        self, load: tuple[Load, ...], sensor: str, percents: Mapping[str, float]
    ) -> float:
        tested = [s for s in self._with(load, sensor) if self._same(s, percents)]
        if tested:
            weights = [_weight(s) for s in tested]
            values = _values(tested, sensor)
            return float(np.average(values, weights=weights))
        added = [self.added(load, sensor, fan, percents[fan]) for fan in self.fans]
        return self.base(load, sensor) + sum(added)

    def faster_than_tested(
        self, sensor: str, tested: Mapping[str, float], percents: Mapping[str, float]
    ) -> float:
        """What was measured at the tested speeds, less what faster fans add to that."""
        return max(
            self.under_load(load, sensor, tested)
            + sum(
                self.added(load, sensor, fan, percents[fan])
                - self.added(load, sensor, fan, tested[fan])
                for fan in self.fans
                if percents[fan] > tested[fan]
            )
            for load in self.constraints(sensor)
        )

    def added(
        self, load: tuple[Load, ...], sensor: str, fan: str, percent: float
    ) -> float:
        """The part of an estimate that comes from this fan."""
        missing = self._missing.get(sensor, 0.0) * (FULL - percent)
        return self._fits[load, sensor].responses[fan].at(percent) + missing

    def noticeable_c(self, sensor: str) -> float:
        """The smallest difference between two steps that is more than chance, by how
        much this temperature changed where the test repeated the same speeds."""
        squares, repeats = _USUAL_REPEATS * MATTERS_C**2 / 2, _USUAL_REPEATS
        for load in self.loads:
            if (load, sensor) not in self._fits:
                continue
            left, found = self._with(load, sensor), 0
            while left:
                same = [s for s in left if self._same(s, left[0].percents)]
                left = [s for s in left if s not in same]
                values = _values(same, sensor)
                squares += float(np.sum((np.array(values) - np.mean(values)) ** 2))
                found += len(same) - 1
            if found > _EXPLAINED:
                squares += self.drift.uneven.get((load, sensor), 0.0)
                repeats += found - _EXPLAINED
        # Both steps are off by chance, so their variances add up.
        return math.sqrt(2 * squares / repeats)

    def effect(self, fan: str, sensor: str, quiet: float) -> Effect:
        most = max(
            self.added(load, sensor, fan, quiet) - self.added(load, sensor, fan, 100)
            for load in self.constraints(sensor)
        )
        settled = self._settled_near(fan, sensor, quiet) and self._settled_near(
            fan, sensor, 100
        )
        too_warm = quiet < self.slowest_safe(fan, sensor)
        # What is estimated for slower speeds would only make chance look bigger.
        slowest = max(quiet, self.slowest_measured(fan))
        times = self.times_noticeable(fan, sensor, slowest, FULL)
        return Effect(fan, sensor, most, settled, too_warm, times)

    def times_noticeable(
        self, fan: str, sensor: str, slow: float, fast: float
    ) -> float:
        """How much cooler this gets with the fan at the faster speed. From 1 on it is
        more than chance."""
        return max(
            self.added(load, sensor, fan, slow) - self.added(load, sensor, fan, fast)
            for load in self.constraints(sensor)
        ) / self.noticeable_c(sensor)

    def matter_together(self, sensor: str, quiet: Mapping[str, float]) -> bool:
        """Whether these fans cool it noticeably with each other. Each may do too little
        for that by itself."""
        slowest = {f: max(p, self.slowest_measured(f)) for f, p in quiet.items()}
        most = max(
            sum(
                self.added(load, sensor, fan, percent)
                - self.added(load, sensor, fan, FULL)
                for fan, percent in slowest.items()
            )
            for load in self.constraints(sensor)
        )
        # What each of them is off by chance adds up like this.
        return most >= self.noticeable_c(sensor) * math.sqrt(max(len(quiet), 1))

    def _speeds(self, fan: str, loads: tuple[Load, ...]) -> list[float]:
        return [step.percents[fan] for step in self._steps if step.loads == loads]

    def _with(self, load: tuple[Load, ...], sensor: str) -> list[CoolingStep]:
        return [s for s in self._steps if s.loads == load and sensor in s.temperatures]

    def _same(self, step: CoolingStep, percents: Mapping[str, float]) -> bool:
        return self._equal(step.percents, percents)

    def _equal(self, one: Mapping[str, float], other: Mapping[str, float]) -> bool:
        return all(abs(one[fan] - other[fan]) < 0.5 for fan in self.fans)

    def _settled_near(self, fan: str, sensor: str, percent: float) -> bool:
        steps = [s for s in self._steps if sensor in s.temperatures]
        nearest = min(abs(s.percents[fan] - percent) for s in steps)
        near = [s for s in steps if abs(s.percents[fan] - percent) < nearest + 0.5]
        return any(step.settled for step in near)

    def _fit(self, steps: Sequence[CoolingStep], sensor: str) -> _Fit:
        """One value for each fan at each measured speed, that together fit best."""
        measured = np.array([s.temperatures[sensor] for s in steps], dtype=np.float64)
        weights = np.sqrt([_weight(s) for s in steps])
        mean = float(np.average(measured, weights=weights))
        columns: list[Floats] = [np.ones(len(steps))]
        levels: dict[str, list[int]] = {}
        for fan in self.fans:
            at = np.array([round(s.percents[fan]) for s in steps])
            levels[fan] = np.unique(at).tolist()
            columns += [(at == level).astype(np.float64) for level in levels[fan][1:]]
        table = np.column_stack(columns)
        found = np.linalg.lstsq(table * weights[:, None], (measured - mean) * weights)
        solved: list[float] = found[0].tolist()
        base = mean + solved.pop(0)
        responses: dict[str, _Response] = {}
        for fan, at_levels in levels.items():
            others = len(at_levels) - 1
            degrees = np.array([0.0, *solved[:others]])
            solved = solved[others:]
            percents = np.array(at_levels, dtype=np.float64)
            responses[fan] = _Response(percents, degrees)
        return _Fit(base, responses)

    def _fit_together(self, steps: Sequence[CoolingStep], sensor: str) -> _Fit:
        """One value for each fan, as few steps have to tell what all of them do at any
        speed. None can be below 0: no fan cools less by running faster.

        On simulated PCs, one more value for how the fans add up made hardly any
        difference.
        """

        def row(percents: Mapping[str, float]) -> list[float]:
            return [1.0, *(_slowness(percents[fan]) for fan in self.fans)]

        rows = [row(s.percents) for s in steps]
        degrees = _values(steps, sensor)
        weights = [_weight(s) for s in steps]
        lowest = [-np.inf] + [0.0] * len(self.fans)

        def solved() -> list[float]:
            by = np.sqrt(weights)
            table = np.array(rows) * by[:, None]
            found = lsq_linear(table, np.array(degrees) * by, (lowest, np.inf))
            values: list[float] = found.x.tolist()
            return values

        values = solved()
        for left in self._too_warm:
            if (left.loads, left.sensor) != (steps[0].loads, sensor):
                continue
            if not left.percents.keys() >= {*self.fans}:
                continue
            at = row(left.percents)
            reached = left.reached_c + self.drift.least(left.loads, left.part, sensor)
            if float(np.dot(at, values)) < reached:
                # It would have got warmer still, but this much is certain.
                rows.append(at)
                degrees.append(reached)
                weights.append(1.0)
                values = solved()
        base, *each = values
        return _Fit(
            base,
            {fan: _PerSpeed(one) for fan, one in zip(self.fans, each, strict=True)},
        )


def _slowness(percent: float) -> float:
    """0 at full speed."""
    return FULL / max(percent, _STOPPED) - 1


def _alone(left: LeftOutStep) -> bool:
    return all(
        percent >= FULL for fan, percent in left.percents.items() if fan != left.fan
    )


def _values(steps: Sequence[CoolingStep], sensor: str) -> list[float]:
    return [s.temperatures[sensor] for s in steps if sensor in s.temperatures]


def _in_order(steps: Sequence[CoolingStep]) -> list[str]:
    return list(dict.fromkeys(fan for step in steps for fan in step.percents))


def _weight(step: CoolingStep) -> float:
    return 1.0 if step.settled else _UNSETTLED_WEIGHT
