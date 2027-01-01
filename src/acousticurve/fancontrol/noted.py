"""Which config FanControl starts with next time, as its own file says."""

import json
import logging
from pathlib import Path

from .config import as_object, text

_FOLDER = "Configurations"

_logger = logging.getLogger(__name__)


def noted_config(fancontrol: Path) -> Path | None:
    """fancontrol: its folder. None if nobody can tell, as with other versions of it."""
    folder = fancontrol / _FOLDER
    try:
        found = as_object(
            json.loads((folder / "CACHE").read_text(encoding="utf-8-sig"))
        )
    except (OSError, ValueError) as error:
        _logger.info("FanControl's note of its config could not be read: %s", error)
        return None
    name = text(found, "CurrentConfigFileName")
    if not name:
        return None
    return Path(text(found, "CustomConfigFolder") or folder, name)
