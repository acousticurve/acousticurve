import csv
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from acousticurve.sensors.export import Period, StoppedError, export_csv, headings
from acousticurve.sensors.samples import Block, Channel, Run, pack
from acousticurve.sensors.store import SensorFileError, Store

NOON = 1_800_014_400.0
CPU = Channel("/amdcpu/0/temperature/2", "Temperature", "CPU, inside", "Some CPU")
FAN = Channel("/lpc/a1/fan/0", "Rpm", "Front")
VOLTS = Channel("/lpc/a1/voltage/0", "Voltage", "Vcore")
DATA = Channel("/nvme/0/data/0", "Data", "Written")


@pytest.fixture
def recorded(tmp_path: Path) -> Path:
    """Eleven days ago an hour of one sensor, and today 90 minutes of four."""
    path = tmp_path / "sensors.sqlite3"
    old, new = Run(NOON - 11 * 86400), Run(NOON)
    values = np.column_stack(
        [np.arange(5400) / 100, np.full(5400, 899.6), np.full(5400, 1.2345)]
    )
    values = np.column_stack([values, np.full(5400, 123456.0)])
    values[5000:, 1] = np.nan
    with Store(path) as store:
        seconds = np.arange(5400) * 10
        store.save([pack(Block(old, (CPU,), seconds[:3600], values[:3600, :1]))])
        for part in (slice(0, 3600), slice(3600, 5400)):
            block = Block(new, (FAN, CPU, VOLTS, DATA), seconds[part], values[part])
            store.save([pack(Block(new, block.channels, block.time, block.values))])
        assert store.tidy()
    return path


def files(recorded: Path) -> set[str]:
    """All but what SQLite keeps beside its own."""
    return {p.name for p in recorded.parent.iterdir() if "journal" not in p.name}


def export(recorded: Path, period: Period) -> list[list[str]]:
    place = recorded.with_name("Sensors.csv")
    rows = export_csv(recorded, place, period, threading.Event(), lambda: NOON + 5400)
    assert place.read_bytes().startswith(b"\xef\xbb\xbf")
    with place.open(encoding="utf-8-sig", newline="") as file:
        found = list(csv.reader(file))
    assert len(found) == rows + 1
    assert files(recorded) == {recorded.name, place.name}
    return found


def test_every_second_of_the_last_hour_in_local_time(recorded: Path) -> None:
    title, *rows = export(recorded, "hour")
    assert title == [
        *("Time", "Front (RPM)", "CPU, inside [Some CPU] (°C)", "Vcore (V)"),
        "Written",
    ]
    assert len(rows) == 3600
    assert rows[0][0] == f"{datetime.fromtimestamp(NOON + 1800):%Y-%m-%d %H:%M:%S}"
    assert rows[0][1:] == ["18", "899.6", "1.234", "123456"]
    assert rows[-1][2] == ""


def test_every_reading_leaves_out_what_is_only_averages(recorded: Path) -> None:
    assert len(export(recorded, "readings")) == 5401


def test_averages_of_everything(recorded: Path) -> None:
    title, *rows = export(recorded, "averages")
    cpu = "CPU, inside [Some CPU] (°C)"
    assert title[1:5] == [cpu, f"{cpu} lowest", f"{cpu} highest", "Front (RPM)"]
    assert len(rows) == 12 + 18
    assert rows[0][1:] == ["1.5", "0.0", "3.0"] + [""] * 9
    assert rows[12][1:7] == ["899.6"] * 3 + ["1", "0", "3"]
    assert rows[12][7:] == ["1.234"] * 3 + ["123456"] * 3


def test_nothing_in_the_period_is_an_error_and_leaves_nothing(recorded: Path) -> None:
    place = recorded.with_name("Sensors.csv")
    place.write_text("older")
    with pytest.raises(SensorFileError, match="Nothing was recorded"):
        export_csv(recorded, place, "hour", threading.Event(), lambda: NOON + 10**6)
    assert place.read_text() == "older"
    assert files(recorded) == {recorded.name, place.name}


def test_it_can_be_stopped(recorded: Path) -> None:
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(StoppedError):
        export_csv(recorded, recorded.with_name("a.csv"), "averages", stopped)
    assert files(recorded) == {recorded.name}


def test_a_folder_that_cannot_be_written_is_an_error(recorded: Path) -> None:
    with pytest.raises(SensorFileError, match="cannot be written there"):
        export_csv(
            *(recorded, recorded.parent / "none" / "a.csv", "averages"),
            threading.Event(),
        )


def test_the_same_name_twice_gets_a_number() -> None:
    twice = [FAN, Channel("/lpc/a1/fan/1", "Rpm", "Front"), Channel("x", "Data")]
    assert headings(twice) == ["Front (RPM)", "Front 2 (RPM)", "x"]
