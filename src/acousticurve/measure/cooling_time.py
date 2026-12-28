"""How long the cooling test takes, and how long it still has to go."""

from .cooling_model import CoolingResult, CoolingTestPlan
from .cooling_resume import OpenSteps, open_steps

COOL_DOWN_S = 300
"""At most this long before each set of loads."""
BEFORE_LOAD_S = 30
_WARM_UP_S = COOL_DOWN_S + BEFORE_LOAD_S
_STEP_S = 2.5 * 3600 / 16
"""Measured on one PC: 16 steps under full load took 2.5 hours."""
_TRUST = 2
"""That figure counts as much as this many steps measured now."""
_CATCH_UP_S = 300.0
_FASTEST = 4.0


def estimate_seconds(
    plan: CoolingTestPlan, earlier: CoolingResult | None = None
) -> float:
    """For which the PC must be left alone. 0 if the earlier result is complete.

    plan.everyday_s comes before it, unless the earlier result has that. Leave out the
    loads this PC cannot run.
    """
    missing = open_steps(plan, earlier)
    return count_steps(missing) * _usual_step_s(plan) + len(missing) * _WARM_UP_S


def count_steps(missing: OpenSteps) -> int:
    """With all fans at 100 %, which is measured before and after the others."""
    return sum(sum(map(len, fans.values())) + 2 for fans in missing.values())


class TimeLeft:
    """The time left, to be shown while the test runs.

    It goes by the steps measured so far, but does not jump when they correct it: it
    only passes faster or slower for a while, and never rises.
    """

    def __init__(
        self, plan: CoolingTestPlan, missing: OpenSteps, everyday_s: float
    ) -> None:
        self.everyday_s = everyday_s
        self.steps = count_steps(missing)
        """Not finished yet."""
        self._warm_ups_s = float(len(missing) * _WARM_UP_S)
        self._loads = len(missing)
        self._usual_s = _usual_step_s(plan)
        self._measured: list[float] = []
        self._in_step = 0.0
        self.seconds = self._expected()

    def everyday_over(self) -> None:
        self.everyday_s = 0

    def load_started(self) -> None:
        self._loads -= 1
        self._warm_ups_s = self._loads * _WARM_UP_S

    def step_started(self) -> None:
        self._in_step = 0

    def step_finished(self) -> None:
        self._measured.append(self._in_step)
        self._in_step = 0
        self.steps -= 1

    def step_left_out(self) -> None:
        self.steps -= 1

    def tick(self, seconds: float, *, loaded: bool) -> None:
        if loaded:
            self._in_step += seconds
        elif self.everyday_s > 0:
            self.everyday_s = max(0, self.everyday_s - seconds)
        else:
            self._warm_ups_s = max(0, self._warm_ups_s - seconds)
        ahead = self.seconds - self._expected()
        pace = min(max(1 + ahead / _CATCH_UP_S, 0), _FASTEST)
        self.seconds = max(0, self.seconds - pace * seconds)

    def _expected(self) -> float:
        known = _TRUST * self._usual_s + sum(self._measured)
        step = known / (_TRUST + len(self._measured))
        steps = self.steps * step - min(self._in_step, step)
        return self.everyday_s + self._warm_ups_s + max(0, steps)


def _usual_step_s(plan: CoolingTestPlan) -> float:
    return min(_STEP_S, plan.longest_step_s)
