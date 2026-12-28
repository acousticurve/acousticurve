"""Draws the pictures to share, dark and light, at full size and as a phone shows them.

Run it with: python tests/draw_cards.py FOLDER [part of a picture's name]
"""

import os
import sys
from pathlib import Path

from draw_pages import use_windows_fonts, wait
from PySide6.QtCore import QObject, QSize, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from shared_results import EXAMPLES

from acousticurve.ui import window as window_module
from acousticurve.ui.bridge import plain_value
from acousticurve.ui.card import Card, cards
from acousticurve.ui.picture import plain
from acousticurve.ui.window import make_application

SIZE = 1080
PHONE = 360


class Drawer:
    """Draws cards without the rest of the window."""

    def __init__(self) -> None:
        self._engine = QQmlEngine()
        self._window = QQuickWindow()
        self._window.resize(SIZE, SIZE)
        self._window.show()
        file = Path(window_module.__file__).with_name("qml") / "ShareCard.qml"
        self._component = QQmlComponent(self._engine, QUrl.fromLocalFile(file))

    def item(self, card: Card, *, dark: bool) -> QQuickItem:
        made: QObject | None = self._component.createWithInitialProperties(
            {"value": plain_value(card), "dark": dark}
        )
        assert isinstance(made, QQuickItem), self._component.errorString()
        made.setParentItem(self._window.contentItem())
        wait(30)
        return made

    def draw(self, card: Card, *, dark: bool) -> QImage:
        item = self.item(card, dark=dark)
        result = item.grabToImage(QSize(SIZE, SIZE))
        wait(100)
        image = result.data().image()
        item.setVisible(False)
        item.deleteLater()
        return plain(image)


def main(folder: Path, wanted: str) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    folder.mkdir(parents=True, exist_ok=True)
    make_application()
    use_windows_fonts()
    drawer = Drawer()
    for name, result in EXAMPLES.items():
        if wanted not in name:
            continue
        named, numbered = cards(result)
        (folder / f"{name}.txt").write_text(f"{named.text}\n\n{numbered.text}\n")
        for colours in ("dark", "light"):
            image = drawer.draw(named, dark=colours == "dark")
            image.save(str(folder / f"{name}-{colours}.png"))
            small = image.scaled(
                PHONE,
                PHONE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            small.save(str(folder / f"{name}-{colours}-{PHONE}.png"))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "")
