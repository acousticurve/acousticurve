"""Names for new files of results."""

import logging
import re
from pathlib import Path

_NAMES = re.compile(rb'"([^"\\/]+\.json)"')

_logger = logging.getLogger(__name__)


def free_path(folder: Path, name: str) -> Path:
    """Such as "Cooling 1 May.json", or "Cooling 1 May (2).json" if the first is taken.

    It is also taken if that file was deleted, but another one still mentions it: the
    curves of a deleted test would otherwise count as made from the new one.
    """
    mentioned = _mentioned(folder)
    path, number = folder / f"{name}.json", 1
    while path.exists() or path.name.lower() in mentioned:
        number += 1
        path = folder / f"{name} ({number}).json"
    return path


def _mentioned(folder: Path) -> set[str]:
    """In lower case. Damaged files count too, so this only looks for the names."""
    found: set[str] = set()
    for path in folder.glob("*.json"):
        try:
            content = path.read_bytes()
        except OSError as error:
            _logger.warning("the names in a file are not known: %s", error)
        else:
            names = _NAMES.findall(content)
            found |= {name.decode(errors="replace").lower() for name in names}
    return found
