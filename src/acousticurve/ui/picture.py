"""The picture of a result on its way out: to the clipboard, or into a file.

Each function says what came of it, for the window to show. Nothing is sent anywhere.
"""

import ctypes
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt
from PySide6.QtGui import QGuiApplication, QImage, QImageWriter

from .pages import Message

FILE_NAME = "AcoustiCurve result.png"
_COPIED = Message("good", "Copied.", "Paste it into Discord, Reddit or a mail.")
_NOT_COPIED = Message(
    "problem",
    "It was not copied.",
    "Another program may be using the clipboard. Try again.",
)
_AS_PNG = 'application/x-qt-windows-mime;value="PNG"'
"""How Qt calls the format named "PNG", which browsers look for first."""
SIZE = 1080
_SIGNATURE = 8
"""Bytes at the start of a PNG file. Parts follow, each with its length and name."""
_PICTURE_ITSELF = (b"IHDR", b"IDAT", b"IEND")

_logger = logging.getLogger(__name__)


def plain(image: QImage) -> QImage:
    """Only the colours: some programs show what can be seen through as black."""
    solid = image.convertToFormat(QImage.Format.Format_RGB32)
    solid.setDevicePixelRatio(1)
    if solid.width() > SIZE:  # as on a screen whose scaling does not divide it
        smooth = Qt.TransformationMode.SmoothTransformation
        solid = solid.scaled(SIZE, SIZE, mode=smooth)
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
    clipboard = QGuiApplication.clipboard()
    # Not with an alpha channel, however full: Qt then adds a format that others read
    # three pixels to the side.
    solid = plain(image)
    if not _on_windows():
        clipboard.setImage(solid)
        return _copied()
    data = QMimeData()
    data.setImageData(solid)
    data.setData(_AS_PNG, png(solid))
    clipboard.setMimeData(data)
    return _copied()


def copy_text(text: str) -> Message:
    QGuiApplication.clipboard().setText(text)
    return _copied()


def _copied() -> Message:
    """Qt reports no failure, but on Windows it knows whose the clipboard is."""
    if _on_windows():
        if not QGuiApplication.clipboard().ownsClipboard():
            _logger.warning("Windows did not take what was to be copied")
            return _NOT_COPIED
        if sys.platform == "win32":
            # Else it could go with the window.
            ctypes.windll.ole32.OleFlushClipboard()
    return _COPIED


def _on_windows() -> bool:
    """False in tests, which draw to nowhere."""
    return QGuiApplication.platformName() == "windows"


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
