"""The pictures to share, as they are drawn, copied and saved."""

import re
import struct
import sys
from collections.abc import Iterator
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import pytest
from draw_cards import SIZE, Drawer
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQuick import QQuickItem
from shared_results import EXAMPLES

from acousticurve.ui import picture, window
from acousticurve.ui.card import cards, make_card
from acousticurve.ui.picture import copy_picture, copy_text, png, save_picture


@pytest.fixture(scope="module")
def drawer(application: QGuiApplication) -> Drawer:
    return Drawer()


def chunks(data: bytes) -> Iterator[str]:
    at = 8
    while at < len(data):
        (length,) = struct.unpack_from(">I", data, at)
        yield data[at + 4 : at + 8].decode("ascii")
        at += length + 12


def texts(item: QQuickItem) -> Iterator[tuple[str, QRectF]]:
    """Those that can be seen, and where their letters are."""
    for child in item.childItems():
        if not child.isVisible():
            continue
        text = child.property("text")
        if isinstance(text, str) and text:
            lines = child.property("lineCount") * child.property("line")
            top = child.property("topPadding")
            area = QRectF(0, top, child.property("contentWidth"), lines)
            yield text, child.mapRectToItem(item.window().contentItem(), area)
        yield from texts(child)


@pytest.mark.parametrize("name", EXAMPLES)
def test_nothing_runs_out_of_the_picture_or_over_something_else(
    drawer: Drawer, name: str
) -> None:
    for card in cards(EXAMPLES[name]):
        item = drawer.item(card, dark=True)
        found = list(texts(item))
        item.setVisible(False)
        assert len(found) > 4
        inside = QRectF(60, 40, SIZE - 120, SIZE - 76)
        for text, area in found:
            assert inside.contains(area), (text, area)
        for (one, first), (other, second) in combinations(found, 2):
            shared = first.intersected(second)
            assert shared.width() <= 1 or shared.height() <= 4, (one, other, shared)


def test_its_colours_are_the_ones_of_the_window() -> None:
    qml = Path(window.__file__).with_name("qml")
    theme = {
        name: (dark, light)
        for name, dark, light in re.findall(
            r'color (\w+): pick\("(#\w+)", "(#\w+)"', (qml / "Theme.qml").read_text()
        )
    }
    pairs = re.findall(
        r'color (\w+): dark \? "(#\w+)" : "(#\w+)"',
        (qml / "CardColours.qml").read_text(),
    )
    assert len(pairs) == 10
    for name, dark, light in pairs:
        assert theme[name] == (dark, light), name


@pytest.mark.parametrize("dark", [True, False])
def test_the_file_holds_only_the_picture(drawer: Drawer, dark: bool) -> None:
    image = drawer.draw(make_card(EXAMPLES["one"]), dark=dark)
    data = png(image)
    kinds = list(chunks(data))
    assert set(kinds) == {"IHDR", "IDAT", "IEND"}
    assert struct.unpack_from(">II", data, 16) == (SIZE, SIZE)
    assert data[25] == 2  # red, green and blue, and no transparency
    assert image.pixelColor(20, 20) == QColor("#12181A" if dark else "#F5F8F8")
    assert len(data) < 200_000


def test_what_an_image_carries_along_is_left_out() -> None:
    image = QImage(4, 4, QImage.Format.Format_ARGB32)
    image.fill(QColor(255, 0, 0, 255))
    image.setText("Author", "somebody")
    assert set(chunks(png(image))) == {"IHDR", "IDAT", "IEND"}


def test_the_picture_is_saved_or_the_reason_is_said(
    application: QGuiApplication, tmp_path: Path
) -> None:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(0)
    folder = tmp_path / "Pictures"
    folder.mkdir()
    saved = save_picture(image, folder / "AcoustiCurve result.png")
    assert (saved.mark, saved.text) == (
        "good",
        "AcoustiCurve result.png is in Pictures.",
    )
    assert QImage(str(folder / "AcoustiCurve result.png")).size() == image.size()
    failed = save_picture(image, tmp_path / "gone" / "a.png")
    assert (failed.mark, failed.fact) == ("problem", "It was not saved.")
    assert "gone" in failed.text


def test_copying(application: QGuiApplication) -> None:
    image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("teal"))
    assert copy_picture(image).fact == "Copied."
    copied = application.clipboard().image()
    assert copied.size() == image.size() and not copied.hasAlphaChannel()
    assert copy_picture(QImage()).mark == "problem"
    assert copy_text("Rear exhaust hums.").fact == "Copied."
    assert application.clipboard().text() == "Rear exhaust hums."


def test_a_clipboard_that_does_not_take_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def nothing(*_: object) -> bool:
        return False

    busy = SimpleNamespace(setMimeData=nothing, ownsClipboard=nothing)
    there = SimpleNamespace(clipboard=lambda: busy)
    monkeypatch.setattr(picture, "QGuiApplication", there)
    monkeypatch.setattr(sys, "platform", "win32")
    assert copy_text("a").fact == "It was not copied."
