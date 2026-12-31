"""Results of the cooling test for the tests of its page, without a PC."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np

from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    HeatSource,
    Load,
    TemperatureLog,
)

CPU, GPU = "/amdcpu/0/temperature/0", "/gpu-nvidia/0/temperature/0"
FANS = {"a": "Exhaust", "b": "Intake"}
SENSORS = {CPU: "CPU Package", GPU: "GPU Core"}
LIMITS = {CPU: 85.0, GPU: 80.0}
EVERYTHING: tuple[Load, ...] = ("cpu", "gpu", "ram")
FULL_C = {CPU: 70.0, GPU: 65.0}
POWER: Mapping[HeatSource, float] = {"cpu": 120.0, "gpu": 200.0}
NOTHING = TemperatureLog(1.0, {})
RISE = TemperatureLog(1.0, {s: np.linspace(40, c, 60) for s, c in FULL_C.items()})
"""Every load warmed what it is for."""


def full(extra: float = 0.0, *, loads: tuple[Load, ...] = EVERYTHING) -> CoolingStep:
    warm = {s: c + extra for s, c in FULL_C.items()}
    speeds = dict.fromkeys(FANS, 100.0)
    return CoolingStep(loads, speeds, warm, True, power_w=POWER)


def slower(
    fan: str,
    warmer: Mapping[str, float],
    percent: float = 40.0,
    *,
    loads: tuple[Load, ...] = EVERYTHING,
) -> CoolingStep:
    """warmer: by how much, for each temperature."""
    return CoolingStep(
        loads,
        dict.fromkeys(FANS, 100.0) | {fan: percent},
        {s: c + warmer.get(s, 0.0) for s, c in FULL_C.items()},
        True,
        fan=fan,
        asked=percent,
        power_w=POWER,
    )


EXHAUST = slower("a", {CPU: 6.2, GPU: 0.3})
INTAKE = slower("b", {CPU: 0.4, GPU: -0.2})


def result_of(
    *steps: CoolingStep, notes: Sequence[str] = (), plan: CoolingTestPlan | None = None
) -> CoolingResult:
    return CoolingResult(
        plan or CoolingTestPlan.quick(tuple(FANS)),
        FANS,
        SENSORS,
        LIMITS,
        steps,
        NOTHING,
        (RISE,),
        notes=notes,
        has_gpu=True,
    )


WHOLE = result_of(full(), EXHAUST, INTAKE, full())
CHECKED = replace(
    WHOLE,
    checks=[
        CoolingStep(EVERYTHING, {"a": 55.0, "b": 30.0}, {CPU: 82.0, GPU: 70.0}, True)
    ],
    checked={"a": 55.0, "b": 30.0},
    up_to_limits=True,
)
HALF = result_of(full(), EXHAUST, notes=["The test did not finish. Something."])
CALM = TemperatureLog(1.0, {CPU: np.full(60, 45.0)})
