"""Which fans each part needs by itself, and how fast.

Under the load of the test every part is hot at once. In use that is rare, so a fan only
speeds up for a part that it cools, and only as far as this part needs it.
"""

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from .effects import CoolingModel
from .search import quietest_speeds
from .speeds import FULL, Speeds

_ROUNDING = 1e-3
_NEVER_DB = 200.0
"""So loud that a search takes any other speed first."""

type Part = tuple[str, ...]
"""Its sensors."""


@dataclass(frozen=True)
class Need:
    speeds: Mapping[str, float]
    """Of the fans that speed up for this part, where it is at its limit. All others
    can stay at their quiet speed."""
    cools: frozenset[str]
    """The fans that cool it noticeably, with those above. Above the limit only these
    help."""


def find_needs(
    model: CoolingModel,
    choices: Mapping[str, Speeds],
    quiet: Mapping[str, float],
    held: Mapping[str, float],
    targets: Mapping[str, float],
    joint: Mapping[str, float],
    parts: Sequence[Part],
) -> dict[Part, Need]:
    """For each part that has a target.

    choices: the speeds that the fans can have under load. quiet: those without any.
    held: the fans that no curve controls. joint: the speeds that keep every target with
    all parts hot at once. No part gets more than those, and each fan gets as much for
    at least one part that it cools.
    """
    found: dict[Part, Need] = {}
    for part in parts:
        # Where the joint speeds were confirmed, they are enough whatever is calculated.
        allowed = {
            sensor: max(targets[sensor], model.temperature(sensor, {**held, **joint}))
            for sensor in part
            if sensor in targets
        }
        if allowed:
            alone = _Alone(model, choices, quiet, held, allowed, joint)
            found[part] = alone.need()
    return _up_to(joint, found, model, quiet)


class _Alone:
    """One part that is hot while nothing else asks for faster fans."""

    def __init__(
        self,
        model: CoolingModel,
        choices: Mapping[str, Speeds],
        quiet: Mapping[str, float],
        held: Mapping[str, float],
        allowed: Mapping[str, float],
        joint: Mapping[str, float],
    ) -> None:
        self._model = model
        self._quiet = {fan: quiet[fan] for fan in joint}
        self._held = held
        self._allowed = allowed
        self._joint = joint
        self._choices = {
            fan: _no_faster(one, joint[fan])
            for fan, one in choices.items()
            if fan in joint
        }

    def need(self) -> Need:
        most = {fan: self._most(fan) for fan in self._joint}
        cools = {fan for fan, times in most.items() if times >= 1}
        follow = {fan for fan in cools if fan in self._choices}
        wanted: set[str] = set()
        while (speeds := self._quietest(follow)) is None:
            # Many fans that each cool a little can still be what a part needs.
            left = [fan for fan in self._choices if fan not in follow]
            if not left:
                speeds = {**self._joint}
                break
            follow.add(max(left, key=most.__getitem__))
        while small := [
            fan
            for fan, percent in speeds.items()
            if fan not in wanted and self._gains(fan, percent) < 1
        ]:
            least = min(small, key=lambda fan: self._gains(fan, speeds[fan]))
            without = self._quietest(follow - {least})
            if without is None:
                wanted.add(least)
            else:
                follow.remove(least)
                speeds = without
        faster = {f: p for f, p in speeds.items() if p > self._quiet[f]}
        return Need(faster, frozenset(cools | faster.keys()))

    def _most(self, fan: str) -> float:
        if any(
            self._quiet[fan] < self._model.slowest_safe(fan, sensor)
            for sensor in self._allowed
        ):
            return math.inf
        # What is estimated for slower speeds would only make chance look bigger.
        slowest = max(self._quiet[fan], self._model.slowest_measured(fan))
        return _times_noise(self._model, self._allowed, fan, slowest, FULL)

    def _gains(self, fan: str, percent: float) -> float:
        return _times_noise(self._model, self._allowed, fan, self._quiet[fan], percent)

    def _quietest(self, follow: Collection[str]) -> dict[str, float] | None:
        """None if these fans are not enough, with all others at their quiet speeds."""
        others = {f: p for f, p in self._quiet.items() if f not in follow}
        held = {**self._held, **others}
        choices = {fan: self._choices[fan] for fan in self._choices if fan in follow}
        found = quietest_speeds(self._model, choices, held, self._allowed)
        everything = {**held, **found}
        kept = all(
            self._model.temperature(sensor, everything) <= most + _ROUNDING
            for sensor, most in self._allowed.items()
        )
        capped = all(percent <= self._joint[fan] for fan, percent in found.items())
        return found if kept and capped else None


def _up_to(
    joint: Mapping[str, float],
    found: dict[Part, Need],
    model: CoolingModel,
    quiet: Mapping[str, float],
) -> dict[Part, Need]:
    """With all parts hot, the fans run as fast as was calculated, or confirmed, for
    that. A fan that no part needs so fast by itself does so for the one that gains
    most."""
    for fan, percent in joint.items():
        cooled = [part for part, need in found.items() if fan in need.cools]
        reached = [found[part].speeds.get(fan, quiet[fan]) for part in cooled]
        if not cooled or max(reached) >= percent:
            continue
        most = max(
            cooled, key=lambda part: _times_noise(model, part, fan, max(reached), FULL)
        )
        need = found[most]
        found[most] = replace(need, speeds={**need.speeds, fan: percent})
    return found


def _times_noise(
    model: CoolingModel, sensors: Collection[str], fan: str, slow: float, fast: float
) -> float:
    """How much cooler any of these gets with this fan at the faster speed, compared
    with the smallest difference that the test can tell from chance."""
    return max(
        (model.added(load, sensor, fan, slow) - model.added(load, sensor, fan, fast))
        / model.noticeable_c(sensor)
        for sensor in sensors
        if sensor in model.sensors
        for load in model.constraints(sensor)
    )


def _no_faster(speeds: Speeds, percent: float) -> Speeds:
    levels = {p: db for p, db in speeds.levels.items() if p <= percent}
    allowed = tuple(sorted(levels)) or (percent,)
    levels = levels or {percent: speeds.levels[FULL]}
    sounds = {p: speeds.sounds.get(p, db) for p, db in levels.items()}
    # Where nothing is enough, the search answers with full speed.
    return replace(
        speeds,
        allowed=allowed,
        levels={FULL: speeds.levels[FULL], **levels},
        sounds={FULL: _NEVER_DB, **sounds},
    )
