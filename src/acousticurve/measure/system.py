"""The few things a load asks of the operating system."""

import ctypes
import os
import sys
from collections.abc import Callable, Sequence

_SYNCHRONIZE = 0x00100000
_WAIT_TIMEOUT = 0x102
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x1
_PROCESS_TERMINATE = 0x1
_PROCESS_SET_QUOTA = 0x100
_JOB_EXTENDED_LIMITS = 9
_JOB_KILL_ON_CLOSE = 0x2000
_EACH_CORE = 0
_POWER_THROTTLING = 4
_EXECUTION_SPEED = 0x1


class _MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("length", ctypes.c_uint32),
        ("load_percent", ctypes.c_uint32),
        ("total", ctypes.c_uint64),
        ("available", ctypes.c_uint64),
        ("rest", ctypes.c_uint64 * 5),
    )


class _PowerThrottling(ctypes.Structure):
    _fields_ = (
        ("version", ctypes.c_uint32),
        ("decides", ctypes.c_uint32),
        ("throttled", ctypes.c_uint32),
    )


class _JobLimits(ctypes.Structure):
    _fields_ = (
        ("times", ctypes.c_int64 * 2),
        ("flags", ctypes.c_uint32),
        ("working_sets", ctypes.c_size_t * 2),
        ("active_processes", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priorities", ctypes.c_uint32 * 2),
        ("transfers", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    )


def free_memory() -> int:
    """Bytes that programs can still use."""
    if sys.platform == "win32":
        status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
        ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status))
        available: int = status.available
        return available
    return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


def cpu_cores() -> int:
    """Whole ones, however many threads each has. Fast and slow ones count alike."""
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        size = ctypes.c_uint32(0)
        kernel32.GetLogicalProcessorInformationEx(_EACH_CORE, None, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(max(size.value, 1))
        if kernel32.GetLogicalProcessorInformationEx(
            _EACH_CORE, buffer, ctypes.byref(size)
        ):
            return count_cores(buffer.raw[: size.value])
    # Most have two threads each. Too few cores only make this load a lighter one.
    return max((os.cpu_count() or 1) // 2, 1)


def count_cores(listed: bytes) -> int:
    """listed: one entry for each core, that begins with its kind and its length."""
    count = at = 0
    while at + 8 <= len(listed):
        length = int.from_bytes(listed[at + 4 : at + 8], "little")
        if length < 8:
            break
        count, at = count + 1, at + length
    return max(count, 1)


def ask_for_speed() -> None:
    """Windows treats this process like a program in the foreground. Else it could save
    power on one without a window, by a lower clock or on slow cores."""
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        wanted = _PowerThrottling(1, _EXECUTION_SPEED, 0)
        kernel32.SetProcessInformation(
            ctypes.c_void_p(kernel32.GetCurrentProcess()),
            _POWER_THROTTLING,
            ctypes.byref(wanted),
            ctypes.sizeof(wanted),
        )


def own_command(*given: str) -> Sequence[str]:
    """Starts this program once more, as its own helper."""
    # The packaged app has no Python interpreter: it is started once more itself.
    packaged = bool(getattr(sys, "frozen", False))
    return [sys.executable, *(() if packaged else ("-m", "acousticurve")), *given]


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
    """No sleep until let_sleep, or while the calling thread lives: nobody touches the
    PC for as long as a test takes."""
    _set_needs(_ES_SYSTEM_REQUIRED)


def let_sleep() -> None:
    """From the thread that has called keep_awake."""
    _set_needs(0)


def _set_needs(what: int) -> None:
    if sys.platform == "win32":
        ctypes.WinDLL("kernel32").SetThreadExecutionState(
            ctypes.c_uint32(_ES_CONTINUOUS | what)
        )


def end_with_app(identifier: int) -> None:
    """Windows ends that process when this one ends, however it ends.

    For programs that are not ours; they do not look whether anybody still listens.
    """
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.OpenProcess.restype = ctypes.c_void_p
        # Never closed: that Windows closes it for us is the whole point.
        job = ctypes.c_void_p(kernel32.CreateJobObjectW(None, None))
        limits = _JobLimits(flags=_JOB_KILL_ON_CLOSE)
        kernel32.SetInformationJobObject(
            job, _JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        process = ctypes.c_void_p(
            kernel32.OpenProcess(
                _PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, identifier
            )
        )
        kernel32.AssignProcessToJobObject(job, process)
        kernel32.CloseHandle(process)
