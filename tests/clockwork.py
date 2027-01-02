"""The demo in steps, so that it always arrives at exactly the same picture.

The demo is a real session, with threads and a clock. Here, time stands still while
any of them works, and moves only once all of them wait. The day is fixed too.
"""

import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Self, override
from unittest.mock import patch

from acousticurve.audio.devices import InputDevice
from acousticurve.ui import demo
from acousticurve.ui.demo import DemoPc, DemoSession, DemoState
from acousticurve.ui.live import LiveFrame
from acousticurve.ui.microphones import Microphones
from acousticurve.ui.services import OnBlock
from acousticurve.ui.worker import Worker

NOW = datetime(2026, 12, 29, 18, 0)
"""The demo's files are from this day and the one before."""
_STEP_S = 0.1
_BLOCK_S = 0.02
_PATIENCE_S = 60.0
_KNOW_THE_DAY = (
    "acousticurve.measure.soundtest",
    "acousticurve.ui.comparison",
    "acousticurve.ui.demo",
    "acousticurve.ui.demo_cooling",
    "acousticurve.ui.demo_library",
    "acousticurve.ui.library",
)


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
        samples = self._sound.render(count, pc.percents(), pc.far_db)
        self._played += 1
        if self._played % demo._TAP_EVERY_BLOCKS == 0 and not pc.taken:
            samples *= 40
        self._on_block(samples * (not pc.muted), False)


class Clockwork:
    def __init__(self) -> None:
        self._now_s = 1000.0
        self._changed = threading.Condition()
        self._working = 0
        """Threads that have something to do."""
        self._wakes_at: float | None = None
        """When the test goes on, which sleeps now."""
        self._over = False
        self._heard_s = 0.0
        self._earlier: LiveFrame | None = None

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

    def turn(self, session: DemoSession) -> None:
        """Let the window's side and the threads do all they can, then move time."""
        session.pump()
        self._settle()
        microphones = session._microphones
        hears = microphones.watched or not session.testing
        microphone = microphones.running
        step_s = _STEP_S
        if self._wakes_at is not None:
            left = self._wakes_at - self._now_s
            step_s = min(left, _STEP_S) if hears else left
        self._now_s += step_s
        if hears and isinstance(microphone, _QuietMicrophone):
            self._heard_s += step_s
            while self._heard_s >= _BLOCK_S:
                self._heard_s -= _BLOCK_S
                microphone.play_block()
            self._earlier = microphones._look_at_sound(self._earlier, self._now_s)
        else:
            self._earlier = None
        if self._wakes_at is not None and self._now_s >= self._wakes_at - 1e-9:
            self._wake()
            self._settle()

    def finish(self) -> None:
        """From now on nothing waits, so that the session can be closed."""
        self._over = True
        if self._wakes_at is not None:
            self._wake()

    def _wake(self) -> None:
        with self._changed:
            self._wakes_at = None
            self._working += 1
            self._changed.notify_all()

    def _settle(self) -> None:
        with self._changed:
            done = self._changed.wait_for(lambda: self._working == 0, _PATIENCE_S)
        assert done, "a thread of the demo never came to rest"

    def _sleep(self, seconds: float) -> None:
        """On the thread of a test."""
        if self._over:
            self._now_s += seconds
            return
        with self._changed:
            self._wakes_at = self._now_s + seconds
            self._working -= 1
            self._changed.notify_all()
            self._changed.wait_for(lambda: self._wakes_at is None)

    def _done(self) -> None:
        with self._changed:
            self._working -= 1
            self._changed.notify_all()

    @contextmanager
    def running(self) -> Generator[Self]:
        submit = Worker.submit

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

        def clock() -> float:
            return self._now_s

        def clock_of(_: DemoPc) -> float:
            return self._now_s

        def sleep(_: DemoPc, seconds: float) -> None:
            self._sleep(seconds)

        def listen(_: Microphones) -> None:
            """turn() looks at the sound instead."""

        changes = [
            patch.object(Worker, "submit", submit_counted),
            patch.object(Microphones, "_listen", listen),
            patch.object(demo, "_DemoMicrophone", _QuietMicrophone),
            patch.object(DemoPc, "clock", clock_of),
            patch.object(DemoPc, "sleep", sleep),
            patch("acousticurve.ui.checking.monotonic", clock),
            patch("acousticurve.ui.microphones.monotonic", clock),
            *(patch(f"{module}.datetime", _FixedDay) for module in _KNOW_THE_DAY),
        ]
        for change in changes:
            change.start()
        try:
            yield self
        finally:
            for change in reversed(changes):
                change.stop()
