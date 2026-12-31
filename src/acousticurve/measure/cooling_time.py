"""How long the cooling test takes, and how long it still has to go."""

from collections.abc import Sequence

from .cooling_model import CoolingResult, CoolingTestPlan
from .cooling_resume import OpenSteps, open_steps
from .few_cores import REST_S, SETTLES_S, TRY_S, in_which

COOL_DOWN_S = 300
"""At most this long before each set of loads."""
BEFORE_LOAD_S = 30
_WARM_UP_S = COOL_DOWN_S + BEFORE_LOAD_S
_STEP_S = 2.5 * 3600 / 16
"""Measured on one PC: 16 steps under full load took 2.5 hours."""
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
_FEW_CORES_S = REST_S + TRY_S
"""For each time that the CPU load runs on a few cores."""
_TRIES = 2
"""On half and on a quarter of the cores, to see whether that is hotter."""
_MORE_TIMES = 2
"""If it is: at a slower speed of all fans, and in the check."""
_CATCH_UP_S = 300.0
_FASTEST = 4.0
_TOO_FEW = 0.75
"""Below this share of what is expected, the time left is corrected at once."""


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
    seconds += len(missing) * _WARM_UP_S
    if check and (missing or earlier is None or not earlier.checked):
        steps = CHECK_ROUNDS * len(plan.loads)
        seconds += steps * (_usual_step_s(plan) + FULL_SPEED_S)
    return seconds + few_cores_seconds(plan, missing, earlier)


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
    longest_s += few_cores_seconds(plan, missing, earlier, hotter=True)
    shortest_s = estimate_seconds(plan, earlier)
    return shortest_s, max(shortest_s, longest_s)


def few_cores_seconds(
    plan: CoolingTestPlan,
    missing: OpenSteps,
    earlier: CoolingResult | None = None,
    *,
    hotter: bool = False,
) -> float:
    """For the CPU load on a few cores. hotter: if that turns out to heat the CPU more,
    which nobody knows before."""
    if earlier is not None and earlier.few_cores is not None:
        if not earlier.few_cores.steps or (earlier.checked and not missing):
            return 0.0
        return _FEW_CORES_S * (_MORE_TIMES if missing else 1)
    if in_which(plan.loads) not in missing:
        return 0.0
    return SETTLES_S + _FEW_CORES_S * (_TRIES + (_MORE_TIMES if hotter else 0))


def count_steps(plan: CoolingTestPlan, missing: OpenSteps) -> int:
    around = steps_with_all(plan)
    return sum(sum(map(len, fans.values())) + around for fans in missing.values())


def steps_with_all(plan: CoolingTestPlan) -> int:
    """Those under each load in which all fans run alike: at 100%, then slower, and at
    the end once more. Finding the slower speed can take one or two more."""
    return 3 if plan.slows_together else 2


class TimeLeft:
    """The time left, to be shown while the test runs.

    It goes by how long this PC has taken for its steps so far. When they correct it by
    a little, it only passes faster or slower for a while. It rises when that would tell
    people far too little.
    """

    def __init__(
        self,
        plan: CoolingTestPlan,
        missing: OpenSteps,
        everyday_s: float,
        *,
        check: bool = False,
        earlier: CoolingResult | None = None,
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
        self._measured: list[float] = []
        """With the time to cool down before the step, or for one that was left out."""
        self._checked: list[float] = []
        self._few_cores_s = few_cores_seconds(plan, missing, earlier)
        self._on_few_cores = False
        self._in_step = 0.0
        self._lost = 0.0
        self._shown = self._expected()

    @property
    def seconds(self) -> float | None:
        """None if nobody can tell: the last step takes longer than any before."""
        if self._shown <= 0 and self.steps + self._checks > 0:
            return None
        return self._shown

    def everyday_over(self) -> None:
        self.everyday_s = 0

    def load_started(self) -> None:
        self._loads -= 1
        self._warm_ups_s = self._loads * _WARM_UP_S
        self._in_step = 0

    def load_again(self) -> None:
        """A lower one, after another cooldown."""
        self._loads += 1
        self._warm_ups_s = self._loads * _WARM_UP_S
        self._in_step = 0

    def load_left_out(self, steps: int) -> None:
        self.steps -= steps
        self._in_step = 0
        if self._checks:
            self._checks -= CHECK_ROUNDS
            self._round -= 1

    def few_cores_started(self) -> None:
        """What runs now is none of the steps."""
        self._on_few_cores = True

    def few_cores_finished(self, more: int) -> None:
        """more: how often they will still run."""
        self._on_few_cores = False
        self._few_cores_s = more * _FEW_CORES_S

    def check_step_finished(self) -> None:
        self._checked.append(self._in_step)
        self._in_step = 0
        self._checks = max(0, self._checks - 1)

    def round_over(self, *, again: bool) -> None:
        self._in_step = 0
        rounds = max(1, self._checks // self._round) if again else 0
        self._checks = rounds * self._round

    def step_finished(self) -> None:
        self._measured.append(self._lost + self._in_step)
        self._lost = self._in_step = 0
        self.steps -= 1

    def step_left_out(self) -> None:
        self._lost += self._in_step
        self._in_step = 0
        self.steps -= 1

    def tick(self, seconds: float, *, loaded: bool) -> None:
        if self._on_few_cores:
            self._few_cores_s = max(0, self._few_cores_s - seconds)
        elif loaded:
            self._in_step += seconds
        elif self.everyday_s > 0:
            self.everyday_s = max(0, self.everyday_s - seconds)
        else:
            self._warm_ups_s = max(0, self._warm_ups_s - seconds)
        expected = self._expected()
        if self._shown < _TOO_FEW * expected - _CATCH_UP_S or self._shown <= 0:
            self._shown = expected
            return
        pace = min(max(1 + (self._shown - expected) / _CATCH_UP_S, 0), _FASTEST)
        self._shown = max(0, self._shown - pace * seconds)

    def _expected(self) -> float:
        step = _average(self._usual_s, _TRUST, self._measured)
        check = _average(step + FULL_SPEED_S, 1, self._checked)
        left = self.steps * step + self._checks * check
        left -= min(self._in_step, step if self.steps else check)
        return self.everyday_s + self._warm_ups_s + self._few_cores_s + max(0, left)


def _average(usual_s: float, trust: int, measured: Sequence[float]) -> float:
    """trust: as many of the measured ones as the usual one counts."""
    return (trust * usual_s + sum(measured)) / (trust + len(measured))


def _usual_step_s(plan: CoolingTestPlan) -> float:
    return min(_STEP_S, plan.longest_step_s)
