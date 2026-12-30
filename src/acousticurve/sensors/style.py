"""How this PC writes numbers, for files that a spreadsheet opens."""

import ctypes
import sys
from dataclasses import dataclass

_DECIMAL, _LIST = 0x0E, 0x0C
"""LOCALE_SDECIMAL and LOCALE_SLIST."""
_IN_THE_WAY = " .:-+\"'\r\n"
"""They are in the times and numbers of a file, or have a meaning in it."""


@dataclass(frozen=True)
class Style:
    decimal: str = "."
    separator: str = ","
    """Between the columns."""


def style_of_this_pc() -> Style:
    """As in Windows' regional settings. Excel goes by them too when it opens a file."""
    if sys.platform != "win32":
        return Style()
    return fitting(_ask(_DECIMAL), _ask(_LIST))


def fitting(decimal: str, separator: str) -> Style:
    """The settings, unless a file with them could not be read."""
    decimal, separator = decimal[:1], separator[:1]
    if not decimal or decimal.isalnum() or decimal.isspace() or decimal in "-+\"'":
        decimal = "."
    if (
        not separator
        or separator.isalnum()
        or separator in _IN_THE_WAY
        or separator == decimal
    ):
        separator = "," if decimal == "." else ";"
    return Style(decimal, separator)


def _ask(what: int) -> str:
    """Also what people have changed there. Empty if Windows does not say."""
    if sys.platform != "win32":
        return ""
    text = ctypes.create_unicode_buffer(16)
    ctypes.WinDLL("kernel32").GetLocaleInfoEx(None, what, text, len(text))
    return str(text.value)
