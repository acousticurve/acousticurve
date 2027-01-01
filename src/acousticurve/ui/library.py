"""Everything that is saved: the sound tests, the cooling tests, and the configs that
were made from them."""

import json
import logging
import re
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from fnmatch import fnmatch
from pathlib import Path, PureWindowsPath
from typing import Literal, Protocol

from ..dsp.spectrum import Spectrum
from ..measure.cooling_store import load_cooling
from ..measure.model import SoundTestResult
from ..profile.json_object import JsonObject
from ..profile.store import Profile, load_profile, load_spectra, write_whole
from .cooling_results import is_whole
from .fit import FanKey, SameFan
from .services import SavedCooling, SavedResult
from .state import MONTHS

type Kind = Literal["sound", "cooling", "curves"]

SOUND_TESTS = ("Results *.json", "sound-test-*.json")
"""The second is how the first versions named them."""
COOLING_TESTS = ("Cooling *.json",)
_RECORD = "saved-results.json"
_DAY = re.compile(r"(?:Cooling|Results) (\d{1,2}) ([A-Z][a-z]+)\b")
_SURE_S = 60.0
"""Copies of a folder are written at about the same time, in any order."""

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SavedEntry:
    key: str
    """The name of its file, or the whole path of a config."""
    kind: Kind
    made: datetime
    name: str
    """What people called it. Empty if nothing."""
    fans: tuple[tuple[str, str], ...]
    """Identifier and name."""
    limits: Mapping[str, float]
    """By temperature. Empty for a sound test."""
    finished: bool
    checked: bool
    """The speeds were confirmed together."""
    sound: str = ""
    """The keys of what it belongs to. Empty if nobody knows."""
    cooling: str = ""
    changed: bool = False
    """Somebody has changed a config since the app saved it."""


class Library(Protocol):
    """From any thread. Raises OSError or ValueError."""

    def entries(self) -> Sequence[SavedEntry]:
        """The newest first, without what cannot be read."""
        ...

    def open_sound(self, key: str) -> SavedResult: ...

    def open_cooling(self, key: str) -> SavedCooling: ...

    def rename(self, key: str, name: str) -> None:
        """name: empty for none."""
        ...

    def opened(self) -> tuple[str, str]:
        """The keys of the sound test and the cooling test that people opened last. Only
        one of them if the other does not exist or is not known, and both empty for the
        newest ones."""
        ...

    def remember_opened(self, sound: str, cooling: str) -> None: ...

    def same_fans(self) -> Mapping[FanKey, SameFan]:
        """Those of which people said that they are still the same. Empty if that cannot
        be read."""
        ...

    def remember_same_fans(self, fans: Collection[FanKey], result: datetime) -> None:
        """People say so now. result: when the one was made at which they were asked."""
        ...

    def forget_same_fans(self, fans: Collection[FanKey]) -> None:
        """One was changed after all."""
        ...


class Configs(Protocol):
    """As OwnConfigs."""

    def saved(self) -> Sequence[Path]: ...

    def made_from(self, saved: Path) -> tuple[str, str]: ...

    def is_changed(self, saved: Path) -> bool | None: ...


@dataclass(frozen=True)
class _Record:
    """What no result says itself, in a small file of its own."""

    names: Mapping[str, str]
    sound: str = ""
    cooling: str = ""
    same: Mapping[FanKey, SameFan] = field(default_factory=dict)


@dataclass(frozen=True)
class _Seen:
    """A file as it was when it was last read. That takes a while for many of them."""

    changed_ns: int
    size: int
    entry: SavedEntry | None
    """None if it could not be read."""


class DataFolder:
    """Satisfies Library, with the files in the app's own folder."""

    def __init__(self, folder: Path, configs: Callable[[], Configs]) -> None:
        """configs: reads what is known now of the configs that the app has saved."""
        self._folder = folder
        self._configs = configs
        self._record = folder / _RECORD
        self._seen: dict[Path, _Seen] = {}
        self._changed: dict[Path, tuple[int, int, bool]] = {}
        """Of each config: its time and size when it was compared."""
        self._lock = threading.Lock()

    def entries(self) -> Sequence[SavedEntry]:
        with self._lock:
            tests = self._tests()
            sounds = [one for one in tests if one.kind == "sound"]
            tests = [
                replace(one, sound=_sound_of(one, sounds))
                if one.kind == "cooling"
                else one
                for one in tests
            ]
            found = [*tests, *self._made({one.key: one for one in tests})]
            names = self._names()
        found = [replace(one, name=names.get(one.key, "")) for one in found]
        return sorted(found, key=lambda one: one.made, reverse=True)

    def open_sound(self, key: str) -> SavedResult:
        path = self._path(key, SOUND_TESTS)
        return SavedResult(with_spectra(read_saved(path, load_profile), path), path)

    def open_cooling(self, key: str) -> SavedCooling:
        path = self._path(key, COOLING_TESTS)
        return read_cooling(path)

    def rename(self, key: str, name: str) -> None:
        with self._lock:
            # Its config may not be there any more, which is no result's problem.
            if PureWindowsPath(key).name == key or key not in map(
                str, self._configs().saved()
            ):
                self._path(key, (*SOUND_TESTS, *COOLING_TESTS)).stat()
            record = self._read()
            names = {**record.names, key: " ".join(name.split())}
            self._write(replace(record, names={k: n for k, n in names.items() if n}))

    def opened(self) -> tuple[str, str]:
        with self._lock:
            try:
                record = self._read()
                for key, kind in (
                    (record.sound, SOUND_TESTS),
                    (record.cooling, COOLING_TESTS),
                ):
                    if key:
                        self._path(key, kind).stat()
            except (OSError, ValueError) as error:
                _logger.info("nothing that was opened before: %s", error)
                return "", ""
        return record.sound, record.cooling

    def remember_opened(self, sound: str, cooling: str) -> None:
        if sound:
            self._path(sound, SOUND_TESTS)
        if cooling:
            self._path(cooling, COOLING_TESTS)
        with self._lock:
            self._write(replace(self._read(), sound=sound, cooling=cooling))

    def same_fans(self) -> Mapping[FanKey, SameFan]:
        with self._lock:
            try:
                return self._read().same
            except OSError as error:
                _logger.warning("what people said of their fans: %s", error)
                return {}

    def remember_same_fans(self, fans: Collection[FanKey], result: datetime) -> None:
        with self._lock:
            record = self._read()
            said = SameFan(result, datetime.now())
            self._write(
                replace(record, same={**record.same, **dict.fromkeys(fans, said)})
            )

    def forget_same_fans(self, fans: Collection[FanKey]) -> None:
        with self._lock:
            record = self._read()
            same = {fan: one for fan, one in record.same.items() if fan not in fans}
            if same != record.same:
                self._write(replace(record, same=same))

    def _path(self, key: str, kind: Sequence[str]) -> Path:
        """Only of a result in the folder, as an assistant can ask for any name."""
        # Windows also takes a slash, and a drive, for a part of a path.
        is_name = PureWindowsPath(key).name == key
        if not is_name or not any(fnmatch(key, pattern) for pattern in kind):
            raise ValueError(f'There is no saved result "{key}".')
        return self._folder / key

    def _tests(self) -> list[SavedEntry]:
        """Each without its name, and a cooling test with only the sound test that its
        own file names."""
        before = self._seen.copy()
        self._seen.clear()
        found: list[SavedEntry] = []
        for patterns, read in ((SOUND_TESTS, _sound), (COOLING_TESTS, _cooling)):
            for path in (p for one in patterns for p in self._folder.glob(one)):
                entry = self._look(path, before.get(path), read)
                if entry is not None:
                    found.append(entry)
        return found

    def _look(
        self,
        path: Path,
        before: _Seen | None,
        read: Callable[[Path, datetime], SavedEntry],
    ) -> SavedEntry | None:
        try:
            now = path.stat()
        except OSError as error:
            _logger.warning("skipped a result: %s", error)
            return None
        if before is None or (before.changed_ns, before.size) != (
            now.st_mtime_ns,
            now.st_size,
        ):
            entry: SavedEntry | None = None
            try:
                entry = read(path, datetime.fromtimestamp(now.st_mtime))
            except OSError as error:
                # Another program may only hold it for a moment.
                _logger.warning("skipped a result: %s", error)
                return None
            except ValueError as error:
                _logger.warning("skipped a result: %s", error)
            before = _Seen(now.st_mtime_ns, now.st_size, entry)
        self._seen[path] = before
        return before.entry

    def _made(self, tests: Mapping[str, SavedEntry]) -> list[SavedEntry]:
        try:
            configs = self._configs()
            paths = configs.saved()
        except (OSError, ValueError) as error:
            _logger.warning("the configs are not listed: %s", error)
            return []
        found: list[SavedEntry] = []
        for path in paths:
            try:
                made = datetime.fromtimestamp(path.stat().st_mtime)
            except (OSError, ValueError) as error:
                _logger.warning("skipped a config: %s", error)
            else:
                one = _curves(path, made, configs.made_from(path), tests)
                changed = self._is_changed(path, configs)
                confirmed = one.checked and changed is False
                found.append(replace(one, checked=confirmed, changed=bool(changed)))
        return found

    def _is_changed(self, path: Path, configs: Configs) -> bool | None:
        """Reads the config only if its file is not as it was before."""
        try:
            now = path.stat()
        except OSError:
            return None
        *known, changed = self._changed.get(path, (0, 0, False))
        if known == [now.st_mtime_ns, now.st_size]:
            return changed
        found = configs.is_changed(path)
        if found is not None:
            self._changed[path] = now.st_mtime_ns, now.st_size, found
        return found

    def _names(self) -> Mapping[str, str]:
        """Forgets those of deleted files, or a new one could get the name of an old
        one: files are called after the day."""
        try:
            record = self._read()
        except OSError as error:
            _logger.warning("the names are not known: %s", error)
            return {}
        names = {k: n for k, n in record.names.items() if not self._is_gone(k)}
        if names != record.names:
            try:
                self._write(replace(record, names=names))
            except OSError as error:  # such as a full drive
                _logger.warning("the names were not written: %s", error)
        return names

    def _is_gone(self, key: str) -> bool:
        """Not if its whole folder cannot be reached."""
        path = self._folder / key
        return path.parent.exists() and not path.exists()

    def _read(self) -> _Record:
        """Raises OSError if it is there, but cannot be read now. It must not be written
        then."""
        try:
            data = JsonObject(json.loads(self._record.read_bytes()))
            data = data.filled({"same_fans": []})
            names, opened = data.named_texts("names"), data.named_texts("opened")
        except FileNotFoundError:
            return _Record({})
        except (TypeError, ValueError, RecursionError) as error:
            _logger.warning("the names of the results are lost: %s", error)
            return _Record({})
        sound, cooling = opened.get("sound", ""), opened.get("cooling", "")
        return _Record(names, sound, cooling, _read_same(data))

    def _write(self, record: _Record) -> None:
        data = {
            "names": dict(record.names),
            "opened": {"sound": record.sound, "cooling": record.cooling},
            "same_fans": [
                {
                    "identifier": identifier,
                    "name": name,
                    "result": one.result.isoformat(),
                    "said": one.said.isoformat(),
                }
                for (identifier, name), one in record.same.items()
            ],
        }
        text = json.dumps(data, ensure_ascii=False, indent=2)
        write_whole(self._record, lambda file: file.write(f"{text}\n".encode()))


def _read_same(data: JsonObject) -> Mapping[FanKey, SameFan]:
    """Empty if there is anything strange. Then people are asked again."""
    try:
        return dict(
            data.many(
                "same_fans",
                lambda fan: (
                    (fan.text("identifier"), fan.text("name")),
                    SameFan(
                        *(
                            datetime.fromisoformat(fan.text(key)).replace(tzinfo=None)
                            for key in ("result", "said")
                        )
                    ),
                ),
            )
        )
    except (TypeError, ValueError) as error:
        _logger.warning("what people said of their fans is lost: %s", error)
        return {}


def read_saved[T](path: Path, load: Callable[[Path], T]) -> T:
    """Whatever is in the file, it only raises OSError or ValueError."""
    try:
        return load(path)
    except OSError, ValueError:
        raise
    except Exception as error:
        raise ValueError(f"cannot read {path.name}: {error!r}") from error


def read_cooling(path: Path) -> SavedCooling:
    """Raises only OSError or ValueError."""
    result = read_saved(path, load_cooling)
    saved = _time(result.measured) or read_saved(path, _file_time)
    return SavedCooling(result, path, saved.date(), saved)


def _file_time(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime)


def with_spectra(profile: Profile, path: Path) -> SoundTestResult:
    """A result is worth more than its charts."""
    spectra: dict[str, Spectrum] = {}
    try:
        spectra = read_saved(path, load_spectra)
    except (OSError, ValueError) as error:
        _logger.warning("a result has lost its spectra: %s", error)
    return SoundTestResult(profile, spectra)


def measured_at(profile: Profile) -> datetime | None:
    return _time(profile.measured or "")


def _time(text: str) -> datetime | None:
    try:
        measured = datetime.fromisoformat(text)
    except ValueError:
        return None
    # One with a time zone could not be compared with the others.
    return measured.astimezone().replace(tzinfo=None) if measured.tzinfo else measured


def _sound(path: Path, saved: datetime) -> SavedEntry:
    profile = read_saved(path, load_profile)
    return SavedEntry(
        path.name,
        "sound",
        measured_at(profile) or saved,
        "",
        tuple((fan.identifier or "", fan.name) for fan in profile.fans),
        {},
        finished=profile.ended is None and not profile.remaining,
        checked=False,
    )


def _cooling(path: Path, saved: datetime) -> SavedEntry:
    result = read_saved(path, load_cooling)
    return SavedEntry(
        path.name,
        "cooling",
        _time(result.measured) or saved,
        "",
        tuple((fan, result.fans.get(fan, fan)) for fan in result.plan.fans),
        dict(result.limits),
        finished=is_whole(result),
        checked=bool(result.checked),
        sound=result.sound_file,
    )


def _curves(
    path: Path,
    made: datetime,
    made_from: tuple[str, str],
    tests: Mapping[str, SavedEntry],
) -> SavedEntry:
    """tests: by their keys."""
    sound, cooling = (key if key in tests else "" for key in made_from)
    measured = tests.get(cooling)
    return SavedEntry(
        str(path),
        "curves",
        made,
        "",
        () if measured is None else measured.fans,
        {} if measured is None else measured.limits,
        finished=True,
        checked=measured is not None and measured.checked,
        sound=sound,
        cooling=cooling,
    )


def _sound_of(cooling: SavedEntry, sounds: Sequence[SavedEntry]) -> str:
    """The key of the sound test that it was made with. An older file does not say it:
    the newest one from before that has all its fans."""
    if cooling.sound:
        return cooling.sound if cooling.sound in {one.key for one in sounds} else ""
    fans = {fan for fan, _ in cooling.fans}
    before = [
        one
        for one in sounds
        if fans and fans <= {fan for fan, _ in one.fans} and one.made <= _begun(cooling)
    ]
    return max(before, key=lambda one: one.made).key if before else ""


def _begun(cooling: SavedEntry) -> datetime:
    """Not later than this. An earlier version saved a check into the same file, maybe
    days later, but the name still has the day of the test."""
    day = _day_in(cooling.key, cooling.made)
    if day is None:
        return cooling.made
    return min(cooling.made, day + timedelta(days=1))


def _day_in(name: str, latest: datetime) -> datetime | None:
    """The last one before `latest` with the day in the name of a file."""
    found = _DAY.match(name)
    if found is None or found[2] not in MONTHS:
        return None
    month = MONTHS.index(found[2]) + 1
    for year in (latest.year, latest.year - 1):
        try:
            day = datetime(year, month, int(found[1]))
        except ValueError:
            continue
        if day <= latest:
            return day
    return None


def sound_is_newer(cooling: SavedCooling, sound: SavedResult) -> bool | None:
    """Whether the sound test was made after the cooling test. None if nobody can tell.
    The times of the files count last, as people copy their folder."""
    if cooling.result.sound_file == sound.path.name:
        return False
    heard, cooled = measured_at(sound.result.profile), _time(cooling.result.measured)
    if heard is not None and cooled is not None:
        return heard > cooled
    try:
        files = _file_time(sound.path), _file_time(cooling.path)
    except OSError, OverflowError, ValueError:
        return None
    days = (
        _day_of(heard, sound.path, files[0]),
        _day_of(cooled, cooling.path, files[1]),
    )
    if days[0] is None or days[1] is None:
        return None
    if days[0] != days[1]:
        return days[0] > days[1]
    written_then = all(file.date() == days[0] for file in files)
    if not written_then or abs((files[0] - files[1]).total_seconds()) < _SURE_S:
        return None
    return files[0] > files[1]


def _day_of(inside: datetime | None, path: Path, file: datetime) -> date | None:
    """inside: what the result says itself."""
    found = inside or _day_in(path.name, file)
    return None if found is None else found.date()
