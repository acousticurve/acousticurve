import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import override

import numpy as np
import pytest

from acousticurve.fancontrol.rpc import Sensor
from acousticurve.sensors import recorder as recorder_module
from acousticurve.sensors import store as store_module
from acousticurve.sensors.recorder import Collector, Recorder
from acousticurve.sensors.samples import Packed, unpack
from acousticurve.sensors.store import SensorFileError, Store

NOON = 1_800_014_400.0
CPU, WATTS = "/amdcpu/0/temperature/2", "/amdcpu/0/power/0"


def look(watts: float | None = 40.0) -> list[Sensor]:
    return [
        Sensor(CPU, "Temperature", "Tctl", "Some CPU", 50.0),
        Sensor(WATTS, "Power", "Package", "Some CPU", watts),
    ]


class Clocks:
    """The PC's, and what a collector made of its sensors."""

    def __init__(self, clock_s: float = NOON) -> None:
        self.collector = Collector()
        self.steady_s, self.clock_s = 500.0, clock_s
        self.done: list[Packed] = []

    def runs(self, seconds: int, sensors: Sequence[Sensor] | None = None) -> None:
        for _ in range(seconds):
            self.steady_s += 1
            self.clock_s += 1
            shown = look() if sensors is None else sensors
            self.done += self.collector.add(self.steady_s, self.clock_s, shown)

    def ends(self) -> list[Packed]:
        self.done += self.collector.flush()
        return self.done


def test_every_reading_is_kept_also_when_nothing_happens() -> None:
    pc = Clocks()
    pc.runs(600)
    done = pc.ends()
    assert sum(block.count for block in done) == 600
    assert len(done) == 10
    times = np.concatenate([unpack(block).time for block in done])
    assert set(np.diff(times)) == {10}


def test_no_block_reaches_into_the_next_hour() -> None:
    pc = Clocks(NOON + 3570)
    pc.runs(60)
    first, second = pc.ends()
    assert unpack(first).time_s[-1] < NOON + 3600 <= unpack(second).time_s[0]


@pytest.mark.parametrize(
    ("steady", "clock"), [(3600, 3600), (0, 3600), (0, -3600), (11, 11), (-400, 0)]
)
def test_sleep_and_a_changed_clock_begin_another_run(steady: int, clock: int) -> None:
    pc = Clocks(NOON + 60)
    pc.runs(30)
    pc.steady_s += steady
    pc.clock_s += clock
    pc.runs(30)
    first, second = pc.ends()
    assert first.run is not second.run
    assert second.run.start_s == pytest.approx(NOON + 60 + 31 + clock)
    assert first.count == second.count == 30


def test_sensors_come_and_go() -> None:
    pc = Clocks()
    pc.runs(5, [])
    pc.runs(20)
    pc.runs(20, look(watts=None))
    pc.runs(20, look()[:1])
    pc.runs(20, [*look(), Sensor("/nvme/0/temperature/0", "Temperature", "", "", 40)])
    done = pc.ends()
    assert [len(block.channels) for block in done] == [2, 3]
    watts = unpack(done[0]).values[:, 1]
    assert np.isfinite(watts).tolist() == [True] * 20 + [False] * 40


def test_a_sensor_without_any_value_is_left_out() -> None:
    pc = Clocks()
    pc.runs(70, look(watts=None))
    assert {len(block.channels) for block in pc.ends()} == {1}


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Running:
    """A recorder whose clocks the test moves."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.steady, self.clock = Clock(1000), Clock(NOON)
        self.free_bytes = 10**12
        self.recorder = Recorder(
            path,
            lambda: lambda: [Sensor("windows/cpu/0/power", "Power", "CPU", "", 9.0)],
            self.steady,
            self.clock,
            lambda folder: self.free_bytes,
        )
        self.recorder.switch(True)

    def runs(self, seconds: int) -> None:
        for _ in range(seconds):
            self.steady.now += 1
            self.clock.now += 1
            self.recorder.hear(look())
        self.rests()

    def rests(self) -> None:
        assert self.recorder._order(lambda: None, 20)

    def recorded(self) -> int:
        with Store(self.path, is_new=False) as store:
            return sum(len(block.time) for block in store.readings())

    @property
    def trouble(self) -> str:
        return self.recorder.status.trouble


@pytest.fixture
def pc(tmp_path: Path) -> Iterator[Running]:
    running = Running(tmp_path / "sensors.sqlite3")
    yield running
    running.recorder.close()


def test_nothing_exists_before_it_is_switched_on(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path / "sensors.sqlite3")
    recorder.hear(look())
    recorder.look()
    recorder.save()
    recorder.close()
    assert list(tmp_path.iterdir()) == []
    assert recorder.status == recorder_module.Status()


def test_a_crash_loses_a_minute_at_most(pc: Running) -> None:
    pc.runs(185)
    assert pc.recorded() >= 120
    pc.recorder.close()
    assert pc.recorded() == 185


def test_the_status_says_what_there_is(pc: Running) -> None:
    pc.runs(70)
    status = pc.recorder.status
    assert (status.on, status.sensors, status.trouble) == (True, 3, "")
    assert status.size_bytes == pc.path.stat().st_size
    assert status.first_s == NOON
    assert not status.waits
    pc.steady.now += 20
    assert pc.recorder.status.waits


def test_nothing_is_recorded_while_it_is_off(pc: Running) -> None:
    pc.runs(30)
    pc.recorder.switch(False)
    pc.runs(200)
    assert pc.recorded() == 30
    assert not pc.recorder.status.on
    pc.recorder.switch(True)
    pc.runs(30)
    pc.recorder.close()
    assert pc.recorded() == 60


def test_looks_that_come_too_often_are_left_out(pc: Running) -> None:
    for _ in range(100):
        pc.steady.now += 0.25
        pc.clock.now += 0.25
        pc.recorder.hear(look())
    pc.recorder.save()
    assert 25 <= pc.recorded() <= 34


def test_people_see_their_own_names(pc: Running) -> None:
    pc.recorder.name({CPU: "Processor"})
    pc.runs(70)
    with Store(pc.path) as store:
        assert [c.name for c in store.channels(0)] == ["Processor", "Package", "CPU"]


def test_a_new_name_counts_while_it_records(pc: Running) -> None:
    pc.recorder.name({CPU: "Old"})
    pc.runs(30)
    pc.recorder.name({CPU: "New"})
    pc.runs(30)
    pc.recorder.close()
    with Store(pc.path) as store:
        assert [c.name for c in store.channels(0)] == ["New", "Package", "CPU"]
        (block,) = store.readings()
        assert len(block.time) == 60


def test_only_one_app_records(pc: Running) -> None:
    pc.runs(70)
    second = Running(pc.path)
    second.runs(70)
    assert "Another copy" in second.trouble
    pc.recorder.close()
    second.runs(70)
    second.recorder.close()
    assert not second.trouble
    assert pc.recorded() == 210


def test_a_damaged_file_is_moved_aside(tmp_path: Path) -> None:
    path = tmp_path / "sensors.sqlite3"
    path.write_bytes(b"no database at all " * 1000)
    path.with_name(path.name + "-journal").write_bytes(b"old")
    pc = Running(path)
    pc.runs(70)
    assert not pc.trouble
    pc.recorder.close()
    assert pc.recorded() == 70
    assert (tmp_path / "sensors-damaged.sqlite3").exists()


def test_a_file_that_gets_damaged_meanwhile_is_moved_aside(pc: Running) -> None:
    pc.runs(130)
    size = pc.path.stat().st_size
    pc.path.write_bytes(b"\x55" * size)
    pc.runs(130)
    assert not pc.trouble
    pc.recorder.close()
    assert pc.recorded() >= 130


def test_a_full_disk_is_told_at_once_and_loses_nothing(pc: Running) -> None:
    pc.free_bytes = 1000
    pc.recorder.look()
    pc.rests()
    assert pc.trouble == "The disk is nearly full."
    pc.runs(130)
    pc.free_bytes = 10**12
    pc.runs(130)
    assert not pc.trouble
    pc.recorder.close()
    assert pc.recorded() == 260


def test_a_locked_file_loses_nothing(
    pc: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, "_WAIT_S", 0.05)
    pc.recorder.switch(False)
    pc.recorder.switch(True)
    pc.runs(70)
    other = sqlite3.connect(pc.path, autocommit=True)
    other.execute("BEGIN EXCLUSIVE")
    pc.runs(70)
    assert "Another program" in pc.trouble
    other.execute("ROLLBACK")
    other.close()
    pc.runs(130)
    assert not pc.trouble
    pc.recorder.close()
    assert pc.recorded() == 270


def test_a_folder_that_is_gone_is_no_error_for_the_caller(tmp_path: Path) -> None:
    pc = Running(tmp_path / "gone" / "sensors.sqlite3")
    pc.runs(130)
    assert "cannot be written" in pc.trouble
    pc.recorder.close()


def test_delete_leaves_nothing_of_before(pc: Running) -> None:
    pc.runs(100)
    damaged = pc.path.with_stem("sensors-damaged")
    damaged.write_bytes(b"old")
    pc.recorder.delete()
    assert not damaged.exists()
    assert pc.recorded() == 0
    assert pc.recorder.status.first_s is None
    pc.runs(70)
    pc.recorder.close()
    assert pc.recorded() == 70


def test_delete_does_not_say_that_all_is_gone_when_it_is_not(pc: Running) -> None:
    pc.runs(70)
    damaged = pc.path.with_stem("sensors-damaged")
    damaged.mkdir()  # as little to unlink as a file that a program has open
    with pytest.raises(SensorFileError, match="sensors-damaged.sqlite3"):
        pc.recorder.delete()
    damaged.rmdir()
    pc.recorder.delete()
    assert pc.recorded() == 0


def test_delete_says_when_something_unforeseen_happens(
    pc: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_self: Store) -> None:
        raise RuntimeError

    pc.runs(70)
    monkeypatch.setattr(Store, "clear", broken)
    with pytest.raises(SensorFileError, match="could not be deleted"):
        pc.recorder.delete()


def test_closing_leaves_no_connection_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Noted] = []

    class Noted(sqlite3.Connection):
        is_closed = False

        @override
        def close(self) -> None:
            super().close()
            self.is_closed = True

    connect = sqlite3.connect

    def noted(path: Path, *, timeout: float, autocommit: bool) -> sqlite3.Connection:
        opened.append(
            connect(path, timeout=timeout, autocommit=autocommit, factory=Noted)
        )
        return opened[-1]

    monkeypatch.setattr(sqlite3, "connect", noted)
    pc = Running(tmp_path / "sensors.sqlite3")
    pc.runs(130)
    pc.recorder.look()
    pc.recorder.switch(False)
    pc.recorder.look()
    pc.recorder.switch(True)
    pc.runs(10)
    pc.recorder.save()
    pc.recorder.close()
    pc.recorder.close()
    assert len(opened) >= 2
    assert all(connection.is_closed for connection in opened)


def test_delete_says_why_it_did_not_work(pc: Running) -> None:
    pc.runs(70)
    pc.recorder.close()
    other = Running(pc.path)
    other.rests()
    with pytest.raises(SensorFileError, match="Another copy"):
        pc.recorder.delete()
    other.recorder.close()


def test_delete_works_on_a_full_disk(pc: Running) -> None:
    """That is how people make room."""
    pc.runs(70)
    pc.free_bytes = 0
    pc.runs(70)
    assert pc.trouble
    pc.recorder.delete()
    assert pc.recorded() == 0


def test_a_file_that_people_removed_is_not_shown(pc: Running) -> None:
    pc.runs(70)
    pc.recorder.switch(False)
    pc.rests()
    pc.path.unlink()
    pc.recorder.look()
    pc.rests()
    assert pc.recorder.status.first_s is None
    assert pc.recorder.status.size_bytes == 0


def test_nobody_waits_for_a_disk_that_hangs(
    pc: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    hangs = threading.Event()

    def slow(_self: Recorder, _store: Store) -> None:
        hangs.wait(20)

    monkeypatch.setattr(Recorder, "_write", slow)
    began = time.monotonic()
    for _ in range(3000):
        pc.steady.now += 1
        pc.recorder.hear(look())
    assert pc.recorder.status.on
    pc.recorder.close(patience_s=0.1)
    assert time.monotonic() - began < 5
    hangs.set()


def test_cores_that_fail_do_not_end_it(tmp_path: Path) -> None:
    def connect() -> Callable[[], Sequence[Sensor]]:
        raise RuntimeError("some fault of Windows")

    recorder = Recorder(tmp_path / "sensors.sqlite3", connect)
    recorder.switch(True)
    recorder.hear(look())
    recorder.close()
    with Store(recorder.path) as store:
        assert sum(len(block.time) for block in store.readings()) == 1
