"""Stands in for acousticurve.fancontrol.processes where there is no Windows."""

import os
import select
import signal
import sys
from pathlib import Path

from acousticurve.fancontrol.processes import Identity, Process


def current() -> Identity:
    return identify(os.getpid())


def identify(pid: int) -> Identity:
    return Identity(pid, int(_status(pid)[19]))


def open_process(identity: Identity) -> Process:
    process = _LinuxProcess(identity.pid)
    if identify(identity.pid) != identity:
        process.close()
        raise ProcessLookupError("The process has ended, and another has its id.")
    return process


def parent(pid: int) -> int:
    return int(_status(pid)[1])


def _status(pid: int) -> list[str]:
    """From the third value on; the second is a name, which may contain anything."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ProcessLookupError("The process has ended.") from error
    return text.rpartition(")")[2].split()


class _LinuxProcess:
    def __init__(self, pid: int) -> None:
        if sys.platform != "linux":
            raise OSError("This works only on Linux.")
        self._file = os.pidfd_open(pid)

    def running(self) -> bool:
        return not self.ends_within(0)

    def ends_within(self, seconds: float) -> bool:
        return bool(select.select([self._file], [], [], seconds)[0])

    def end(self) -> None:
        if sys.platform == "linux":
            signal.pidfd_send_signal(self._file, signal.SIGKILL)

    def close(self) -> None:
        os.close(self._file)
