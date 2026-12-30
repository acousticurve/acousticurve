"""Made-up measurements that the tests of the curve builder share."""

import math
from collections.abc import Callable, Mapping, Sequence

import numpy as np

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
    Load,
    TemperatureLog,
)
from acousticurve.profile.store import Profile

CPU, GPU = "/cpu/0/temperature/0", "/gpu/0/temperature/0"
RAM, RAM2 = "/memory/dimm/0/temperature/0", "/memory/dimm/1/temperature/0"
FRONT, REAR, FLOOR = "/chip/control/0", "/chip/control/1", "/chip/control/2"
NAMES = {CPU: "CPU", GPU: "GPU", RAM: "DIMM #1", RAM2: "DIMM #2"}
FAN_NAMES = {FRONT: "Front intakes", REAR: "Exhaust", FLOOR: "Floor intake"}
TODAY = {**NAMES, **FAN_NAMES}
"""What FanControl calls all of them when the curves are saved."""
PERCENTS = tuple(float(p) for p in range(20, 101, 5))


def count_turns(values: Floats, by: float = 3.0) -> int:
    """How often it changes direction, ignoring changes smaller than by."""
    turns = 0
    direction = 0
    low = high = float(values[0])
    for value in values.tolist():
        low, high = min(low, value), max(high, value)
        if direction >= 0 and value <= high - by:
            turns += direction != 0
            direction, low = -1, value
        elif direction <= 0 and value >= low + by:
            turns += direction != 0
            direction, high = 1, value
    return turns


def sound(
    fan: str,
    *,
    loud: float = -40,
    bad: Sequence[tuple[float, float]] = (),
    stops_below: float = 0,
    signal: bool = True,
    percents: Sequence[float] = PERCENTS,
) -> FanResult:
    """Louder with speed, by 50 dB for ten times the speed, as fans are."""
    steps = [
        StepResult(
            p,
            (p * 15 if p >= stops_below else 0) if signal else None,
            loud + 50 * math.log10(p / 100),
            1,
            False,
            True,
            [],
            [],
        )
        for p in percents
    ]
    ranges = [BadRange(low, high, None, None) for low, high in bad]
    return FanResult(FAN_NAMES[fan], fan, steps, [], ranges, [], [], [])


def profile(*fans: FanResult) -> Profile:
    return Profile("Desk microphone", "desk", "exclusive", None, [*fans])


type Heat = Callable[[Mapping[str, float]], Mapping[str, float]]
"""From the speed of every fan to every temperature."""


def warmer(percent: float, degrees: float) -> float:
    """What a fan leaves of the most it can cool, from full speed to 25%."""
    return degrees * (1 / percent - 1 / 100) / (1 / 25 - 1 / 100)


def one_at_a_time(
    heat: Heat, fans: Sequence[str], loads: tuple[Load, ...] = ("cpu", "gpu", "ram")
) -> list[CoolingStep]:
    settings = [{fan: 50.0 for fan in fans}]
    settings += [{**settings[0], fan: p} for fan in fans for p in (25.0, 100.0)]
    return [CoolingStep(loads, s, heat(s), settled=True) for s in settings]


def steady(level: float, seconds: int = 3600) -> Floats:
    values: Floats = np.full(seconds, level, dtype=np.float64)
    return values


def spiky(level: float) -> Floats:
    """Short spikes of about 20 degrees, some 40 s apart."""
    rng = np.random.default_rng(1)
    values = steady(level)
    at = 10
    while at < 3500:
        values[at : at + 4] += 20 * rng.uniform(0.5, 1.5)
        at += int(40 * rng.uniform(0.5, 1.5))
    return values


def chip_rise(start: float, sudden: float = 25, slow: float = 15) -> Floats:
    t: Floats = np.maximum(np.arange(900.0) - 20, 0)
    rise: Floats = sudden * (1 - np.exp(-t / 1.5)) + slow * (1 - np.exp(-t / 200))
    return start + rise


def cooling(
    steps: Sequence[CoolingStep],
    limits: Mapping[str, float],
    everyday: Mapping[str, Floats] | None = None,
    names: Mapping[str, str] = NAMES,
    left_out: Sequence[LeftOutStep] = (),
    *,
    has_gpu: bool | None = False,
) -> CoolingResult:
    """Calm chips and slow memory, unless everyday says otherwise. has_gpu: False needs
    nothing about one, and most tests are about something else."""
    logs = {CPU: steady(45), GPU: steady(40), RAM: steady(38), RAM2: steady(38)}
    rises = {
        CPU: chip_rise(45),
        GPU: chip_rise(40),
        RAM: chip_rise(38, sudden=0, slow=12),
        RAM2: chip_rise(38, sudden=0, slow=12),
    }
    fans = dict.fromkeys(fan for step in steps for fan in step.percents)
    loads = dict.fromkeys(step.loads for step in steps)
    return CoolingResult(
        CoolingTestPlan(tuple(fans), tuple(loads)),
        FAN_NAMES,
        names,
        limits,
        steps,
        TemperatureLog(1, {**logs, **(everyday or {})}),
        [TemperatureLog(1, rises)],
        left_out,
        has_gpu=has_gpu,
    )
