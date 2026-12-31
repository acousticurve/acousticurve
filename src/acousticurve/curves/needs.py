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
_MAY_COOL = 0.4
"""Times what is noticeable. A fan that did less for a part in the test is no help."""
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
    """The fans that cool it noticeably, with those above."""
    helps: frozenset[str] = frozenset()
    """The fans that run at full speed a little above the limit: with those, all that
    may cool it. Never empty."""

    def __post_init__(self) -> None:
        if not self.helps:
            object.__setattr__(self, "helps", self.cools)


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
        # Only fans that cool it make up for what chance may hide.
        spare = True
        while (speeds := self._quietest(follow, spare=spare)) is None:
            # Many fans that each cool a little can still be what a part needs.
            left = [fan for fan in self._choices if fan not in follow]
            if not left:
                speeds = {**self._joint}
                break
            follow.add(max(left, key=most.__getitem__))
            spare = False
        while small := [
            fan
            for fan, percent in speeds.items()
            if fan not in wanted and self._gains(fan, percent) < 1
        ]:
            least = min(small, key=lambda fan: self._gains(fan, speeds[fan]))
            without = self._quietest(follow - {least}, spare=spare)
            if without is None:
                wanted.add(least)
            else:
                follow.remove(least)
                speeds = without
        faster = {f: p for f, p in speeds.items() if p > self._quiet[f]}
        cools |= faster.keys()
        helps = cools | {fan for fan, times in most.items() if times >= _MAY_COOL}
        # Fans can cool a part together of which none does so noticeably by itself.
        return Need(faster, frozenset(cools), frozenset(helps or self._joint))

    def _most(self, fan: str) -> float:
        """1 or more if it cools this part noticeably."""
        effects = [
            self._model.effect(fan, sensor, self._quiet[fan])
            for sensor in self._allowed
        ]
        if any(effect.too_warm for effect in effects):
            return math.inf
        return max(effect.times_noticeable for effect in effects)

    def _gains(self, fan: str, percent: float) -> float:
        return _times_noticeable(
            self._model, self._allowed, fan, self._quiet[fan], percent
        )

    def _quietest(
        self, follow: Collection[str], *, spare: bool
    ) -> dict[str, float] | None:
        """None if these fans are not enough, with all others at their quiet speeds.

        spare: each of the others may cool it a bit more than was measured, by chance.
        These fans make up for that, as far as the joint speeds go."""
        others = {f: p for f, p in self._quiet.items() if f not in follow}
        held = {**self._held, **others}
        choices = {fan: self._choices[fan] for fan in self._choices if fan in follow}
        fastest = {fan: self._joint[fan] for fan in choices}
        if not self._cool_enough({**held, **fastest}):
            return None
        slower = sum(percent < self._joint[fan] for fan, percent in others.items())
        times = math.sqrt(slower) if spare else 0.0
        allowed = {
            sensor: most - times * self._model.noticeable_c(sensor)
            for sensor, most in self._allowed.items()
        }
        found = quietest_speeds(self._model, choices, held, allowed)
        enough = self._cool_enough({**held, **found}, times)
        capped = all(percent <= fastest[fan] for fan, percent in found.items())
        return found if enough and capped else fastest

    def _cool_enough(self, percents: Mapping[str, float], times: float = 0) -> bool:
        """By this many times what is noticeable."""
        return all(
            self._model.temperature(sensor, percents)
            <= most - times * self._model.noticeable_c(sensor) + _ROUNDING
            for sensor, most in self._allowed.items()
        )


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
        reached = [need.speeds.get(fan, quiet[fan]) for need in found.values()]
        fastest = max(reached, default=percent)
        if fastest >= percent:
            continue
        cooled = [part for part, need in found.items() if fan in need.cools]
        most = max(
            cooled,
            key=lambda part: _times_noticeable(model, part, fan, fastest, percent),
            default=None,
        )
        # If it cools none noticeably, a check showed that all fans have to help. Nobody
        # knows which part that was for.
        for part in found if most is None else [most]:
            need = found[part]
            speeds = {**need.speeds, fan: percent}
            found[part] = Need(speeds, need.cools | {fan}, need.helps | {fan})
    return found


def _times_noticeable(
    model: CoolingModel, sensors: Collection[str], fan: str, slow: float, fast: float
) -> float:
    return max(
        model.times_noticeable(fan, sensor, slow, fast)
        for sensor in sensors
        if sensor in model.sensors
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
