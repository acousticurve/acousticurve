"""A load has to warm what it loads, or the temperature cannot be trusted."""

from dataclasses import replace

import numpy as np
import pytest
from cooling_pc import PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.measure.cooling import CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan
from acousticurve.measure.load_check import warmed
from acousticurve.measure.settling import Recording

PLAN = CoolingTestPlan(("floor",), (("cpu",), ("gpu",)), (25.0,), everyday_s=20)


def run(pc: SimulatedPC, plan: CoolingTestPlan = PLAN) -> CoolingResult:
    test = CoolingTest(
        pc, pc, plan, {}, pc.clock, pc.sleep, FakeMeter(None), has_gpu=False
    )
    return test.run(lambda progress: None, lambda: False)


def stopped(pc: SimulatedPC) -> CoolingTestError:
    with pytest.raises(CoolingTestError) as caught:
        run(pc)
    assert pc.events[-2:] == ["stop", "end"]
    return caught.value


def test_a_graphics_temperature_that_stands_still() -> None:
    pc = SimulatedPC(stuck={"gpu": 41.0})
    started: list[float] = []

    def watch() -> None:
        if pc.active == ("gpu",):
            started.append(pc.now)

    pc.on_read = watch
    error = stopped(pc)
    assert "Graphics card" in str(error) and "did not heat up" in str(error)
    assert started[-1] - started[0] == pytest.approx(120, abs=2)
    assert error.result is not None
    assert {step.loads for step in error.result.steps} == {("cpu",)}


def test_a_processor_temperature_that_belongs_to_something_else() -> None:
    board = Part("Processor", {}, {"cpu": 2}, {})
    error = stopped(SimulatedPC(parts={**PARTS, "cpu": board}))
    assert "Processor did not heat up" in str(error)


def test_every_later_load_is_checked_too() -> None:
    pc = SimulatedPC()

    def fail() -> None:
        if pc.active == ("cpu",) and pc.percent["floor"] == 25:
            pc.stuck["gpu"] = 40.0

    pc.on_read = fail
    assert "Graphics card" in str(stopped(pc))


def cooled(chip: float, cooler: float) -> dict[str, Part]:
    return {
        "cpu": Part("CPU", {"cpu": chip}, {"cpu": cooler}, {}),
        "gpu": Part("Card", {"gpu": chip}, {"gpu": cooler}, {}),
    }


@pytest.mark.parametrize(
    "pc",
    [
        SimulatedPC(cooler_s=900),
        SimulatedPC(parts=cooled(7, 12), cooler_s=1800),
        SimulatedPC(parts=cooled(0, 25), cooler_s=300),
        SimulatedPC(power=lambda source: None),
    ],
    ids=["water", "water that hardly warms", "slow all over", "power unknown"],
)
def test_healthy_pcs_go_on(pc: SimulatedPC) -> None:
    assert len(run(pc).steps) == 6


def test_a_small_pc_that_uses_few_watts() -> None:
    pc = SimulatedPC(parts=cooled(3, 3))
    pc.power = lambda source: 14.0 if source in pc.active else 5.0
    assert len(run(pc).steps) == 6


def test_a_processor_that_another_program_keeps_busy() -> None:
    """It was warm before, and the load can hardly add to that."""
    busy = Part("CPU", {}, {"cpu": 1}, {}, always=50)
    pc = SimulatedPC(parts={**PARTS, "cpu": busy}, power=lambda source: 95.0)
    assert len(run(pc).steps) == 6


def test_an_idle_second_card_need_not_get_warm() -> None:
    idle = Part("Processor graphics", {}, {}, {})
    assert len(run(SimulatedPC(parts={"gpu-own": idle, **PARTS})).steps) == 6


def test_a_part_that_shows_no_temperature_is_not_loaded() -> None:
    pc = SimulatedPC(missing={"gpu"})
    result = run(pc, replace(PLAN, loads=(("gpu",), ("cpu", "gpu", "ram"))))
    assert result.plan.loads == (("cpu", "ram"),)
    assert result.notes == (
        "The GPU load was skipped because FanControl shows no temperature of your GPU.",
        (
            "Graphics card showed no temperature when the test began, so it was not "
            "measured."
        ),
    )
    error = stopped(SimulatedPC(missing={"cpu", "gpu"}))
    assert "CPU" in str(error) and "GPU" in str(error)


def around(
    before: float, during: float, watts: tuple[float, float] | None = None
) -> Recording:
    recording = Recording(["chip"])
    for seconds, degrees, now in ((30, before, 0), (120, during, 1)):
        if now:
            recording.start_step()
        for _ in range(seconds):
            recording.add({"chip": degrees}, {"cpu": watts[now] if watts else None})
    return recording


@pytest.mark.parametrize(
    ("before", "during", "watts", "passes"),
    [
        # The more power, the more it has to warm.
        (40, 44.5, (30, 230), False),
        (40, 45.5, (30, 230), True),
        (40, 45.5, (30, 600), True),
        (40, 41.5, (10, 60), False),
        (40, 42.5, (10, 60), True),
        # Nothing known, or the load does not show in the power.
        (40, 42.5, None, True),
        (40, 41.5, None, False),
        (40, 40, (20, 20), False),
        # Busy before.
        (70, 70, (90, 95), False),
        (70, 69, (90, 95), True),
        (70, 70, None, False),
        (70, 69, None, True),
    ],
)
def test_how_much_warmer_it_has_to_get(
    before: float, during: float, watts: tuple[float, float] | None, passes: bool
) -> None:
    assert warmed(around(before, during, watts), "cpu", ["chip"]) is passes


def test_a_short_spike_is_no_warmth() -> None:
    recording = Recording(["chip"])
    for degrees in np.full(30, 40.0):
        recording.add({"chip": float(degrees)}, {})
    recording.start_step()
    for second in range(120):
        recording.add({"chip": 60.0 if second == 50 else 40.0}, {})
    assert not warmed(recording, "cpu", ["chip"])
