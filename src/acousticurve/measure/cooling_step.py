"""What the cooling test keeps of a step beside what the curves are made from."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .cooling_model import CoolingStep, Load, Shares

SHARES: Mapping[Load, Sequence[float]] = {
    "cpu": (1.0, 0.5, 0.0),
    "gpu": (1.0, 0.7, 0.5, 0.35),
    "ram": (1.0, 0.7, 0.5, 0.35, 0.0),
}
"""Of a full load. The next one is for a PC that gets too hot under the one before.

A processor with a little less to do only runs at a higher clock: on a real one, 70% was
3 °C hotter than a full load, and half was 2 °C cooler. The RAM needs no load of its own
if there are others, as they warm it as well. A load alone is never lowered to nothing.
"""
_HELPS_C = 3.0
"""A load that heats a part by less than this can run on, as something else does more.
Where the part would end up is only known to a degree or two by then."""


@dataclass(frozen=True)
class MeasuredStep(CoolingStep):
    shares: Shares = field(default_factory=dict)
    """How much of each load ran. The same for all steps under these loads."""
    rpm: Mapping[str, float] = field(default_factory=dict)
    """Of every fan with an RPM reading, by identifier. Those that FanControl only shows
    go by their name."""
    others: Mapping[str, float] = field(default_factory=dict)
    """The percent of the fans that are not in the test. They stay on their own curves,
    so they can get faster when a part gets warmer."""
    pauses: bool = False
    """Whether less of the CPU load meant pauses. Before that, it meant fewer threads,
    which can be much hotter."""


def loads_that_ran(step: CoolingStep) -> tuple[Load, ...]:
    """Without one that was lowered to nothing."""
    shares = step.shares if isinstance(step, MeasuredStep) else {}
    return tuple(load for load in step.loads if shares.get(load, 1.0) > 0)


def used_fewer_threads(step: CoolingStep) -> bool:
    """For less of the CPU load, as an earlier version did."""
    if not isinstance(step, MeasuredStep) or step.pauses:
        return False
    return "cpu" in step.loads and 0 < step.shares.get("cpu", 1.0) < 1


def least_shares(steps: Iterable[CoolingStep]) -> dict[Load, float]:
    """What each load was lowered to; empty if none has run."""
    least: dict[Load, float] = {}
    for step in steps:
        shares = step.shares if isinstance(step, MeasuredStep) else {}
        for load in step.loads:
            least[load] = min(least.get(load, 1.0), shares.get(load, 1.0))
    return least


def shares_of(steps: Sequence[CoolingStep], loads: tuple[Load, ...]) -> Shares:
    """What these loads were lowered to; empty if they have not run."""
    return least_shares(step for step in steps if step.loads == loads)


@dataclass(frozen=True)
class _Try:
    """A load that got lower to see whether it heats a part."""

    hot: str
    load: Load
    share: float
    """What it had before."""
    ends_c: float | None
    """Where the part would have ended up with that."""


class LessLoad:
    """Finds the loads that a PC can cool, by what less of each one changed."""

    def __init__(self, shares: Shares) -> None:
        self._shares = dict(shares)
        self._try: _Try | None = None
        self._no_help: set[tuple[str, Load]] = set()

    def lower(self, hot: str, own: Load | None, ends_c: float | None) -> Shares | None:
        """The next shares to try. None if there is nothing left to lower.

        hot: the sensor that got too hot with the shares so far. ends_c: where it would
        have ended up with them; None if nobody knows. own: the load that runs on this
        part. That one comes first: the others have to keep their parts warm, or the
        test would say little about them.

        Which of the others heats a part differs from PC to PC. So one after the other
        gets lower, and one that made no difference gets back what it had.
        """
        self._judge(hot, ends_c)
        lower = self._lower()
        if own in lower:
            self._shares[own] = lower[own]
            return dict(self._shares)
        others = [load for load in lower if (hot, load) not in self._no_help]
        if not others:
            # None of them helps alone.
            self._shares |= lower
            return dict(self._shares) if lower else None
        load = others[0]
        if self._try is None or (self._try.hot, self._try.load) != (hot, load):
            self._try = _Try(hot, load, self._shares[load], ends_c)
        self._shares[load] = lower[load]
        return dict(self._shares)

    def compares(self, own: Load | None) -> bool:
        """Whether the next load to get lower for this part is not its own. Then it
        counts where the part ends up now, not only that it gets too hot."""
        lower = self._lower()
        return bool(lower) and own not in lower

    def _lower(self) -> dict[Load, float]:
        """What each load that can get lower would have then."""
        lowest = {load: self._less(load) for load in self._shares}
        return {load: less for load, less in lowest.items() if less is not None}

    def _judge(self, hot: str, ends_c: float | None) -> None:
        """Once the load cannot get any lower: half of it can say too little."""
        tried = self._try
        if tried is None or tried.hot != hot or self._less(tried.load) is not None:
            return
        self._try = None
        if tried.ends_c is None or ends_c is None:
            return
        if tried.ends_c - ends_c < _HELPS_C:
            self._shares[tried.load] = tried.share
            self._no_help.add((hot, tried.load))

    def _less(self, load: Load) -> float | None:
        alone = not any(much for one, much in self._shares.items() if one != load)
        lower = [
            share
            for share in SHARES[load]
            if share < self._shares[load] and (share or not alone)
        ]
        return max(lower, default=None)
