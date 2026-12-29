"""The window itself: Qt Quick draws it from the files in qml/."""

import logging
import os
import sys
from importlib.metadata import version
from pathlib import Path

import shiboken6
from PySide6.QtCore import (
    QMessageLogContext,
    Qt,
    QTimer,
    QtMsgType,
    QUrl,
    qInstallMessageHandler,
)
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

from ..assistant.pipe import Pipe
from .bridge import Bridge
from .desktop import ICON, Desktop, Notification, Taskbar, has_direct3d
from .garbage import GarbageCollector
from .pages import Colours, Pages

_QML = Path(__file__).with_name("qml")
# Windows 11's, then Windows 10's. The semibold ones have names of their own, because
# Qt takes bold for a semibold "Segoe UI Variable".
_FONTS = {
    "text_font": ("Segoe UI Variable Text", "Segoe UI"),
    "strong_font": ("Segoe UI Variable Text Semibold", "Segoe UI Semibold"),
    "title_font": ("Segoe UI Variable Display Semibold", "Segoe UI Semibold"),
}
_TITLE_BAR = 40
_SCHEMES: dict[Colours, Qt.ColorScheme] = {
    "windows": Qt.ColorScheme.Unknown,
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}

_logger = logging.getLogger(__name__)


class WindowError(RuntimeError):
    """The window's own files could not be loaded."""


def show_pages(pages: Pages, folder: Path) -> int:
    """Show the window until people close it. Returns the program's exit code.

    However this ends, close() has waited for the fans. If they did not come back,
    pages.fans_left says so.

    folder: where the app keeps what it writes.
    """
    pipe: Pipe | None = None
    try:
        application = make_application()
        bridge = Bridge(pages)
        window = Window(application, bridge, Desktop(folder))
        pipe = Pipe(pages.desk, folder)
        _follow_setting(pages, bridge, pipe)
        # quit() would ask the window, which refuses while it waits for the fans.
        bridge.ended.connect(lambda: application.exit(0))
        # From inside the loop, so that an end during the start is not lost.
        QTimer.singleShot(0, bridge.run)
        application.exec()
        pipe.close()
        window.close()  # giving the fans back can take seconds, without drawing
        if bridge.error is not None:
            raise bridge.error
    finally:
        if pipe is not None:
            pipe.close()
        pages.close()
    return 0


def _follow_setting(pages: Pages, bridge: Bridge, pipe: Pipe) -> None:
    """There is a pipe only while people let assistants connect."""

    def follow(changed: str) -> None:
        if changed == "assistants_allowed" and (why := pipe.follow(pages.assistants)):
            pages.desk.tell_no_connection(why)

    bridge.changed.connect(follow)
    follow("assistants_allowed")


def make_application() -> QGuiApplication:
    running = QGuiApplication.instance()
    if isinstance(running, QGuiApplication):
        return running
    qInstallMessageHandler(_log)
    # Qt would keep caches in the user's profile. Deleting the app's folder has to
    # remove everything.
    os.environ["QML_DISABLE_DISK_CACHE"] = "1"
    os.environ["QSG_RHI_DISABLE_DISK_CACHE"] = "1"
    if not has_direct3d():
        os.environ["QT_QUICK_BACKEND"] = "software"
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    application = QGuiApplication(["AcoustiCurve"])
    application.setApplicationName("AcoustiCurve")
    application.setWindowIcon(QIcon(str(ICON)))
    # Closing the window waits for the fans; the bridge says when it is time.
    application.setQuitOnLastWindowClosed(False)
    GarbageCollector(application)
    return application


class Window:
    def __init__(
        self, application: QGuiApplication, bridge: Bridge, desktop: Desktop
    ) -> None:
        self._bridge = bridge
        self._hints = application.styleHints()
        families = QFontDatabase.families()
        usual = application.font().family()
        for name, wanted in _FONTS.items():
            font = next((f for f in wanted if f in families), usual)
            bridge.shown.insert(name, font)
        bridge.shown.insert("text_scale", _text_scale())
        bridge.shown.insert("version", version("acousticurve"))
        # Without the taskbar, and what a title bar takes.
        room = application.primaryScreen().availableSize()
        bridge.shown.insert("room_width", room.width())
        bridge.shown.insert("room_height", room.height() - _TITLE_BAR)
        self._choose_colours()
        accessibility = self._hints.accessibility()
        self._hints.colorSchemeChanged.connect(self._follow_windows)
        accessibility.contrastPreferenceChanged.connect(self._follow_windows)
        accessibility.motionPreferenceChanged.connect(self._follow_windows)

        self._engine = QQmlApplicationEngine()
        self._desktop = desktop  # the engine keeps no reference
        self._engine.setInitialProperties(
            {"shown": bridge.shown, "actions": bridge, "desktop": desktop}
        )
        self._engine.load(QUrl.fromLocalFile(_QML / "Main.qml"))
        roots = self._engine.rootObjects()
        if not roots or not isinstance(roots[0], QQuickWindow):
            raise WindowError("The window could not be displayed.")
        self.view: QQuickWindow = roots[0]
        self._taskbar = Taskbar(self.view.winId())
        self._notification = Notification(self.view.winId())
        bridge.changed.connect(self._react)
        bridge.test_ended.connect(self._tell)
        bridge.needs_people.connect(self._tell)
        self.view.activeChanged.connect(self._notification.remove)
        # Without somebody listening, Qt would end the program on the spot.
        self.view.sceneGraphError.connect(self._cannot_draw)

    def close(self) -> None:
        self._notification.remove()
        self.view.hide()
        # Now, and not in an order that Python picks: QML reads the bridge to the end.
        shiboken6.delete(self._engine)

    def _react(self, changed: str) -> None:
        if changed == "colours":
            self._choose_colours()
        elif changed == "share":
            self._taskbar.show(self._bridge.test_share)

    def _tell(self, title: str, text: str) -> None:
        if not self.view.isActive():
            self._notification.show(title, text)

    def _cannot_draw(self, _: QQuickWindow.SceneGraphError, message: str) -> None:
        self._bridge.fail(WindowError(message))

    def _choose_colours(self) -> None:
        colours: Colours = self._bridge.shown.value("colours")
        self._hints.setColorScheme(_SCHEMES[colours])
        self._follow_windows()

    def _follow_windows(self) -> None:
        accessibility = self._hints.accessibility()
        shown = self._bridge.shown
        scheme = _SCHEMES[shown.value("colours")]
        if scheme == Qt.ColorScheme.Unknown:
            scheme = self._hints.colorScheme()
        shown.insert("dark", scheme == Qt.ColorScheme.Dark)
        shown.insert(
            "contrast",
            accessibility.contrastPreference() == Qt.ContrastPreference.HighContrast,
        )
        shown.insert(
            "motion",
            accessibility.motionPreference() != Qt.MotionPreference.ReducedMotion,
        )


def check_qml() -> str:
    """Compile every file of the window. Raises if one, or a part of Qt, is missing."""
    application = make_application()
    engine = QQmlEngine()
    files = sorted(_QML.glob("*.qml"))
    for file in files:
        component = QQmlComponent(engine, QUrl.fromLocalFile(file))
        if not component.isReady():
            raise WindowError(component.errorString())
    del engine, application
    return f"{len(files)} files ready"


def _text_scale() -> float:
    """Windows' own setting for larger text, which Qt leaves to the program."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility"
            ) as key:
                percent: object = winreg.QueryValueEx(key, "TextScaleFactor")[0]
        except OSError:  # never changed
            return 1.0
        if isinstance(percent, int):
            return percent / 100
    return 1.0


def _log(kind: QtMsgType, _: QMessageLogContext, message: str) -> None:
    serious = kind not in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg)
    _logger.log(logging.WARNING if serious else logging.INFO, "%s", message)
