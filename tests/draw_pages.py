"""Draws the window in every state of the demo, to look at.

Run it with: python tests/draw_pages.py FOLDER [part of a state's name]
"""

import os
import sys
import tempfile
from pathlib import Path

from demo_states import STATES, session_in
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtGui import QFontDatabase, QGuiApplication

from acousticurve.ui.bridge import Bridge
from acousticurve.ui.desktop import Desktop
from acousticurve.ui.pages import Colours
from acousticurve.ui.window import Window, make_application

SIZES = ((1100, 760), (1600, 1000))
COLOURS: tuple[Colours, ...] = ("dark", "light")
WINDOWS_FONTS = Path("/mnt/c/Windows/Fonts")


def main(folder: Path, wanted: str) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    folder.mkdir(parents=True, exist_ok=True)
    application = make_application()
    use_windows_fonts()
    for state in STATES:
        if wanted in state:
            with tempfile.TemporaryDirectory() as own:
                draw(application, state, Path(own), folder)


def use_windows_fonts() -> None:
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
        if (font := WINDOWS_FONTS / name).exists():
            QFontDatabase.addApplicationFont(str(font))


def draw(application: QGuiApplication, state: str, own: Path, folder: Path) -> None:
    session = session_in(state, own)
    bridge = Bridge(session)
    window = Window(application, bridge, Desktop(own))
    for colours in COLOURS:
        bridge.choose_colours(colours)
        for width, height in SIZES:
            window.view.resize(width, height)
            wait(500)
            name = f"{state}-{colours}-{width}x{height}.png"
            window.view.grabWindow().save(str(folder / name))
    window.close()
    session.close()


def wait(milliseconds: int) -> None:
    loop = QEventLoop(QCoreApplication.instance())
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "")
