"""How warm the PC was during a sound test, and what the fans did meanwhile."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from ..fancontrol.guards import is_believable
from ..fancontrol.model import Readings, Temperature
from ..fancontrol.warmth import by_part, starts_below_c

type PhaseKind = Literal["full speed", "off", "slow", "fan", "break"]
"""Of the ticked fans. slow: some stand still and the others run slowly. fan: one is
listened to. break: here a test ended, and was gone on with later."""

_EVERY_S = 0.9
"""A little less than a second, as no two waits of the test are equally long."""
_MOST = 600
"""More than this, and every second one goes. A screen shows no more, and a file stays
small."""


@dataclass(frozen=True)
class PartHeat:
    name: str
    guard_from_c: float
    """The fans speed up from here."""
    celsius: tuple[float | None, ...]
    """Of its hottest sensor, at each moment; None where there was no reading."""


@dataclass(frozen=True)
class HeatPhase:
    kind: PhaseKind
    start_s: float
    end_s: float
    fan: str = ""
    """The name of the one that is listened to."""


@dataclass(frozen=True)
class HeatHistory:
    """All times are since the test began."""

    at_s: tuple[float, ...]
    parts: tuple[PartHeat, ...]
    phases: tuple[HeatPhase, ...] = ()
    guards_s: tuple[float, ...] = ()
    """When a guard on the heat sped up the fans."""

    @property
    def end_s(self) -> float:
        return max([*self.at_s[-1:], *(p.end_s for p in self.phases[-1:])], default=0.0)


@dataclass(frozen=True)
class _Sample:
    at_s: float
    celsius: tuple[float | None, ...]


class HeatLog:
    """Takes it down while the test runs. Each method that returns a bool says whether
    there is something new to show."""

    def __init__(
        self, temperatures: Sequence[Temperature], clock: Callable[[], float]
    ) -> None:
        self._parts = [(p, found) for p, found in by_part(temperatures) if p.known]
        self._clock = clock
        self._began_at = clock()
        self._kept: list[_Sample] = []
        self._waiting: list[_Sample] = []
        """One of these will be kept."""
        self._one_of = 1
        """How many wait until one is kept."""
        self._latest: _Sample | None = None
        self._phases: list[HeatPhase] = []
        self._in_phase = False
        self._guards_s: list[float] = []

    def add(self, readings: Readings) -> bool:
        now = self._now()
        if self._latest is not None and now - self._latest.at_s < _EVERY_S:
            return False
        celsius = tuple(_hottest(sensors, readings) for _, sensors in self._parts)
        self._latest = _Sample(now, celsius)
        self._waiting.append(self._latest)
        if len(self._waiting) == self._one_of:
            self._kept.append(_farthest(self._kept, self._waiting))
            self._waiting = []
        if len(self._kept) > _MOST:
            self._thin()
        return True

    def phase(self, kind: PhaseKind, fan: str = "") -> bool:
        if self._in_phase:
            last = self._phases[-1]
            if (last.kind, last.fan) == (kind, fan):
                return False
            self.end_phase()
        now = self._now()
        self._phases.append(HeatPhase(kind, now, now, fan))
        self._in_phase = True
        return True

    def some_turn(self) -> bool:
        """Not all fans stopped that were asked to."""
        if not self._in_phase or self._phases[-1].kind != "off":
            return False
        self._phases[-1] = replace(self._phases[-1], kind="slow")
        return True

    def end_phase(self) -> bool:
        ended, self._in_phase = self._in_phase, False
        if ended:
            self._phases[-1] = replace(self._phases[-1], end_s=self._now())
        return ended

    def guard_acted(self) -> bool:
        self._guards_s.append(self._now())
        return True

    def history(self) -> HeatHistory:
        samples = list(self._kept)
        if self._latest is not None and samples[-1:] != [self._latest]:
            samples.append(self._latest)
        phases = list(self._phases)
        if self._in_phase:
            phases[-1] = replace(phases[-1], end_s=self._now())
        return HeatHistory(
            tuple(s.at_s for s in samples),
            tuple(
                PartHeat(
                    part.short,
                    min(starts_below_c(t) for t in sensors),
                    tuple(s.celsius[i] for s in samples),
                )
                for i, (part, sensors) in enumerate(self._parts)
            ),
            tuple(phases),
            tuple(self._guards_s),
        )

    def _now(self) -> float:
        return round(self._clock() - self._began_at, 1)

    def _thin(self) -> None:
        kept: list[_Sample] = []
        for i in range(0, len(self._kept), 2):
            kept.append(_farthest(kept, self._kept[i : i + 2]))
        self._kept = kept
        self._one_of *= 2


def joined(
    earlier: HeatHistory | None, later: HeatHistory | None
) -> HeatHistory | None:
    """Of a test that was gone on with. Nobody read anything in between."""
    if earlier is None:
        return later
    if later is None or not later.phases:
        return earlier  # it ended before it had the fans
    start = earlier.end_s
    parts = {p.name: p for p in earlier.parts} | {p.name: p for p in later.parts}
    before = {p.name: p.celsius for p in earlier.parts}
    after = {p.name: p.celsius for p in later.parts}
    nothing_before: tuple[None, ...] = (None,) * len(earlier.at_s)
    nothing_after: tuple[None, ...] = (None,) * len(later.at_s)
    return HeatHistory(
        (*earlier.at_s, start, *(start + s for s in later.at_s)),
        tuple(
            replace(
                part,
                celsius=(
                    *before.get(name, nothing_before),
                    None,
                    *after.get(name, nothing_after),
                ),
            )
            for name, part in parts.items()
        ),
        (
            *earlier.phases,
            HeatPhase("break", start, start),
            *(
                replace(p, start_s=start + p.start_s, end_s=start + p.end_s)
                for p in later.phases
            ),
        ),
        (*earlier.guards_s, *(start + s for s in later.guards_s)),
    )


def _hottest(sensors: Sequence[Temperature], readings: Readings) -> float | None:
    shown = (readings.temperatures.get(t.identifier) for t in sensors)
    known = [value for value in shown if value is not None and is_believable(value)]
    return round(max(known), 1) if known else None


def _farthest(kept: Sequence[_Sample], some: Sequence[_Sample]) -> _Sample:
    """The one least like the last that was kept, so that the peaks stay."""
    if not kept:
        return some[0]
    before = kept[-1].celsius

    def distance(sample: _Sample) -> float:
        return sum(
            abs(now - was)
            for now, was in zip(sample.celsius, before, strict=True)
            if now is not None and was is not None
        )

    return max(some, key=distance)
