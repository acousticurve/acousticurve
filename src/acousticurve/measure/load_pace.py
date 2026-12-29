"""Work for only a part of the time, for a load that is not to be a full one."""

import time

_SHORTEST_REST_S = 0.02
"""Windows does not wake a program sooner than that for sure."""


class Pace:
    def __init__(self, share: float) -> None:
        """share: of the time, over 0 and up to 1."""
        self._rest_per_work = 1 / share - 1
        self._owed_s = 0.0

    @property
    def rests(self) -> bool:
        return self._rest_per_work > 0

    def worked(self, seconds: float) -> None:
        """Rests, unless the rest is still too short to be worth it."""
        self._owed_s += seconds * self._rest_per_work
        if self._owed_s >= _SHORTEST_REST_S:
            start = time.perf_counter()
            time.sleep(self._owed_s)
            # It can take longer than asked. The next rests are shorter then.
            self._owed_s -= time.perf_counter() - start
