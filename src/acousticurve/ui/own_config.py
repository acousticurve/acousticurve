"""Which config is the user's own, once FanControl uses one that the app has saved."""

import json
import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from ..profile.json_object import JsonObject

OWN_CONFIGS = "own-configs.json"
"""The file's name in the app's folder."""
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


@dataclass(frozen=True)
class _Made:
    """One config of the app."""

    path: str
    own: str | None = None
    """The user's own, that it was built on. None if nobody knows it."""
    sound: str = ""
    cooling: str = ""
    """The names of both tests' files. Empty if nobody knows, as in a record from before
    this."""


class OwnConfigs:
    """Remembers which config and which tests each one of the app's was built on, in a
    file."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._made = _load(file)

    def look(self, used: Path) -> Used:
        """used: the config that FanControl uses now."""
        made = self._made.get(_key(used))
        own = None if made is None else made.own
        if own is None and not used.stem.lower().startswith(_OURS):
            return Used(used, used.stem)
        if own is None or not Path(own).exists():
            return Used(used, "", used.stem)
        return Used(Path(own), Path(own).stem, used.stem)

    def made_from(self, saved: Path) -> tuple[str, str]:
        """The names of the files of its sound test and its cooling test."""
        made = self._made.get(_key(saved))
        return ("", "") if made is None else (made.sound, made.cooling)

    def saved(self) -> list[Path]:
        """Those that still exist, the latest last."""
        found = (_as_written(Path(made.path)) for made in self._made.values())
        return [path for path in found if path is not None]

    def remember(
        self, saved: Path, own: Path | None, sound: str = "", cooling: str = ""
    ) -> None:
        """own: None if nobody knows it. The name may have been another config's.
        sound, cooling: the names of the files of both tests."""
        self._made.pop(_key(saved), None)
        self._made[_key(saved)] = _Made(
            str(saved), None if own is None else str(own), sound, cooling
        )
        partial = self._file.with_name(f"{self._file.name}.tmp")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            made = {key: asdict(one) for key, one in self._made.items()}
            text = json.dumps(made, ensure_ascii=False, indent=2)
            partial.write_text(text, encoding="utf-8")
            os.replace(partial, self._file)
        except OSError as error:
            # The new config is saved all the same. After a restart the page then says
            # that the original is not known.
            _logger.warning("The user's own config was not remembered: %s", error)


def _load(file: Path) -> dict[str, _Made]:
    try:
        data: object = json.loads(file.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    values: dict[object, object] = dict(data)
    found: dict[str, _Made] = {}
    for key, value in values.items():
        if isinstance(key, str) and (made := _read(key, value)) is not None:
            found[key] = made
    return found


def _read(key: str, value: object) -> _Made | None:
    """None if that is no record of a config."""
    if isinstance(value, str):  # all that earlier versions wrote
        return _Made(key, value)
    try:
        data = JsonObject(value)
        return _Made(
            data.text("path"),
            data.optional_text("own"),
            data.text("sound"),
            data.text("cooling"),
        )
    except TypeError, ValueError:
        return None


def _as_written(path: Path) -> Path | None:
    """With the capitals of its name, which earlier versions did not keep. None if it is
    gone."""
    try:
        names = [entry.name for entry in path.parent.iterdir()]
    except OSError:
        return None
    if path.name in names:
        return path
    here = (path.with_name(name) for name in names)
    return next((one for one in here if _key(one) == _key(path)), None)


def _key(path: Path) -> str:
    """Windows does not tell capitals apart."""
    return os.path.normcase(path)
