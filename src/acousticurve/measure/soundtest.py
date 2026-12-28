"""The sound test: every fan through its speeds, while the microphone listens."""

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, replace

from ..analysis import FanResult, Recording, Step, analyse_fan, is_unspoiled, record
from ..audio.capture import MicrophoneError
from ..dsp.arrays import Floats
from ..dsp.spectrum import Spectrum
from ..dsp.thresholds import Thresholds
from ..fancontrol.model import Fan, FanControlError, FanLink, Readings
from ..profile.store import Profile
from .miccheck import check_microphone
from .model import (
    Microphone,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
    Stage,
)

_LOOK_EVERY_S = 0.5
"""At fans, FanControl and the cancel button; the fans may be off, so never rarely."""
_STEADY_FOR_S = 2.0
_STEADY_RPM = 15.0
_SETTLE_LEAST_S = 2.5
_SETTLE_MOST_S = 15.0
_NO_SIGNAL_WAIT_S = 8.0
"""How long a fan gets whose speed cannot be read."""
_STOP_MOST_S = 20.0
_REST_S = 10.0
"""The fans run this long before they are all stopped again."""
_TAKES = 3
_OFF_BY = 3.0
"""Percent between what was asked and what the fan got."""
_MOST_REPEATS = 6

_TYPICAL_SETTLE_S = 6.0
_TYPICAL_STOP_S = 6.0


def estimate_seconds(plan: SoundTestPlan) -> float:
    """How long the test takes when nothing has to be recorded again."""
    listen = _TYPICAL_SETTLE_S + plan.record_s
    room = _TYPICAL_STOP_S + plan.room_s
    background = _TYPICAL_STOP_S + _SETTLE_LEAST_S + plan.record_s
    per_fan = background + len(plan.percents) * listen
    return plan.countdown_s + 2 * listen + room + len(plan.fans) * per_fan


@dataclass(frozen=True)
class _Sweep:
    result: FanResult
    spectra: Mapping[str, Spectrum]


class SoundTest:
    """One run of the test. clock and sleep are replaced in tests."""

    def __init__(
        self,
        link: FanLink,
        microphone: Microphone,
        plan: SoundTestPlan,
        th: Thresholds,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._link = link
        self._microphone = microphone
        self._plan = plan
        self._th = th
        self._clock = clock
        self._sleep = sleep
        self._on_progress: Callable[[Progress], None] = lambda progress: None
        self._cancelled = threading.Event()
        self._done = 0
        self._total = 3 + len(plan.fans) * (1 + len(plan.percents))
        self._asked: dict[str, float] = {}
        self._left_out_in_a_row = 0

    def run(
        self, on_progress: Callable[[Progress], None], cancelled: threading.Event
    ) -> SoundTestResult:
        """Blocks until the test is over; the fans are given back in any case."""
        self._on_progress = on_progress
        self._cancelled = cancelled
        try:
            try:
                return self._run()
            finally:
                try:
                    self._tell("restoring", "Giving the fans back to FanControl")
                finally:
                    self._link.end()
        except (FanControlError, MicrophoneError) as error:
            raise SoundTestError(str(error)) from error

    def _run(self) -> SoundTestResult:
        fans = self._chosen_fans()
        for left in range(self._plan.countdown_s, 0, -1):
            self._tell("countdown", f"Starting in {left} s. Please keep quiet")
            self._pause(1)
        hold = self._plan.hold_percent
        self._check_cancelled()
        self._link.begin([f.identifier for f in fans], hold)
        self._asked = {f.identifier: hold for f in fans}
        notes = self._check_microphone(fans)
        room = self._record_room(fans, notes)
        spectra: dict[str, Spectrum] = {"room": room.spectrum}
        results: list[FanResult] = []
        for fan in fans:
            others = [f for f in fans if f is not fan]
            sweep = self._sweep(fan, others, room)
            spectra |= sweep.spectra
            result = sweep.result
            results.append(replace(result, notes=[*notes, *result.notes]))
        profile = Profile(
            self._microphone.name,
            self._plan.microphone_kind,
            self._microphone.mode,
            None,
            results,
        )
        return SoundTestResult(profile, spectra)

    def _chosen_fans(self) -> list[Fan]:
        """With names that differ, since the names are what tells the results apart."""
        if not self._plan.fans:
            raise SoundTestError("Choose at least one fan to test.")
        known = {f.identifier: f for f in self._link.fans()}
        chosen: list[Fan] = []
        for identifier in self._plan.fans:
            if identifier not in known:
                raise SoundTestError(
                    "FanControl no longer has one of the fans you chose. "
                    "Go back and choose again."
                )
            fan = known[identifier]
            name, number = fan.name, 1
            while any(f.name == name for f in chosen):
                number += 1
                name = f"{fan.name} ({number})"
            chosen.append(replace(fan, name=name))
        return chosen

    def _check_microphone(self, fans: Sequence[Fan]) -> list[str]:
        self._tell("microphone", "Checking the microphone with the fans quiet")
        self._settle(fans)
        quiet, _ = self._listen(self._plan.record_s)
        self._done += 1
        self._tell("microphone", "Checking the microphone with the fans at full speed")
        self._set(fans, 100)
        self._settle(fans)
        loud, rate = self._listen(self._plan.record_s)
        self._done += 1
        kind = self._plan.microphone_kind
        check = self._watched(lambda: check_microphone(quiet, loud, rate, kind))
        if not check.usable:
            raise SoundTestError(" ".join(check.warnings))
        return list(check.warnings)

    def _record_room(self, fans: Sequence[Fan], notes: list[str]) -> Recording:
        room, running = self._stop_all_and_listen(fans)
        for _ in range(_TAKES - 1):
            if is_unspoiled(room, self._th):
                break
            self._tell("room", "There was a noise. The fans run before the next try")
            self._settle(fans)
            self._pause(_REST_S)
            room, running = self._stop_all_and_listen(fans)
        notes += [
            f"{f.name} did not stop, so the recording of the room has its sound in it"
            for f in fans
            if f.identifier in running
        ]
        if not is_unspoiled(room, self._th):
            notes.append("The recording of the room was unsteady")
        self._done += 1
        return room

    def _stop_all_and_listen(self, fans: Sequence[Fan]) -> tuple[Recording, set[str]]:
        """The room, and the fans that ran on all the same."""
        self._tell("room", "All fans off, to hear the room")
        self._set(fans, 0)
        self._wait_until_stopped(fans)
        running = self._running(fans)
        heard = self._listen(self._plan.room_s)
        running |= self._running(fans)
        self._set(fans, self._plan.hold_percent)
        return self._watched(lambda: record(*heard)), running

    def _sweep(self, fan: Fan, others: Sequence[Fan], room: Recording) -> _Sweep:
        notes: list[str] = []
        background = self._record_background(fan, others, notes)
        self._done += 1
        steps: list[Step] = []
        for percent in self._plan.percents:
            step = self._step(fan, percent, "step", f"{fan.name} at {percent:g} %")
            if isinstance(step, Step):
                steps.append(step)
            else:
                notes.append(
                    f"Left out {percent:g} %: FanControl ran the fan at "
                    f"{step:.0f} % instead"
                )
            self._done += 1

        def analyse() -> FanResult:
            return analyse_fan(
                fan.name, fan.identifier, steps, room, background, self._th
            )

        result = self._watched(analyse)
        doubtful = _to_repeat(result, self._th)
        for i in doubtful:
            percent = steps[i].percent
            message = f"{fan.name} at {percent:g} %, to make sure"
            again = self._step(fan, percent, "repeat", message)
            if isinstance(again, Step):
                steps[i] = replace(steps[i], repeat=again.recording)
        if doubtful:
            result = self._watched(analyse)
        spectra = {f"{fan.name}/{s.percent:g}": s.recording.spectrum for s in steps}
        spectra[f"{fan.name}/reference"] = background.spectrum
        return _Sweep(replace(result, notes=[*notes, *result.notes]), spectra)

    def _record_background(
        self, fan: Fan, others: Sequence[Fan], notes: list[str]
    ) -> Recording:
        message = f"{fan.name} off, to hear everything else"
        self._tell("background", message)
        self._set(others, self._plan.hold_percent)
        self._set([fan], 0)
        self._wait_until_stopped([fan])
        self._settle(others)
        running = self._running([fan])
        background = self._record_unspoiled("background", message)
        if running | self._running([fan]):
            notes.append(
                f"{fan.name} did not stop, so the recording of its background has "
                "its sound in it"
            )
        if not is_unspoiled(background, self._th):
            notes.append("The recording of the background was unsteady")
        return background

    def _step(
        self, fan: Fan, percent: float, stage: Stage, message: str
    ) -> Step | float:
        """The step, or the percent the fan ran at instead."""
        self._tell(stage, message)
        self._set([fan], percent)
        self._settle([fan])
        before = self._link.read()
        if not self._is_off(fan, before):
            recording = self._record_unspoiled(stage, message)
            after = self._link.read()
            if not self._is_off(fan, after):
                self._left_out_in_a_row = 0
                rpms = [
                    rpm
                    for rpm in (_rpm(fan, before), _rpm(fan, after))
                    if rpm is not None
                ]
                rpm = sum(rpms) / len(rpms) if rpms else None
                return Step(percent, rpm, recording)
            before = after
        self._left_out_in_a_row += 1
        got = before.percent.get(fan.identifier) or 0.0
        if self._left_out_in_a_row == 2:
            raise SoundTestError(
                f"FanControl twice ran {fan.name} at another speed than the test "
                f"asked for, last at {got:.0f} % instead of {percent:g} %. The PC may "
                "be too warm. Close heavy programs, let it cool down and try again."
            )
        return got

    def _record_unspoiled(self, stage: Stage, message: str) -> Recording:
        taken = self._record()
        for _ in range(_TAKES - 1):
            if is_unspoiled(taken, self._th):
                break
            self._tell(stage, f"{message}, again because of a noise")
            taken = self._record()
        return taken

    def _record(self) -> Recording:
        heard = self._listen(self._plan.record_s)
        return self._watched(lambda: record(*heard))

    def _listen(self, seconds: float) -> tuple[Floats, int]:
        return self._watched(lambda: self._microphone.record(seconds))

    def _watched[T](self, work: Callable[[], T]) -> T:
        """Do this on another thread, which is left behind when the test has to end."""
        self._look()
        thread = ThreadPoolExecutor(1)
        result = thread.submit(work)
        thread.shutdown(wait=False)
        while not wait([result], _LOOK_EVERY_S).done:
            self._look()
        return result.result()

    def _look(self) -> None:
        """Reading fails when FanControl hangs, and with it the guard on the heat."""
        self._check_cancelled()
        if self._asked:
            self._link.read()

    def _set(self, fans: Sequence[Fan], percent: float) -> None:
        for fan in fans:
            self._asked[fan.identifier] = percent
            self._link.set_percent(fan.identifier, percent)

    def _settle(self, fans: Sequence[Fan]) -> None:
        """Wait until the fans have taken up their new speed and keep it."""
        if not fans:
            return
        start = self._clock()
        seen: dict[str, list[tuple[float, float]]] = {f.identifier: [] for f in fans}
        while (elapsed := self._clock() - start) < _SETTLE_MOST_S:
            readings = self._link.read()
            steady = [self._is_steady(f, readings, seen, elapsed) for f in fans]
            if elapsed >= _SETTLE_LEAST_S and all(steady):
                return
            self._pause(_LOOK_EVERY_S)

    def _is_steady(
        self,
        fan: Fan,
        readings: Readings,
        seen: Mapping[str, list[tuple[float, float]]],
        now: float,
    ) -> bool:
        rpm = _rpm(fan, readings)
        if rpm is None:
            return now >= _NO_SIGNAL_WAIT_S
        speeds = seen[fan.identifier]
        if self._is_off(fan, readings):
            # Until the command has arrived, the old speed looks steady.
            speeds.clear()
            return False
        speeds.append((now, rpm))
        while len(speeds) > 1 and speeds[1][0] <= now - _STEADY_FOR_S:
            speeds.pop(0)
        values = [speed for _, speed in speeds]
        return (
            now - speeds[0][0] >= _STEADY_FOR_S
            and max(values) - min(values) < _STEADY_RPM
        )

    def _wait_until_stopped(self, fans: Sequence[Fan]) -> None:
        start = self._clock()
        while (elapsed := self._clock() - start) < _STOP_MOST_S:
            readings = self._link.read()
            blind = any(_rpm(f, readings) is None for f in fans)
            if not self._running(fans, readings) and not (
                blind and elapsed < _NO_SIGNAL_WAIT_S
            ):
                return
            self._pause(_LOOK_EVERY_S)

    def _running(
        self, fans: Sequence[Fan], readings: Readings | None = None
    ) -> set[str]:
        """Those known to turn; without a speed signal nobody can tell."""
        now = readings or self._link.read()
        return {f.identifier for f in fans if _rpm(f, now)}

    def _is_off(self, fan: Fan, readings: Readings) -> bool:
        """Whether the fan got another percent than it was asked for."""
        percent = readings.percent.get(fan.identifier)
        asked = self._asked[fan.identifier]
        return percent is not None and abs(percent - asked) > _OFF_BY

    def _pause(self, seconds: float) -> None:
        end = self._clock() + seconds
        while (left := end - self._clock()) > 0:
            self._look()
            self._sleep(min(left, _LOOK_EVERY_S))
        self._check_cancelled()

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise SoundTestError("You stopped the test.")

    def _tell(self, stage: Stage, message: str) -> None:
        self._on_progress(Progress(stage, message, self._done, self._total))


def _rpm(fan: Fan, readings: Readings) -> float | None:
    return readings.rpm.get(fan.identifier) if fan.has_speed_signal else None


def _to_repeat(result: FanResult, th: Thresholds) -> list[int]:
    """The steps whose second recording can settle an unconfirmed tone.

    A tone counts only if it is heard again at every one of its speeds, so a tone is
    taken with all of them or not at all. Without a speed signal, a tone heard at one
    speed only may be the fan's own, which a second recording would seem to confirm.
    """
    least = 1 if any(s.rpm for s in result.steps) else 2
    doubtful: list[tuple[float, tuple[int, ...]]] = []
    for tone in result.fixed:
        if not tone.confirmed and len(tone.steps) >= least:
            strength = max(
                (
                    t.excess_db
                    for i in tone.steps
                    for t in result.steps[i].tones
                    if abs(t.freq_hz - tone.freq_hz) <= th.same_frequency_hz
                ),
                default=0.0,
            )
            doubtful.append((strength, tone.steps))
    chosen: set[int] = set()
    for _, steps in sorted(doubtful, reverse=True):
        if len(chosen | set(steps)) <= _MOST_REPEATS:
            chosen |= set(steps)
    return sorted(chosen)
