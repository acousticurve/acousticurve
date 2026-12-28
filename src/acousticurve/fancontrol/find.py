"""Find the folder of the FanControl that is running."""

import ctypes
import sys
from pathlib import Path

DEFAULT_FOLDER = Path(r"C:\Program Files (x86)\FanControl")
_NAMES = {"fancontrol.exe", "fancontrol.service.exe"}
_MAY_ASK_FOR_NAME = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION


def fancontrol_folder() -> Path:
    for path in _running_programs():
        if path.name.lower() in _NAMES:
            return path.parent
    return DEFAULT_FOLDER


def _running_programs() -> list[Path]:
    """The ones Windows lets this user see."""
    if sys.platform != "win32":
        return []
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    ids = (ctypes.c_uint32 * 16384)()
    used = ctypes.c_uint32()
    kernel.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used))
    found: list[Path] = []
    for process_id in ids[: used.value // ctypes.sizeof(ctypes.c_uint32)]:
        handle = kernel.OpenProcess(_MAY_ASK_FOR_NAME, False, process_id)
        if not handle:
            continue
        name = ctypes.create_unicode_buffer(32768)
        length = ctypes.c_uint32(len(name))
        process = ctypes.c_void_p(handle)
        if kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(length)):
            found.append(Path(name.value))
        kernel.CloseHandle(process)
    return found
