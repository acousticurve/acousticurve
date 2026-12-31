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
from acousticurve.measure.cooling_time import TimeLeft, estimate_seconds

LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
PLAN = CoolingTestPlan(tuple(FANS), everyday_s=600)


def run(
    pc: SimulatedPC,
    earlier: CoolingResult | None = None,
    until: Callable[[CoolingProgress], bool] = lambda progress: False,
    plan: CoolingTestPlan = PLAN,
) -> tuple[list[tuple[float, CoolingProgress]], CoolingResult | None]:
    """When each message came, and the result."""
    seen: list[tuple[float, CoolingProgress]] = []
    test = CoolingTest(
        pc, pc, plan, LIMITS, pc.clock, pc.sleep, FakeMeter(), earlier=earlier
    )
    try:
        result = test.run(
            lambda now: seen.append((pc.now, now)),
            lambda: bool(seen) and until(seen[-1][1]),
        )
    except CoolingTestError as error:
        return seen, error.result
    return seen, result


def left_of(now: CoolingProgress) -> float:
    assert now.seconds_left is not None
    return now.seconds_left


@pytest.mark.parametrize(("fans", "hours"), [(4, 5), (6, 7)])
def test_five_to_seven_hours_for_four_to_six_fans(fans: int, hours: float) -> None:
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


@pytest.mark.parametrize("cooler_s", [30, 100, 200])
def test_the_time_left_falls_steadily_to_the_end(cooler_s: float) -> None:
    """The steps take 4 to 8 minutes here, and 9 in the first estimate."""
    pc = SimulatedPC(cooler_s=cooler_s)
    seen, _ = run(pc)
    whole = 600 + estimate_seconds(PLAN, check=False)
    assert seen[0][1].seconds_left == pytest.approx(whole, abs=1)
    for (before, one), (after, other) in pairwise(seen[:-1]):
        fallen = left_of(one) - left_of(other)
        assert 0 <= fallen <= 4 * (after - before) + 1
    assert left_of(seen[-2][1]) < 1000
    assert seen[-1][1].seconds_left == 0


@pytest.mark.parametrize("cooler_s", [100, 200, 900])
def test_halfway_the_time_left_is_about_right(cooler_s: float) -> None:
    seen, _ = run(SimulatedPC(cooler_s=cooler_s))
    first, last = seen[0][0], seen[-1][0]
    at, now = next((at, now) for at, now in seen if at > (first + last) / 2)
    assert now.seconds_left == pytest.approx(last - at, rel=0.35)


def time_left(steps: int, checks: int = 0) -> TimeLeft:
    """After the cooldown, with so many steps to go."""
    plan = CoolingTestPlan(("a",), (("cpu",),), (40.0,), everyday_s=0)
    left = TimeLeft(plan, {("cpu",): {"a": [40.0]}}, 0, check=checks > 0)
    left.load_started()
    left.few_cores_finished(0)
    left.steps = steps
    return left


def pass_time(left: TimeLeft, seconds: int) -> None:
    for _ in range(seconds):
        left.tick(1, loaded=True)


def test_the_time_left_goes_by_how_long_the_steps_really_take() -> None:
    """On a PC that takes three times as long as the first estimate."""
    left = time_left(steps=12)
    for _ in range(6):
        pass_time(left, 1700)
        left.step_finished()
    assert left.seconds == pytest.approx(6 * 1700, rel=0.25)


def test_the_time_to_cool_down_between_steps_counts_as_well() -> None:
    left = time_left(steps=24)
    for _ in range(8):
        pass_time(left, 400)
        left.step_left_out()
        pass_time(left, 400)
        left.step_finished()
    assert left.steps == 8
    assert left.seconds == pytest.approx(8 * 750, rel=0.2)


def test_nobody_knows_how_long_a_last_step_takes_that_lasts_too_long() -> None:
    left = time_left(steps=1)
    pass_time(left, 1200)
    assert left.seconds is None
    left.step_finished()
    assert left.seconds == 0


def test_a_check_that_goes_on_has_time_left_again() -> None:
    left = time_left(steps=0, checks=2)
    pass_time(left, 3000)
    left.check_step_finished()
    pass_time(left, 5000)
    assert left.seconds is None
    left.round_over(again=True)
    pass_time(left, 1)
    assert left.seconds is not None and left.seconds > 600


@pytest.mark.parametrize("cooler_s", [100, 900, 1500])
@pytest.mark.parametrize(
    "plan", [CoolingTestPlan.quick(tuple(FANS)), PLAN], ids=["quick", "full"]
)
def test_the_time_does_not_run_out_long_before_the_end(
    cooler_s: float, plan: CoolingTestPlan
) -> None:
    seen, _ = run(SimulatedPC(cooler_s=cooler_s), plan=plan)
    ended = seen[-1][0]
    soon = [
        at for at, now in seen if now.seconds_left is not None and now.seconds_left < 60
    ]
    assert ended - min(soon) < 180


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
