"""The file of the recorded sensors.

It works much as Home Assistant's recorder does, whose names it uses where they fit.
Every reading is kept for some days. After that, statistics has the average, the lowest
and the highest value of each five minutes. statistics_meta names the sensors, and
recorder_runs the times in which the app recorded.

One row holds all sensors for a minute, and later for an hour. With a row for each new
value, as in Home Assistant, the file would be more than 50 times as large.
"""

import hashlib
import json
import logging
import re
import secrets
import sqlite3
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from .samples import (
    PER_S,
    Averages,
    Block,
    Channel,
    Packed,
    Run,
    averages,
    joined,
    pack,
    unpack,
)

KEEP_DAYS = 10
"""As in Home Assistant."""
LIMIT_BYTES = 2_000_000_000
"""Only a PC with many times the usual number of sensors gets there."""
_ENOUGH = 0.9
"""Of the limit, when something had to go."""
_AT_ONCE = 24
"""Hours that one round of tidying works on, so that it never takes long."""
_WAIT_S = 5.0
_APP = 0x41434356
"""Marks the file as ours."""

_logger = logging.getLogger(__name__)


class SensorFileError(Exception):
    """The file cannot be used now. The text is for the user."""


class DamagedError(SensorFileError):
    """It will not get better by itself."""


class NewerError(SensorFileError):
    """A newer version of the app made it, so this one leaves it alone."""


def _first_layout(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE facts (name TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID")
    db.execute("INSERT INTO facts VALUES ('salt', ?)", (secrets.token_hex(16),))
    db.execute(
        "CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, "
        "statistic_id TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, "
        "unit_of_measurement TEXT, name TEXT NOT NULL, UNIQUE (statistic_id, kind))"
    )
    db.execute(
        "CREATE TABLE sensor_sets (id INTEGER PRIMARY KEY, "
        "metadata_ids TEXT NOT NULL UNIQUE)"
    )
    db.execute(
        "CREATE TABLE recorder_runs (run_id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "start_ts REAL NOT NULL)"
    )
    # hour: since 1970, by the PC's clock. No row reaches from one into the next.
    # start and end: tenths of a second since the run began.
    both = (
        "(id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, "
        "sensor_set_id INTEGER NOT NULL, hour INTEGER NOT NULL, "
        "count INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, "
    )
    db.execute(f"CREATE TABLE samples {both} data BLOB NOT NULL)")
    db.execute(
        f"CREATE TABLE statistics {both} mean BLOB NOT NULL, min BLOB NOT NULL, "
        "max BLOB NOT NULL)"
    )
    for table in ("samples", "statistics"):
        db.execute(
            f"CREATE INDEX {table}_by_hour ON {table} (hour, run_id, sensor_set_id)"
        )


LAYOUTS: tuple[Callable[[sqlite3.Connection], None], ...] = (_first_layout,)
"""What brings a file from each layout to the next. A new one is added at the end, and
the others never change."""

UNITS = {
    "Temperature": "°C",
    "Power": "W",
    "Control": "%",
    "UsagePercent": "%",
    "Rpm": "RPM",
    "Frequency": "MHz",
    "Voltage": "V",
}

type _Hour = tuple[int, int]
"""The hour and the run."""


@dataclass(frozen=True)
class _Row:
    id: int
    packed: Packed


class Store:
    """An open file. For one thread."""

    def __init__(self, path: Path, *, is_new: bool = True) -> None:
        """is_new: whether to make the file if there is none."""
        self._runs: dict[Run, int] = {}
        self._sets: dict[tuple[Channel, ...], int] = {}
        self._newest: tuple[int, int, int] | None = None
        """What was saved last: its hour, its run, and when it ended in that run."""
        self._is_shrinking = False
        if not is_new and not path.exists():
            raise SensorFileError("Nothing has been recorded yet.")
        with _told():
            self._db = sqlite3.connect(path, timeout=_WAIT_S, autocommit=True)
        try:
            with _told():
                self._prepare()
                self._salt = str(self._one("SELECT value FROM facts"))
        except BaseException:
            self._db.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        with _told():
            self._db.close()

    @property
    def size_bytes(self) -> int:
        """What it takes on the disk."""
        with _told():
            return self._pragma("page_count") * self._pragma("page_size")

    @property
    def first_s(self) -> float | None:
        """When the oldest that is left was recorded, by the PC's clock."""
        with _told():
            hours = [
                hour
                for table in ("samples", "statistics")
                if isinstance(hour := self._one(f"SELECT min(hour) FROM {table}"), int)
            ]
        return min(hours) * 3600.0 if hours else None

    def key(self, identifier: str) -> str:
        """What a sensor is called in this file."""
        return _key(identifier, self._salt)

    def save(self, blocks: Iterable[Packed]) -> None:
        """All or none of them."""
        newest = self._newest
        with _told(), self._change():
            for packed in blocks:
                hour = hour_of(packed.run, packed.start), self._run_id(packed.run)
                self._insert(hour, packed)
                newest = *hour, packed.end
        self._newest = newest

    def tidy(
        self, keep_days: float = KEEP_DAYS, limit_bytes: int = LIMIT_BYTES
    ) -> bool:
        """Join the rows of each hour, turn what is old into statistics, and make room
        if the file is above its limit. False if there is more to do, so that the caller
        can do something else first."""
        if self._newest is None:
            return True
        with _told():
            left = self._join_hours(_AT_ONCE)
            left = self._purge(self._certain_hour() - round(keep_days * 24), left)
            self._is_shrinking |= self._used() > limit_bytes
            if self._is_shrinking:
                self._is_shrinking = not self._shrink(round(limit_bytes * _ENOUGH))
            if self._pragma("freelist_count") * 10 > self._pragma("page_count"):
                self._db.execute("PRAGMA incremental_vacuum").fetchall()
            return left > 0 and not self._is_shrinking

    def clear(self) -> None:
        """Delete everything. The file stays, as somebody else may have it open."""
        with _told():
            with self._change():
                for table in (
                    *("samples", "statistics"),
                    *("recorder_runs", "sensor_sets", "statistics_meta"),
                ):
                    self._db.execute(f"DELETE FROM {table}")
                self._salt = secrets.token_hex(16)
                self._db.execute("UPDATE facts SET value = ?", (self._salt,))
            self._forget()
            self._newest = None
            self._db.execute("VACUUM")

    def channels(self, start_s: float, table: str = "samples") -> list[Channel]:
        """All sensors that were recorded since then."""
        found: dict[Channel, None] = {}
        with _told():
            sets = self._all_sets()
            for (number,) in self._db.execute(
                f"SELECT sensor_set_id FROM {table} WHERE hour >= ? "
                "GROUP BY sensor_set_id ORDER BY min(id)",
                (int(start_s // 3600),),
            ).fetchall():
                found |= dict.fromkeys(sets[number])
        return list(found)

    def readings(self, start_s: float = 0.0) -> Iterator[Block]:
        """Every reading of the hour of start_s and after, at most an hour at a time.

        The file is free between two of them."""
        for hour in self._hours(start_s, "samples"):
            with _told():
                rows = self._rows(hour)
            if (block := _joined(rows)) is not None:
                yield block

    def statistics(self) -> Iterator[Averages]:
        """Of all that was recorded, at most an hour at a time."""
        for hour in self._hours(0.0, "samples", "statistics"):
            # At one moment, as readings may turn into averages at any time.
            with _told(), self._moment():
                kept = self._kept_averages(hour)
                rows = self._rows(hour)
            yield from kept
            if (block := _joined(rows)) is not None:
                yield averages(block)

    def _prepare(self) -> None:
        version = self._pragma("user_version")
        if version > len(LAYOUTS):
            raise NewerError(
                "The sensor file was made by a newer version of AcoustiCurve."
            )
        is_empty = not self._one("SELECT count(*) FROM sqlite_schema")
        if not is_empty and self._pragma("application_id") != _APP:
            raise DamagedError(_DAMAGED)
        if is_empty:
            # Only before the first table. It lets the file get smaller again.
            self._db.execute("PRAGMA auto_vacuum = INCREMENTAL")
        # Works on any disk, also on a network drive.
        self._db.execute("PRAGMA journal_mode = TRUNCATE").fetchall()
        self._db.execute("PRAGMA synchronous = FULL")
        if version < len(LAYOUTS):
            with self._change():
                # Another copy of the app may have been faster.
                for step in LAYOUTS[self._pragma("user_version") :]:
                    step(self._db)
                self._db.execute(f"PRAGMA application_id = {_APP}")
                self._db.execute(f"PRAGMA user_version = {len(LAYOUTS)}")

    @contextmanager
    def _change(self) -> Generator[None]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.execute("COMMIT")
        except BaseException:
            self._forget()
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    @contextmanager
    def _moment(self) -> Generator[None]:
        """Everything read in it fits together."""
        self._db.execute("BEGIN")
        try:
            yield
        finally:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")

    def _forget(self) -> None:
        """The ids, as what they stand for may not be in the file."""
        self._runs.clear()
        self._sets.clear()

    def _one(self, query: str, values: Sequence[object] = ()) -> object:
        row: tuple[object, ...] | None = self._db.execute(query, values).fetchone()
        return None if row is None else row[0]

    def _pragma(self, name: str) -> int:
        value = self._one(f"PRAGMA {name}")
        return value if isinstance(value, int) else 0

    def _used(self) -> int:
        pages = self._pragma("page_count") - self._pragma("freelist_count")
        return pages * self._pragma("page_size")

    def _run_id(self, run: Run) -> int:
        if run not in self._runs:
            added = self._db.execute(
                "INSERT INTO recorder_runs (start_ts) VALUES (?)", (run.start_s,)
            ).lastrowid
            assert added is not None
            self._runs[run] = added
        return self._runs[run]

    def _set_id(self, channels: tuple[Channel, ...]) -> int:
        if channels not in self._sets:
            ids = json.dumps([self._metadata_id(channel) for channel in channels])
            self._db.execute(
                "INSERT OR IGNORE INTO sensor_sets (metadata_ids) VALUES (?)", (ids,)
            )
            found = self._one(
                "SELECT id FROM sensor_sets WHERE metadata_ids = ?", (ids,)
            )
            assert isinstance(found, int)
            # Only the latest, as another one may have other names for the same sensors.
            self._sets = {channels: found}
        return self._sets[channels]

    def _metadata_id(self, channel: Channel) -> int:
        """A sensor that people have renamed gets its new name."""
        key = self.key(channel.identifier)
        self._db.execute(
            "INSERT INTO statistics_meta (statistic_id, source, kind, "
            "unit_of_measurement, name) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO UPDATE "
            "SET name = excluded.name, source = excluded.source",
            (
                *(key, _harmless(channel.origin), channel.kind),
                *(UNITS.get(channel.kind), _harmless(channel.name)),
            ),
        )
        number = self._one(
            "SELECT id FROM statistics_meta WHERE statistic_id = ? AND kind = ?",
            (key, channel.kind),
        )
        assert isinstance(number, int)
        return number

    def _insert(self, hour: _Hour, packed: Packed) -> None:
        self._db.execute(
            "INSERT INTO samples (hour, run_id, sensor_set_id, count, start, end, data)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                *(*hour, self._set_id(packed.channels), packed.count),
                *(packed.start, packed.end, packed.data),
            ),
        )

    def _all_sets(self) -> dict[int, tuple[Channel, ...]]:
        known = {
            number: Channel(identifier, kind, name, origin)
            for number, identifier, kind, name, origin in self._db.execute(
                "SELECT id, statistic_id, kind, name, source FROM statistics_meta"
            )
        }
        return {
            number: tuple(known[i] for i in json.loads(ids))
            for number, ids in self._db.execute(
                "SELECT id, metadata_ids FROM sensor_sets"
            )
        }

    def _run(self, number: int) -> Run:
        start_s = self._one(
            "SELECT start_ts FROM recorder_runs WHERE run_id = ?", (number,)
        )
        assert isinstance(start_s, int | float)
        return Run(float(start_s))

    def _hours(self, start_s: float, *tables: str) -> list[_Hour]:
        with _told():
            return self._db.execute(
                f"SELECT DISTINCT hour, run_id FROM ({_hours_of(*tables)}) "
                "WHERE hour >= ? ORDER BY run_id, hour",
                (int(start_s // 3600),),
            ).fetchall()

    def _certain_hour(self) -> int:
        """The hour that it is at least. A clock that is ahead for a while must not end
        the days early that readings are kept. So it only counts up to how long this run
        has lasted since the one before, until the next run says the same."""
        assert self._newest is not None
        hour, run, end = self._newest
        earlier = self._one(
            f"SELECT hour FROM ({_hours_of('samples', 'statistics')}) "
            "WHERE run_id < ? ORDER BY run_id DESC, hour DESC LIMIT 1",
            (run,),
        )
        if not isinstance(earlier, int):
            return hour
        return min(hour, earlier + 1 + end // (3600 * PER_S))

    def _rows(self, hour: _Hour) -> list[_Row]:
        run, sets = self._run(hour[1]), self._all_sets()
        return [
            _Row(number, Packed(run, sets[sensors], count, start, end, data))
            for number, sensors, count, start, end, data in self._db.execute(
                "SELECT id, sensor_set_id, count, start, end, data FROM samples "
                f"WHERE {_IS_HOUR} ORDER BY start, id",
                hour,
            )
        ]

    def _kept_averages(self, hour: _Hour) -> list[Averages]:
        run, sets = self._run(hour[1]), self._all_sets()
        kept: list[Averages] = []
        for number, sensors, count, start, end, *data in self._db.execute(
            "SELECT id, sensor_set_id, count, start, end, mean, min, max "
            f"FROM statistics WHERE {_IS_HOUR} ORDER BY start, id",
            hour,
        ):
            try:
                mean, low, high = (
                    unpack(Packed(run, sets[sensors], count, start, end, part))
                    for part in data
                )
            except ValueError:
                _logger.warning("Averages %d in the sensor file are damaged", number)
            else:
                kept.append(Averages(mean, low, high))
        return kept

    def _join_hours(self, most: int) -> int:
        """All but the one that is being recorded. How many more could be done."""
        assert self._newest is not None
        hours = self._db.execute(
            "SELECT hour, run_id FROM samples WHERE hour <> ? "
            "GROUP BY hour, run_id HAVING count(*) > 1 LIMIT ?",
            (self._newest[0], most),
        ).fetchall()
        for hour in hours:
            block = _joined(self._rows(hour))
            with self._change():
                self._remove(hour)
                if block is not None:
                    self._insert(hour, pack(block))
        return most - len(hours)

    def _purge(self, before: int, most: int) -> int:
        hours = self._db.execute(
            "SELECT DISTINCT hour, run_id FROM samples "
            "WHERE hour < ? ORDER BY hour LIMIT ?",
            (before, most),
        ).fetchall()
        for hour in hours:
            self._average(hour)
        return most - len(hours)

    def _average(self, hour: _Hour) -> None:
        """Only the five minutes stay."""
        block = _joined(self._rows(hour))
        with self._change():
            self._remove(hour)
            if block is not None:
                made = averages(block)
                mean, low, high = pack(made.mean), pack(made.low), pack(made.high)
                self._db.execute(
                    "INSERT INTO statistics (hour, run_id, sensor_set_id, count, "
                    "start, end, mean, min, max) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        *(*hour, self._set_id(block.channels), mean.count),
                        *(mean.start, mean.end, mean.data, low.data, high.data),
                    ),
                )

    def _remove(self, hour: _Hour) -> None:
        self._db.execute(f"DELETE FROM samples WHERE {_IS_HOUR}", hour)

    def _shrink(self, goal: int) -> bool:
        """The oldest readings become averages early, then the oldest averages go. True
        once it is small enough, or empty."""
        for _ in range(_AT_ONCE):
            if self._used() <= goal:
                return True
            if self._purge(1 << 40, 1) == 0:
                continue
            with self._change():
                gone = self._db.execute(
                    "DELETE FROM statistics WHERE id IN "
                    "(SELECT id FROM statistics ORDER BY hour LIMIT 24)"
                ).rowcount
            if not gone:
                return True
        return False


def hour_of(run: Run, time: int) -> int:
    """time: as in Block."""
    return int((run.start_s + time / PER_S) // 3600)


def _hours_of(*tables: str) -> str:
    return " UNION ALL ".join(f"SELECT hour, run_id FROM {t}" for t in tables)


_IS_HOUR = "hour = ? AND run_id = ?"
_DAMAGED = "The file with the recorded sensors is damaged."


def _joined(rows: Sequence[_Row]) -> Block | None:
    blocks: list[Block] = []
    for row in rows:
        try:
            blocks.append(unpack(row.packed))
        except ValueError:
            _logger.warning("Row %d in the sensor file is damaged", row.id)
    return joined(blocks) if blocks else None


_HARDWARE = re.compile(
    r"/(amdcpu|intelcpu|cpu|gpu(-[a-z]+)*|lpc|memory|ram|vram|nvme|ssd|hdd|ata|scsi)"
    r"(/([a-z-]{1,20}|[a-z]{1,4}\d{1,5}[a-z]{0,3}|\d{1,3})){1,5}"
    r"|NVApiWrapper/\d{1,2}-[A-Z]{1,3}\d{1,4}(-[A-Z0-9]{1,2})?(/[a-z]+)+(/\d{1,3})?"
    r"|(windows|Time|Mix|File|Offset)(/[a-z]+|/\d{1,3}){1,6}"
    r"|other/[0-9a-f]{16}"
)
"""Identifiers that say only which part it is. Those of USB devices and plugins can hold
a serial number."""
_SERIAL = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
    r"|(?:[0-9A-Fa-f]{2}[:-]){5,}[0-9A-Fa-f]{2}"
    r"|(?=(?:[A-Z0-9-]*\d){4})[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3,}"
    r"|(?=(?:[A-Z0-9]*\d){4})[A-Z0-9]{10,}"
    r"|(?=(?:[A-Za-z0-9]*\d){6})[A-Za-z0-9]{10,}"
    r")(?![A-Za-z0-9])"
)
"""Also such as 00:1A:7D:DA:71:13. Lower case has to have more digits, as people give
names such as "Noctua2000rpm"."""


def _key(identifier: str, salt: str) -> str:
    if _HARDWARE.fullmatch(identifier):
        return identifier
    digest = hashlib.sha256(f"{salt}{identifier}".encode()).hexdigest()
    return f"other/{digest[:16]}"


def _harmless(name: str) -> str:
    """Without what looks like a serial number."""
    cleaned, found = _SERIAL.subn("", name)
    if found:
        cleaned = cleaned.strip(" #:_-")
    return " ".join(cleaned.split())[:100]


@contextmanager
def _told() -> Generator[None]:
    """SQLite's errors as ours, with a text for the user."""
    try:
        yield
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise DamagedError(_DAMAGED) from error
        raise SensorFileError(
            _TEXTS.get(code, "The file with the recorded sensors cannot be used.")
        ) from error


_LOCKED = "Another program is using the file with the recorded sensors."
_TEXTS = {
    sqlite3.SQLITE_FULL: "The disk is full.",
    sqlite3.SQLITE_BUSY: _LOCKED,
    sqlite3.SQLITE_LOCKED: _LOCKED,
    sqlite3.SQLITE_READONLY: "The file with the recorded sensors is write-protected.",
    sqlite3.SQLITE_IOERR: "The disk could not be read or written.",
}
