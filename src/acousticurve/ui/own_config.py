"""Which config is the user's own, once FanControl uses one that the app has saved."""

import json
import logging
import os
import threading
from collections.abc import Collection
from dataclasses import asdict, dataclass
from pathlib import Path

from ..curves.checksum import checksum
from ..fancontrol.config import read_config
from ..fancontrol.model import FanControlError
from ..profile.json_object import JsonObject
from ..profile.store import write_whole
from .free_name import free_path

OWN_CONFIGS = "own-configs.json"
"""The file's name in the app's folder."""
_OURS = "acousticurve quiet"
"""How the names begin that save_beside gives, in lower case."""
_COMPARED = "1:"
"""Before each checksum. Another number once it is calculated in another way."""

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
    checksum: str = ""
    """Of the config as it was saved. Empty if nobody knows."""
    sensors: tuple[str, ...] = ()
    """Those in it that the app has added, by identifier. Empty if nobody knows."""


class OwnConfigs:
    """Remembers which config and which tests each one of the app's was built on, in a
    file."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._made: dict[str, _Made] = {}
        self._damaged: bytes | None = None
        """What the file had, if not all of it could be understood."""
        self._is_read = False
        self._is_written = True
        self._lock = threading.Lock()
        self._known()

    def look(self, used: Path) -> Used:
        """used: the config that FanControl uses now."""
        made = self._known().get(_key(used))
        own = None if made is None else made.own
        if own is None and not used.stem.lower().startswith(_OURS):
            return Used(used, used.stem)
        if own is None or not Path(own).exists():
            return Used(used, "", used.stem)
        return Used(Path(own), Path(own).stem, used.stem)

    def made_from(self, saved: Path) -> tuple[str, str]:
        """The names of the files of its sound test and its cooling test."""
        made = self._known().get(_key(saved))
        return ("", "") if made is None else (made.sound, made.cooling)

    def sensors_of(self, saved: Path) -> tuple[str, ...]:
        """Those in it that the app has added for sure, by identifier."""
        made = self._known().get(_key(saved))
        return () if made is None else made.sensors

    def is_changed(self, saved: Path) -> bool | None:
        """Whether its fans run differently now than when the app saved it. None if
        nobody knows: it is not in the record, or cannot be read now."""
        made = self._known().get(_key(saved))
        if made is None or not made.checksum.startswith(_COMPARED):
            return None
        now = _checksum(saved)
        return now != made.checksum if now else None

    def saved(self) -> list[Path]:
        """Those that still exist, the latest last."""
        found = (_as_written(Path(made.path)) for made in self._known().values())
        return [path for path in found if path is not None]

    def remember(
        self,
        saved: Path,
        own: Path | None,
        sound: str = "",
        cooling: str = "",
        sensors: Collection[str] = (),
    ) -> None:
        """own: None if nobody knows it. The name may have been another config's.
        sound, cooling: the names of the files of both tests. sensors: those that the
        app has added, by identifier."""
        made = _Made(
            str(saved),
            None if own is None else str(own),
            sound,
            cooling,
            _checksum(saved),
            tuple(sensors),
        )
        with self._lock:
            others = {k: one for k, one in self._made.items() if k != _key(saved)}
            self._made = {**others, _key(saved): made}
            self._is_written = False
        self._known()

    def _known(self) -> dict[str, _Made]:
        """Reads the file if that was not possible before, and writes what is not in it
        yet: another program may have held it for a moment."""
        with self._lock:
            if not self._is_read:
                self._read()
            if not self._is_written:
                self._write()
            return self._made

    def _read(self) -> None:
        try:
            content = self._file.read_bytes()
        except FileNotFoundError:
            pass
        except OSError as error:
            _logger.warning("the saved configs are not known for now: %s", error)
            return
        else:
            found, is_whole = _parsed(content)
            self._damaged = None if is_whole else content
            earlier = {k: one for k, one in found.items() if k not in self._made}
            self._made = {**earlier, **self._made}
        self._is_read = True

    def _write(self) -> None:
        """Never over a file that could not be read for now."""
        if not self._is_read:
            return
        made = {key: asdict(one) for key, one in self._made.items()}
        text = json.dumps(made, ensure_ascii=False, indent=2)
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            if (damaged := self._damaged) is not None:
                name = f"{self._file.stem} (damaged)"
                kept = free_path(self._file.parent, name)
                write_whole(kept, lambda file: file.write(damaged))
                _logger.warning("a damaged record was kept as %s", kept.name)
                self._damaged = None
            write_whole(self._file, lambda file: file.write(text.encode()))
            self._is_written = True
        except OSError as error:
            # The new config is saved all the same. After a restart the page then says
            # that the original is not known.
            _logger.warning("The user's own config was not remembered: %s", error)


def _checksum(saved: Path) -> str:
    """Empty if it cannot be read."""
    try:
        return f"{_COMPARED}{checksum(read_config(saved))}"
    except (FanControlError, RecursionError) as error:
        _logger.info("a config cannot be compared: %s", error)
        return ""


def _parsed(content: bytes) -> tuple[dict[str, _Made], bool]:
    """What can be understood of it, and whether that is all."""
    try:
        data: object = json.loads(content)
    except ValueError, RecursionError:
        return {}, False
    if not isinstance(data, dict):
        return {}, False
    values: dict[object, object] = dict(data)
    made = {str(key): _read(str(key), value) for key, value in values.items()}
    found = {key: one for key, one in made.items() if one is not None}
    return found, len(found) == len(made)


def _read(key: str, value: object) -> _Made | None:
    """None if that is no record of a config."""
    if isinstance(value, str):  # all that earlier versions wrote
        return _Made(key, value)
    try:
        data = JsonObject(value).filled({"checksum": "", "sensors": []})
        return _Made(
            data.text("path"),
            data.optional_text("own"),
            data.text("sound"),
            data.text("cooling"),
            data.text("checksum"),
            tuple(data.texts("sensors")),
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
