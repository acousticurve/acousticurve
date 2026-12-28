"""Notice when FanControl's guards on the heat have stopped working.

FanControl reads every sensor and moves every fan in one loop, and a graphics driver
that hangs can hold that loop for a minute or more. It still answers, but the guards
stand still.
"""

import threading
from collections.abc import Sequence
from time import monotonic

from .checks import LONGEST_GAP_S, Check
from .model import FanControlError
from .rpc import Rpc, Sensor

LOOK_EVERY_S = 1.0


class GuardWatch:
    """Looks once a second on its own thread, as a test may not read for a while."""

    def __init__(self, rpc: Rpc, checks: Sequence[Check]) -> None:
        self._rpc = rpc
        self._checks = checks
        self._seen: list[Sensor] = []
        self._since = monotonic()
        self._fault: str | None = None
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
        if self._fault is not None:
            raise FanControlError(self._fault)

    def look(self) -> None:
        with self._looking:
            try:
                sensors = self._rpc.sensors()
            except FanControlError:
                sensors = self._seen
            now = monotonic()
            fault = self._stalled(sensors, now)
            shown = {s.identifier: s for s in sensors}
            for check in self._checks:
                fault = check.look(shown, now) or fault
            self._fault = self._fault or fault

    def _stalled(self, sensors: list[Sensor], now: float) -> str | None:
        # All sensors, as a few temperatures can well stay the same. And as text, in
        # which a value that is no number is equal to itself.
        if repr(sensors) != repr(self._seen):
            self._seen, self._since = sensors, now
        elif now - self._since >= LONGEST_GAP_S:
            return (
                "FanControl has stopped updating your temperatures and fans, so the "
                "test stopped. A graphics driver that hangs can cause this. Try again "
                "in a few minutes."
            )
        return None

    def _run(self) -> None:
        while not self._stop.wait(LOOK_EVERY_S):
            self.look()
