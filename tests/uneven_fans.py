"""Simulated fans whose speed is not proportional to the percent, as most real ones."""

from collections.abc import Callable
from dataclasses import replace
from functools import cache

import numpy as np
from synth import RATE, fan_audio

from acousticurve.analysis import FanResult, Recording, Step, analyse_fan, record

PERCENTS = tuple(float(p) for p in range(20, 101, 5))

type Shape = Callable[[float], float]
"""From percent to the share of full speed."""


def floor(lowest: float) -> Shape:
    return lambda percent: max(percent, lowest) / 100


def flat_from(highest: float) -> Shape:
    return lambda percent: min(percent, highest) / 100


def power(exponent: float) -> Shape:
    return lambda percent: (percent / 100) ** exponent


def starts_at(lowest: float) -> Shape:
    return lambda percent: percent / 100 if percent >= lowest else 0


def by_voltage(percent: float) -> float:
    """Too little voltage does not turn it."""
    return (percent - 20) / 80 if percent >= 40 else 0


def with_a_base(percent: float) -> float:
    return 0.3 + 0.7 * percent / 100


SHAPES: dict[str, Shape] = {
    "floor at 20 %": floor(20),
    "floor at 30 %": floor(30),
    "floor at 40 %": floor(40),
    "floor at 50 %": floor(50),
    "flat from 65 %": flat_from(65),
    "flat from 80 %": flat_from(80),
    "flat from 90 %": flat_from(90),
    "percent^0.7": power(0.7),
    "percent^0.8": power(0.8),
    "percent^0.9": power(0.9),
    "percent^1.1": power(1.1),
    "percent^1.3": power(1.3),
    "starts at 35 %": starts_at(35),
    "DC, still below 40 %": by_voltage,
}
TWO_FANS = "two unequal fans"
TWINS = "two like fans"
ALL = (*SHAPES, TWO_FANS, TWINS)

_MODELS = ((1500, 9), (1350, 7), (1800, 11), (1150, 9))
"""Full speed and blades."""


@cache
def _recording(
    turning: tuple[tuple[float, int], ...], seed: int, *, hums: bool, gain: float = 1
) -> Recording:
    """turning: the rpm and blades of each fan. The first one may hum."""
    sound = fan_audio(0, seed=seed)
    for number, (rpm, blades) in enumerate(turning):
        sound += gain * fan_audio(
            rpm,
            seed=100 * (number + 1) + seed,
            blades=blades,
            bumps={1: 15.0} if hums and number == 0 else {},
        )
    return record(sound, RATE)


def room() -> Recording:
    return _recording((), 99, hums=False)


def analyse_uneven(
    name: str,
    *,
    signal: bool,
    hums_at: tuple[float, ...] = (),
    seed: int = 0,
    gain: float = 1,
) -> FanResult:
    """As the sound test does it: a tone that nothing explains is recorded again.

    signal: whether FanControl shows the speed. gain: below 1, the fan is quieter.
    """
    full, blades = _MODELS[seed % len(_MODELS)]

    def take(i: int, number: int) -> Step:
        percent = PERCENTS[i]
        # No fan holds its speed exactly.
        drift = np.random.default_rng([seed, number, i]).normal(1, 0.003)
        rpm = full * SHAPES.get(name, power(1))(percent) * drift
        turning = [(rpm, blades)] if rpm else []
        if name == TWO_FANS:
            turning.append((0.8 * full * with_a_base(percent), blades - 2))
        if name == TWINS:
            turning.append((1.045 * rpm, blades))
        heard = _recording(
            tuple(turning),
            1000 * (2 * seed + number) + i,
            hums=percent in hums_at,
            gain=gain,
        )
        return Step(percent, float(round(rpm)) if signal else None, heard)

    steps = [take(i, 0) for i in range(len(PERCENTS))]
    result = analyse_fan(name, None, steps, room(), room())
    doubtful = {i for tone in result.fixed for i in tone.steps}
    for i in doubtful:
        steps[i] = replace(steps[i], repeat=take(i, 1).recording)
    return analyse_fan(name, None, steps, room(), room()) if doubtful else result
