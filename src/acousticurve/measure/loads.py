"""Loads that warm the PC, each in a process of its own.

One that hangs or crashes then takes nothing else with it, and Windows can give the rest
of the PC priority over it.
"""

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress

import numpy as np

from ..dsp.arrays import Floats
from . import graphics_load, system
from .cooling_model import Load

_MATRIX = 512
_PIECE = 2**21
"""Numbers copied at once, 16 MB."""
_MOST_RAM_BYTES = 4 * 2**30
_CHECK_S = 0.2
_LONGEST_END_S = 3.0


class ProcessLoads:
    """The LoadRunner for the real PC."""

    def __init__(self) -> None:
        self._processes: list[subprocess.Popen[bytes]] = []

    def available(self) -> list[Load]:
        """Looking for a graphics card can take a second."""
        found: list[Load] = ["cpu", "ram"]
        if graphics_load.has_graphics_card():
            found.append("gpu")
        return found

    def start(self, loads: Sequence[Load], seconds: float) -> None:
        self.stop()
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
        # Each of our threads multiplies by itself, so numpy must not add its own.
        environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1"}
        try:
            for load in loads:
                self._processes.append(
                    subprocess.Popen(
                        _command(load, seconds), creationflags=flags, env=environment
                    )
                )
        except OSError:
            self.stop()
            raise

    def running(self) -> bool:
        return bool(self._processes) and all(
            process.poll() is None for process in self._processes
        )

    def stop(self) -> None:
        for process in self._processes:
            process.kill()
        for process in self._processes:
            # Stuck in a driver, it ends once the driver lets go. The fans cannot wait.
            with suppress(subprocess.TimeoutExpired):
                process.wait(_LONGEST_END_S)
        self._processes.clear()


def load_main(argv: Sequence[str]) -> int:
    """The whole life of a load's process.

    argv is what follows --load: the kind, the seconds and the app's process number.
    """
    try:
        kind, seconds, app = argv
        threads, work = _LOADS[kind]
        length = float(seconds)
        app_ended = system.process_watch(int(app))
    except KeyError, ValueError:
        return 2
    system.keep_awake()
    ends = time.monotonic() + length
    over = threading.Event()
    # Daemons: a graphics driver that hangs must not keep the process alive.
    workers = [
        threading.Thread(target=work, args=(over,), daemon=True)
        for _ in range(threads())
    ]
    for worker in workers:
        worker.start()
    failed = False
    while time.monotonic() < ends and not app_ended() and not failed:
        time.sleep(_CHECK_S)
        failed = not all(worker.is_alive() for worker in workers)
    over.set()
    for worker in workers:
        worker.join(1)
    return int(failed)


def cpu_threads() -> int:
    return max((os.process_cpu_count() or 1) - 2, 1)


def ram_threads() -> int:
    """More would fill the memory's bandwidth, which froze a whole desktop once."""
    return max((os.process_cpu_count() or 1) // 3, 1)


def ram_bytes() -> int:
    return min(_MOST_RAM_BYTES, system.free_memory() // 2)


def _command(load: Load, seconds: float) -> list[str]:
    # The packaged app has no Python interpreter: it is started once more itself.
    start = [sys.executable]
    if not getattr(sys, "frozen", False):
        start += ["-m", "acousticurve"]
    return [*start, "--load", load, str(seconds), str(os.getpid())]


def _multiply(over: threading.Event) -> None:
    left, right = np.random.default_rng().random((2, _MATRIX, _MATRIX))
    result = np.empty_like(left)
    while not over.is_set():
        np.matmul(left, right, out=result)


def _copy(over: threading.Event) -> None:
    half = ram_bytes() // ram_threads() // 16
    source: Floats = np.ones(half)
    target: Floats = np.zeros(half)
    while not over.is_set():
        for start in range(0, half, _PIECE):
            if over.is_set():
                break
            target[start : start + _PIECE] = source[start : start + _PIECE]
        source, target = target, source


_LOADS: dict[str, tuple[Callable[[], int], Callable[[threading.Event], None]]] = {
    "cpu": (cpu_threads, _multiply),
    "gpu": (lambda: 1, graphics_load.run),
    "ram": (ram_threads, _copy),
}
