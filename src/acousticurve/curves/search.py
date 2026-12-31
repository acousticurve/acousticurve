"""The quietest speeds of all fans together that keep every temperature low enough."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linprog

from ..dsp.arrays import Floats
from .effects import CoolingModel
from .speeds import FULL, Speeds, power

_ROUNDING = 1e-6
_SLOWER_WINS = 1e-6
_MOST_TRIES = 60_000
"""Of one more speed for one more fan. A count and not a time, so that every run finds
the same on every PC. Up to 7 fans need far fewer, and then nothing quieter exists."""
_INFEASIBLE = 2


@dataclass(frozen=True, eq=False)
class _Choice:
    percent: float
    power: float
    adds: tuple[float, ...]
    """Degrees, for each load and temperature."""


def quietest_speeds(
    model: CoolingModel,
    speeds: Mapping[str, Speeds],
    held: Mapping[str, float],
    targets: Mapping[str, float],
) -> dict[str, float]:
    """For the fans in speeds; those in held stay as they are.

    Full speed for all if nothing keeps every target. With many fans it may miss the
    very quietest, but what it returns keeps the targets.
    """
    cases = [(load, sensor) for sensor in targets for load in model.constraints(sensor)]
    most = [targets[sensor] + _ROUNDING for _, sensor in cases]
    fans = list(speeds)
    if not fans:
        return {}

    def keeps(percents: Mapping[str, float]) -> bool:
        everything = {**held, **percents}
        return all(
            model.under_load(load, sensor, everything) <= highest
            for (load, sensor), highest in zip(cases, most, strict=True)
        )

    def loudness(percents: Mapping[str, float]) -> float:
        return sum(_power(speeds[fan], p) for fan, p in percents.items())

    best = dict.fromkeys(fans, FULL)
    best_power = loudness(best) if keeps(best) else float("inf")
    # Fans together may do better than the sum says, so what was tested goes first.
    for tested in model.tested_speeds():
        if all(abs(tested[fan] - percent) < 0.5 for fan, percent in held.items()):
            percents = {fan: tested[fan] for fan in fans}
            if all(p in speeds[fan].levels for fan, p in percents.items()):
                total = loudness(percents)
                if total < best_power and keeps(percents):
                    best, best_power = percents, total

    choices = [
        _worth_trying(
            [
                _Choice(
                    p,
                    _power(speeds[fan], p),
                    tuple(model.added(load, sensor, fan, p) for load, sensor in cases),
                )
                for p in speeds[fan].allowed
            ]
        )
        for fan in fans
    ]
    room = [
        highest
        - model.base(load, sensor)
        - sum(model.added(load, sensor, fan, p) for fan, p in held.items())
        for (load, sensor), highest in zip(cases, most, strict=True)
    ]

    def keep(chosen: Sequence[_Choice]) -> bool:
        nonlocal best
        percents = {fan: one.percent for fan, one in zip(fans, chosen, strict=True)}
        if not keeps(percents):
            return False
        best = percents
        return True

    _Search(choices, room, best_power, keep).run()
    return best


def _power(speeds: Speeds, percent: float) -> float:
    # Of two that sound alike the slower one is taken.
    return power(speeds.sounds[percent]) * (1 + _SLOWER_WINS * percent)


class _Search:
    """One choice for each fan, with the least power that fits into the room.

    Each degree of heat gets a price in loudness. The cheapest choices at those prices
    show at once how quiet any answer can be at best, which rules most of them out.
    """

    def __init__(
        self,
        choices: Sequence[Sequence[_Choice]],
        room: Sequence[float],
        best_power: float,
        keep: Callable[[Sequence[_Choice]], bool],
    ) -> None:
        """keep: gets ever quieter answers, and says whether each is good."""
        self._room = room
        self._best = best_power
        self._tries = 0
        self._accept = keep
        self._prices = _prices(choices, room)
        self._possible = self._prices is not None
        prices = self._prices or (0.0,) * len(room)

        def cost(choice: _Choice) -> float:
            return choice.power + sum(
                price * heat for price, heat in zip(prices, choice.adds, strict=True)
            )

        self._sorted = [
            sorted(((cost(c), c) for c in options), key=lambda pair: pair[0])
            for options in choices
        ]
        # The fans whose choice matters most go first.
        self._order = sorted(
            range(len(choices)),
            key=lambda fan: _regret(self._sorted[fan]),
            reverse=True,
        )
        self._spare = sum(p * r for p, r in zip(prices, room, strict=True))
        # What the fans from each one on cost and add at best.
        self._cheapest = [0.0]
        self._coolest = [(0.0,) * len(room)]
        for fan in reversed(self._order):
            self._cheapest.insert(0, self._cheapest[0] + self._sorted[fan][0][0])
            least = np.min([c.adds for c in choices[fan]], axis=0).tolist()
            self._coolest.insert(
                0, tuple(a + b for a, b in zip(self._coolest[0], least, strict=True))
            )

    def run(self) -> None:
        if self._possible:
            self._descend()
            self._from(0, (0.0,) * len(self._room), 0.0, [])

    def _descend(self) -> None:
        """A good answer to begin with: from the coolest choices to quieter ones, each
        time to the one that saves most for the room that it takes."""
        prices = self._prices or ()
        now = [
            min((c for _, c in self._sorted[fan]), key=lambda c: sum(c.adds))
            for fan in self._order
        ]
        warm = [sum(heat) for heat in zip(*(c.adds for c in now), strict=True)]
        if not self._fits(warm):
            return
        while True:
            best: tuple[float, int, _Choice] | None = None
            for at, fan in enumerate(self._order):
                for _, choice in self._sorted[fan]:
                    saves = now[at].power - choice.power
                    if saves <= 0:
                        continue
                    more = [
                        new - old
                        for new, old in zip(choice.adds, now[at].adds, strict=True)
                    ]
                    if not self._fits([w + m for w, m in zip(warm, more, strict=True)]):
                        continue
                    takes = sum(p * m for p, m in zip(prices, more, strict=True))
                    worth = saves - takes
                    if best is None or worth > best[0]:
                        best = worth, at, choice
            if best is None:
                break
            _, at, choice = best
            warm = [
                w + new - old
                for w, new, old in zip(warm, choice.adds, now[at].adds, strict=True)
            ]
            now[at] = choice
        self._keep(now)

    def _from(
        self, at: int, warm: tuple[float, ...], cost: float, chosen: list[_Choice]
    ) -> None:
        if at == len(self._order):
            self._keep(chosen)
            return
        rest = self._coolest[at + 1]
        for own, choice in self._sorted[self._order[at]]:
            self._tries += 1
            # The next ones cost more, so they cannot be better either.
            least = cost + own + self._cheapest[at + 1] - self._spare
            if self._tries > _MOST_TRIES or least >= self._best * (1 - 1e-9):
                return
            now = tuple(map(sum, zip(warm, choice.adds, strict=True)))
            if self._fits(map(sum, zip(now, rest, strict=True))):
                self._from(at + 1, now, cost + own, [*chosen, choice])

    def _fits(self, warm: Iterable[float]) -> bool:
        return all(w <= r for w, r in zip(warm, self._room, strict=True))

    def _keep(self, chosen: Sequence[_Choice]) -> None:
        total = sum(choice.power for choice in chosen)
        if total >= self._best:
            return
        back = sorted(zip(self._order, chosen, strict=True), key=lambda pair: pair[0])
        if self._accept([choice for _, choice in back]):
            self._best = total


def _prices(
    choices: Sequence[Sequence[_Choice]], room: Sequence[float]
) -> tuple[float, ...] | None:
    """What a degree is worth where the room for it is short: the best prices are those
    of the same problem with parts of a choice allowed. None if nothing fits."""
    if not room or not choices:
        return (0.0,) * len(room)
    everything = [choice for options in choices for choice in options]
    scale = max(choice.power for choice in everything) or 1.0
    one_each = np.zeros((len(choices), len(everything)))
    at = 0
    for fan, options in enumerate(choices):
        one_each[fan, at : at + len(options)] = 1
        at += len(options)
    solved = linprog(
        [choice.power / scale for choice in everything],
        A_ub=np.array([choice.adds for choice in everything]).T,
        b_ub=np.array(room),
        A_eq=one_each,
        b_eq=np.ones(len(choices)),
    )
    if solved.status == _INFEASIBLE:
        return None
    if solved.status != 0:
        return (0.0,) * len(room)
    found: Floats = -solved.ineqlin.marginals * scale
    return tuple(np.maximum(found, 0).tolist())


def _regret(options: Sequence[tuple[float, _Choice]]) -> float:
    """What it costs at least to take another than the cheapest."""
    return options[1][0] - options[0][0] if len(options) > 1 else float("inf")


def _worth_trying(options: Sequence[_Choice]) -> list[_Choice]:
    """Quietest first, without those that are louder and yet cool nothing better."""
    kept: list[_Choice] = []
    for option in sorted(options, key=lambda c: (c.power, c.percent)):
        if not any(
            all(k <= o + _ROUNDING for k, o in zip(one.adds, option.adds, strict=True))
            for one in kept
        ):
            kept.append(option)
    return kept
