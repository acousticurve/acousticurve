"""Loads that warm the PC, each in a process of its own.

One that hangs or crashes then takes nothing else with it, and Windows can give the rest
of the PC priority over it.
"""

import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from ..dsp.arrays import Floats
from ..fancontrol.restore import last_beat, state_path
from ..fancontrol.watchdog import HEARTBEAT_LIMIT_S
from . import graphics_load, system
from .cooling_model import Load, load_name
from .load_pace import Pace

_MATRIX = 512
_PIECE = 2**21
"""Numbers copied at once, 16 MB."""
_MOST_RAM_BYTES = 4 * 2**30
_CHECK_S = 0.2
_LONGEST_END_S = 3.0
_ALONE_S = 60.0
"""The longest for a load that runs without a test, which nobody looks after."""


class LoadStuckError(OSError):
    """A load's process does not end. The text names the loads, within a sentence."""


class ProcessLoads:
    """The LoadRunner for the real PC.

    If the app hangs, the safety helper gives the fans back after a minute without a
    sign of life. The loads look for the same sign, and end as well.
    """

    def __init__(self, work_folder: Path) -> None:
        """work_folder: the one that the fans were connected with."""
        self._state_file = state_path(work_folder.absolute())
        self._processes: list[tuple[Load, subprocess.Popen[bytes]]] = []

    def available(self) -> list[Load]:
        """Looking for a graphics card can take a second."""
        found: list[Load] = ["cpu", "ram"]
        if graphics_load.has_graphics_card():
            found.append("gpu")
        return found

    def start(self, loads: Sequence[Load], seconds: float, share: float = 1.0) -> None:
        self.stop()
        state_file = self._state_file if self._state_file.exists() else None
        if state_file is None:
            seconds = min(seconds, _ALONE_S)
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
        # Each of our threads multiplies by itself, so numpy must not add its own.
        environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1"}
        try:
            for load in loads:
                process = subprocess.Popen(
                    _command(load, seconds, share, state_file),
                    creationflags=flags,
                    env=environment,
                )
                self._processes.append((load, process))
        except OSError:
            self.stop()
            raise

    def running(self) -> bool:
        return bool(self._processes) and all(
            process.poll() is None for _, process in self._processes
        )

    def stop(self) -> None:
        """Raises LoadStuckError if one does not end. The next stop tries again."""
        for _, process in self._processes:
            process.kill()
        stuck: list[tuple[Load, subprocess.Popen[bytes]]] = []
        for load, process in self._processes:
            # Stuck in a driver, it ends once the driver lets go. The fans cannot wait.
            try:
                process.wait(_LONGEST_END_S)
            except subprocess.TimeoutExpired:
                stuck.append((load, process))
        self._processes = stuck
        if stuck:
            loads = load_name([load for load, _ in stuck])
            raise LoadStuckError(f"the {loads} is still running")


def load_main(argv: Sequence[str]) -> int:
    """The whole life of a load's process.

    argv is what follows --load: the kind, the seconds, the app's process number, the
    share of a full load and, during a test, its state file.
    """
    try:
        kind, seconds, app, share, *test = argv
        most_threads, work = _LOADS[kind]
        length = float(seconds)
        threads, each = divide(most_threads(), float(share))
        app_ended = system.process_watch(int(app))
        hangs = _hang_watch(*map(Path, test))
    except KeyError, TypeError, ValueError:
        return 2
    system.keep_awake()
    ends = time.monotonic() + length
    over = threading.Event()
    # Daemons: a graphics driver that hangs must not keep the process alive.
    workers = [
        threading.Thread(target=work, args=(over, Pace(each)), daemon=True)
        for _ in range(threads)
    ]
    for worker in workers:
        worker.start()
    failed = False
    while time.monotonic() < ends and not (app_ended() or hangs() or failed):
        time.sleep(_CHECK_S)
        failed = not all(worker.is_alive() for worker in workers)
    over.set()
    for worker in workers:
        worker.join(1)
    return int(failed)


def divide(most: int, share: float) -> tuple[int, float]:
    """How many threads work, and which part of the time each does. A PC with few
    threads has no other way to run half a load."""
    if not 0 < share <= 1:
        raise ValueError(f"{share} is not a share")
    threads = max(math.ceil(most * share - 1e-9), 1)
    return threads, most * share / threads


def cpu_threads() -> int:
    return max((os.process_cpu_count() or 1) - 2, 1)


def ram_threads() -> int:
    """More would fill the memory's bandwidth, which froze a whole desktop once."""
    return max((os.process_cpu_count() or 1) // 3, 1)


def ram_bytes() -> int:
    return min(_MOST_RAM_BYTES, system.free_memory() // 2)


def _hang_watch(state_file: Path | None = None) -> Callable[[], bool]:
    """Tells whether the app gives no sign of life any more, or the fans are back on the
    user's config. Without a file there is nothing to look at."""
    seen: int | None = -1
    since = time.monotonic()

    def hangs() -> bool:
        nonlocal seen, since
        if state_file is None:
            return False
        beat = last_beat(state_file)
        if beat != seen:
            seen, since = beat, time.monotonic()
        return beat is None or time.monotonic() - since >= HEARTBEAT_LIMIT_S

    return hangs


def _command(
    load: Load, seconds: float, share: float, state_file: Path | None
) -> list[str]:
    # The packaged app has no Python interpreter: it is started once more itself.
    start = [sys.executable]
    if not getattr(sys, "frozen", False):
        start += ["-m", "acousticurve"]
    given = [load, str(seconds), str(os.getpid()), str(share)]
    if state_file is not None:
        given.append(str(state_file))
    return [*start, "--load", *given]


def _multiply(over: threading.Event, pace: Pace) -> None:
    left, right = np.random.default_rng().random((2, _MATRIX, _MATRIX))
    result = np.empty_like(left)
    while not over.is_set():
        start = time.perf_counter()
        np.matmul(left, right, out=result)
        pace.worked(time.perf_counter() - start)


def _copy(over: threading.Event, pace: Pace) -> None:
    half = ram_bytes() // ram_threads() // 16
    source: Floats = np.ones(half)
    target: Floats = np.zeros(half)
    while not over.is_set():
        for start in range(0, half, _PIECE):
            if over.is_set():
                break
            began = time.perf_counter()
            target[start : start + _PIECE] = source[start : start + _PIECE]
            pace.worked(time.perf_counter() - began)
        source, target = target, source


_LOADS: dict[str, tuple[Callable[[], int], Callable[[threading.Event, Pace], None]]] = {
    "cpu": (cpu_threads, _multiply),
    "gpu": (lambda: 1, graphics_load.run),
    "ram": (ram_threads, _copy),
}
