"""Draws every page of the window from the example data, to look at.

Run it with: python tests/draw_pages.py FOLDER
"""

import os
import sys
from pathlib import Path

from example_pages import ExamplePages
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtGui import QFontDatabase

from acousticurve.ui.bridge import Bridge
from acousticurve.ui.desktop import Desktop
from acousticurve.ui.pages import Colours, Page
from acousticurve.ui.window import Window, make_application

PICTURES: tuple[tuple[Page, str], ...] = (
    ("start", ""),
    ("start", "missing"),
    ("start", "warm"),
    ("microphone", ""),
    ("microphone", "off"),
    ("microphone", "unsure"),
    ("microphone", "virtual"),
    ("microphone", "none"),
    ("microphone", "taken"),
    ("microphone", "calibration"),
    ("microphone", "long"),
    ("fans", ""),
    ("fans", "warm"),
    ("fans", "none"),
    ("fans", "empty"),
    ("fans", "many"),
    ("test", ""),
    ("test", "warm"),
    ("test", "room"),
    ("test", "running"),
    ("test", "stopping"),
    ("test", "many"),
    ("test", "stopped"),
    ("test", "failed"),
    ("results", ""),
    ("results", "filtered"),
    ("results", "partial"),
    ("results", "saved"),
    ("fan", ""),
    ("live", ""),
    ("live", "off"),
    ("settings", ""),
)
SIZES = ((1100, 760), (1600, 1000))
COLOURS: tuple[Colours, ...] = ("dark", "light")
WINDOWS_FONTS = Path("/mnt/c/Windows/Fonts")


def main(folder: Path, wanted: str) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    folder.mkdir(parents=True, exist_ok=True)
    application = make_application()
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
        if (font := WINDOWS_FONTS / name).exists():
            QFontDatabase.addApplicationFont(str(font))
    for page, state, colours in product_of_pages():
        names = {
            (w, h): "-".join(filter(None, (page, state, colours, f"{w}x{h}")))
            for w, h in SIZES
        }
        if not any(wanted in name for name in names.values()):
            continue
        pages = ExamplePages(page, state)
        pages.colours = colours
        window = Window(application, Bridge(pages), Desktop(folder))
        for (width, height), name in names.items():
            window.view.resize(width, height)
            wait(700)
            window.view.grabWindow().save(str(folder / f"{name}.png"))
        window.close()


def product_of_pages() -> list[tuple[Page, str, Colours]]:
    return [(page, state, c) for page, state in PICTURES for c in COLOURS]


def wait(milliseconds: int) -> None:
    loop = QEventLoop(QCoreApplication.instance())
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "")
