"""Saves the new config beside the user's own, which stays as it is."""

import json
import os
from collections.abc import Mapping
from contextlib import suppress
from datetime import date
from pathlib import Path

from .plan import CurveError, unique_name

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
"""Python's own names follow the language of the PC."""


def save_beside(own: Path, config: Mapping[str, object], day: date) -> Path:
    """Under a name that is still free, such as "AcoustiCurve quiet (29 December).json".

    own: the config that FanControl uses now. Its folder also holds the user's other
    configs and FanControl's own settings, and none of these files is changed. Raises
    CurveError if the new one cannot be saved.
    """
    folder = own.parent
    wanted = f"AcoustiCurve quiet ({day.day} {_MONTHS[day.month - 1]})"
    text = json.dumps(config, ensure_ascii=False, indent=2)
    partial = folder / f"{wanted}.tmp"
    try:
        # Whatever its capitals: Windows does not tell them apart.
        taken = {path.stem.lower() for path in folder.iterdir() if path != partial}
        place = folder / f"{unique_name(wanted, taken)}.json"
        with partial.open("w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        # A crash leaves no half config under a name that FanControl lists. On Windows
        # this fails if there is such a file by now, and replaces nothing.
        partial.rename(place)
    except OSError as error:
        with suppress(OSError):
            partial.unlink()
        raise CurveError(
            f"The new config could not be saved in {folder}. Check that you may save "
            "files there and that the drive is not full, then try again."
        ) from error
    return place
