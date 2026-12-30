"""How long the cooling test takes, and how long it still has to go."""

from .cooling_model import CoolingResult, CoolingTestPlan
from .cooling_resume import OpenSteps, open_steps

COOL_DOWN_S = 300
"""At most this long before each set of loads."""
BEFORE_LOAD_S = 30
_WARM_UP_S = COOL_DOWN_S + BEFORE_LOAD_S
_STEP_S = 250.0
"""From recordings of one PC, whose steps would have ended after 230 s on average, and
the time to make room for the next one."""
_FIRST_STEP_S = 540.0
"""The first one under each set of loads also has to show how slow every part is. As on
simulated PCs, like the next one."""
_CHECK_STEP_S = 540.0
_TRUST = 2
"""That figure counts as much as this many steps measured now."""
FULL_SPEED_S = 60
"""Under each load of the check, before the fans get slower."""
CHECK_ROUNDS = 2
"""What it took at most on simulated PCs."""
CHECK_LASTS_S = 1800.0
"""At most, under each load of a round. The check says whether the new speeds are safe,
and a big water loop takes that long to get warm."""
_SEARCH_S = 900.0
"""For a load that the PC can cool, and the cooldown after it. The first real PC needed
that long."""
_CATCH_UP_S = 300.0
_SLOWEST, _FASTEST = 0.35, 4.0
"""How much time left may pass in a second. Never none, or a long step would look as if
the test had stopped."""


def estimate_seconds(
    plan: CoolingTestPlan, earlier: CoolingResult | None = None, *, check: bool = True
) -> float:
    """For which the PC must be left alone. 0 if the earlier result is complete and its
    speeds are checked.

    plan.everyday_s comes before it, unless the earlier result has that. Leave out the
    loads this PC cannot run. check: the new speeds are tried together afterwards.
    """
    missing = open_steps(plan, earlier)
    seconds = count_steps(plan, missing) * _usual_step_s(plan)
    seconds += len(missing) * (_WARM_UP_S + _first_takes_more_s(plan))
    if check and (missing or earlier is None or not earlier.checked):
        steps = CHECK_ROUNDS * len(plan.loads)
        seconds += steps * (_CHECK_STEP_S + FULL_SPEED_S)
    return seconds


def estimate_range(
    plan: CoolingTestPlan, earlier: CoolingResult | None = None
) -> tuple[float, float]:
    """The shortest and the longest time to expect, with the check. Nobody knows before
    the test whether the PC can cool the full load, or how soon it gets steady."""
    missing = open_steps(plan, earlier)
    longest_s = count_steps(plan, missing) * plan.longest_step_s
    if plan.slows_together:
        # Each shared speed may have to be measured, and one is counted.
        spare_s = (len(plan.shared) - 1) * plan.longest_step_s
        longest_s += len(missing) * spare_s
    longest_s += len(missing) * (_WARM_UP_S + _SEARCH_S)
    if missing or earlier is None or not earlier.checked:
        steps = CHECK_ROUNDS * len(plan.loads)
        longest_s += steps * (CHECK_LASTS_S + FULL_SPEED_S)
    shortest_s = estimate_seconds(plan, earlier)
    return shortest_s, max(shortest_s, longest_s)


def count_steps(plan: CoolingTestPlan, missing: OpenSteps) -> int:
    around = steps_with_all(plan)
    return sum(sum(map(len, fans.values())) + around for fans in missing.values())


def steps_with_all(plan: CoolingTestPlan) -> int:
    """Those under each load in which all fans run alike: at 100%, then slower, and at
    the end once more. Finding the slower speed can take one or two more."""
    return 3 if plan.slows_together else 2


class TimeLeft:
    """The time left, to be shown while the test runs.

    It goes by the steps measured so far, but does not jump when they correct it: it
    only passes faster or slower for a while, and never rises.
    """

    def __init__(
        self,
        plan: CoolingTestPlan,
        missing: OpenSteps,
        everyday_s: float,
        *,
        check: bool = False,
    ) -> None:
        self.everyday_s = everyday_s
        self.steps = count_steps(plan, missing)
        """Not finished yet."""
        self._warm_ups_s = float(len(missing) * _WARM_UP_S)
        self._loads = len(missing)
        self._round = len(plan.loads)
        """Loads in one round of the check."""
        self._checks = CHECK_ROUNDS * self._round if check else 0
        """Loads that the check still has to run."""
        self._usual_s = _usual_step_s(plan)
        self._first_more_s = _first_takes_more_s(plan)
        self._in_first = False
        self._measured: list[float] = []
        self._in_step = 0.0
        self.seconds = self._expected()

    def everyday_over(self) -> None:
        self.everyday_s = 0

    def load_started(self) -> None:
        self._loads -= 1
        self._warm_ups_s = self._loads * _WARM_UP_S
        self._in_first = True

    def load_again(self) -> None:
        """A lower one, after another cooldown."""
        self._loads += 1
        self._warm_ups_s = self._loads * _WARM_UP_S
        self._in_step = 0
        self._in_first = False

    def load_left_out(self, steps: int) -> None:
        self.steps -= steps
        self._in_step = 0
        self._in_first = False
        if self._checks:
            self._checks -= CHECK_ROUNDS
            self._round -= 1

    def check_step_finished(self) -> None:
        self._in_step = 0
        self._checks = max(0, self._checks - 1)

    def round_over(self, *, again: bool) -> None:
        self._in_step = 0
        rounds = max(1, self._checks // self._round) if again else 0
        self._checks = rounds * self._round

    def step_started(self) -> None:
        self._in_step = 0

    def step_finished(self) -> None:
        if not self._in_first:
            self._measured.append(self._in_step)
        self._in_first = False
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
        pace = min(max(1 + ahead / _CATCH_UP_S, _SLOWEST), _FASTEST)
        self.seconds = max(0, self.seconds - pace * seconds)

    def _expected(self) -> float:
        known = _TRUST * self._usual_s + sum(self._measured)
        step = known / (_TRUST + len(self._measured))
        check = max(step, _CHECK_STEP_S) + FULL_SPEED_S
        firsts = self._loads + self._in_first
        steps = self.steps * step + firsts * self._first_more_s + self._checks * check
        longest = step + self._in_first * self._first_more_s if self.steps else check
        steps -= min(self._in_step, longest)
        return self.everyday_s + self._warm_ups_s + max(0, steps)


def _usual_step_s(plan: CoolingTestPlan) -> float:
    return min(_STEP_S, plan.longest_step_s)


def _first_takes_more_s(plan: CoolingTestPlan) -> float:
    return min(_FIRST_STEP_S, plan.longest_step_s) - _usual_step_s(plan)
