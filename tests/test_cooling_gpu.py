"""No cooling test goes on for a PC whose separate GPU it cannot see under load."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import override

import pytest
from cooling_pc import FANS, PARTS, FakeMeter, Part, SimulatedPC

from acousticurve.curves.sensors import gpu_was_seen
from acousticurve.fancontrol.model import Temperature
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
    GpuTrouble,
)
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan, Load

PLAN = CoolingTestPlan.quick(tuple(FANS), everyday_s=60)
BOTH = replace(PLAN, loads=(("cpu",), ("gpu",)))
UNMEASURED = " showed no temperature when the test began, so it was not measured."
LIMITS = {"cpu": 90.0, "gpu": 85.0, "ram": 80.0}
WITHOUT = {key: part for key, part in PARTS.items() if key != "gpu"}
IN_CPU = "/gpu-amd/0/temperature/0"
WITH_BOTH = {
    **PARTS,
    IN_CPU: Part("AMD Radeon(TM) Graphics GPU Core", {}, {"cpu": 30}, {}),
}
"""The GPU in the CPU is as warm as that, and a card is beside it."""


def run(
    pc: SimulatedPC,
    plan: CoolingTestPlan = PLAN,
    *,
    limits: Mapping[str, float] = LIMITS,
    earlier: CoolingResult | None = None,
    tell: Callable[[CoolingProgress], None] = lambda progress: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> CoolingResult:
    test = CoolingTest(
        pc,
        pc,
        plan,
        {sensor: limit for sensor, limit in limits.items() if sensor in pc.parts},
        pc.clock,
        pc.sleep,
        FakeMeter(),
        earlier=earlier,
        has_gpu=pc.has_gpu,
    )
    return test.run(tell, cancelled)


def refused(
    pc: SimulatedPC,
    why: GpuTrouble,
    plan: CoolingTestPlan = PLAN,
    earlier: CoolingResult | None = None,
) -> str:
    """Before anything of the test began. The text says why."""
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        run(pc, plan, earlier=earlier, tell=lambda now: seen.append(now.stage))
    error = caught.value
    assert (error.ended_by, error.gpu) == ("gpu", why)
    assert error.fans_back and error.ended == str(error)
    assert error.result is None or earlier is not None
    assert not [event for event in pc.events if event.startswith("begin")]
    assert {*seen} <= {"checking", "restoring"}
    assert not pc.active
    return str(error)


@pytest.mark.parametrize("has_gpu", [True, None])
def test_a_gpu_that_fancontrol_does_not_read(has_gpu: bool | None) -> None:
    said = refused(SimulatedPC(parts=WITHOUT, has_gpu=has_gpu), "not-listed")
    assert "GPU, NvAPI or ADLX" in said
    assert ("could not find out" in said) is (has_gpu is None)


def test_a_gpu_that_shows_nothing_even_when_it_is_awake() -> None:
    pc = SimulatedPC(missing={"gpu"})
    assert "shows no temperature of your GPU" in refused(pc, "no-value")
    assert "start gpu" in pc.events


def test_a_gpu_that_sleeps_is_woken() -> None:
    pc = SimulatedPC(card_sleeps=True)
    result = run(pc)
    assert result.has_gpu is True and gpu_was_seen(result)
    assert not result.notes


def test_a_gpu_that_does_not_wake_up_again_after_normal_use() -> None:
    pc = SimulatedPC(card_sleeps=True)

    def lose(now: CoolingProgress) -> None:
        if now.stage == "everyday":
            pc.missing = {"gpu"}

    with pytest.raises(CoolingTestError) as caught:
        run(pc, tell=lose)
    assert (caught.value.ended_by, caught.value.gpu) == ("gpu", "no-value")
    assert pc.events.count("begin 100") == 1, "only the trial before normal use"


@pytest.mark.parametrize("has_gpu", [True, None])
def test_a_pc_without_a_gpu_load(has_gpu: bool | None) -> None:
    pc = SimulatedPC(can=["cpu", "ram"], has_gpu=has_gpu)
    assert "Update your GPU driver" in refused(pc, "no-load")
    assert not pc.events or pc.events == ["stop", "end"]


class BrokenLoad(SimulatedPC):
    """wgpu finds the card, but the work on it ends with an error."""

    crashes = True

    @override
    def running(self) -> bool:
        return super().running() and not (self.crashes and "gpu" in self.active)


@pytest.mark.parametrize("asleep", [True, False])
def test_a_gpu_load_that_crashes(asleep: bool) -> None:
    assert "driver" in refused(BrokenLoad(card_sleeps=asleep), "no-load")


def test_the_try_does_not_keep_a_warm_pc_from_starting() -> None:
    """It may be 60 °C at the start, is 54 °C, and gets 7 °C warmer by the try."""
    warm = replace(PARTS["gpu"], chip={"gpu": 20}, cooler={}, always=32)
    pc = SimulatedPC(parts={**PARTS, "gpu": warm}, guard_band_c=None)
    result = run(pc, replace(PLAN, everyday_s=0), limits={**LIMITS, "gpu": 70.0})
    assert gpu_was_seen(result)
    assert pc.events[:3] == ["start gpu", "stop", "begin 100"]


def test_a_gpu_load_that_cannot_start() -> None:
    class Unable(SimulatedPC):
        @override
        def start(self, shares: object, seconds: float, cores: int = 0) -> None:
            raise OSError("no more processes")

    assert "driver" in refused(Unable(), "no-load")


def test_a_gpu_load_that_does_nothing_beside_the_others() -> None:
    """It works while it is tried alone, but gets no time once the CPU is busy too."""
    pc = SimulatedPC()

    def starve() -> None:
        pc.stuck = {"gpu": pc.room + 1} if "cpu" in pc.active else {}

    pc.on_read = starve
    pc.power = lambda source: 90.0 if source == "cpu" else 41.0 if pc.active else 39.0
    with pytest.raises(CoolingTestError) as caught:
        run(pc, replace(PLAN, everyday_s=0))
    assert (caught.value.ended_by, caught.value.gpu) == ("gpu", "no-load")
    assert "hardly drew more power" in str(caught.value)
    assert caught.value.fans_back and not pc.active


def test_a_gpu_whose_temperature_is_lost_under_load() -> None:
    pc = SimulatedPC()

    def lose(now: CoolingProgress) -> None:
        if now.stage == "step":
            pc.missing = {"gpu"}

    with pytest.raises(CoolingTestError, match="no longer shows a value") as caught:
        run(pc, tell=lose)
    error = caught.value
    assert (error.ended_by, error.gpu) == ("gpu", "lost")
    assert error.result is not None and error.fans_back


@pytest.mark.parametrize("missing", [set[str](), {"gpu"}])
def test_the_gpu_in_the_cpu_does_not_stand_for_the_card(missing: set[str]) -> None:
    parts = {**WITHOUT, IN_CPU: WITH_BOTH[IN_CPU]} if not missing else WITH_BOTH
    pc = SimulatedPC(parts=parts, missing=missing)
    refused(pc, "no-value" if missing else "not-listed")


def test_the_gpu_in_the_cpu_does_not_prove_that_the_load_warms_the_card() -> None:
    pc = SimulatedPC(parts=WITH_BOTH, stuck={"gpu": 41.0})
    with pytest.raises(CoolingTestError, match="Graphics card did not heat up"):
        run(pc)


def test_the_gpu_in_the_cpu_does_not_let_the_card_sleep_under_load() -> None:
    pc = SimulatedPC(parts=WITH_BOTH)

    def lose(now: CoolingProgress) -> None:
        if now.stage == "step":
            pc.missing = {"gpu"}

    with pytest.raises(CoolingTestError) as caught:
        run(pc, tell=lose)
    assert caught.value.gpu == "lost"


def test_a_pc_without_a_separate_gpu_needs_none() -> None:
    pc = SimulatedPC(parts=WITHOUT, can=["cpu", "ram"], has_gpu=False)
    result = run(pc)
    assert result.has_gpu is False and result.plan.loads == (("cpu", "ram"),)
    assert gpu_was_seen(result)
    pc = SimulatedPC(parts=WITHOUT, has_gpu=False)
    assert any("GPU load was skipped" in note for note in run(pc).notes)


def test_a_gpu_load_that_is_too_much_ends_the_test() -> None:
    """The other loads would take hours, and no curves could come of it."""
    hot = replace(PARTS["gpu"], chip={"gpu": 20}, cooler={"gpu": 200})
    pc = SimulatedPC(parts={**PARTS, "gpu": hot}, guard_band_c=None)
    plan = replace(BOTH, loads=(("gpu",), ("cpu",)))
    with pytest.raises(CoolingTestError, match="could not be tested under") as caught:
        run(pc, plan)
    error = caught.value
    assert (error.ended_by, error.gpu) == ("heat", None)
    assert "start cpu" not in pc.events
    assert error.result is not None and ("gpu",) in error.result.plan.loads
    pc = SimulatedPC(parts={**PARTS, "gpu": hot}, guard_band_c=None, has_gpu=False)
    assert run(pc, plan).plan.loads == (("cpu",),)


def stopped_at_the_end(pc: SimulatedPC, plan: CoolingTestPlan) -> CoolingResult:
    seen: list[str] = []
    with pytest.raises(CoolingTestError) as caught:
        run(
            pc,
            plan,
            tell=lambda now: seen.append(now.stage),
            cancelled=lambda: "repeat" in seen,
        )
    assert caught.value.result is not None and caught.value.gpu is None
    return caught.value.result


def test_an_earlier_test_without_the_gpu_does_not_go_on() -> None:
    before = stopped_at_the_end(SimulatedPC(parts=WITHOUT, has_gpu=False), PLAN)
    assert "Start a new cooling test" in refused(
        SimulatedPC(), "not-in-test", before.plan, before
    )
    # It ran the load, but had no temperature of the card.
    whole = replace(before, plan=replace(before.plan, loads=PLAN.loads))
    whole = replace(
        whole,
        steps=[replace(step, loads=PLAN.loads[0]) for step in whole.steps],
        names={**whole.names, "gpu": "Graphics card"},
        limits={**whole.limits, "gpu": 85.0},
        notes=[f"Graphics card{UNMEASURED}"],
    )
    refused(SimulatedPC(), "not-in-test", whole.plan, whole)


@pytest.mark.parametrize("known", [True, False])
def test_what_was_known_before_stays_if_windows_cannot_tell(known: bool) -> None:
    before = stopped_at_the_end(SimulatedPC(has_gpu=known), PLAN)
    after = run(SimulatedPC(has_gpu=None), before.plan, earlier=before)
    assert after.has_gpu is known


def test_an_answer_that_is_not_known_is_kept_as_that() -> None:
    result = run(SimulatedPC(has_gpu=None))
    assert result.has_gpu is None and gpu_was_seen(result)


@pytest.mark.parametrize("has_gpu", [True, None])
@pytest.mark.parametrize("loads", [("cpu",), ("cpu", "ram")])
def test_a_result_without_the_gpu_under_load(
    has_gpu: bool | None, loads: tuple[Load, ...]
) -> None:
    pc = SimulatedPC(parts=WITHOUT, has_gpu=False)
    result = run(pc, replace(PLAN, loads=(loads,)))
    assert not gpu_was_seen(replace(result, has_gpu=has_gpu))


def test_the_gpu_in_the_cpu_was_not_the_one_to_see() -> None:
    parts = {**WITHOUT, IN_CPU: replace(WITH_BOTH[IN_CPU], cooler={"gpu": 30})}
    result = run(SimulatedPC(parts=parts, has_gpu=False))
    assert gpu_was_seen(result)
    assert not gpu_was_seen(replace(result, has_gpu=None))


def test_fancontrols_name_of_the_card_counts_not_the_users() -> None:
    class Renamed(SimulatedPC):
        @override
        def temperatures(self) -> list[Temperature]:
            return [
                replace(t, name="My GPU", device="AMD Radeon(TM) Graphics")
                if t.identifier == IN_CPU
                else t
                for t in super().temperatures()
            ]

    refused(Renamed(parts={**WITHOUT, IN_CPU: WITH_BOTH[IN_CPU]}), "not-listed")
