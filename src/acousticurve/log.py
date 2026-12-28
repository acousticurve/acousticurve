"""The log that people send with a report. It names neither them nor their folders."""

import logging
import os
import re
import sys
from collections.abc import Generator
from contextlib import contextmanager, suppress
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import override

_MOST_BYTES = 1_000_000
_SHORTEST_NAME = 3
"""A shorter user name is not looked for outside of paths: it could be any word."""

_NAME = r"""[^\\/:*?"<>|\r\n]+"""
_FOLDERS = re.compile(
    rf"(?:(?<![A-Za-z])(?:file:/+)?[A-Za-z]:[\\/]+|\\{{2,}})(?:{_NAME}[\\/]+)*"
)
"""All of a Windows path but its last name: with either slash, doubled as Python shows
it in an error, as an address, in the short 8.3 form, or on a server."""


@contextmanager
def log_to(file: Path, most_bytes: int = _MOST_BYTES) -> Generator[None]:
    """Keep what is logged meanwhile, and one older file once this one is full.

    Two programs cannot share a file. One that cannot be written is left alone.
    """
    handler = _Handler(
        file, maxBytes=most_bytes, backupCount=1, encoding="utf-8", delay=True
    )
    handler.setFormatter(
        _Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield
    finally:
        root.setLevel(level)
        root.removeHandler(handler)
        with suppress(OSError):
            handler.close()


def clean(text: str) -> str:
    """Without folders and without the user's name."""
    home = Path.home()
    for folder in (home, Path(sys.executable).parent, Path.cwd()):
        for form in (folder.as_uri(), str(folder)):
            text = text.replace(f"{form}/", "")
    text = _FOLDERS.sub("", text)
    names = {home.name, os.environ.get("USERNAME", "")}
    for name in names:
        if len(name) >= _SHORTEST_NAME:
            word = rf"(?<!\w){re.escape(name)}(?!\w)"
            text = re.sub(word, "<user>", text, flags=re.IGNORECASE)
    return text


class _Handler(RotatingFileHandler):
    @override
    def handleError(self, record: logging.LogRecord) -> None:
        """A full or missing disk must not disturb a test."""


class _Formatter(logging.Formatter):
    @override
    def format(self, record: logging.LogRecord) -> str:
        return clean(super().format(record))
