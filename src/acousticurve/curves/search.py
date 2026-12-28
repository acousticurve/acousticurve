"""The quietest speeds of all fans together that keep every temperature low enough."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from ..dsp.arrays import Floats
from .effects import CoolingModel
from .speeds import FULL, Speeds, power

_ROUNDING = 1e-6


@dataclass(frozen=True, eq=False)
class _Choice:
    percent: float
    power: float
    adds: Floats
    """Degrees, for each load and temperature."""


def quietest_speeds(
    model: CoolingModel,
    speeds: Mapping[str, Speeds],
    held: Mapping[str, float],
    targets: Mapping[str, float],
) -> dict[str, float]:
    """For the fans in speeds; those in held stay as they are.

    Full speed for all if nothing keeps every target.
    """
    cases = [(load, sensor) for sensor in targets for load in model.constraints(sensor)]
    most: Floats = np.array([targets[sensor] for _, sensor in cases], dtype=np.float64)

    def temperatures(percents: Mapping[str, float]) -> Floats:
        everything = {**held, **percents}
        values = [model.under_load(load, s, everything) for load, s in cases]
        return np.array(values, dtype=np.float64)

    def added(fan: str, percent: float) -> Floats:
        values = [model.added(load, sensor, fan, percent) for load, sensor in cases]
        return np.array(values, dtype=np.float64)

    fans = list(speeds)
    choices = [
        _worth_trying(
            [
                _Choice(p, power(speeds[fan].levels[p]), added(fan, p))
                for p in speeds[fan].allowed
            ]
        )
        for fan in fans
    ]
    fixed = np.array(
        [model.base(load, sensor) for load, sensor in cases], dtype=np.float64
    )
    for fan, percent in held.items():
        fixed = fixed + added(fan, percent)

    # What the fans from each one on can do at best.
    coolest: list[Floats] = [np.zeros(len(cases))]
    softest = [0.0]
    for options in reversed(choices):
        coolest.insert(0, coolest[0] + np.min([c.adds for c in options], axis=0))
        softest.insert(0, softest[0] + min(c.power for c in options))

    best = dict.fromkeys(fans, FULL)
    best_power = float("inf")

    def loudness(percents: Mapping[str, float]) -> float:
        return sum(power(speeds[fan].levels[p]) for fan, p in percents.items())

    def consider(percents: dict[str, float]) -> None:
        nonlocal best, best_power
        total = loudness(percents)
        if total < best_power and np.all(temperatures(percents) <= most + _ROUNDING):
            best, best_power = percents, total

    # Fans together may do better than the sum says, so what was tested goes first.
    for tested in model.tested_speeds():
        if all(abs(tested[fan] - percent) < 0.5 for fan, percent in held.items()):
            percents = {fan: tested[fan] for fan in fans}
            if all(p in speeds[fan].levels for fan, p in percents.items()):
                consider(percents)

    def search(at: int, warm: Floats, loud: float, percents: dict[str, float]) -> None:
        if loud + softest[at] >= best_power:
            return
        if np.any(warm + coolest[at] > most + _ROUNDING):
            return
        if at == len(fans):
            consider(percents)
            return
        for choice in choices[at]:
            search(
                at + 1,
                warm + choice.adds,
                loud + choice.power,
                {**percents, fans[at]: choice.percent},
            )

    search(0, fixed, 0.0, {})
    return best


def _worth_trying(options: Sequence[_Choice]) -> list[_Choice]:
    """Quietest first, without those that are louder and yet cool nothing better."""
    kept: list[_Choice] = []
    for option in sorted(options, key=lambda c: (c.power, c.percent)):
        if not any(np.all(k.adds <= option.adds + _ROUNDING) for k in kept):
            kept.append(option)
    return kept
