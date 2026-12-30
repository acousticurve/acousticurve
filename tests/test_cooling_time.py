from collections.abc import Callable
from itertools import pairwise

import pytest
from cooling_pc import FANS, FakeMeter, SimulatedPC

from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan
from acousticurve.measure.cooling_resume import open_steps
from acousticurve.measure.cooling_time import TimeLeft, estimate_seconds

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), everyday_s=600)


def run(
    pc: SimulatedPC,
    earlier: CoolingResult | None = None,
    until: Callable[[CoolingProgress], bool] = lambda progress: False,
) -> tuple[list[tuple[float, CoolingProgress]], CoolingResult | None]:
    """When each message came, and the result."""
    seen: list[tuple[float, CoolingProgress]] = []
    test = CoolingTest(
        pc, pc, PLAN, LIMITS, pc.clock, pc.sleep, FakeMeter(), earlier=earlier
    )
    try:
        result = test.run(
            lambda now: seen.append((pc.now, now)),
            lambda: bool(seen) and until(seen[-1][1]),
        )
    except CoolingTestError as error:
        return seen, error.result
    return seen, result


@pytest.mark.parametrize(("fans", "hours"), [(4, 2.8), (6, 3.6)])
def test_about_three_to_four_hours_for_four_to_six_fans(
    fans: int, hours: float
) -> None:
    """And one more to try the new speeds."""
    plan = CoolingTestPlan(tuple(map(str, range(fans))))
    measuring = estimate_seconds(plan, check=False) / 3600
    assert measuring == pytest.approx(hours, abs=0.3)
    assert estimate_seconds(plan) / 3600 == pytest.approx(measuring + 1, abs=0.1)


def test_what_is_done_takes_no_time() -> None:
    _, stopped = run(SimulatedPC(), until=lambda now: now.done == 12)
    assert stopped is not None
    # Of the second of three loads, 100% twice and 4 more steps are left.
    left = estimate_seconds(PLAN, stopped, check=False)
    assert 0 < left < 0.7 * estimate_seconds(PLAN, check=False)
    _, finished = run(SimulatedPC(), stopped)
    assert finished is not None
    assert estimate_seconds(PLAN, finished, check=False) == 0


@pytest.mark.parametrize("cooler_s", [30, 100, 200, 900])
def test_the_time_left_falls_steadily_to_the_end(cooler_s: float) -> None:
    """The steps take 2 to 10 minutes here, and 5 in the first estimate."""
    pc = SimulatedPC(cooler_s=cooler_s)
    seen, _ = run(pc)
    whole = 600 + estimate_seconds(PLAN, check=False)
    assert seen[0][1].seconds_left == pytest.approx(whole, abs=1)
    for (before, one), (after, other) in pairwise(seen[:-1]):
        fallen = one.seconds_left - other.seconds_left
        assert 0 <= fallen <= 4 * (after - before) + 1
    assert seen[-2][1].seconds_left < 1000
    assert seen[-1][1].seconds_left == 0


@pytest.mark.parametrize("cooler_s", [100, 200, 900])
def test_halfway_the_time_left_is_about_right(cooler_s: float) -> None:
    seen, _ = run(SimulatedPC(cooler_s=cooler_s))
    first, last = seen[0][0], seen[-1][0]
    at, now = next((at, now) for at, now in seen if at > (first + last) / 2)
    assert now.seconds_left == pytest.approx(last - at, rel=0.35)


def test_the_long_first_step_does_not_make_the_others_longer() -> None:
    """It has to find out how slow each part is."""
    left = TimeLeft(PLAN, open_steps(PLAN, None), 0)
    for _ in range(330):
        left.tick(1, loaded=False)
    left.load_started()
    left.step_started()
    before = left.seconds
    for _ in range(540):
        left.tick(1, loaded=True)
    left.step_finished()
    assert before - left.seconds == pytest.approx(540, abs=60)


def test_the_minutes_are_told_during_a_step() -> None:
    seen, _ = run(SimulatedPC(cooler_s=900))
    longest = max(after - before for (before, _), (after, _) in pairwise(seen))
    assert longest <= 180


def test_everyday_use_counts_down() -> None:
    seen, _ = run(SimulatedPC(), until=lambda now: now.stage == "load-rise")
    left = [now.everyday_left_s for _, now in seen if now.stage == "everyday"]
    assert left[0] == 600 and left == sorted(left, reverse=True)
    assert left[-1] <= 60
    assert seen[-2][1].everyday_left_s == 0


def test_progress_tells_what_runs() -> None:
    seen, _ = run(SimulatedPC())
    now = next(now for _, now in seen if "Exhaust at 25%" in now.message)
    assert (now.loads, now.fan, now.percent) == (("cpu",), "rear", 25)
    rise = next(now for _, now in seen if now.stage == "load-rise")
    assert (rise.loads, rise.fan, rise.percent) == (("cpu",), None, None)
