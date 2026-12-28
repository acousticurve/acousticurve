"""Other processes on this PC, to wait for and to end.

One is known by its id and its start time, because Windows gives an id away again.
"""

import ctypes
import sys
from dataclasses import dataclass
from typing import Protocol

_MAY_END_IT = 0x0001  # PROCESS_TERMINATE
_MAY_ASK_FOR_TIMES = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_MAY_WAIT = 0x00100000  # SYNCHRONIZE
_NO_SUCH_ID = 87  # ERROR_INVALID_PARAMETER
_STILL_RUNNING = 0x102  # WAIT_TIMEOUT


@dataclass(frozen=True)
class Identity:
    pid: int
    started: int
    """In a unit of Windows' own: good only for a comparison."""


class Process(Protocol):
    def running(self) -> bool: ...

    def ends_within(self, seconds: float) -> bool: ...

    def end(self) -> None:
        """At once, without asking it."""
        ...

    def close(self) -> None:
        """Forget it. It goes on running."""
        ...


def current() -> Identity:
    """This process."""
    kernel = _kernel32()
    return Identity(
        int(kernel.GetCurrentProcessId()),
        _start_time(kernel, ctypes.c_void_p(kernel.GetCurrentProcess())),
    )


def identify(pid: int) -> Identity:
    """Only for a process that cannot have ended and been forgotten yet."""
    process = _WindowsProcess(pid)
    try:
        return process.identity
    finally:
        process.close()


def open_process(identity: Identity) -> Process:
    """Raises ProcessLookupError if it has ended, else OSError if Windows refuses."""
    process = _WindowsProcess(identity.pid)
    if process.identity != identity:
        process.close()
        raise ProcessLookupError("The process has ended, and another has its id.")
    return process


class _WindowsProcess:
    def __init__(self, pid: int) -> None:
        self._kernel = _kernel32()
        rights = _MAY_END_IT | _MAY_ASK_FOR_TIMES | _MAY_WAIT
        handle: int | None = self._kernel.OpenProcess(rights, False, pid)
        if not handle:
            raise _last_error()
        self._handle = ctypes.c_void_p(handle)
        try:
            self.identity = Identity(pid, _start_time(self._kernel, self._handle))
        except OSError:
            self.close()
            raise

    def running(self) -> bool:
        return not self.ends_within(0)

    def ends_within(self, seconds: float) -> bool:
        waited: int = self._kernel.WaitForSingleObject(
            self._handle, round(seconds * 1000)
        )
        return waited != _STILL_RUNNING

    def end(self) -> None:
        self._kernel.TerminateProcess(self._handle, 1)

    def close(self) -> None:
        self._kernel.CloseHandle(self._handle)


def _kernel32() -> ctypes.CDLL:
    if sys.platform != "win32":
        raise OSError("This works only on Windows.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    return kernel


def _start_time(kernel: ctypes.CDLL, handle: ctypes.c_void_p) -> int:
    started, *others = (ctypes.c_uint64() for _ in range(4))
    if not kernel.GetProcessTimes(
        handle, ctypes.byref(started), *(ctypes.byref(time) for time in others)
    ):
        raise _last_error()
    return started.value


def _last_error() -> OSError:
    if sys.platform != "win32":
        return OSError("This works only on Windows.")
    code = ctypes.get_last_error()
    if code == _NO_SUCH_ID:
        return ProcessLookupError("The process has ended.")
    return ctypes.WinError(code)
