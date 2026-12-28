"""The window itself: Qt Quick draws it from the files in qml/."""

import logging
import sys
from pathlib import Path

import shiboken6
from PySide6.QtCore import QMessageLogContext, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

from .bridge import Bridge
from .pages import Colours, Pages
from .services import Services
from .session import Session

_QML = Path(__file__).with_name("qml")
_TEXT_FONTS = ("Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI")
_TITLE_FONTS = ("Segoe UI Variable Display", "Segoe UI Variable", "Segoe UI")
_SCHEMES: dict[Colours, Qt.ColorScheme] = {
    "windows": Qt.ColorScheme.Unknown,
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}

_logger = logging.getLogger(__name__)


class WindowError(RuntimeError):
    """The window's own files could not be loaded."""


def run_window(services: Services) -> int:
    """Show the window until people close it. Returns the program's exit code."""
    session: object = Session(services)
    if not isinstance(session, Pages):
        raise TypeError("Session has no pages for the window yet.")
    return show_pages(session)


def show_pages(pages: Pages) -> int:
    """However this ends, close() has given the fans back."""
    try:
        application = make_application()
        bridge = Bridge(pages)
        window = Window(application, bridge)
        bridge.ended.connect(application.quit)
        bridge.run()
        application.exec()
        window.close()  # giving the fans back can take seconds, without drawing
        if bridge.error is not None:
            raise bridge.error
    finally:
        pages.close()
    return 0


def make_application() -> QGuiApplication:
    running = QGuiApplication.instance()
    if isinstance(running, QGuiApplication):
        return running
    qInstallMessageHandler(_log)
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    application = QGuiApplication(["AcoustiCurve"])
    application.setApplicationName("AcoustiCurve")
    # Closing the window waits for the fans; the bridge says when it is time.
    application.setQuitOnLastWindowClosed(False)
    return application


class Window:
    def __init__(self, application: QGuiApplication, bridge: Bridge) -> None:
        self._bridge = bridge
        self._hints = application.styleHints()
        families = QFontDatabase.families()
        usual = application.font().family()
        for name, wanted in (("text_font", _TEXT_FONTS), ("title_font", _TITLE_FONTS)):
            font = next((f for f in wanted if f in families), usual)
            bridge.shown.insert(name, font)
        bridge.shown.insert("text_scale", _text_scale())
        self._choose_colours("colours")
        bridge.changed.connect(self._choose_colours)
        accessibility = self._hints.accessibility()
        self._hints.colorSchemeChanged.connect(self._follow_windows)
        accessibility.contrastPreferenceChanged.connect(self._follow_windows)
        accessibility.motionPreferenceChanged.connect(self._follow_windows)

        self._engine = QQmlApplicationEngine()
        self._engine.setInitialProperties({"shown": bridge.shown, "actions": bridge})
        self._engine.load(_QML / "Main.qml")
        roots = self._engine.rootObjects()
        if not roots or not isinstance(roots[0], QQuickWindow):
            raise WindowError("The window could not be drawn.")
        self.view: QQuickWindow = roots[0]

    def close(self) -> None:
        self.view.hide()
        # Now, and not in an order that Python picks: QML reads the bridge to the end.
        shiboken6.delete(self._engine)

    def _choose_colours(self, changed: str) -> None:
        if changed == "colours":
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
        component = QQmlComponent(engine, str(file))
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
