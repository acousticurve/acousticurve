"""The picture of a result on its way out: to the clipboard, or into a file.

Each function says what came of it, for the window to show. Nothing is sent anywhere.
"""

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QStandardPaths
from PySide6.QtGui import QGuiApplication, QImage, QImageWriter

from .pages import Message

FILE_NAME = "AcoustiCurve result.png"
_COPIED = Message("good", "Copied.", "Paste it into Discord, Reddit or a mail.")
_NOT_COPIED = Message(
    "problem",
    "It was not copied.",
    "Another program may be using the clipboard. Try again.",
)
_SIGNATURE = 8
"""Bytes at the start of a PNG file. Parts follow, each with its length and name."""
_PICTURE_ITSELF = (b"IHDR", b"IDAT", b"IEND")

_logger = logging.getLogger(__name__)


def plain(image: QImage) -> QImage:
    """Only the colours: some programs show what can be seen through as black."""
    solid = image.convertToFormat(QImage.Format.Format_RGB32)
    solid.setDevicePixelRatio(1)
    return solid


def png(image: QImage) -> bytes:
    """Without anything but the picture in it."""
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buffer, QByteArray(b"png"))
    if not writer.write(plain(image)):
        raise OSError(writer.errorString())
    # Qt adds the screen's resolution and any notes that came with the image.
    data = bytes(buffer.data().data())
    kept, at = [data[:_SIGNATURE]], _SIGNATURE
    while at < len(data):
        end = at + int.from_bytes(data[at : at + 4]) + 12
        if data[at + 4 : at + 8] in _PICTURE_ITSELF:
            kept.append(data[at:end])
        at = end
    return b"".join(kept)


def copy_picture(image: QImage) -> Message:
    if image.isNull():
        return Message("problem", "It was not copied.", "There is no picture.")
    data = QMimeData()
    data.setImageData(plain(image))
    return _copy(data)


def copy_text(text: str) -> Message:
    data = QMimeData()
    data.setText(text)
    return _copy(data)


def _copy(data: QMimeData) -> Message:
    clipboard = QGuiApplication.clipboard()
    clipboard.setMimeData(data)
    # Qt reports no failure. Elsewhere it does not know whose the clipboard is.
    if sys.platform == "win32" and not clipboard.ownsClipboard():
        _logger.warning("Windows did not take what was to be copied")
        return _NOT_COPIED
    return _COPIED


def save_picture(image: QImage, path: Path) -> Message:
    try:
        path.write_bytes(png(image))
    except OSError as error:
        _logger.warning("The picture was not saved: %s", error)
        where = path.parent.name or str(path.parent)
        return Message(
            "problem",
            "It was not saved.",
            f"It could not be written in {where}. Choose another folder.",
        )
    return Message("good", "Saved.", f"{path.name} is in {path.parent.name}.")


def place_for_picture() -> Path:
    pictures = QStandardPaths.StandardLocation.PicturesLocation
    return Path(QStandardPaths.writableLocation(pictures)) / FILE_NAME
