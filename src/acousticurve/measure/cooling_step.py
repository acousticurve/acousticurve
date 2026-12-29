"""What the cooling test keeps of a step beside what the curves are made from."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .cooling_model import CoolingStep, Load, Shares

SHARES = (1.0, 0.7, 0.5, 0.35)
"""Of a full load. The next one is for a PC that gets too hot under the one before."""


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


def loads_that_ran(step: CoolingStep) -> tuple[Load, ...]:
    """Without one that was lowered to nothing."""
    shares = step.shares if isinstance(step, MeasuredStep) else {}
    return tuple(load for load in step.loads if shares.get(load, 1.0) > 0)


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


def lowered(shares: Shares, hot: Load | None) -> Shares | None:
    """The next lower load for a PC in which something gets too hot. None if there is
    nothing left to lower.

    hot: the load that heats it. That one comes first: the others have to keep their
    parts warm, or the test would say little about them. RAM needs no load of its own
    if there are others, as they warm it as well. None: every load heats it.
    """

    def less(load: Load) -> float:
        share = shares[load]
        if share > SHARES[-1]:
            return max(one for one in SHARES if one < share)
        return 0.0 if load == "ram" and len(shares) > 1 else share

    if hot in shares and less(hot) < shares[hot]:
        return {**shares, hot: less(hot)}
    lower = {load: less(load) for load in shares}
    return None if lower == shares else lower
