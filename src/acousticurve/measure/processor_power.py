"""What Windows says of the processor's power, for when FanControl does not."""

import ctypes
import math
import sys
import threading
import time
from collections.abc import Callable, Mapping

type ReadCounters = Callable[[], Mapping[str, float]]
"""Milliwatts by the name of the counter. Raises OSError if there are none now."""

_EVERY_S = 1.0
_OLDEST_S = 10.0
_BELIEVABLE_W = 1.0, 2000.0
POWER = r"\Energy Meter(*)\Power"
"""Of the RAPL registers, since Windows 11 on many PCs. Needs no administrator."""
_WHOLE = "_pkg"
"""How the name of a whole processor ends. The others are its cores and its RAM."""
_AS_FLOAT = 0x200 | 0x8000
"""Not cut off at 100, which matters for percent."""
_MORE_DATA = 0x800007D2


class ProcessorPower:
    """The ProcessorMeter for the real PC. Nobody waits for Windows' answer."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        connect: Callable[[], ReadCounters] | None = None,
        every_s: float = _EVERY_S,
    ) -> None:
        self._clock = clock
        self._connect = connect or _connect_power
        self._every_s = every_s
        self._stopped = threading.Event()
        self._latest = -math.inf, 0.0

    def start(self) -> None:
        self.stop()
        self._stopped = threading.Event()
        threading.Thread(
            target=self._follow, args=(self._stopped,), daemon=True
        ).start()

    def watts(self) -> float | None:
        came, value = self._latest
        return None if self._clock() - came > _OLDEST_S else value

    def stop(self) -> None:
        self._stopped.set()

    def _follow(self, stopped: threading.Event) -> None:
        try:
            read = self._connect()
        except OSError:
            return
        while not stopped.wait(self._every_s):
            try:
                watts = whole_watts(read())
            except OSError:
                continue
            if watts is not None and not stopped.is_set():
                self._latest = self._clock(), watts


def whole_watts(milliwatts: Mapping[str, float]) -> float | None:
    """Of all processors. None if no counter tells it."""
    whole = [v for name, v in milliwatts.items() if name.lower().endswith(_WHOLE)]
    watts = sum(whole) / 1000
    least, most = _BELIEVABLE_W
    return watts if least <= watts <= most else None


class _Value(ctypes.Structure):
    _fields_ = (("status", ctypes.c_uint32), ("number", ctypes.c_double))


class _Item(ctypes.Structure):
    _fields_ = (("name", ctypes.c_wchar_p), ("value", _Value))


def _connect_power() -> ReadCounters:
    return connect(POWER)


def connect(name: str) -> ReadCounters:
    """name: of a counter, in English, with a * for all of its instances."""
    if sys.platform != "win32":
        raise OSError("only Windows has these counters")
    pdh = ctypes.WinDLL("pdh")
    query, counter = ctypes.c_void_p(), ctypes.c_void_p()
    _check(pdh.PdhOpenQueryW(None, None, ctypes.byref(query)))
    # The English name works in every language of Windows.
    _check(pdh.PdhAddEnglishCounterW(query, name, None, ctypes.byref(counter)))

    def read() -> Mapping[str, float]:
        _check(pdh.PdhCollectQueryData(query))
        size, count = ctypes.c_uint32(0), ctypes.c_uint32(0)
        given = counter, _AS_FLOAT, ctypes.byref(size), ctypes.byref(count)
        _check(pdh.PdhGetFormattedCounterArrayW(*given, None), _MORE_DATA)
        space = ctypes.create_string_buffer(max(size.value, 1))
        _check(pdh.PdhGetFormattedCounterArrayW(*given, space))
        items = ctypes.cast(space, ctypes.POINTER(_Item))
        found: dict[str, float] = {}
        for i in range(count.value):
            item = items[i]
            # 0 and 1 are valid values, the second a new one.
            if item.value.status <= 1:
                found[item.name] = item.value.number
        return found

    return read


def _check(status: int, *also: int) -> None:
    status &= 0xFFFFFFFF
    if status and status not in also:
        raise OSError(f"Windows' counters answered {status:#x}")
