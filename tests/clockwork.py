"""The demo in steps, so that it always arrives at exactly the same picture.

The demo is a real session, with threads and a clock. Here, time stands still while
any of them works, and moves only once all of them wait. The day is fixed too.
"""

import math
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar, Self, override
from unittest.mock import patch

from acousticurve.audio.devices import InputDevice
from acousticurve.fancontrol.model import Readings
from acousticurve.measure.soundtest import SoundTest
from acousticurve.ui import demo
from acousticurve.ui.demo import DemoPc, DemoSession, DemoState
from acousticurve.ui.live import LiveFrame
from acousticurve.ui.microphones import Microphones
from acousticurve.ui.services import OnBlock
from acousticurve.ui.session import Session
from acousticurve.ui.worker import Worker

NOW = datetime(2026, 12, 29, 18, 0)
"""The demo's files are from this day and the one before."""
_STEP_S = 0.1
_BLOCK_S = 0.02
_PATIENCE_S = 60.0
_ON_THE_WAY = 10
"""So many steps at each look, while the demo passes over what nobody is to see."""
_FAST = 0.01
"""The pace of the demo while it does that, or less."""
_KNOW_THE_DAY = (
    "acousticurve.measure.soundtest",
    "acousticurve.ui.comparison",
    "acousticurve.ui.demo",
    "acousticurve.ui.demo_cooling",
    "acousticurve.ui.demo_library",
    "acousticurve.ui.library",
)


type Action = Callable[[Session], None]


class _FixedDay(datetime):
    @classmethod
    @override
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls.combine(NOW.date(), NOW.time(), tz)


class _QuietMicrophone(demo._DemoMicrophone):
    """Its thread does nothing: Clockwork plays the sound."""

    def __init__(self, device: InputDevice, on_block: OnBlock, pc: DemoPc) -> None:
        self._sound = demo._Sound(pc.fans, seed=1)
        self._played = 0
        super().__init__(device, on_block, pc)

    @override
    def _play(self) -> None:
        pass

    def play_block(self) -> None:
        pc = self._pc
        count = int(_BLOCK_S * self.rate)
        samples = self._sound.render(count, pc.percents(), pc.far_db, in_air=pc.in_air)
        self._played += 1
        if self._played % demo._TAP_EVERY_BLOCKS == 0 and not pc.taken:
            samples *= 40
        self._on_block(samples * (not pc.muted), False)


@dataclass(eq=False)
class _Sleeper:
    until_s: float


class Clockwork:
    in_use: ClassVar[Clockwork | None] = None
    """The one that is running(), for what turns every session."""

    def __init__(self, *, strict: bool = True) -> None:
        """strict: only turn() moves time. Otherwise every look at the session does."""
        self._strict = strict
        self._now_s = 1000.0
        self._changed = threading.Condition()
        self._working = 0
        """Threads that have something to do."""
        self._sleepers: list[_Sleeper] = []
        """A test, or its recording. That can still sleep after the test was stopped."""
        self._over = False
        self._turns = False
        self._heard_s = 0.0
        self._earlier: LiveFrame | None = None

    @property
    def now_s(self) -> float:
        return self._now_s

    def session(self, state: DemoState, folder: Path) -> DemoSession:
        """In this state, which is then the same every time. Within running()."""
        session = DemoSession(folder, state)
        session.start()
        self._settle()
        deadline = time.monotonic() + _PATIENCE_S
        while not session.arrived:
            assert time.monotonic() < deadline, f"{state} never came"
            self.turn(session)
        return session

    def turn(self, session: Session) -> None:
        """Let the window's side and the threads do all they can, then move time."""
        self._turns = True
        try:
            session.pump()
        finally:
            self._turns = False
        self._move(session, at_once=True)

    def _move(self, session: Session, *, at_once: bool) -> None:
        """at_once: to where the test goes on, if nobody hears the time between."""
        self._settle()
        microphones = session._microphones
        hears = microphones.watched or not session.testing
        microphone = microphones.running
        step_s = _STEP_S
        if (wakes_at := self._wakes_at()) is not None:
            left = wakes_at - self._now_s
            step_s = min(left, _STEP_S) if hears or not at_once else left
        self._now_s += step_s
        if hears and isinstance(microphone, _QuietMicrophone):
            self._heard_s += step_s
            while self._heard_s >= _BLOCK_S:
                self._heard_s -= _BLOCK_S
                microphone.play_block()
            self._earlier = microphones._look_at_sound(self._earlier, self._now_s)
        else:
            self._earlier = None
        if wakes_at is not None and self._now_s >= wakes_at - 1e-9:
            self._wake(self._now_s + 1e-9)
            self._settle()

    def _wakes_at(self) -> float | None:
        with self._changed:
            return min((sleeper.until_s for sleeper in self._sleepers), default=None)

    def finish(self) -> None:
        """From now on nothing waits, so that the session can be closed."""
        with self._changed:
            self._over = True
            self._wake(math.inf)

    def _wake(self, until_s: float) -> None:
        with self._changed:
            asleep = [s for s in self._sleepers if s.until_s > until_s]
            self._working += len(self._sleepers) - len(asleep)
            self._sleepers = asleep
            self._changed.notify_all()

    def _settle(self) -> None:
        with self._changed:
            done = self._changed.wait_for(lambda: self._working == 0, _PATIENCE_S)
        assert done, "a thread of the demo never came to rest"

    def _sleep(self, seconds: float) -> None:
        """On the thread of a test."""
        with self._changed:
            if self._over:
                self._now_s += seconds
                return
            sleeper = _Sleeper(self._now_s + seconds)
            self._sleepers.append(sleeper)
            self._working -= 1
            self._changed.notify_all()
            self._changed.wait_for(lambda: sleeper not in self._sleepers)

    def _await(self, wait: Callable[[], bool]) -> bool:
        """Until somebody does something, which time does not wait for."""
        self._done()
        try:
            return wait()
        finally:
            with self._changed:
                self._working += 1

    def _watch[T](
        self, watched: Callable[[Callable[[], T]], T], work: Callable[[], T]
    ) -> T:
        """A test does this on a thread of its own, and waits for it or leaves it.
        Only one of the two counts as working, until the other is left."""
        begun = ended = left = False

        def counted() -> T:
            nonlocal begun, ended
            with self._changed:
                begun = True
                self._working += left
            try:
                return work()
            finally:
                with self._changed:
                    ended = True
                    self._working -= left
                    self._changed.notify_all()

        try:
            return watched(counted)
        finally:
            with self._changed:
                left = True
                self._working += begun and not ended

    def _done(self) -> None:
        with self._changed:
            self._working -= 1
            self._changed.notify_all()

    @contextmanager
    def running(self) -> Generator[Self]:
        of, awaited = self, list[threading.Event]()
        submit, pump, pump_demo = Worker.submit, Session.pump, DemoSession.pump
        close, give_back = Session.close, Session.give_back

        def submit_counted[T](
            worker: Worker,
            work: Callable[[], T],
            done: Callable[[T], None],
            failed: Callable[[str], None],
        ) -> None:
            with self._changed:
                self._working += 1
            submit(worker, work, done, failed)
            # After the job, and after the inbox has what follows from it.
            worker._jobs.put(self._done)

        def while_time_goes_on(wait: Callable[[Session], None]) -> Action:
            """These wait for a thread, and nobody can turn the session meanwhile."""

            def waits(session: Session) -> None:
                self.finish()
                wait(session)
                self._over = False

            return waits

        def close_at_once(session: Session) -> None:
            for event in awaited:
                event.set()  # nobody is there any more who could do it
            close(session)

        def pump_and_move(session: Session) -> None:
            pump(session)
            if not (self._strict or self._turns or isinstance(session, DemoSession)):
                self._move(session, at_once=False)

        def pump_demo_and_move(session: DemoSession) -> None:
            pump_demo(session)
            if self._strict or self._turns:
                return
            self._move(session, at_once=False)
            for _ in range(_ON_THE_WAY):
                if session.arrived or session._pc.pace > _FAST:
                    return
                pump_demo(session)
                self._move(session, at_once=True)

        watched = SoundTest._watched

        def watch[T](
            test: SoundTest,
            work: Callable[[], T],
            check: Callable[[Readings], None] = lambda readings: None,
        ) -> T:
            return self._watch(lambda counted: watched(test, counted, check), work)

        def clock() -> float:
            return self._now_s

        def clock_of(_: DemoPc) -> float:
            return self._now_s

        def sleep(_: DemoPc, seconds: float) -> None:
            self._sleep(seconds)

        class Awaited(threading.Event):
            def __init__(self) -> None:
                super().__init__()
                awaited.append(self)

            @override
            def wait(self, timeout: float | None = None) -> bool:
                return of._await(lambda: super(Awaited, self).wait(timeout))

        def listen(_: Microphones) -> None:
            """turn() looks at the sound instead."""

        changes = [
            patch.object(Worker, "submit", submit_counted),
            patch.object(Session, "close", while_time_goes_on(close_at_once)),
            patch.object(Session, "give_back", while_time_goes_on(give_back)),
            patch.object(Session, "pump", pump_and_move),
            patch.object(DemoSession, "pump", pump_demo_and_move),
            patch.object(SoundTest, "_watched", watch),
            patch.object(Microphones, "_listen", listen),
            patch.object(demo, "_DemoMicrophone", _QuietMicrophone),
            # The demo waits for these alone. Everybody else has the real ones.
            patch.object(
                demo,
                "threading",
                SimpleNamespace(**{**vars(threading), "Event": Awaited}),
            ),
            patch.object(DemoPc, "clock", clock_of),
            patch.object(DemoPc, "sleep", sleep),
            patch("acousticurve.ui.checking.monotonic", clock),
            patch("acousticurve.ui.microphones.monotonic", clock),
            *(patch(f"{module}.datetime", _FixedDay) for module in _KNOW_THE_DAY),
        ]
        for change in changes:
            change.start()
        Clockwork.in_use = self
        try:
            yield self
        finally:
            Clockwork.in_use = None
            for change in reversed(changes):
                change.stop()
