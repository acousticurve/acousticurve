"""Writes the readings of all sensors to a file, in a thread of its own.

It asks FanControl for nothing: it gets what the app reads anyway. Whatever happens to
the file or the disk, whoever hands over the readings never waits and never gets an
error.
"""

import logging
import math
import os
import queue
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from ..fancontrol.rpc import Sensor
from ..fancontrol.turn import release, take
from .samples import PER_S, Block, Channel, Packed, Run, pack
from .store import DamagedError, SensorFileError, Store, hour_of

SAVE_S = 60.0
"""A crash loses no more than the readings of so long."""
_SOONEST_S = 0.7
"""FanControl reads the sensors once a second. During a test the app looks more often,
which would only repeat them."""
_LONGEST_GAP_S = 10.0
"""The PC slept, or FanControl was not there."""
_CLOCK_MOVED_S = 2.0
_MOST_CHANNELS = 2000
_LEAST_FREE_BYTES = 500_000_000
_MOST_WAITING = 1000
"""Minutes that are kept in memory while the file cannot be used, a few MB."""
_MOST_QUEUED = 600
_AGAIN_S = 60.0
_SILENT_S = 15.0

type ReadCores = Callable[[], Sequence[Sensor]]

_logger = logging.getLogger(__name__)


class Collector:
    """Makes blocks of single readings."""

    def __init__(self) -> None:
        self._run: Run | None = None
        self._began_s = 0.0
        self._last_s = 0.0
        self._channels: list[Channel] = []
        self._column: dict[str, int] = {}
        self._times: list[int] = []
        self._rows: list[list[float]] = []

    @property
    def count(self) -> int:
        """Of the sensors."""
        return len(self._channels)

    def add(
        self, steady_s: float, clock_s: float, sensors: Sequence[Sensor]
    ) -> list[Packed]:
        """What can be saved now.

        steady_s: by a clock that nobody can change and that goes on during sleep.
        clock_s: by the PC's, in seconds since 1970."""
        done: list[Packed] = []
        since = steady_s - self._last_s
        run = self._run
        if (
            run is None
            or not 0 < since <= _LONGEST_GAP_S
            or abs(clock_s - run.start_s - (steady_s - self._began_s)) > _CLOCK_MOVED_S
        ):
            done += self.flush()
            run = self._run = Run(clock_s)
            self._began_s = steady_s
            self._channels.clear()
            self._column.clear()
        time_now = round((steady_s - self._began_s) * PER_S)
        if self._times and (
            time_now - self._times[0] >= SAVE_S * PER_S
            or hour_of(run, time_now) != hour_of(run, self._times[0])
        ):
            done += self.flush()
        renamed = {
            self._column[s.identifier]: s
            for s in sensors
            if s.value is not None and s.identifier in self._column
        }
        for column, sensor in renamed.items():
            known = self._channels[column]
            if (known.name, known.origin) != (sensor.name, sensor.origin):
                done += self.flush()
                self._channels[column] = replace(
                    known, name=sensor.name, origin=sensor.origin
                )
        new = {
            s.identifier: s
            for s in sensors
            if s.value is not None and s.identifier and s.identifier not in self._column
        }
        if new and len(self._channels) + len(new) <= _MOST_CHANNELS:
            done += self.flush()
            # Sensors that go away keep their place, as many come back.
            for sensor in new.values():
                self._column[sensor.identifier] = len(self._channels)
                self._channels.append(
                    Channel(sensor.identifier, sensor.kind, sensor.name, sensor.origin)
                )
        self._last_s = steady_s
        if not self._channels:
            return done
        row = [math.nan] * len(self._channels)
        for sensor in sensors:
            column = self._column.get(sensor.identifier)
            if column is not None and sensor.value is not None:
                row[column] = sensor.value
        self._times.append(time_now)
        self._rows.append(row)
        return done

    def flush(self) -> list[Packed]:
        """All that is left."""
        if not self._times or self._run is None:
            return []
        block = Block(
            self._run,
            tuple(self._channels),
            np.array(self._times, np.int64),
            np.array(self._rows, np.float64),
        )
        self._times.clear()
        self._rows.clear()
        return [pack(block)]


@dataclass(frozen=True)
class Status:
    on: bool = False
    sensors: int = 0
    trouble: str = ""
    """Why nothing is saved, for the user. Empty while all is well."""
    waits: bool = False
    """It is on, but no readings arrive."""
    size_bytes: int = 0
    """Of the file. 0 without one."""
    first_s: float | None = None
    """When the oldest that is left was recorded, by the PC's clock."""


@dataclass(frozen=True)
class _Reading:
    steady_s: float
    clock_s: float
    sensors: Sequence[Sensor]


class _Order:
    """Something to do in between."""

    def __init__(self, work: Callable[[], None]) -> None:
        self.work = work
        self.done = threading.Event()


class Recorder:
    """Any thread may use it. Nothing runs and there is no file before it is needed."""

    def __init__(
        self,
        path: Path,
        connect_cores: Callable[[], ReadCores] | None = None,
        steady: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
        free_bytes: Callable[[Path], int] = lambda folder: (
            shutil.disk_usage(folder).free
        ),
    ) -> None:
        """connect_cores: for what FanControl does not have. Only its own thread waits
        for it."""
        self.path = path
        self._connect_cores = connect_cores
        self._cores: ReadCores | None = None
        self._steady = steady
        self._clock = clock
        self._free_bytes = free_bytes
        self._on = False
        self._names: Mapping[str, str] = {}
        self._heard_s = -math.inf
        self._switched_s = -math.inf
        self._queue: queue.Queue[_Reading | _Order | None] = queue.Queue(_MOST_QUEUED)
        self._thread: threading.Thread | None = None
        self._status = Status()
        # These belong to the thread.
        self._collector = Collector()
        self._waiting: deque[Packed] = deque(maxlen=_MOST_WAITING)
        self._store: Store | None = None
        self._lock: int | None = None
        self._again_s = -math.inf

    @property
    def on(self) -> bool:
        return self._on

    @property
    def status(self) -> Status:
        silent = self._steady() - max(self._heard_s, self._switched_s) > _SILENT_S
        return replace(self._status, on=self._on, waits=self._on and silent)

    def switch(self, on: bool) -> None:
        if on == self._on:
            return
        self._switched_s = self._steady()
        self._on = on
        self._order(self._look if on else self._stop)

    def look(self) -> None:
        """Find out how much there is, for the status."""
        self._order(self._look)

    def hear(self, sensors: Sequence[Sensor]) -> None:
        """Everything that FanControl shows now."""
        now = self._steady()
        if not self._on or now - self._heard_s < _SOONEST_S:
            return
        self._heard_s = now
        try:
            self._queue.put_nowait(_Reading(now, self._clock(), sensors))
        except queue.Full:
            _logger.warning("The disk is too slow to record the sensors")

    def name(self, names: Mapping[str, str]) -> None:
        """What people call the sensors in FanControl, by identifier."""
        self._names = names

    def save(self, patience_s: float = 10.0) -> bool:
        """What was heard so far. False if it takes longer."""
        return self._order(self._save_all, patience_s)

    def delete(self, patience_s: float = 30.0) -> None:
        """Everything recorded so far. Raises SensorFileError if that did not work."""
        why = "The disk does not respond."

        def work() -> None:
            nonlocal why
            why = "The recording could not be deleted."
            why = self._delete()

        if not self._order(work, patience_s) or why:
            raise SensorFileError(why)

    def close(self, patience_s: float = 5.0) -> None:
        """Save what is left. Whatever the disk does, this returns after so long."""
        self._on = False
        if self._thread is not None and self._order(self._stop, patience_s):
            self._queue.put(None)
            self._thread = None

    def _order(self, work: Callable[[], None], patience_s: float = 0.0) -> bool:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._work, name="sensor recorder", daemon=True
            )
            self._thread.start()
        order = _Order(work)
        try:
            self._queue.put(order, timeout=max(patience_s, 0.01))
        except queue.Full:
            return False
        return order.done.wait(patience_s)

    # On its own thread

    def _work(self) -> None:
        while (item := self._queue.get()) is not None:
            try:
                if isinstance(item, _Order):
                    item.work()
                else:
                    self._add(item)
            except Exception:  # it must go on: the next reading may be fine
                _logger.exception("The sensors could not be recorded")
            if isinstance(item, _Order):
                item.done.set()

    def _add(self, reading: _Reading) -> None:
        names = self._names
        sensors = [
            replace(s, name=names.get(s.identifier) or s.name)
            if s.identifier in names
            else s
            for s in reading.sensors
        ]
        done = self._collector.add(
            reading.steady_s, reading.clock_s, [*sensors, *self._read_cores()]
        )
        if self._status.sensors != self._collector.count:
            self._status = replace(self._status, sensors=self._collector.count)
        if done:
            self._waiting += done
            if self._steady() >= self._again_s:
                self._with_store(self._write)

    def _read_cores(self) -> Sequence[Sensor]:
        if self._connect_cores is None:
            return ()
        try:
            if self._cores is None:
                self._cores = self._connect_cores()
            return self._cores()
        except Exception:  # what FanControl shows is recorded all the same
            _logger.exception("The CPU cores cannot be read")
            self._cores = tuple
            return ()

    def _look(self) -> None:
        if self._on:
            self._with_store(lambda store: self._check_space())
        elif self.path.exists():
            self._with_store(lambda store: None)
        else:
            self._status = Status()
        if not self._on:
            self._let_go()

    def _save_all(self) -> None:
        self._waiting += self._collector.flush()
        if self._waiting:
            self._with_store(self._write)

    def _stop(self) -> None:
        self._save_all()
        self._collector = Collector()
        self._cores = None
        self._let_go()

    def _delete(self) -> str:
        """Why it did not work, or nothing."""
        self._collector = Collector()
        self._waiting.clear()
        why = ""
        if self._on or self.path.exists():
            self._with_store(Store.clear)
            why = self._status.trouble
        for older in () if why else self._set_aside():
            try:
                older.unlink(missing_ok=True)
            except OSError:
                _logger.warning("%s cannot be deleted", older.name, exc_info=True)
                why = (
                    "An older, damaged file is still there, as it cannot be deleted "
                    f"now: {older.name}. Close programs that use it, then try again."
                )
        if not self._on:
            self._let_go()
        return why

    def _check_space(self) -> None:
        if self._free_bytes(self.path.parent) < _LEAST_FREE_BYTES:
            raise SensorFileError("The disk is nearly full.")

    def _write(self, store: Store) -> None:
        self._check_space()
        store.save(self._waiting)
        self._waiting.clear()
        store.tidy()

    def _with_store(self, action: Callable[[Store], None]) -> None:
        """Rows that could not be saved wait for the next try."""
        try:
            try:
                self._do(action)
            except DamagedError:
                _logger.warning("A new sensor file is made", exc_info=True)
                self._begin_anew()
                self._do(action)
        except (SensorFileError, OSError) as error:
            text = "The folder of AcoustiCurve cannot be written."
            if isinstance(error, SensorFileError):
                text = str(error)
            if text != self._status.trouble:
                _logger.warning("Sensors are not recorded: %s", text, exc_info=True)
            self._status = replace(self._status, trouble=text)
            self._again_s = self._steady() + _AGAIN_S
            self._let_go()

    def _do(self, action: Callable[[Store], None]) -> None:
        store = self._opened()
        action(store)
        self._status = replace(
            self._status,
            trouble="",
            size_bytes=store.size_bytes,
            first_s=store.first_s,
        )
        self._again_s = -math.inf

    def _opened(self) -> Store:
        if self._lock is None:
            lock = os.open(self.path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT)
            if not take(lock):
                os.close(lock)
                raise SensorFileError(
                    "Another copy of AcoustiCurve is recording into the same file."
                )
            self._lock = lock
        if self._store is None:
            self._store = Store(self.path)
        return self._store

    def _let_go(self) -> None:
        """Another copy of the app can go on then."""
        self._close_store()
        if self._lock is not None:
            release(self._lock)
            os.close(self._lock)
            self._lock = None

    def _close_store(self) -> None:
        if self._store is not None:
            store, self._store = self._store, None
            try:
                store.close()
            except SensorFileError:
                _logger.warning("The sensor file did not close", exc_info=True)

    def _set_aside(self) -> tuple[Path, Path]:
        """Where a damaged file goes, and its journal."""
        damaged = self.path.with_stem(f"{self.path.stem}-damaged")
        return damaged, damaged.with_name(f"{damaged.name}-journal")

    def _begin_anew(self) -> None:
        """Keep the damaged file beside a new one."""
        self._close_store()
        damaged, damaged_journal = self._set_aside()
        try:
            self.path.replace(damaged)
            # SQLite would put what is in there into the new file.
            journal = self.path.with_name(f"{self.path.name}-journal")
            if journal.exists():
                journal.replace(damaged_journal)
        except OSError as error:
            raise SensorFileError(
                "The file with the recorded sensors is damaged and in use."
            ) from error
