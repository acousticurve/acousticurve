"""Whether the fans of now are still those of a saved result, over time."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from ..fancontrol.model import Readings
from .fans import Found
from .fit import (
    FanFit,
    FanKey,
    FansSeen,
    Fit,
    SameFan,
    SteadyReadings,
    disproved,
    said_the_same,
)
from .library import sound_is_newer
from .pages import Message, Next
from .services import FitOf, SavedCooling, SavedResult
from .state import day_text, isolated, listed

COMPARING = "Comparing your fans with this test..."
ANSWER_FIRST = "Answer the question about your fans first."


class _Now(Protocol):
    @property
    def found(self) -> Found | None: ...
    @property
    def readings(self) -> Readings | None: ...


@dataclass
class _Seen:
    """Of one cooling result, with the sound test that its curves would be made with."""

    cooling: SavedCooling
    """Kept, as another result could get its id."""
    sound: SavedResult | None
    sound_is_newer: bool | None
    made: datetime
    """As well as anybody knows, or when the window got it."""
    fans: FansSeen = field(default_factory=FansSeen)
    compared: Readings | None = None


class Comparison:
    """Belongs to the window's thread."""

    def __init__(self, fit: FitOf, now: _Now, clock: Callable[[], float]) -> None:
        self._fit = fit
        self._now = now
        self._clock = clock
        self._found: Found | None = None
        self._readings: Readings | None = None
        """The latest that were taken in."""
        self._steady = SteadyReadings()
        self._compared: Readings | None = None
        self._seen: dict[int, _Seen] = {}
        self._same: dict[FanKey, SameFan] | None = None
        """Which fans people know to be the same. None until that was read: nobody is
        asked before."""
        self._wrong: dict[FanKey, SameFan] = {}
        """Those that are not the same after all."""
        self._to_forget: set[FanKey] = set()

    @property
    def readings(self) -> Readings | None:
        """Those that are compared now. Others when there is something new to say."""
        return self._compared

    def remember(self, same: Mapping[FanKey, SameFan]) -> None:
        """What people said earlier. What they have said since counts more."""
        right = {fan: one for fan, one in same.items() if self._wrong.get(fan) != one}
        self._same = {**right, **(self._same or {})}

    def to_forget(self) -> Collection[FanKey]:
        """What is wrong in the file since the last call."""
        fans, self._to_forget = self._to_forget, set()
        return fans

    def look(self) -> None:
        """Take in the newest readings, whichever page is open. Not during a test,
        which has the fans."""
        found, readings = self._now.found, self._now.readings
        if found is None or readings is None:
            self._found = self._readings = self._compared = None
            return
        if found is not self._found:
            # People may have opened the PC since.
            self._found, self._steady = found, SteadyReadings()
            for seen in self._seen.values():
                seen.fans.connected_anew()
        elif readings is self._readings:
            return
        if readings is not self._readings:  # else it is from before
            self._steady.add(readings, self._clock())
        self._readings = readings
        self._compared = self._steady.latest()

    def of(
        self,
        cooling: SavedCooling,
        sound: SavedResult | None,
        *,
        just_heard: bool = False,
    ) -> Fit | None:
        """None while FanControl has not said anything yet.

        just_heard: the sound test is from this window, and the cooling test is not."""
        found, compared = self._found, self._compared
        if found is None or compared is None:
            return None
        key = id(cooling.result)
        seen = self._seen.get(key)
        if seen is None or not _is_same(seen.sound, sound):
            newer = None
            if sound is not None:
                newer = just_heard or sound_is_newer(cooling, sound)
            made = cooling.saved or datetime.now()
            seen = self._seen[key] = _Seen(cooling, sound, newer, made)
        if seen.compared is not compared:
            seen.compared = compared
            shown = [*found.temperatures, *found.others]
            profile = None if sound is None else sound.result.profile
            fit = self._fit(
                cooling.result,
                found.fans,
                shown,
                compared,
                profile,
                seen.sound_is_newer,
            )
            seen.fans.add(fit, self._clock(), self._steady.began)
            self._forget(disproved(self._same or {}, seen.made, fit))
        return seen.fans.fit(self._same_for(seen))

    def asked(self, cooling: SavedCooling) -> tuple[FanFit, ...]:
        """The fans of which only people can say whether they are still those of the
        test. Empty while there is nothing to ask."""
        seen = self._seen.get(id(cooling.result))
        if seen is None or self._found is None or self._same is None:
            return ()
        return seen.fans.to_ask(self._same_for(seen))

    def answer(self, cooling: SavedCooling, *, same: bool) -> Collection[FanKey]:
        """What people say of the fans that they are asked about. Or they take back what
        they have said. Returns these fans."""
        seen = self._seen.get(id(cooling.result))
        if seen is None:
            return ()
        fans = [fan.key for fan in self.asked(cooling)]
        if same:
            now = SameFan(seen.made, datetime.now())
            self._same = {**(self._same or {}), **dict.fromkeys(fans, now)}
            return fans
        if not fans:
            fans = [one.key for one in said_same(seen.fans.fit(self._same_for(seen)))]
        seen.fans.say_changed(fans)
        self._forget(fans)
        return fans

    def _forget(self, fans: Collection[FanKey]) -> None:
        same = self._same or {}
        for fan in fans:
            if fan in same:
                self._wrong[fan] = same.pop(fan)
                self._to_forget.add(fan)

    def _same_for(self, seen: _Seen) -> Mapping[FanKey, datetime]:
        return said_the_same(self._same or {}, seen.made)


def _is_same(one: SavedResult | None, other: SavedResult | None) -> bool:
    if one is None or other is None:
        return one is other
    return one.result is other.result


def only_to_look(fit: Fit | None) -> bool:
    """Its curves are for other fans than those of now."""
    return fit is not None and fit.answer in ("check", "test")


def waits_for_fans(fit: Fit | None, asked: Collection[FanFit]) -> str:
    """Why nobody may go on with a result or use its curves yet. Empty once it is known
    whether its fans are those of now."""
    if fit is not None and fit.answer != "cannot-tell":
        return ""
    return ANSWER_FIRST if asked else COMPARING


def question(asked: Collection[FanFit], following: Next | None) -> Message | None:
    """Only if the button waits for the answer: nobody is asked for nothing."""
    if not asked or following is None or following.note != ANSWER_FIRST:
        return None
    return Message(
        "unknown",
        "Are these still the same fans?",
        f"{' '.join(fan.why for fan in asked)} So AcoustiCurve cannot compare "
        f"{'it' if len(asked) == 1 else 'them'} with this test.",
    )


def said_same(fit: Fit | None) -> tuple[FanFit, ...]:
    """The fans that only fit because people said so."""
    if fit is None or fit.answer != "fits":
        return ()
    return tuple(fan for fan in fit.fans if fan.said is not None)


def said_line(fit: Fit | None, today: date) -> str:
    """Where that is why people may go on, so that they can take it back. Else empty."""
    said: dict[date, list[str]] = {}
    for fan in said_same(fit):
        if fan.said is not None:
            said.setdefault(fan.said.date(), []).append(isolated(fan.name))
    return " ".join(
        f"You said {day_text(day, today)} that {listed(names)} "
        f"{'is still the same fan' if len(names) == 1 else 'are still the same fans'}."
        for day, names in sorted(said.items())
    )


def fit_message(fit: Fit | None, *, finished: bool = True) -> Message | None:
    """That the fans are not those of the result. None if nobody has found that.

    finished: the test has all its steps, so that its speeds can be checked."""
    if fit is None or not only_to_look(fit):
        return None
    why = " ".join(fit.why)
    if fit.answer == "test":
        return Message(
            "problem",
            "Your fans or temperatures have changed since this test.",
            f"{why} You can look at the result. For new curves, run a new test.",
        )
    then = "For new curves, run a new test."
    if finished:
        then = "Check the new speeds before you save or use its curves."
    return Message(
        "problem",
        "Your fans do not match this test.",
        f"{why} You can look at the result. {then}",
    )


def fit_notes(fit: Fit | None) -> tuple[Message, ...]:
    """What people should know, although it changes nothing about what they can do."""
    return () if fit is None else tuple(Message("unknown", "", n) for n in fit.notes)
