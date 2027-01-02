"""Draws the pictures of the README and the docs, from the demo.

uv run python tests/draw_docs.py            draws all of them
uv run python tests/draw_docs.py curves     only those with this in their name
uv run python tests/draw_docs.py --check    says which ones are out of date

docs/pictures/pictures.toml lists them. It needs no screen, microphone, FanControl or
network, and draws the same picture each time: see clockwork.py.
"""

import argparse
import os
import sys
import tempfile
import tomllib
from collections.abc import Iterator
from contextlib import chdir
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import numpy as np
from clockwork import Clockwork
from draw_pages import wait
from numpy.typing import NDArray
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QImage,
    QPainter,
)
from PySide6.QtQuick import QQuickItem, QQuickWindow

from acousticurve.ui.bridge import Bridge
from acousticurve.ui.demo import DemoState
from acousticurve.ui.desktop import Desktop
from acousticurve.ui.pages import Colours, Page
from acousticurve.ui.window import Window, make_application

DOCS = Path(__file__).parents[1] / "docs"
LIST = DOCS / "pictures" / "pictures.toml"
FONTS = Path(__file__).with_name("fonts")
SCALE = 2
"""Pixels for each of the window's, as sharp screens have."""
MARGIN = 16
"""Around a block, in the window's pixels. Nothing of what is beside it is in there."""
LOSSLESS = 100
STATES: tuple[DemoState, ...] = get_args(DemoState.__value__)
PAGES: tuple[Page, ...] = get_args(Page.__value__)
COLOURS: tuple[Colours, ...] = get_args(Colours.__value__)
_LOOK: dict[str, object] = {
    "text_font": "Selawik",
    "strong_font": "Selawik Semibold",
    "title_font": "Selawik Semibold",
    "text_scale": 1.0,
    "contrast": False,
    "motion": False,
}
"""What the window would take from Windows. Selawik looks like Segoe UI, and its licence
allows to have it here."""
_FONTCONFIG = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>FOLDER</dir>
  <match target="font">
    <edit name="antialias" mode="assign"><bool>true</bool></edit>
    <edit name="hinting" mode="assign"><bool>false</bool></edit>
    <edit name="rgba" mode="assign"><const>none</const></edit>
  </match>
</fontconfig>
"""


class PictureError(Exception):
    """Says what is wrong with one of the list."""


@dataclass(frozen=True)
class Picture:
    name: str
    state: str
    page: str
    block: str
    size: tuple[int, int]
    colours: tuple[str, ...]

    def file(self, colours: str) -> Path:
        return LIST.parent / f"{self.name}-{colours}.webp"


@dataclass(frozen=True)
class Drawn:
    picture: Picture
    colours: str
    image: QImage


def listed() -> list[Picture]:
    table = tomllib.loads(LIST.read_text(encoding="utf-8"))
    colours = tuple(table.pop("colours"))
    found: list[Picture] = []
    for name, row in table.items():
        width, height = row["size"]
        found.append(
            Picture(
                name,
                row["state"],
                row["page"],
                row["block"],
                (width, height),
                colours,
            )
        )
    return found


def prepare(folder: Path) -> QGuiApplication:
    """Before Qt draws anything: no screen, and the fonts that come with the tests."""
    fontconfig = folder / "fonts.conf"
    fontconfig.write_text(_FONTCONFIG.replace("FOLDER", str(FONTS)), encoding="utf-8")
    os.environ["FONTCONFIG_FILE"] = str(fontconfig)
    os.environ["QT_QPA_FONTDIR"] = str(FONTS)  # the same on Windows
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    os.environ["QT_SCALE_FACTOR"] = str(SCALE)
    application = make_application()
    for file in sorted(FONTS.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(file))
    font = QFont("Selawik")
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)  # on Windows
    application.setFont(font)
    return application


def draw(application: QGuiApplication, pictures: list[Picture]) -> Iterator[Drawn]:
    """One after another. Those of the same state follow from the same session."""
    for state in dict.fromkeys(one.state for one in pictures):
        for picture, window, bridge in shown(
            application, [one for one in pictures if one.state == state]
        ):
            for colours in picture.colours:
                bridge.choose_colours(_one_of(COLOURS, colours))
                bridge.shown.insert("motion", False)
                yield Drawn(picture, colours, _grab(window.view, picture))


def shown(
    application: QGuiApplication, pictures: list[Picture]
) -> Iterator[tuple[Picture, Window, Bridge]]:
    """The window with each of these pictures, which are of the same state."""
    clockwork = Clockwork()
    with tempfile.TemporaryDirectory() as own, clockwork.running():
        session = clockwork.session(_one_of(STATES, pictures[0].state), Path(own))
        bridge = Bridge(session, lambda: 0.0)
        window = Window(application, bridge, Desktop(Path(own)))
        for name, value in _LOOK.items():
            bridge.shown.insert(name, value)
        try:
            for picture in pictures:
                if picture.page != session.page:
                    session.show(_one_of(PAGES, picture.page))
                bridge.tick()
                window.view.resize(*picture.size)
                wait(50)  # until the page before this one is gone
                yield picture, window, bridge
        finally:
            window.close()
            clockwork.finish()
            session.close()


def _one_of[T](names: tuple[T, ...], name: object) -> T:
    found = next((one for one in names if one == name), None)
    if found is None:
        raise PictureError(f"There is no {name!r}, only {', '.join(map(str, names))}.")
    return found


def find(view: QQuickWindow, picture: Picture) -> QQuickItem:
    """The block, by its name alone."""
    if picture.block == view.objectName():
        return view.contentItem()
    found = [
        item
        for item in view.findChildren(QQuickItem, picture.block)
        if item.isVisible()
    ]
    if len(found) != 1:
        raise PictureError(
            f"{picture.name}: {len(found) or 'no'} visible block {picture.block!r} on "
            f"the page {picture.page!r} in the state {picture.state!r}."
        )
    if min(found[0].width(), found[0].height()) < 1:
        raise PictureError(f"{picture.name}: the block {picture.block!r} is empty.")
    return found[0]


def _grab(view: QQuickWindow, picture: Picture) -> QImage:
    width, height = picture.size
    for item in view.findChildren(QQuickItem):
        # Without a graphics card, a part that scrolls is a layer, which Qt draws in
        # the wrong size on a sharp screen. Nothing is scrolled out of sight here.
        if item.metaObject().className().startswith("Sheet_"):
            item.setProperty("clip", False)
    block = find(view, picture)
    for _ in range(4):  # some charts take what the window gives them
        place = block.mapRectToScene(QRectF(0, 0, block.width(), block.height()))
        missing = place.bottom() + MARGIN - _seen_to(block, view)
        if picture.block == view.objectName() or missing <= 0:
            break
        height += round(missing + 0.5)
        view.resize(width, height)
        wait(50)
    image = view.grabWindow()
    for _ in range(40):
        wait(50)
        again = view.grabWindow()
        if again == image:
            break
        image = again
    else:
        raise PictureError(f"{picture.name}: the page does not come to rest.")
    if picture.block == view.objectName():
        return image
    place = block.mapRectToScene(QRectF(0, 0, block.width(), block.height()))
    corner, size = place.topLeft() * SCALE, place.size() * SCALE
    alone = image.copy(
        round(corner.x()), round(corner.y()), round(size.width()), round(size.height())
    )
    return _framed(alone, view.color(), picture)


def _framed(block: QImage, page: QColor, picture: Picture) -> QImage:
    """With the margin, which counts from the first row that has something in it."""
    rgb = page.red(), page.green(), page.blue()
    empty = (pixels(block).reshape(block.height(), -1, 3) == rgb).all(2)
    rows = np.flatnonzero(~empty.all(1))
    if not len(rows):
        raise PictureError(f"{picture.name}: the block {picture.block!r} is empty.")
    top, height = int(rows[0]), int(rows[-1] - rows[0]) + 1
    around = MARGIN * SCALE
    framed = QImage(
        block.width() + 2 * around, height + 2 * around, QImage.Format.Format_RGB888
    )
    framed.fill(page)
    with QPainter(framed) as painter:
        painter.drawImage(
            QRect(around, around, block.width(), height),
            block,
            QRect(0, top, block.width(), height),
        )
    return framed


def _seen_to(block: QQuickItem, view: QQuickWindow) -> float:
    """Where the footer of its page begins, or the end of the window."""
    above = block.parentItem()
    while above is not None:
        seen: object = above.property("viewHeight")
        if isinstance(seen, float | int):
            return above.mapToScene(above.boundingRect().topLeft()).y() + seen
        above = above.parentItem()
    return float(view.height())


def pixels(image: QImage) -> NDArray[np.uint8]:
    plain = image.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(plain.constBits(), np.uint8)
    table = rows.reshape(plain.height(), plain.bytesPerLine())[:, : plain.width() * 3]
    return table.copy()  # the other one goes with the image


def differs(image: QImage, file: Path) -> bool:
    before = QImage(str(file))
    return (
        before.isNull()
        or before.size() != image.size()
        or not np.array_equal(pixels(before), pixels(image))
    )


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Draw the pictures of the docs.")
    parser.add_argument("part", nargs="?", default="", help="of the pictures' names")
    parser.add_argument("--check", action="store_true", help="write nothing")
    given = parser.parse_args(arguments)
    wanted = [one for one in listed() if given.part in one.name]
    old: list[str] = []
    with tempfile.TemporaryDirectory() as folder, chdir(folder):
        application = prepare(Path(folder))
        try:
            for drawn in draw(application, wanted):
                file = drawn.picture.file(drawn.colours)
                if not differs(drawn.image, file):
                    continue
                old.append(file.name)
                if given.check:
                    continue
                if not drawn.image.save(str(file), quality=LOSSLESS):
                    raise PictureError(f"{file} could not be written.")
        except PictureError as error:
            print(error, file=sys.stderr)
            return 2
    print("\n".join([f"{'Out of date' if given.check else 'Drawn'}: {n}" for n in old]))
    print(f"{len(old)} of {sum(len(one.colours) for one in wanted)} were out of date.")
    return 1 if given.check and old else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
