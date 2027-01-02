"""What an NVIDIA graphics card says of itself, for when FanControl does not."""

import math
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from typing import IO

from ..fancontrol.card_limit import nvidia_smi
from . import system

_EVERY_MS = 2000
_OLDEST_S = 10.0
_ASKED = ("power.draw", "temperature.gpu", "fan.speed", "utilization.gpu")
_WATTS, _CELSIUS, _FAN, _LOAD = _ASKED


class NvidiaPower:
    """The PowerMeter for the real PC.

    One nvidia-smi keeps running and nobody waits for it: a query can take 20 s while
    the card is busy.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._process: subprocess.Popen[str] | None = None
        self._latest: dict[str, tuple[float, float]] = {}
        """When each value came, and the value."""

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
        return self._recent(_WATTS)

    def temperature_c(self) -> float | None:
        return self._recent(_CELSIUS)

    def fan_percent(self) -> float | None:
        return self._recent(_FAN)

    def load_percent(self) -> float | None:
        return self._recent(_LOAD)

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            # Stuck in the driver, it ends once the driver lets go.
            with suppress(subprocess.TimeoutExpired):
                process.wait(1)

    def _recent(self, what: str) -> float | None:
        came, value = self._latest.get(what, (-math.inf, 0.0))
        return None if self._clock() - came > _OLDEST_S else value

    def _follow(self, output: IO[str]) -> None:
        with output:
            for line in output:
                values = line.split(",")
                if len(values) != len(_ASKED):
                    continue
                for what, value in zip(_ASKED, values, strict=True):
                    # Cards that do not measure it say "[N/A]".
                    with suppress(ValueError):
                        self._latest[what] = (self._clock(), float(value))


def _command() -> list[str] | None:
    program = nvidia_smi()
    if program is None:
        return None
    return [
        program,
        "--id=0",  # like FanControl's, the first card's
        f"--query-gpu={','.join(_ASKED)}",
        "--format=csv,noheader,nounits",
        "-lms",
        str(_EVERY_MS),
    ]
