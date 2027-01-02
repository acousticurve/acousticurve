"""The check of the microphone's position while it runs: what it hears so far."""

import math
from collections.abc import Callable
from time import monotonic

import numpy as np

from ..dsp.arrays import Floats
from ..dsp.spectrum import Spectrum
from ..measure.model import Place, Progress, SoundTestPlan, Stage
from ..measure.placement import GOOD_SHARE
from ..measure.so_far import (
    EVERY_S,
    Ear,
    SoFar,
    air_text,
    background_text,
    fans_text,
    recording_text,
)
from ..measure.soundtest import check_seconds, on_purpose_text
from .live import LiveFrame, LiveView
from .pages import NO_CURVE, CheckChart, CheckLine, CheckNow, CheckPhase, PlaceNow

_LATE_S = 0.2
"""The sound arrives this much later than the word that a recording has begun."""
_SPEAK_EVERY_S = 8.0
_FAST: tuple[Stage, ...] = "position", "microphone", "flush"
"""The stages with the fans at full speed."""
_LONG_S, _SHORT_S = 90, 40

_FULL, _COOLING, _STOPPED = "Fans at full speed", "Cooling down", "Fans stopped"


def shown_place(now: Place) -> PlaceNow:
    starts = now.starts_in_s
    return PlaceNow(
        now.advice,
        now.share,
        GOOD_SHARE,
        now.good,
        now.can_go_on,
        now.hint,
        on_purpose_text(now.minutes_left),
        "" if starts is None else f"Recording starts in {starts} s.",
        now.at_least,
    )


class LiveCheck:
    """hear is called on the thread that listens, and the rest on the window's."""

    def __init__(
        self,
        plan: SoundTestPlan,
        clock: Callable[[], float],
        before: Floats,
        rate: int,
        *,
        alone: bool,
    ) -> None:
        """before: the last seconds before the fans were sped up. alone: no sound test
        follows."""
        self._left = "left" if alone else "left for this check"
        self._clock = clock
        self._ear = Ear(before, rate)
        self._rate = rate
        self._full_s, self._flush_s, self._room_s = check_seconds(plan)
        self._record_s = plan.record_s
        self._so_far = SoFar(is_earlier=plan.heard is not None)
        self._stage: Stage = "countdown"
        self._since = clock()
        self._fast_since = clock()
        """When the fans were first asked for full speed."""
        self._position: Place | None = None
        self._over = False
        self._flushes = plan.heard is None
        self._moved = False
        """People have looked for another position, so nothing from before counts."""
        self._listens_from = math.inf
        self._heard_at = 0.0
        self._clipped = False
        self._said: dict[str, str] = {}
        self._spoken = ""
        self._spoke_at = -math.inf

    @property
    def is_shown(self) -> bool:
        if self._stage == "restoring" and self._so_far.place is None:
            return False
        return not self._over and self._stage != "place"

    @property
    def recorded(self) -> tuple[Spectrum, ...]:
        """To draw: the fans at full speed, and then the room."""
        both = (self._so_far.full, self._so_far.room)
        return tuple(one.spectrum for one in both if one is not None)

    def add(self, progress: Progress) -> None:
        if progress.stage == "pair" or progress.heard is not None:
            self._over = True
        if self._over:
            return
        judged = self._so_far.place is not None
        again = ("place", "position", "microphone", "restoring")
        if judged and progress.stage not in again:
            return
        self._add_position(progress)
        if progress.stage == "place":
            self._moved = True
            self._ear = Ear(np.zeros(self._rate), self._rate)
        if progress.stage != self._stage:
            if progress.stage == "flush" and self._stage == "room":
                # The PC got too warm, and the background begins again after it.
                self._pause()
                self._ear.forget_room()
            if progress.stage in _FAST and self._stage not in _FAST:
                self._fast_since = self._clock()
            positioned = self._stage == "position"
            self._stage, self._since = progress.stage, self._clock()
            if progress.stage in ("place", "room"):
                self._pause()
            if progress.stage in ("position", "microphone") and not positioned:
                self._flushes = not self._moved
                self._so_far = SoFar()
            self._flushes |= progress.stage == "flush"
        before, now = self._so_far, progress.so_far
        if now is None:
            return
        self._so_far = now
        begins = now.recording and not before.recording
        if begins and before.positioning:
            self._ear.stays()
        elif begins or (now.again and now.again != before.again):
            if progress.stage == "microphone":
                self._ear.hear_full_speed()
            else:
                self._ear.hear_room()
            self._listens_from = monotonic() + _LATE_S
        elif before.recording and not now.recording and progress.stage == "room":
            self._pause()

    def _add_position(self, progress: Progress) -> None:
        """Listen as soon as the fans keep their speed."""
        before, now = self._position, progress.place
        self._position = now if progress.stage == "position" else None
        if self._position is None or self._position.starts_in_s is None:
            return
        if before is None or before.starts_in_s is None:
            self._ear.hear_full_speed(moving=True)
            self._listens_from = monotonic() + _LATE_S

    def _pause(self) -> None:
        self._listens_from = math.inf
        self._ear.rest()

    def hear(self, view: LiveView, frame: LiveFrame) -> None:
        self._clipped = frame.snapshot.clipped
        now = monotonic()
        if now - max(self._listens_from, self._heard_at) >= EVERY_S:
            self._heard_at = now
            self._ear.hear(view.latest(EVERY_S), frame.lasting)

    def chart(self, frame: LiveFrame | None) -> CheckChart:
        if frame is None:
            return CheckChart(NO_CURVE, NO_CURVE, (), NO_CURVE)
        full, room, *_ = (*frame.recorded, NO_CURVE, NO_CURVE)
        return CheckChart(frame.now, full, frame.marks(), room)

    def page(self, heat: str) -> CheckNow:
        """heat: how warm the PC is."""
        lines = self._lines()
        done = self._so_far.place is not None
        return CheckNow(
            self._phases(heat),
            "" if done else self._time_left(),
            lines,
            done,
            self._speak(lines, done=done),
            self._so_far.full is not None,
            self._so_far.room is not None,
            None if self._position is None else shown_place(self._position),
        )

    def _lines(self) -> tuple[CheckLine, ...]:
        so_far, heard = self._so_far, self._ear.heard
        stopping = self._stage != "countdown" and self._stage not in _FAST
        live = (
            CheckLine("Fans", fans_text(so_far, heard, stopping=stopping)),
            CheckLine("Airflow", air_text(so_far, heard)),
        )
        if self._position is not None:
            return live  # the others say nothing new yet
        return (
            *live,
            CheckLine("Background", background_text(so_far, stopping=stopping)),
            CheckLine("Recording", recording_text(so_far, clipped=self._clipped)),
        )

    def _phases(self, heat: str) -> tuple[CheckPhase, ...]:
        names = [_FULL, _COOLING, _STOPPED]
        if self._so_far.is_earlier:
            names.remove(_FULL)
        if not self._flushes:
            names.remove(_COOLING)
        here = {"flush": _COOLING, "room": _STOPPED}.get(self._stage, names[0])
        at = names.index(here)
        if self._stage == "countdown":
            at = -1
        if self._so_far.place is not None:
            at = len(names)
        texts = {
            _FULL: "Recording the fans"
            if self._position is None
            else "Move the microphone now",
            _COOLING: heat if here == _COOLING and heat else "Blowing out warm air",
            _STOPPED: "Recording the background",
        }
        return tuple(
            CheckPhase(
                name, texts[name], "done" if i < at else "now" if i == at else "next"
            )
            for i, name in enumerate(names)
        )

    def _time_left(self) -> str:
        """Typically. How long the PC takes to cool down is not known before."""
        now = self._clock()
        fast_s = self._full_s + self._flush_s if self._flushes else self._full_s
        if self._so_far.is_earlier:
            fast_s = self._flush_s if self._flushes else 0.0
        if self._stage == "room":
            left = max(self._room_s - (now - self._since), 0.0)
        else:
            left = self._room_s + fast_s
            if self._stage in _FAST:
                left = max(left - (now - self._fast_since), self._room_s)
        if self._position is not None:
            waits_s = self._position.starts_in_s or 0
            left = max(left, waits_s + self._record_s + self._room_s)
        if left >= _LONG_S:
            return f"About {left / 60:.0f} minutes {self._left}"
        about = "About 1 minute" if left >= _SHORT_S else "Less than a minute"
        return f"{about} {self._left}"

    def _speak(self, lines: tuple[CheckLine, ...], *, done: bool) -> str:
        """Each line that is new, but the result at once."""
        now = self._clock()
        new = [line for line in lines if self._said.get(line.name) != line.text]
        result = done and not self._said.get("done")
        if new and (result or now - self._spoke_at >= _SPEAK_EVERY_S):
            said = lines if result else new
            told = " ".join(f"{line.name}: {line.text}" for line in said)
            self._spoken = told if done else f"So far. {told}"
            self._said = {line.name: line.text for line in lines}
            self._said["done"] = "yes" if done else ""
            self._spoke_at = now
        return self._spoken
