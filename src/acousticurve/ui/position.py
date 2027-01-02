"""The check of the microphone's position alone, on the Microphone page."""

from dataclasses import replace

from ..measure.model import STOPPED, MicrophoneKind, SoundTestPlan
from ..measure.placement import Verdict, advise, describe, last_loudness
from ..measure.soundtest import KEEPS_CHANGING, CheckedPlace, place_range
from .pages import Message, Next, PositionCheck
from .running import RunningTest
from .state import range_text

type Heard = tuple[str, MicrophoneKind | None]
"""The microphone by name, and its type."""

_FACTS: dict[Verdict, Message] = {
    "good": Message("good", "Good position.", ""),
    "usable": Message(
        "unknown", "Usable, but not ideal.", "You can run the sound test here."
    ),
    "not usable": Message("problem", "Not a good position.", ""),
}


class Position:
    def __init__(self) -> None:
        self.running: RunningTest | None = None
        self.was_latest = False
        """No other test has begun since."""
        self.fresh = False
        """The page has not been left since it ended."""
        self._found: tuple[Message, ...] = ()
        self._of: Heard | None = None

    @property
    def is_shown(self) -> bool:
        """How the latest check ended, until the microphone is another one."""
        return self._of is not None

    def begin(self, test: RunningTest) -> None:
        self.running, self.was_latest = test, True
        self._found, self._of = (), None

    def ended(self, found: CheckedPlace | None, why: str, of: Heard) -> None:
        """why: nothing was found. Empty if the fans are not back, as that is said
        elsewhere."""
        self.running = None
        self.fresh = True
        self._of = of
        self._found = ()
        if found is not None:
            self._found = _told(found, of[1] or "unknown")
            if found.kept_changing:
                self._found += (Message("unknown", "", KEEPS_CHANGING),)
        elif why == STOPPED:
            text = "You stopped the check before it had a result."
            self._found = (Message("unknown", "", text),)
        elif why:
            self._found = (Message("problem", "The check ended early.", why),)

    def page(
        self, plan: SoundTestPlan, waits: str | None, of: Heard, *, stopping: bool
    ) -> PositionCheck:
        """waits: why it cannot start now."""
        test = self.running
        if test is not None:
            title, text = test.title, test.text
            if stopping and not test.lost:
                title, text = "Stopping", "Restoring your fan settings."
            return PositionCheck(
                running=True,
                title=title,
                text=text,
                messages=(),
                next=Next("", "", False),
                place=None if stopping else test.place,
                stopping=stopping or test.lost,
            )
        if of != self._of:
            self._found, self._of = (), None
        label = "Check again" if self._of is not None else "Check position"
        return PositionCheck(
            running=False,
            title="",
            text=_what_happens(plan),
            messages=self._found,
            next=Next(label, waits or "", waits is None),
            fresh=self.fresh and bool(self._found),
        )


def _what_happens(plan: SoundTestPlan) -> str:
    count = len(plan.fans)
    if not count:
        return "The sound test checks the position too."
    if count == 1:
        fans = "The selected fan runs at full speed, then stops"
    else:
        fans = f"The {count} selected fans run at full speed, then stop"
    return (
        f"{fans} while the background noise is recorded. You can move the microphone "
        f"while the fans run. This takes {range_text(place_range(plan))}. Your fan "
        "settings are restored afterwards. Save changes in FanControl first, or they "
        "are lost. You can skip this, as the sound test checks the position too."
    )


def _told(found: CheckedPlace, kind: MicrophoneKind) -> tuple[Message, ...]:
    place = found.placement
    fact = _FACTS[place.verdict]
    if place.verdict == "good":
        return (replace(fact, text=" ".join(describe(place, kind))),)
    # People may have moved the microphone since.
    ended = "" if found.ended == STOPPED else found.ended
    texts = (ended, fact.text, last_loudness(place))
    whole = replace(fact, text=" ".join(text for text in texts if text))
    return (whole, *(Message("unknown", "", text) for text in advise(place, kind)))
