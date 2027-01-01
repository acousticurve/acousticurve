"""Whether the PC still has the fans and the parts that a saved result is from.

FanControl knows headers, and not what is plugged into them. So another fan only shows
by its speed: one that runs as fast as the old one cannot be told from it. Neither can
one behind a splitter, where only a single fan reports its speed.
"""

from collections import deque
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from statistics import fmean, median
from typing import Literal

from ..fancontrol.model import Fan, Readings, Temperature
from ..fancontrol.warmth import part_of
from ..measure.cooling_model import CoolingResult, joined
from ..measure.cooling_step import MeasuredStep
from ..profile.store import Profile
from .state import isolated

_OFF_BY = 0.1
"""Of the RPM. On real fans, the same one was off by up to 5% on another day, or with
the other fans at other speeds. The numbers are in the design document, 9.25."""
_OFF_BY_RPM = 70.0
"""At least. A slow fan was off by up to 45 RPM, which was 12% of its 380."""
_ONE_IS_OFF_BY = 0.15
"""Of the RPM, if two tests have only one percentage in common."""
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
_ASK_AFTER_S = 60.0
"""People are asked about a fan that could not be compared by then."""

type FanKey = tuple[str, str]
"""Identifier and name."""


@dataclass(frozen=True)
class SameFan:
    """People said that a fan is still the one of a test."""

    result: datetime
    """When that test was made. Before it, there may have been another fan."""
    said: datetime


@dataclass(frozen=True)
class FanFit:
    """Of one fan."""

    identifier: str
    name: str
    answer: Literal["fits", "cannot-tell", "check"]
    why: str = ""
    """A sentence. Empty while the fan only has to get steady."""
    waits: bool = True
    """False: waiting does not help, as the tests have no RPM of it."""
    said: datetime | None = None
    """It only fits because people said so then."""

    @property
    def key(self) -> FanKey:
        return self.identifier, self.name


@dataclass(frozen=True)
class Fit:
    answer: Literal["fits", "cannot-tell", "check", "test"]
    """"fits" only if every fan does."""
    why: tuple[str, ...] = ()
    """Sentences for people. Empty for "cannot-tell" while the fans only have to get
    steady."""
    fans: tuple[FanFit, ...] = ()
    """Empty for "test"."""
    notes: tuple[str, ...] = ()
    """Sentences that change nothing about the answer. Also with "fits"."""


class FansSeen:
    """What was found out about the fans of one result, as long as FanControl stays
    connected. A fan that follows a busy part is seldom steady."""

    def __init__(self) -> None:
        self._latest = Fit("cannot-tell")
        self._fits: set[FanKey] = set()
        self._check: dict[FanKey, FanFit] = {}
        self._since: float | None = None
        self._now = 0.0
        self._began: float | None = None

    def add(self, fit: Fit, now: float, began: float | None) -> None:
        """now: as for SteadyReadings. began: what these say. Another beginning, such as
        after a sleep, starts anew."""
        if began != self._began:
            self.connected_anew()
        self._latest, self._now, self._began = fit, now, began
        if self._since is None:
            self._since = now
        if fit.answer == "test":
            return
        for fan in _fans_of(fit):
            if fan.answer == "fits":
                self._fits.add(fan.key)
            elif fan.answer == "check":
                self._check[fan.key] = fan

    def connected_anew(self) -> None:
        """Somebody may have opened the PC since."""
        self._fits.clear()
        self._latest = Fit("cannot-tell")
        self._since = None

    def say_changed(self, fans: Collection[FanKey]) -> None:
        """People know it."""
        for identifier, name in fans:
            said = f"You said that {isolated(name)} is another fan now."
            self._check[identifier, name] = FanFit(identifier, name, "check", said)

    def fit(self, same: Mapping[FanKey, datetime] | None = None) -> Fit:
        """same: the fans of which people said so earlier, and when. Any of them may
        have been changed since. So that only counts where people would be asked now,
        and their RPM counts more."""
        latest = self._latest
        if latest.answer == "test":
            return latest
        fans = [self._known(fan, same or {}) for fan in _fans_of(latest)]
        return replace(
            _all(fans), fans=tuple(fans) if latest.fans else (), notes=latest.notes
        )

    def to_ask(
        self, same: Mapping[FanKey, datetime] | None = None
    ) -> tuple[FanFit, ...]:
        """The fans of which only people can say whether they are still the same. Each
        has a sentence. Empty for "check" and "test", where that would not help."""
        fit = self.fit(same)
        if fit.answer != "cannot-tell":
            return ()
        moving = "{} did not keep one speed for long enough."
        return tuple(
            replace(fan, why=fan.why or moving.format(isolated(fan.name)))
            for fan in fit.fans
            if self._needs_people(fan)
        )

    def _known(self, fan: FanFit, same: Mapping[FanKey, datetime]) -> FanFit:
        if fan.key in self._check:
            return self._check[fan.key]
        if fan.key in self._fits:
            return FanFit(fan.identifier, fan.name, "fits")
        if fan.key in same and self._needs_people(fan):
            return FanFit(fan.identifier, fan.name, "fits", said=same[fan.key])
        return fan

    def _needs_people(self, fan: FanFit) -> bool:
        if fan.answer != "cannot-tell" or self._since is None:
            return False
        return not fan.waits or self._now - self._since >= _ASK_AFTER_S


def said_the_same(
    answers: Mapping[FanKey, SameFan], made: datetime | None
) -> Mapping[FanKey, datetime]:
    """Which ones count for a result from then, and when people said so. It must be from
    between the result at which they were asked and their answer."""
    if made is None:
        return {}
    return {
        fan: one.said for fan, one in answers.items() if one.result <= made <= one.said
    }


def disproved(
    answers: Mapping[FanKey, SameFan], made: datetime | None, fit: Fit
) -> frozenset[FanKey]:
    """Which ones are wrong, by how well the fans fit to a result from then. One that
    does not count for it can still be right."""
    others = {fan.key for fan in fit.fans if fan.answer == "check"}
    return frozenset(others & said_the_same(answers, made).keys())


def _fans_of(fit: Fit) -> Sequence[FanFit]:
    """One without a name stands for all where nobody said more."""
    if fit.fans or fit.answer == "test":
        return fit.fans
    return [FanFit("", "", fit.answer, " ".join(fit.why))]


def _all(fans: Sequence[FanFit]) -> Fit:
    """The worst answer counts."""
    for answer in ("check", "cannot-tell"):
        found = [fan.why for fan in fans if fan.answer == answer]
        if found:
            return Fit(answer, tuple(filter(None, found)), tuple(fans))
    return Fit("fits", fans=tuple(fans))


class SteadyReadings:
    """Gets every reading, one a second, and gives those that fit_of can compare."""

    def __init__(self) -> None:
        self._seen: deque[tuple[float, Readings]] = deque()
        self._began: float | None = None

    @property
    def began(self) -> float | None:
        """Since when they have come without a pause, such as a sleep."""
        return self._began

    def add(self, readings: Readings, now: float) -> None:
        """now: in seconds, from a clock that only goes forward."""
        if self._seen and now - self._seen[-1][0] > _PAUSE_S:
            self._seen.clear()
        if not self._seen:
            self._began = now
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
    sound_is_newer: bool | None = None,
) -> Fit:
    """fans and temperatures: what FanControl shows now.

    readings: never a single look. The RPM lags behind while a fan changes its speed, so
    the caller hands over a fan whose percent is None until that has been steady for 30
    seconds. Such a fan is "cannot-tell" without a sentence, and never "check".
    SteadyReadings does this.

    sound: the sound test that belongs to the result. It has the RPM at slow speeds that
    a cooling test never uses, but at which an idle PC runs its fans.

    sound_is_newer: than the cooling test. None if nobody can tell.
    """
    if why := tuple(_changed(result, fans, temperatures, readings)):
        return Fit("test", why)
    tested = result.fans or dict.fromkeys(result.plan.fans, "")
    if not tested:
        return Fit("test", ("This result does not name its fans.",))
    known = {
        fan: _Known(result, sound, fan.identifier)
        for fan in fans
        if fan.identifier in tested
    }
    looks = [
        _differs(fan, one)
        if one.other and (sound_is_newer is not False or not result.checked)
        else _look(fan, one, readings)
        for fan, one in known.items()
    ]
    notes = [
        f"No curve watches {isolated(one.name)} yet."
        for one in temperatures
        if one.identifier not in result.names and _gets_a_limit(one)
    ]
    if others := [isolated(fan.name) for fan, one in known.items() if one.other]:
        notes.append(_two_tests(joined(others), sound_is_newer))
    return replace(_all(looks), notes=tuple(notes))


def _two_tests(others: str, sound_is_newer: bool | None) -> str:
    """others: the fans that were not the same in both."""
    if sound_is_newer is None:
        return (
            f"The sound test and the cooling test differ: {others} did not have the "
            "same RPM in both."
        )
    if sound_is_newer:
        return (
            f"The cooling test seems to be from before the fans were changed: {others} "
            "ran at another RPM in the newer sound test."
        )
    return (
        f"The sound test seems to be from other fans: {others} ran at another RPM "
        "there. Other speeds can hum now. Run the sound test again."
    )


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
    """The RPM of one fan at the percentages at which the tests had it.

    The fans may have been changed between two parts of the tests. What counts is the
    part in which the speeds were confirmed, and of the others what agrees with it.
    """

    def __init__(self, result: CoolingResult, sound: Profile | None, fan: str) -> None:
        sure, older = _parts(result)
        heard = [
            (step.percent, step.rpm)
            for one in ([] if sound is None else sound.fans)
            if one.identifier == fan
            for step in one.steps
            if step.rpm is not None
        ]
        self._sure = _latest(_points(sure, fan))
        self._before = [
            test
            for test in (_latest(_points(older, fan)), _latest(heard))
            if not _others(test, self._sure)
        ]
        self.other = _others(_latest(heard), self._sure)
        """What shows that the sound test had another fan: a percentage, and the RPM in
        the sound test and in the cooling test. None if nothing does."""
        self._checked_later = bool(result.checked) and not any(
            step in result.steps for step in sure
        )
        self.has_rpm = any(
            rpm > 0 for test in (self._sure, *self._before) for rpm in test.values()
        )

    def at(self, percent: float) -> float | None:
        """None if nobody knows, as it stood still there or was not measured."""
        for test in (self._sure, *self._before):
            if (rpm := _between(test, percent)) is not None:
                return rpm or None
        return None

    def proves(self, percent: float) -> bool:
        """Whether another RPM there means another fan. Not if only tests from before
        the last check had that speed: it may have been changed before the check."""
        return not self._checked_later or _between(self._sure, percent) is not None


def _parts(
    result: CoolingResult,
) -> tuple[Sequence[MeasuredStep], Sequence[MeasuredStep]]:
    """The steps that count first, and the others. The latest first."""
    steps = [
        step
        for step in reversed((*result.steps, *result.checks))
        if isinstance(step, MeasuredStep)
    ]
    if result.checked and result.checks:
        part = result.checks[-1].part
        sure = [step for step in steps if step.part == part]
    else:
        sure = [step for step in steps if step in result.steps]
    return sure, [step for step in steps if step not in sure]


def _points(steps: Sequence[MeasuredStep], fan: str) -> list[tuple[float, float]]:
    """0% stands for a fan that stood still, whatever it was asked for."""
    found = [(step.percents.get(fan, 0.0), step.rpm.get(fan)) for step in steps]
    return [(percent, rpm) for percent, rpm in found if percent > 0 and rpm]


def _others(
    test: Mapping[float, float], sure: Mapping[float, float]
) -> tuple[float, float, float] | None:
    """Where they differ most, if they are of two fans: a percentage and both RPM.

    One step alone proves little: a real one was off by 11%.
    """
    both = [
        (percent, then, rpm)
        for percent, rpm in sure.items()
        if (then := _between(test, percent))
    ]
    off = [one for one in both if not _same(one[1], one[2])]
    if len(both) == 1:
        off = [one for one in off if abs(one[1] / one[2] - 1) > _ONE_IS_OFF_BY]
    elif len(off) < 2:
        return None
    return max(off, key=lambda one: abs(one[1] / one[2] - 1), default=None)


def _same(rpm: float, then: float) -> bool:
    return abs(rpm - then) <= max(_OFF_BY * then, _OFF_BY_RPM)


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


def _differs(fan: Fan, known: _Known) -> FanFit:
    """Both tests, without a look at the fan of now."""
    percent, heard, cooled = known.other or (0.0, 0.0, 0.0)
    return FanFit(
        fan.identifier,
        fan.name,
        "check",
        f"{isolated(fan.name)} ran at about {_rounded(heard)} RPM at {percent:.0f}% in "
        f"the sound test, and at about {_rounded(cooled)} RPM in the cooling test.",
    )


def _look(fan: Fan, known: _Known, readings: Readings) -> FanFit:
    def unknown(why: str = "", *, waits: bool = True) -> FanFit:
        return FanFit(fan.identifier, fan.name, "cannot-tell", why, waits)

    def other(why: str) -> FanFit:
        return FanFit(fan.identifier, fan.name, "check", why)

    name = isolated(fan.name)
    if fan.identifier not in readings.rpm:
        return unknown()
    rpm, percent = readings.rpm[fan.identifier], readings.percent.get(fan.identifier)
    if rpm is None or not (rpm or known.has_rpm):
        return unknown(f"FanControl shows no RPM for {name}.", waits=known.has_rpm)
    if not known.has_rpm:
        return unknown(f"The tests have no RPM of {name}.", waits=False)
    if percent is None:
        return unknown()
    then = known.at(percent)
    if not rpm:
        if then is None or percent < _STARTS_BY_ITSELF:
            return unknown(f"{name} stands still now.")
        return other(
            f"{name} does not turn at {percent:.0f}%. In the test it ran at "
            f"about {_rounded(then)} RPM."
        )
    if then is None:
        return unknown(
            f"{name} runs at {percent:.0f}%, and the tests have no RPM for that."
        )
    if _same(rpm, then):
        return FanFit(fan.identifier, fan.name, "fits")
    runs = f"{name} runs at about {_rounded(rpm)} RPM at {percent:.0f}%."
    if not known.proves(percent):
        return unknown(f"{runs} Before the last check it was about {_rounded(then)}.")
    return other(f"{runs} In the test it was about {_rounded(then)} RPM.")


def _rounded(rpm: float) -> int:
    return 10 * round(rpm / 10)
