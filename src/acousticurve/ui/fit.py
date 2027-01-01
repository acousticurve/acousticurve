"""Whether the PC still has the fans and the parts that a saved result is from.

FanControl knows headers, and not what is plugged into them. So another fan only shows
by its speed: one that runs as fast as the old one cannot be told from it. Neither can
one behind a splitter, where only a single fan reports its speed.
"""

from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import fmean, median
from typing import Literal

from ..fancontrol.model import Fan, Readings, Temperature
from ..fancontrol.warmth import part_of
from ..measure.cooling_model import CoolingResult
from ..measure.cooling_step import MeasuredStep
from ..profile.store import Profile
from .state import isolated

_OFF_BY = 0.1
"""Of the RPM. On real fans, the same one was off by up to 5% on another day, or with
the other fans at other speeds. The numbers are in the design document, 9.25."""
_OFF_BY_RPM = 70.0
"""At least. A slow fan was off by up to 45 RPM, which was 12% of its 380."""
_SAME_PERCENT = 0.5
_STARTS_BY_ITSELF = 60.0
"""Percent. Below that, a fan that stands still may only need a push, as in the cooling
test."""
_STEADY_S = 30.0
"""Until a fan has the RPM of its new percentage. After 12 to 20 seconds a real one was
still off by 11%, and after 20 no longer by more than from day to day."""
_AVERAGED_S = 20.0
_WOBBLES = 2.0
"""Percent. A curve follows a temperature, so it is never quite still."""
_AGREES, _STRANGE = 0.05, 2
"""The readings of a steady fan were within 3% of each other."""
_AGREES_RPM = 30.0
_PAUSE_S = 5.0


@dataclass(frozen=True)
class Fit:
    answer: Literal["fits", "cannot-tell", "check", "test"]
    why: tuple[str, ...] = ()
    """Sentences for people. Empty for "cannot-tell" while the fans only have to get
    steady."""


@dataclass(frozen=True)
class _Look:
    """At one fan."""

    answer: Literal["fits", "cannot-tell", "check"]
    why: str = ""


class SteadyReadings:
    """Gets every reading, one a second, and gives those that fit_of can compare."""

    def __init__(self) -> None:
        self._seen: deque[tuple[float, Readings]] = deque()

    def add(self, readings: Readings, now: float) -> None:
        """now: in seconds, from a clock that only goes forward."""
        if self._seen and now - self._seen[-1][0] > _PAUSE_S:
            self._seen.clear()
        self._seen.append((now, readings))
        # The first one that is old enough stays, to show how far they go back.
        while len(self._seen) > 1 and now - self._seen[1][0] >= _STEADY_S:
            self._seen.popleft()

    def latest(self) -> Readings:
        """The RPM of a fan is the one of the last 20 seconds. Its percent is None until
        that has been steady for 30 seconds and the latest RPM agree with each other."""
        if not self._seen:
            return Readings({}, {}, {})
        now, latest = self._seen[-1]
        every = [one for _, one in self._seen]
        last = [one for at, one in self._seen if now - at <= _AVERAGED_S]
        rpm: dict[str, float | None] = {}
        percent: dict[str, float | None] = {}
        for fan in latest.rpm:
            seen = _known([one.rpm for one in last], fan)
            rpm[fan] = median(seen) if seen else None
        for fan in latest.percent:
            # One that stands still does so all the time, or its reading dropped out.
            turns = [one.rpm for one in (last if rpm.get(fan) else every)]
            percent[fan] = None
            if now - self._seen[0][0] >= _STEADY_S and _agree(_known(turns, fan)):
                percent[fan] = _steady([one.percent for one in every], fan, len(last))
        return replace(latest, rpm=rpm, percent=percent)


def _known(seen: Sequence[Mapping[str, float | None]], fan: str) -> list[float]:
    """Empty if it was missing in half of them."""
    known = [value for one in seen if (value := one.get(fan)) is not None]
    return known if len(known) > len(seen) / 2 else []


def _agree(rpm: Sequence[float]) -> bool:
    """One or two strange values do not count. Also true for a fan without any."""
    if not rpm:
        return True
    usual = median(rpm)
    most = max(_AGREES * usual, _AGREES_RPM) if usual else 0.0
    off = sum(abs(one - usual) > most for one in rpm)
    return off <= (_STRANGE if usual else 0)


def _steady(
    seen: Sequence[Mapping[str, float | None]], fan: str, averaged: int
) -> float | None:
    every, last = _known(seen, fan), _known(seen[-averaged:], fan)
    if not every or not last or max(every) - min(every) > _WOBBLES:
        return None
    return fmean(last)


def fit_of(
    result: CoolingResult,
    fans: Sequence[Fan],
    temperatures: Sequence[Temperature],
    readings: Readings,
    sound: Profile | None = None,
) -> Fit:
    """fans and temperatures: what FanControl shows now.

    readings: never a single look. The RPM lags behind while a fan changes its speed, so
    the caller hands over a fan whose percent is None until that has been steady for 30
    seconds. Such a fan is "cannot-tell" without a sentence, and never "check".
    SteadyReadings does this.

    sound: the sound test that belongs to the result. It has the RPM at slow speeds that
    a cooling test never uses, but at which an idle PC runs its fans.
    """
    if why := tuple(_changed(result, fans, temperatures, readings)):
        return Fit("test", why)
    tested = result.fans or dict.fromkeys(result.plan.fans, "")
    if not tested:
        return Fit("cannot-tell", ("This result does not name its fans.",))
    looks = [
        _look(fan, _Known(result, sound, fan.identifier), readings)
        for fan in fans
        if fan.identifier in tested
    ]
    for answer in ("check", "cannot-tell"):
        found = [look.why for look in looks if look.answer == answer]
        if found:
            return Fit(answer, tuple(filter(None, found)))
    return Fit("fits")


def _changed(
    result: CoolingResult,
    fans: Sequence[Fan],
    temperatures: Sequence[Temperature],
    readings: Readings,
) -> Iterator[str]:
    """What is gone, new, or something else by its name."""
    tested = result.fans or dict.fromkeys(result.plan.fans, "")
    limited = {s: result.names.get(s, s) for s in result.limits}
    now = {
        **{fan.identifier: fan.name for fan in fans},
        **{one.identifier: one.name for one in temperatures},
    }
    for identifier, name in {**tested, **limited}.items():
        if identifier not in now:
            yield f"FanControl no longer shows {isolated(name or identifier)}."
        elif name and now[identifier] != name:
            yield (
                f'FanControl now shows "{isolated(now[identifier])}" in place of '
                f'"{isolated(name)}". If you only renamed it, give it its old name in '
                "FanControl."
            )
    there = _fans_then(result)
    new = [
        fan.name
        for fan in fans
        if there and fan.identifier not in there and _shows(fan.identifier, readings)
    ]
    new += [
        one.name
        for one in temperatures
        if one.identifier not in result.names and _gets_a_limit(one)
    ]
    for name in new:
        yield f"{isolated(name)} was not there in the test."


def _fans_then(result: CoolingResult) -> set[str]:
    """Also those that were not in the test. Empty if an earlier version made it, which
    did not keep them."""
    steps = [s for s in (*result.steps, *result.checks) if isinstance(s, MeasuredStep)]
    others = {fan for step in steps for fan in (*step.rpm, *step.others)}
    return others | {*result.plan.fans} if others else set()


def _shows(fan: str, readings: Readings) -> bool:
    """A fan that shows nothing at all was not seen in the test either."""
    return readings.rpm.get(fan) is not None or readings.percent.get(fan) is not None


def _gets_a_limit(temperature: Temperature) -> bool:
    part = part_of(temperature)
    return temperature.guarded and part.known and part.board is None


class _Known:
    """The RPM of one fan at the percentages at which the tests had it."""

    def __init__(self, result: CoolingResult, sound: Profile | None, fan: str) -> None:
        steps = [
            (step.percents.get(fan, 0.0), step.rpm.get(fan))
            for step in reversed((*result.steps, *result.checks))
            if isinstance(step, MeasuredStep)
        ]
        # 0% stands for a fan that stood still, whatever it was asked for.
        cooling = [(percent, rpm) for percent, rpm in steps if percent > 0 and rpm]
        heard = [
            (step.percent, step.rpm)
            for one in ([] if sound is None else sound.fans)
            if one.identifier == fan
            for step in one.steps
            if step.rpm is not None
        ]
        self._tests = [_latest(cooling), _latest(heard)]
        self.has_rpm = any(rpm > 0 for test in self._tests for rpm in test.values())

    def at(self, percent: float) -> float | None:
        """None if nobody knows, as it stood still there or was not measured."""
        for test in self._tests:
            if (rpm := _between(test, percent)) is not None:
                return rpm or None
        return None


def _latest(points: Sequence[tuple[float, float]]) -> dict[float, float]:
    """points: the latest first."""
    found: dict[float, float] = {}
    for percent, rpm in points:
        if all(abs(percent - known) > _SAME_PERCENT for known in found):
            found[percent] = rpm
    return found


def _between(test: Mapping[float, float], percent: float) -> float | None:
    """0 where it stood still, or may have done so."""
    if not test:
        return None
    nearest = min(test, key=lambda known: abs(known - percent))
    if abs(nearest - percent) <= _SAME_PERCENT:
        return test[nearest]
    slower = max((known for known in test if known < percent), default=None)
    faster = min((known for known in test if known > percent), default=None)
    if slower is None or faster is None:
        return None
    if not test[slower] or not test[faster]:
        return 0.0
    share = (percent - slower) / (faster - slower)
    return test[slower] + share * (test[faster] - test[slower])


def _look(fan: Fan, known: _Known, readings: Readings) -> _Look:
    name = isolated(fan.name)
    same = "Check that it is still the same fan."
    if fan.identifier not in readings.rpm:
        return _Look("cannot-tell")
    rpm, percent = readings.rpm[fan.identifier], readings.percent.get(fan.identifier)
    if rpm is None or not (rpm or known.has_rpm):
        return _Look("cannot-tell", f"FanControl shows no RPM for {name}. {same}")
    if percent is None:
        return _Look("cannot-tell")
    if not known.has_rpm:
        return _Look("cannot-tell", f"The tests have no RPM of {name}. {same}")
    then = known.at(percent)
    if not rpm:
        if then is None or percent < _STARTS_BY_ITSELF:
            return _Look("cannot-tell", f"{name} stands still now. {same}")
        return _Look(
            "check",
            f"{name} does not turn at {percent:.0f}%. In the test it ran at "
            f"about {_rounded(then)} RPM.",
        )
    if then is None:
        return _Look(
            "cannot-tell",
            f"{name} runs at {percent:.0f}%, and the tests have no RPM for that. "
            f"{same}",
        )
    if abs(rpm - then) <= max(_OFF_BY * then, _OFF_BY_RPM):
        return _Look("fits")
    return _Look(
        "check",
        f"{name} runs at about {_rounded(rpm)} RPM at {percent:.0f}%. In the test it "
        f"was about {_rounded(then)} RPM.",
    )


def _rounded(rpm: float) -> int:
    return 10 * round(rpm / 10)
