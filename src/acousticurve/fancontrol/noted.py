"""Which config FanControl starts with next time, as its own file says."""

import json
from pathlib import Path

from .config import as_object, text
from .model import FanControlError

_FOLDER = "Configurations"


def own_folder(fancontrol: Path) -> Path:
    """Where it keeps the configs, unless people have chosen another folder."""
    return fancontrol / _FOLDER


def noted_config(fancontrol: Path) -> Path | None:
    """fancontrol: its folder. None if nobody can tell, as with other versions of it.

    Raises FanControlError if the file cannot be read now: another program may have it
    for itself, or FanControl writes it at this moment."""
    folder = own_folder(fancontrol)
    try:
        found = as_object(
            json.loads((folder / "CACHE").read_text(encoding="utf-8-sig"))
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise FanControlError(
            f"FanControl's note of its config could not be read: {error}"
        ) from error
    name = text(found, "CurrentConfigFileName")
    if not name:
        return None
    return Path(text(found, "CustomConfigFolder") or folder, name)
