"""What the check of the microphone's position looks like while it still runs.

Nothing is judged here that cannot be known yet. How loud the fans are and whether air
blows on the microphone take the background to compare with, which comes last. Until
then this only says what is heard, and after it the words are those of judge_place.
"""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from ..analysis import Recording, is_unspoiled
from ..dsp.airflow import (
    AirflowState,
    Moments,
    has_gusts,
    hear_moments,
    join_moments,
    judge_airflow,
    rumble_db,
)
from ..dsp.arrays import Floats
from ..dsp.thresholds import Thresholds
from ..dsp.tones import Tone
from .placement import HEARD_DB, Placement, louder_text

EVERY_S = 1.0
"""Of sound in each look."""
_KEPT = 10
"""Looks. The fans may get louder or quieter until the recording of them ends."""
_KEPT_MOVING = 4
_FEWEST = 3
"""Looks before anything is said about a rumble: gusts come and go."""
_TONES_KNOWN = 5
"""Looks before it says that there is no tone: until then, one may not count yet."""
_MOST_NAMED = 3
_SILENCE_DB = -150.0
"""No microphone that is on gets as quiet as this."""
_RUMBLE_DB = 8.0
"""How far the lowest pitches stand above the middle ones. For simulated places with a
microphone that hears them: up to 6 for fans, 15 with strong air, and 11 with an air
conditioner in the room. So this alone never tells air from the room."""


@dataclass(frozen=True, eq=False)
class SoFar:
    """What the check has by now. It comes with the progress of the test."""

    recording: bool = False
    """A recording runs right now."""
    positioning: bool = False
    """The fans are fast, people may move the microphone, nothing is recorded yet."""
    full: Recording | None = None
    """The fans at full speed."""
    is_earlier: bool = False
    """That was at the last check, and the microphone is still in the same place."""
    too_loud: bool = False
    """For the microphone, in that recording."""
    again: str = ""
    """Why something is recorded once more."""
    place: Placement | None = None
    """The judgement, once the background is recorded too."""
    room: Recording | None = None


@dataclass(frozen=True)
class Heard:
    """Live, from the sound of the last seconds."""

    rise_db: float | None = None
    """Of the fans at full speed, against the seconds before they sped up. The
    background is no louder than those, so the fans stand out by at least this."""
    rumbles: bool | None = None
    """None: too early to say."""
    in_gusts: bool = False
    above_room_db: float | None = None
    """Of the same fans, against the room so far."""
    air: AirflowState | None = None
    """By the room so far."""
    tones_hz: tuple[float, ...] | None = None
    """None: too early to say."""


class Ear:
    """hear is called on the thread that listens, and the rest on the window's."""

    def __init__(self, before: Floats, rate: int) -> None:
        """before: the last seconds before the fans were sped up. It counts only if
        there is sound in all of it."""
        self._rate = rate
        earlier = hear_moments(before, rate)
        sounds = bool(np.min(earlier.fans_db) > _SILENCE_DB)
        self._before = earlier if sounds else None
        self._full: deque[Moments] = deque(maxlen=_KEPT)
        self._room: deque[Moments] = deque(maxlen=_KEPT)
        self._into: deque[Moments] | None = None
        self.heard = Heard()

    def hear_full_speed(self, *, moving: bool = False) -> None:
        """moving: people position the microphone, so only the last seconds count."""
        self._full = self._into = deque(maxlen=_KEPT_MOVING if moving else _KEPT)
        self.heard = Heard()

    def stays(self) -> None:
        """The microphone is in its place, and what it hears there goes on."""
        self._full = self._into = deque(self._full, maxlen=_KEPT)

    def hear_room(self) -> None:
        self._room = self._into = deque(maxlen=_KEPT)

    def forget_room(self) -> None:
        self._room = deque(maxlen=_KEPT)
        self.heard = replace(self.heard, above_room_db=None, air=None)

    def rest(self) -> None:
        """The fans change their speed."""
        self._into = None

    def hear(self, samples: Floats, tones: Sequence[Tone]) -> None:
        """tones: all that have lasted for a while."""
        into = self._into
        if into is None:
            return
        into.append(hear_moments(samples, self._rate))
        full, room = [*self._full], [*self._room]
        now = self.heard
        if into is self._full:
            th = Thresholds()
            steady = tuple(sorted(tone.freq_hz for tone in tones))
            whole = join_moments(full)
            early = len(full) < _FEWEST
            rise, air = None, None
            if self._before is not None:
                rise = _level(whole) - _level(self._before)
                # What the fans hid before may be air or not. A rumble that is new is.
                if (
                    not early
                    and judge_airflow(whole, self._before, th).state == "blowing"
                ):
                    air = "blowing"
            now = Heard(
                rise,
                None if early else rumble_db(whole) >= _RUMBLE_DB,
                not early and has_gusts(whole, th),
                air=air,
                tones_hz=None if not steady and len(full) < _TONES_KNOWN else steady,
            )
        elif full and room:
            loud, quiet = join_moments(full), join_moments(room)
            now = Heard(
                now.rise_db,
                now.rumbles,
                now.in_gusts,
                _level(loud) - _level(quiet),
                now.air
                if len(room) < _FEWEST
                else judge_airflow(loud, quiet, Thresholds()).state,
                now.tones_hz,
            )
        if into is self._into:  # else it began to hear something else meanwhile
            self.heard = now


def _level(moments: Moments) -> float:
    return float(np.median(moments.fans_db))


def fans_text(so_far: SoFar, heard: Heard, *, stopping: bool) -> str:
    """Shown, like the others, below a heading that says "so far" until the judgement.

    stopping: the fans are, or already stand still."""
    place = so_far.place
    if place is not None:
        return f"{_start(louder_text(place))}{_named(place.tones_hz)}."
    if so_far.is_earlier:
        return "Known from the last check. This is compared with the new background."
    if so_far.full is None and not (so_far.recording or so_far.positioning):
        return "Recorded first, at full speed."
    tones = "" if heard.tones_hz is None else _named(heard.tones_hz)
    if stopping and heard.above_room_db is not None:
        if heard.above_room_db < 1:
            return f"No louder than the background{tones}."
        above = f"About {heard.above_room_db:.0f} dB louder than the background"
        return f"{above}{tones}."
    rise = heard.rise_db
    if rise is not None and rise >= HEARD_DB:
        return f"At least {rise:.0f} dB louder than the background{tones}."
    known = "How loud they are is known once they have stopped."
    return f"{_start(tones.removeprefix(', '))}. {known}" if tones else known


def air_text(so_far: SoFar, heard: Heard) -> str:
    if so_far.place is not None:
        findings = so_far.place.findings
        if "air" in findings or "perhaps air" in findings:
            return "May be blowing on the microphone."
        if "air unknown" in findings:
            return "This microphone can't tell, as it doesn't pick up very low pitches."
        return "No sign of air on the microphone."
    if heard.air is not None:
        if heard.air in ("blowing", "possible"):
            return (
                "The fans make a low rumble that the room doesn't have. It may be air "
                "on the microphone."
            )
        if heard.rumbles:
            return "The low rumble goes on without the fans, so the room makes it."
        if heard.air == "unknown":
            return "This microphone doesn't pick up very low pitches."
        return "No sign of air."
    if so_far.is_earlier:
        return "Known once the background is recorded."
    if so_far.full is None and not (so_far.recording or so_far.positioning):
        return "Known once the fans have stopped."
    if heard.rumbles is None:
        return "Listening."
    if not heard.rumbles:
        return "No strong low rumble."
    what = "A low rumble that comes and goes" if heard.in_gusts else "A low rumble"
    return f"{what}. It may be air on the microphone, or a sound of the room."


def background_text(so_far: SoFar, *, stopping: bool) -> str:
    place = so_far.place
    if place is not None:
        if "noisy room" in place.findings:
            return (
                "Recorded. There is steady noise, such as an air conditioner, a heater "
                "or another PC."
            )
        return "Recorded."
    if not stopping:
        return "Known once the fans have stopped."
    if so_far.recording:
        return "Being recorded."
    return "Waiting until the fans have stopped."


def recording_text(so_far: SoFar, *, clipped: bool) -> str:
    """clipped: a moment ago."""
    if so_far.place is not None:
        findings = so_far.place.findings
        if "too loud" in findings:
            return "Too loud for the microphone at times."
        if "fades" in findings:
            return "The microphone fades out steady sounds."
        if "uneven sound" in findings:
            return "There was an intermittent noise."
        return "Clean, no disturbing noise, not too loud."
    if so_far.again:
        return so_far.again
    if clipped:
        return "Too loud for the microphone right now."
    if so_far.recording:
        return "Recording now. Please stay quiet."
    if so_far.full is None or so_far.is_earlier:
        return "Starts as soon as the fans keep their speed."
    if so_far.too_loud:
        return "The fans were too loud for the microphone at times."
    if not is_unspoiled(so_far.full, Thresholds()):
        return "There was a noise while the fans were recorded."
    return "Clean, no disturbing noise, not too loud."


def _named(tones_hz: Sequence[float]) -> str:
    """After a comma."""
    if not tones_hz:
        return ", no steady tone"
    count = len(tones_hz)
    names = [f"{hz:,.0f} Hz" for hz in tones_hz[:_MOST_NAMED]]
    *first, last = names
    listed = f"{', '.join(first)} and {last}" if first else last
    what = f"{count} tone{'s' * (count > 1)}"
    return f", {what}{', such as' if count > _MOST_NAMED else ':'} {listed}"


def _start(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"
