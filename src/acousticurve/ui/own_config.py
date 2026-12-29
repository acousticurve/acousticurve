"""Which config is the user's own, once FanControl uses one that the app has saved."""

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

_OURS = "acousticurve quiet"
"""How the names begin that save_beside gives, in lower case."""

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Used:
    base: Path
    """What new curves are built on: the user's own config, or the one in use if nobody
    knows the user's."""
    own: str
    """The name of the user's own, to go back to. Empty if nobody knows it."""
    ours: str = ""
    """The name of the config in use, if the app has saved it."""


class OwnConfigs:
    """Remembers which config each one of the app's was built on, in a file."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._own = _load(file)

    def look(self, used: Path) -> Used:
        """used: the config that FanControl uses now."""
        own = self._own.get(_key(used))
        if own is None and not used.stem.lower().startswith(_OURS):
            return Used(used, used.stem)
        if own is None or not Path(own).exists():
            return Used(used, "", used.stem)
        return Used(Path(own), Path(own).stem, used.stem)

    def remember(self, saved: Path, own: Path | None) -> None:
        """own: None if nobody knows it. The name may have been another config's."""
        self._own.pop(_key(saved), None)
        if own is not None:
            self._own[_key(saved)] = str(own)
        partial = self._file.with_name(f"{self._file.name}.tmp")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(self._own, ensure_ascii=False, indent=2)
            partial.write_text(text, encoding="utf-8")
            os.replace(partial, self._file)
        except OSError as error:
            # The new config is saved all the same. After a restart the page then says
            # that the original is not known.
            _logger.warning("The user's own config was not remembered: %s", error)


def _load(file: Path) -> dict[str, str]:
    try:
        data: object = json.loads(file.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    values: dict[object, object] = dict(data)
    return {
        saved: own
        for saved, own in values.items()
        if isinstance(saved, str) and isinstance(own, str)
    }


def _key(path: Path) -> str:
    """Windows does not tell capitals apart."""
    return os.path.normcase(path)
