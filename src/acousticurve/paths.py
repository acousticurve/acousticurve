"""Where the app keeps what it writes."""

import sys
from pathlib import Path


class DataFolderError(OSError):
    """The app cannot save its files. The text is for the user."""


def data_folder() -> Path:
    """Beside the program, so that deleting its folder removes everything."""
    packaged = bool(getattr(sys, "frozen", False))
    home = Path(sys.executable).parent if packaged else Path.cwd()
    folder = home / "data"
    probe = folder / ".write-test"
    try:
        folder.mkdir(exist_ok=True)
        # Windows does not say beforehand whether a folder can be written.
        probe.touch()
        probe.unlink()
    except OSError as error:
        raise DataFolderError(
            f"AcoustiCurve cannot save files in {folder}. Move the "
            "AcoustiCurve folder somewhere you can write to, such as "
            "Documents."
        ) from error
    return folder
