"""How much power an NVIDIA graphics card uses, from its own tool."""

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from typing import IO

from . import system

_EVERY_MS = 2000
_OLDEST_S = 10.0


class NvidiaPower:
    """The PowerMeter for the real PC.

    One nvidia-smi keeps running and nobody waits for it: a query can take 20 s while
    the card is busy.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._process: subprocess.Popen[str] | None = None
        self._latest: tuple[float, float] | None = None
        """When it came, and the watts."""

    def start(self) -> None:
        """Does nothing without an NVIDIA card."""
        self.stop()
        command = _command()
        if command is None:
            return
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=flags,
            )
        except OSError:
            return
        self._process = process
        system.end_with_app(process.pid)
        if process.stdout is not None:
            threading.Thread(
                target=self._follow, args=(process.stdout,), daemon=True
            ).start()

    def watts(self) -> float | None:
        latest = self._latest
        if latest is None or self._clock() - latest[0] > _OLDEST_S:
            return None
        return latest[1]

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            # Stuck in the driver, it ends once the driver lets go.
            with suppress(subprocess.TimeoutExpired):
                process.wait(1)

    def _follow(self, output: IO[str]) -> None:
        with output:
            for line in output:
                # Cards that do not measure it say "[N/A]".
                with suppress(ValueError):
                    self._latest = (self._clock(), float(line))


def _command() -> list[str] | None:
    program = shutil.which("nvidia-smi")
    if program is None:
        return None
    return [
        program,
        "--id=0",  # like FanControl's, the first card's
        "--query-gpu=power.draw",
        "--format=csv,noheader,nounits",
        "-lms",
        str(_EVERY_MS),
    ]
