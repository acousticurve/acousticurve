"""What the window asks of Windows itself: its Explorer, taskbar and notifications."""

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QImage

from ..assistant.setup_text import for_claude_code, for_others, server_command
from ..fancontrol.maximum import PAGES
from . import picture
from .pages import Message

ICON = Path(__file__).with_name("acousticurve.ico")
_PACKAGED: bool = getattr(sys, "frozen", False)
_ROOT = Path(sys.executable).parent if _PACKAGED else Path(__file__).parents[3]
"""Where the licences and the docs are."""
_PASTE = {
    True: Message(
        "good",
        "Copied.",
        "Paste it into PowerShell and press Enter. If you move the AcoustiCurve "
        "folder later, do this again.",
    ),
    False: Message(
        "good",
        "Copied.",
        "Add it to the MCP settings of your assistant. If you move the AcoustiCurve "
        "folder later, do this again.",
    ),
}
"""After the setup was copied, for Claude Code or not."""
_FANCONTROL = "https://github.com/Rem0o/FanControl.Releases"
_RELEASES = "https://github.com/acousticurve/acousticurve/releases/"


class Desktop(QObject):
    """What QML may ask for."""

    def __init__(self, folder: Path) -> None:
        """folder: where the app keeps what it writes."""
        super().__init__()
        self._folder = folder

    @Slot()
    def show_folder(self) -> None:
        _open(self._folder)

    @Slot(str, result=QUrl)
    def in_downloads(self, name: str) -> QUrl:
        """A place for a new file there."""
        return _new_file(QStandardPaths.StandardLocation.DownloadLocation, name)

    @Slot(str)
    def show_file(self, file: str) -> None:
        if sys.platform == "win32":
            # Explorer wants its own kind of quoting, which a list would spoil. By its
            # name alone, Windows would first look for it in the current folder.
            explorer = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "explorer.exe")
            subprocess.Popen(f'"{explorer}" /select,"{file}"')
        else:
            _open(Path(file).parent)

    @Slot(QImage, result="QVariantMap")
    def copy_picture(self, image: QImage) -> dict[str, str]:
        return asdict(picture.copy_picture(image))

    @Slot(str, result="QVariantMap")
    def copy_text(self, text: str) -> dict[str, str]:
        return asdict(picture.copy_text(text))

    @Slot(str, result="QVariantMap")
    def copy_setup(self, assistant: str) -> dict[str, str]:
        """How to tell this assistant of the MCP server: "claude-code" or "others"."""
        command = server_command(self._folder)
        made = for_claude_code if assistant == "claude-code" else for_others
        said = picture.copy_text(made(command))
        if said.mark == "good":
            said = _PASTE[assistant == "claude-code"]
        return asdict(said)

    @Slot(result=QUrl)
    def place_for_picture(self) -> QUrl:
        pictures = QStandardPaths.StandardLocation.PicturesLocation
        return _new_file(pictures, picture.FILE_NAME)

    @Slot(QImage, QUrl, result="QVariantMap")
    def save_picture(self, image: QImage, place: QUrl) -> dict[str, str]:
        """Also where it is, as "file"."""
        path = Path(place.toLocalFile())
        said = picture.save_picture(image, path)
        return asdict(said) | {"file": str(path) if said.mark == "good" else ""}

    @Slot()
    def show_licences(self) -> None:
        _open(_ROOT / "licences" if _PACKAGED else _ROOT)

    @Slot(str)
    def show_help(self, page: str) -> None:
        """page: the name of a file in docs/, without its ending."""
        _open(_ROOT / "docs" / f"{page}{'.html' if _PACKAGED else '.md'}")

    @Slot(str)
    def show_maximums(self, page: str) -> None:
        """page: a manufacturer's, where people can look up a maximum temperature."""
        if page in PAGES.values():
            QDesktopServices.openUrl(QUrl(page))

    @Slot(str)
    def show_release(self, page: str) -> None:
        """page: what is new in a version of this app. It comes from the settings file,
        so nothing else is opened."""
        if page.startswith(_RELEASES):
            QDesktopServices.openUrl(QUrl(page))

    @Slot()
    def get_fancontrol(self) -> None:
        QDesktopServices.openUrl(QUrl(_FANCONTROL))


def has_direct3d() -> bool:
    """Whether Qt can draw as it usually does, with a graphics card or with Windows'
    own stand-in for one. If not, it has to be told to draw by itself."""
    if sys.platform != "win32":
        return True
    try:
        create = ctypes.windll.d3d11.D3D11CreateDevice
    except OSError:
        return False
    kinds = (1, 5)  # a card, the stand-in
    return any(
        create(None, kind, None, 0, None, 0, 7, None, None, None) >= 0 for kind in kinds
    )


def on_battery() -> bool:
    """Only where Windows is sure of it: most desktop PCs have none."""
    if sys.platform != "win32":
        return False
    status = (ctypes.c_ubyte * 12)()  # SYSTEM_POWER_STATUS, ACLineStatus first
    known = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
    return bool(known) and bytes(status)[0] == 0


def _new_file(folder: QStandardPaths.StandardLocation, name: str) -> QUrl:
    place = first = Path(QStandardPaths.writableLocation(folder)) / name
    number = 1
    while place.exists():
        number += 1
        place = first.with_stem(f"{first.stem} ({number})")
    return QUrl.fromLocalFile(str(place))


def _open(place: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(place.resolve())))


class Taskbar:
    """Progress on the window's button. Nothing happens where there is none."""

    def __init__(self, window: int) -> None:
        self._window = window
        self._list = ctypes.c_void_p()
        if sys.platform == "win32":
            ctypes.windll.ole32.CoCreateInstance(
                _guid("{56FDF344-FD6D-11D0-958A-006097C9A090}"),
                None,
                1,  # in this process
                _guid("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"),
                ctypes.byref(self._list),
            )

    def show(self, share: float | None) -> None:
        """share: from 0 to 1, or None to take the progress away."""
        if sys.platform != "win32" or not self._list:
            return
        methods = ctypes.cast(self._list, ctypes.POINTER(ctypes.POINTER(_Methods)))
        state, value = methods[0][0].set_state, methods[0][0].set_value
        state(self._list, self._window, 0 if share is None else 2)
        if share is not None:
            value(self._list, self._window, round(share * 1000), 1000)


class Notification:
    """One message from Windows, without a sound."""

    def __init__(self, window: int) -> None:
        self._data = _NotifyIcon(size=ctypes.sizeof(_NotifyIcon), window=window, id=1)

    def show(self, title: str, text: str) -> None:
        if sys.platform != "win32":
            return
        self.remove()
        load = ctypes.windll.user32.LoadImageW
        load.restype = wintypes.HANDLE
        self._data.icon = load(None, str(ICON), 1, 0, 0, 0x50)  # its usual size
        self._data.flags = 0x2 | 0x4 | 0x10  # icon, name, message
        self._data.tip = "AcoustiCurve"
        self._data.title = title[:63]
        self._data.text = text[:255]
        self._data.look = 0x4 | 0x10  # with our icon, without a sound
        ctypes.windll.shell32.Shell_NotifyIconW(0, ctypes.byref(self._data))

    def remove(self) -> None:
        """Also from beside the clock, where a message needs an icon."""
        if sys.platform == "win32":
            ctypes.windll.shell32.Shell_NotifyIconW(2, ctypes.byref(self._data))


def _guid(text: str) -> ctypes.Array[ctypes.c_char]:
    guid = ctypes.create_string_buffer(16)
    if sys.platform == "win32":
        ctypes.windll.ole32.CLSIDFromString(text, guid)
    return guid


_method = ctypes.CFUNCTYPE if sys.platform != "win32" else ctypes.WINFUNCTYPE


class _Methods(ctypes.Structure):
    """ITaskbarList3, as far as it is used."""

    _fields_ = (
        ("others", ctypes.c_void_p * 9),
        (
            "set_value",
            _method(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.HWND,
                ctypes.c_ulonglong,
                ctypes.c_ulonglong,
            ),
        ),
        (
            "set_state",
            _method(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_int),
        ),
    )


class _NotifyIcon(ctypes.Structure):
    """NOTIFYICONDATAW"""

    _fields_ = (
        ("size", wintypes.DWORD),
        ("window", wintypes.HWND),
        ("id", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("callback", wintypes.UINT),
        ("icon", wintypes.HICON),
        ("tip", wintypes.WCHAR * 128),
        ("state", wintypes.DWORD),
        ("state_mask", wintypes.DWORD),
        ("text", wintypes.WCHAR * 256),
        ("version", wintypes.UINT),
        ("title", wintypes.WCHAR * 64),
        ("look", wintypes.DWORD),
        ("guid", ctypes.c_byte * 16),
        ("balloon_icon", wintypes.HICON),
    )
