"""One zip for somebody who helps: the results, the logs, and what was used."""

import logging
import os
import platform
import re
from collections.abc import Sequence
from contextlib import suppress
from importlib.metadata import version
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .log import clean
from .profile.store import load_profile, spectra_path

ABOUT = "About this report.txt"
_LOGS = (
    "acousticurve.log.1",
    "acousticurve.log",
    "acousticurve-helper.log.1",
    "acousticurve-helper.log",
)
"""The older part of each comes first."""
_FANCONTROL = re.compile(
    r"(?<= INFO Connected to )FanControl .+$|(?<= INFO )FanControl .+(?= answers$)",
    re.MULTILINE,
)
"""The second one is what earlier versions wrote."""

_logger = logging.getLogger(__name__)


def save_report(
    place: Path, folder: Path, result: Path | None, said: Sequence[str]
) -> None:
    """folder: where the logs are. said: what Results says, line by line.

    A file that is missing or cannot be read is left out, so that the others arrive.
    Raises OSError if the zip cannot be written.
    """
    results = () if result is None else (result, spectra_path(result))
    results += _latest_cooling(folder)
    files = {
        path.name: content
        for path in (*results, *(folder / log for log in _LOGS))
        if (content := _read(path)) is not None
    }
    logs = "\n".join(
        files[log].decode(errors="replace") for log in _LOGS if log in files
    )
    about = [
        f"AcoustiCurve {version('acousticurve')}",
        platform.platform(),
        *_FANCONTROL.findall(logs.replace("\r\n", "\n"))[-1:],
        *_microphone(result),
        "",
        *said,
    ]
    partial = place.with_name(f"{place.name}.tmp")
    try:
        with ZipFile(partial, "w", ZIP_DEFLATED) as zipped:
            zipped.writestr(ABOUT, clean("\n".join(about)) + "\n")
            for name, content in files.items():
                zipped.writestr(name, content)
        os.replace(partial, place)
    except OSError:
        with suppress(OSError):
            partial.unlink()
        raise


def _latest_cooling(folder: Path) -> tuple[Path, ...]:
    try:
        found = [(p.stat().st_mtime, p) for p in folder.glob("Cooling *.json")]
    except OSError as error:
        _logger.warning("No cooling test in the report: %s", error)
        return ()
    return (max(found)[1],) if found else ()


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        _logger.warning("Left out of the report: %s", error)
        return None


def _microphone(result: Path | None) -> list[str]:
    if result is None:
        return []
    try:
        profile = load_profile(result)
    except OSError, ValueError:
        return []
    return [f"Microphone: {profile.microphone_kind}, {profile.mode} mode"]
