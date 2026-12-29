"""What the cooling test keeps of a step beside what the curves are made from."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from .cooling_model import CoolingStep, Load

SHARES = (1.0, 0.7, 0.5, 0.35)
"""Of a full load. The next one is for a PC that gets too hot under the one before."""


@dataclass(frozen=True)
class MeasuredStep(CoolingStep):
    load_share: float = 1.0
    """Of a full load. The same for all steps under these loads."""
    rpm: Mapping[str, float] = field(default_factory=dict)
    """Of every fan with an RPM reading, by identifier. Those that FanControl only shows
    go by their name."""
    others: Mapping[str, float] = field(default_factory=dict)
    """The percent of the fans that are not in the test. They stay on their own curves,
    so they can get faster when a part gets warmer."""


def share_of(steps: Sequence[CoolingStep], loads: tuple[Load, ...]) -> float | None:
    """What these loads were lowered to; None if they have not run."""
    own = [step for step in steps if step.loads == loads]
    shares = [s.load_share if isinstance(s, MeasuredStep) else 1.0 for s in own]
    return min(shares, default=None)
