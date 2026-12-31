"""Tries the calculated speeds together, before anything is saved.

The cooling test slows one fan at a time further than the others. Fans that share an
airflow can do more together than the sum says, so the speeds that come out of it can be
too slow.
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import replace

from ..limits import FITS_C
from ..measure.cooling_model import CoolingResult
from ..profile.store import Profile
from .basis import find_basis
from .effects import MATTERS_C
from .search import quietest_speeds
from .speeds import FULL, Speeds, at_least, next_from, total_level

MOST_ROUNDS = 4
_MOST_ON_FEW = 3
_TOO_HOT_C = 5.0
"""How far over its limit a part would have got that made a round end: a guess, as
that round ended early."""


class CurveCheck:
    """Says which speeds to try next. The measuring is somebody else's.

    Fans only get faster from round to round. With each check as one more measurement
    for the model, the search would find ever slower speeds that look good.
    """

    def __init__(
        self,
        profile: Profile,
        cooling: CoolingResult,
        config: Mapping[str, object] | None = None,
    ) -> None:
        """config: the user's own. Without it, a fan may be tried at a speed that is
        below its Start % or that the user skips, and gets a faster one in its curve."""
        self._basis = find_basis(profile, cooling, config)
        self._limits = {s: cooling.limits[s] for s in self._basis.sensors}
        self._highest = self._basis.confirms_below()
        self._targets = dict(self._basis.targets)
        self._known = self._basis.quietest()
        self._others = dict(self._basis.others)
        self._may_use_tested = True
        """Whether those that were cool enough in the test are still to be tried."""
        self._few = self._basis.few_cores
        self._on_few = 0
        self._on_all_cores = self._known
        """The speeds that were confirmed with all cores busy."""
        self.rounds = 0
        self.confirmed = False
        self.over = False
        self.too_warm = self._too_warm_if_slower()
        """The parts that ruled out the speeds of the last round that was not enough,
        the warmest for its limit first. Before the first round, those that rule out
        any slower fan, if all start at full speed. Also those that made FanControl's
        overheat protection run all fans at full speed."""

    def _too_warm_if_slower(self) -> tuple[str, ...]:
        if not _all_full(self.speeds):
            return ()
        model, over = self._basis.model, dict[str, float]()
        for fan, speeds in self._choices():
            below = max((p for p in speeds.allowed if p < FULL), default=FULL)
            slower = {**self.speeds, fan: below}
            for sensor, target in self._targets.items():
                more = model.temperature(sensor, slower) - target
                if model.slowest_safe(fan, sensor) > below:
                    more = math.inf  # it got too warm for the slower steps
                over[sensor] = max(more, over.get(sensor, 0.0))
        return _warmest_first(over)

    @property
    def speeds(self) -> Mapping[str, float]:
        """Of every fan of the cooling test, for the next round or as the result."""
        return {**self._others, **self._known}

    def measured(
        self,
        temperatures: Mapping[str, float],
        percents: Mapping[str, float],
        held: float = 0.0,
    ) -> None:
        """What the speeds led to, once it had settled. percents: what the fans really
        ran at, as FanControl's overheat protection can make them faster. held: the
        least that it runs every fan at with these temperatures."""
        values = {s: temperatures.get(s, math.nan) for s in self._limits}
        if not all(map(math.isfinite, values.values())):
            raise ValueError("A temperature with a limit has no value")
        asked = self.speeds
        cool_enough = all(values[s] <= most for s, most in self._highest.items())
        values = self._in_the_warmest_room(values)
        enough = cool_enough and self._are_cool_enough(values)
        self._ran_at({f: max(p, held if enough else 0) for f, p in percents.items()})
        if enough:
            self.rounds += 1
            self.confirmed = self.over = True
            self._on_all_cores = self._known
            if _all_full(self.speeds) and not _all_full(asked):
                # FanControl's overheat protection did that.
                limits = self._limits.items()
                self.too_warm = _warmest_first({s: values[s] - c for s, c in limits})
            return
        self.too_warm = _warmest_first(
            {s: values[s] - most for s, most in self._highest.items()}
        )
        self._go_faster(values)

    def too_hot(self, sensor: str) -> None:
        """This got above its limit, and the round was ended for that."""
        self.too_warm = (sensor,)
        targets = dict(self._targets)
        if sensor in targets:
            # Only a guess, so it does not count for the rounds after the next.
            most = self._limits[sensor] + _TOO_HOT_C
            targets[sensor] = self._corrected(sensor, most)
            self._try_next(self._calculated(targets))
        else:
            # Such as RAM without a load of its own: nobody knows which fan cools it, or
            # by how much.
            self._try_next(None)

    @property
    def tries_few_cores(self) -> bool:
        """Whether the speeds are meant to be enough for that as well."""
        return self._few is not None

    def on_few_cores(self, temperatures: Mapping[str, float] | None) -> bool:
        """What the confirmed speeds led to with only a few busy cores. None: too close
        to a limit. Whether it is over; else there are faster speeds to try.

        Faster fans keep what was confirmed. If they are not enough either, it stays at
        the speeds for all cores: the curves then get faster by themselves.
        """
        few = self._few
        if few is None:
            return True
        self._on_few += 1
        before = self.speeds
        if temperatures is None:
            got = {s: self._limits[s] + _TOO_HOT_C for s in few.hotter_c}
        else:
            got = self._in_the_warmest_room({s: temperatures[s] for s in few.hotter_c})
        if self._are_cool_enough(got):
            return True
        model = self._basis.model
        hotter = {
            s: known + max(0.0, got[s] - few.temperature(model, s, before))
            for s, known in few.hotter_c.items()
        }
        self._few = replace(few, hotter_c=hotter)
        choices = {f: at_least(s, before[f]) for f, s in self._basis.speeds.items()}
        found = self._quietest(choices, self._targets)
        faster = {**self._others, **found} != before
        if self._on_few >= _MOST_ON_FEW or not faster or _all_full(found):
            self._known = self._on_all_cores
            return True
        self._known = found
        return False

    def _in_the_warmest_room(self, values: Mapping[str, float]) -> dict[str, float]:
        """The check runs right after the test. If the room got cooler meanwhile, the
        same speeds are too slow once it is as warm again."""
        drift = self._basis.model.drift
        return {s: celsius + drift.since_then(s) for s, celsius in values.items()}

    def _are_cool_enough(self, values: Mapping[str, float]) -> bool:
        """Full speed always is: more is not possible."""
        coolest = self._basis.coolest
        return all(
            celsius <= max(self._highest[s], coolest[s] + FITS_C)
            for s, celsius in values.items()
        )

    def _quietest(
        self, choices: Mapping[str, Speeds], targets: Mapping[str, float]
    ) -> dict[str, float]:
        """A fan that cools nothing would only get louder, so it is left as it is, as
        long as the others are enough."""
        idle = {fan: self._known[fan] for fan in self._basis.idle}
        useful = {fan: one for fan, one in choices.items() if fan not in idle}
        searched = self._basis.searched(self._few)
        held = {**self._others, **idle}
        found = quietest_speeds(searched, useful, held, targets)
        return dict.fromkeys(choices, FULL) if _all_full(found) else {**idle, **found}

    def _ran_at(self, percents: Mapping[str, float]) -> None:
        """Nothing is known about slower speeds than these."""
        speeds = self._basis.speeds
        self._known = {
            fan: next_from(speeds[fan], max(percents[fan], asked))
            for fan, asked in self._known.items()
        }
        self._others = {
            fan: max(percents[fan], asked) for fan, asked in self._others.items()
        }

    def _go_faster(self, values: Mapping[str, float]) -> None:
        for sensor in self._targets.keys() & values.keys():
            self._targets[sensor] = self._corrected(sensor, values[sensor])
        self._try_next(self._calculated(self._targets))

    def _corrected(self, sensor: str, celsius: float) -> float:
        """Its target, less what the model is wrong by if it got that warm."""
        model = self._basis.searched(None)
        error = celsius - model.temperature(sensor, self.speeds)
        wanted = self._basis.targets[sensor] - max(0.0, error)
        return min(self._targets[sensor], wanted)

    def _calculated(self, targets: Mapping[str, float]) -> dict[str, float] | None:
        """The quietest faster speeds that keep these targets. None if only full speed
        does, or not even that."""
        choices = {f: at_least(s, self._known[f]) for f, s in self._choices()}
        found = self._quietest(choices, targets)
        if self._few is not None and _all_full(found):
            # What is not enough for a few cores must not cost all the quiet.
            self._few = None
            found = self._quietest(choices, targets)
        return None if _all_full(found) or found == self._known else found

    def _choices(self) -> Iterable[tuple[str, Speeds]]:
        return self._basis.speeds.items()

    def _try_next(self, calculated: dict[str, float] | None) -> None:
        """After a round that was too warm.

        Full speed is the last to be tried, so that there is a result. Before that come
        the calculated speeds, those that were cool enough in the test itself, or else
        half the way to full speed.
        """
        self.rounds += 1
        self.over = self.rounds >= MOST_ROUNDS or _all_full(self.speeds)
        if self.over or self.rounds == MOST_ROUNDS - 1:
            self._known = dict.fromkeys(self._known, FULL)
            return
        chosen = calculated
        if chosen is None and self._may_use_tested:
            # Once only: the room can be warmer than it was in the test.
            self._may_use_tested = False
            chosen = self._from_the_test()
        self._known = self._half_way() if chosen is None else chosen

    def _from_the_test(self) -> dict[str, float] | None:
        """The quietest speeds at which the test kept every part cool enough, but no fan
        slower than in the last round."""
        model = self._basis.model
        found: list[dict[str, float]] = []
        for tested in model.tested_speeds():
            # With one slow fan and the others at full speed, little is gained.
            if max(tested[fan] for fan in self._known) >= FULL:
                continue
            if any(tested[fan] > p + 0.5 for fan, p in self._others.items()):
                continue
            faster = {
                fan: next_from(speeds, max(tested[fan], self._known[fan]))
                for fan, speeds in self._choices()
            }
            if faster == self._known or _all_full(faster):
                continue
            speeds = {**self._others, **faster}
            # The model was wrong for this round, so it only makes up for a little.
            if model.was_tested(tested) and all(
                model.temperature(sensor, tested) <= most + MATTERS_C
                and model.faster_than_tested(sensor, tested, speeds) <= most
                for sensor, most in self._highest.items()
            ):
                found.append(faster)
        return min(found, key=self._loudness, default=None)

    def _half_way(self) -> dict[str, float]:
        idle = {fan: self._known[fan] for fan in self._basis.idle}
        faster = {
            fan: next_from(speeds, (self._known[fan] + FULL) / 2)
            for fan, speeds in self._choices()
        }
        # Those that cool nothing only have to help once the others can do no more.
        enough = any(p < FULL for fan, p in self._known.items() if fan not in idle)
        return {**faster, **idle} if enough else faster

    def _loudness(self, percents: Mapping[str, float]) -> float:
        speeds = self._basis.speeds
        return total_level(speeds[fan].sounds[p] for fan, p in percents.items())


def _warmest_first(over: Mapping[str, float]) -> tuple[str, ...]:
    """over: by how much each part is too warm. Those that are not are left out."""
    warmest = sorted(over, key=lambda s: over[s], reverse=True)
    return tuple(sensor for sensor in warmest if over[sensor] > 0)


def _all_full(speeds: Mapping[str, float]) -> bool:
    return all(percent >= FULL for percent in speeds.values())
