"""Notice when FanControl's guards on the heat have stopped working.

FanControl reads every sensor and moves every fan in one loop, and a graphics driver
that hangs can hold that loop for a minute or more. It still answers, but the guards
stand still. And they are blind once the processor's temperature is gone.
"""

import threading
from collections.abc import Sequence
from time import monotonic

from .guards import is_believable
from .model import FanControlError
from .rpc import Rpc, Sensor

LOOK_EVERY_S = 1.0
_LONGEST_GAP_S = 10.0


class GuardWatch:
    """Looks once a second on its own thread, as a test may not read for a while."""

    def __init__(self, rpc: Rpc, processors: Sequence[str]) -> None:
        """processors: the temperatures that must not be lost."""
        self._rpc = rpc
        self._seen: list[Sensor] = []
        self._since = monotonic()
        self._stalled = False
        self._believable_at = dict.fromkeys(processors, self._since)
        self._blind = False
        self._looking = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """No more looks. One that has begun goes on until it has its answer."""
        self._stop.set()

    def join(self) -> None:
        self._thread.join()

    def check(self) -> None:
        """Raise if it happened at any time: the fans were not where they should be."""
        if self._stalled:
            raise FanControlError(
                "FanControl has stopped updating your temperatures and fans, so the "
                "test stopped. A graphics driver that hangs can cause this. Try again "
                "in a few minutes."
            )
        if self._blind:
            raise FanControlError(
                "The test ended, because FanControl no longer shows a CPU temperature "
                "that can be right. Check there what the CPU shows, then start again."
            )

    def look(self) -> None:
        with self._looking:
            try:
                sensors = self._rpc.sensors()
            except FanControlError:
                sensors = self._seen
            now = monotonic()
            # All sensors, as a few temperatures can well stay the same. And as text, in
            # which a value that is no number is equal to itself.
            if repr(sensors) != repr(self._seen):
                self._seen, self._since = sensors, now
            elif now - self._since >= _LONGEST_GAP_S:
                self._stalled = True
            shown = {s.identifier: s.value for s in sensors}
            for processor, believable_at in self._believable_at.items():
                if is_believable(shown.get(processor)):
                    self._believable_at[processor] = now
                elif now - believable_at >= _LONGEST_GAP_S:
                    self._blind = True

    def _run(self) -> None:
        while not self._stop.wait(LOOK_EVERY_S):
            self.look()
