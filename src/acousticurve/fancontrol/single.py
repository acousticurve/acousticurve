"""Only one copy of the app may use FanControl: a second would end the first's test."""

import ctypes
import sys

_NAME = "AcoustiCurve"
_ALREADY_EXISTS = 183
_ACCESS_DENIED = 5


def claim(name: str = _NAME) -> bool:
    """True if no other copy runs, also from another folder or by another user.

    For the window alone, once, before it does anything else. The claim ends with
    this process, however that ends. The app's helpers do not claim.
    """
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ctypes.set_last_error(0)
    # Never closed: Windows does that when the process ends.
    kernel32.CreateMutexW(None, False, f"Global\\{name}")
    return ctypes.get_last_error() not in (_ALREADY_EXISTS, _ACCESS_DENIED)
