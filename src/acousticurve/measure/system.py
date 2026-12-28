"""The few things a load asks of the operating system."""

import ctypes
import os
import sys
from collections.abc import Callable

_SYNCHRONIZE = 0x00100000
_WAIT_TIMEOUT = 0x102
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x1


class _MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("length", ctypes.c_uint32),
        ("load_percent", ctypes.c_uint32),
        ("total", ctypes.c_uint64),
        ("available", ctypes.c_uint64),
        ("rest", ctypes.c_uint64 * 5),
    )


def free_memory() -> int:
    """Bytes that programs can still use."""
    if sys.platform == "win32":
        status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
        ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status))
        available: int = status.available
        return available
    return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


def process_watch(identifier: int) -> Callable[[], bool]:
    """Tells whether that process has ended."""
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenProcess.restype = ctypes.c_void_p
        # Holding on to it keeps Windows from giving its number to a new process.
        handle = ctypes.c_void_p(kernel32.OpenProcess(_SYNCHRONIZE, False, identifier))

        def ended() -> bool:
            if not handle:
                return True
            waited: int = kernel32.WaitForSingleObject(handle, 0)
            return waited != _WAIT_TIMEOUT

        return ended

    def missing() -> bool:
        try:
            os.kill(identifier, 0)
        except ProcessLookupError:
            return True
        return False

    return missing


def keep_awake() -> None:
    """No sleep while the calling thread lives: nobody touches the PC for hours."""
    if sys.platform == "win32":
        ctypes.WinDLL("kernel32").SetThreadExecutionState(
            ctypes.c_uint32(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
        )
