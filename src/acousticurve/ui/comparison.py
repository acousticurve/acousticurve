"""Whether the fans of now are still those of a saved result, over time."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ..fancontrol.model import Readings
from ..measure.cooling_model import CoolingResult
from ..profile.store import Profile
from .fans import Found
from .fit import Fit, SteadyReadings
from .pages import Message
from .services import FitOf

COMPARING = "Comparing your fans with the result..."


class _Now(Protocol):
    @property
    def found(self) -> Found | None: ...
    @property
    def readings(self) -> Readings | None: ...


@dataclass
class _Seen:
    """Of one result."""

    result: CoolingResult
    """Kept, as another one could get its id."""
    compared: Readings | None = None
    answer: Fit = field(default_factory=lambda: Fit("cannot-tell"))
    fits: Fit | None = None
    check: Fit | None = None

    def add(self, fit: Fit) -> None:
        """A fan is often at a speed at which nobody measured it. So what was seen at
        another one still counts, and a difference counts more than none."""
        if fit.answer == "fits":
            self.fits = fit
        elif fit.answer == "check":
            self.check = fit
        # The lists of FanControl say this, at any time anew.
        gone = fit if fit.answer == "test" else None
        self.answer = gone or self.check or self.fits or fit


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

    @property
    def readings(self) -> Readings | None:
        """Those that are compared now. Others when there is something new to say."""
        return self._compared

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
                seen.fits = None
        elif readings is self._readings:
            return
        if readings is not self._readings:  # else it is from before
            self._steady.add(readings, self._clock())
        self._readings = readings
        self._compared = self._steady.latest()

    def of(self, result: CoolingResult, sound: Profile | None) -> Fit | None:
        """None while FanControl has not said anything yet.

        sound: the sound test that belongs to the result, if that is known."""
        found, compared = self._found, self._compared
        if found is None or compared is None:
            return None
        seen = self._seen.get(id(result))
        if seen is None:
            seen = self._seen[id(result)] = _Seen(result)
        if seen.compared is not compared:
            seen.compared = compared
            shown = [*found.temperatures, *found.others]
            seen.add(self._fit(result, found.fans, shown, compared, sound))
        return seen.answer

    def forget(self, result: CoolingResult) -> None:
        self._seen.pop(id(result), None)


def only_to_look(fit: Fit | None) -> bool:
    """Its curves are for other fans than those of now."""
    return fit is not None and fit.answer in ("check", "test")


def fit_message(fit: Fit | None) -> Message | None:
    """For the pages that show the result. None if there is nothing to say."""
    if fit is None or not fit.why:
        return None
    why = " ".join(fit.why)
    match fit.answer:
        case "fits":
            return None
        case "cannot-tell":
            return Message(
                "unknown",
                "Are these still the same fans?",
                f"{why} If you have changed a fan since this test, run a new one.",
            )
        case "check":
            return Message(
                "problem",
                "A fan does not run as it did in this test.",
                f"{why} You can look at the result. Check the new speeds before you "
                "save or use its curves.",
            )
        case "test":
            return Message(
                "problem",
                "Your fans or temperatures have changed since this test.",
                f"{why} You can look at the result. For new curves, run a new test.",
            )
