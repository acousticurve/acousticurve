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
from .cooling_model import Load, Shares, load_name
from .load_pace import Pace

_MATRIX = 512
_PIECE = 2**21
"""Numbers copied at once, 16 MB."""
_MOST_RAM_BYTES = 4 * 2**30
_CHECK_S = 0.2
_LONGEST_END_S = 3.0
FEW_CORES = "few-cores"
"""The CPU load on so many cores as is said in place of a share."""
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

    def few_cores(self) -> list[int]:
        return few_of(system.cpu_cores(), cpu_threads())

    def start(self, shares: Shares, seconds: float, cores: int = 0) -> None:
        self.stop()
        state_file = self._state_file if self._state_file.exists() else None
        if state_file is None:
            seconds = min(seconds, _ALONE_S)
        # Each of our threads multiplies by itself, so numpy must not add its own.
        environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1"}
        try:
            for load, share in shares.items():
                if not share:
                    continue
                few = load == "cpu" and cores > 0
                process = subprocess.Popen(
                    _command(FEW_CORES, seconds, cores, state_file)
                    if few
                    else _command(load, seconds, share, state_file),
                    creationflags=_creation_flags(FEW_CORES if few else load),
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


def _creation_flags(kind: str) -> int:
    """Windows and the user's programs come first, but the GPU load is no work for the
    CPU: it only hands over the next piece. With the priority of the CPU load it had to
    wait for that, and an RTX 3080 Ti drew 41 W instead of 340 W.

    A load on a few cores leaves the others to them. With a low priority, Windows could
    run it on the slow cores of a CPU that has two kinds, unlike a game."""
    if sys.platform != "win32":
        return 0
    if kind in ("gpu", FEW_CORES):
        return subprocess.CREATE_NO_WINDOW
    return subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS


def load_main(argv: Sequence[str]) -> int:
    """The whole life of a load's process.

    argv is what follows --load: the kind, the seconds, the app's process number, the
    share of a full load (or the number of cores) and, during a test, its state file.
    Or it is the question of has_separate_gpu.
    """
    if [*argv] == [graphics_load.LOOK]:
        return graphics_load.look_for_separate_gpu()
    try:
        kind, seconds, app, share, *test = argv
        _, work = _LOADS[kind]
        length = float(seconds)
        threads, each = divide(kind, float(share))
        app_ended = system.process_watch(int(app))
        hangs = _hang_watch(*map(Path, test))
    except KeyError, TypeError, ValueError:
        return 2
    system.keep_awake()
    if kind == FEW_CORES:
        system.ask_for_speed()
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


def divide(kind: str, share: float) -> tuple[int, float]:
    """How many threads work, and which part of the time each does.

    Those of the CPU load all work and rest. On a Ryzen 9 9900X about half of them drew
    as much power as all, and as it came from fewer cores, the processor got 11 °C
    hotter. A PC with few threads has no other way to run half of another load either.
    """
    most = _LOADS[kind][0]()
    if kind == FEW_CORES:
        if share not in range(1, most + 1):
            raise ValueError(f"{share} is not a number of cores")
        return int(share), 1.0
    if not 0 < share <= 1:
        raise ValueError(f"{share} is not a share")
    if kind == "cpu":
        return most, share
    threads = max(math.ceil(most * share - 1e-9), 1)
    return threads, most * share / threads


def cpu_threads() -> int:
    return max((os.process_cpu_count() or 1) - 2, 1)


def few_of(cores: int, threads: int) -> list[int]:
    """Half and a quarter of the cores, but fewer than the full load keeps busy.

    A core that works while others rest runs faster and gets hotter, as in games."""
    some = dict.fromkeys(((cores + 1) // 2, max((cores + 2) // 4, 1)))
    return [few for few in some if few < min(cores, threads)]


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
    kind: str, seconds: float, share: float, state_file: Path | None
) -> Sequence[str]:
    given: list[str] = [kind, str(seconds), str(os.getpid()), str(share)]
    if state_file is not None:
        given.append(str(state_file))
    return system.own_command("--load", *given)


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
    FEW_CORES: (cpu_threads, _multiply),
    "gpu": (lambda: 1, graphics_load.run),
    "ram": (ram_threads, _copy),
}
