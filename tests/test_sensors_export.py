import csv
import errno
import threading
import time
from dataclasses import astuple, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from acousticurve.sensors import export as export_module
from acousticurve.sensors.export import Period, StoppedError, export_csv, headings
from acousticurve.sensors.samples import Block, Channel, Run, pack
from acousticurve.sensors.store import SensorFileError, Store
from acousticurve.sensors.style import Style, fitting, style_of_this_pc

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
        assert store._purge(int(NOON // 3600) - 240, 24) == 23
    return path


def files(recorded: Path) -> set[str]:
    """All but what SQLite keeps beside its own."""
    return {p.name for p in recorded.parent.iterdir() if "journal" not in p.name}


def export(
    recorded: Path, period: Period, style: Style | None = None
) -> list[list[str]]:
    style = style or Style()
    place = recorded.with_name("Sensors.csv")
    rows = export_csv(
        recorded, place, period, threading.Event(), lambda: NOON + 5400, style
    )
    assert place.read_bytes().startswith(b"\xef\xbb\xbf")
    with place.open(encoding="utf-8-sig", newline="") as file:
        found = list(csv.reader(file, delimiter=style.separator))
    assert len(found) == rows + 1
    assert files(recorded) == {recorded.name, place.name}
    return found


def test_every_second_of_the_last_hour_in_local_time(recorded: Path) -> None:
    title, *rows = export(recorded, "hour")
    assert title == [
        *("Time", "Hours from UTC", "Front (RPM)", "CPU, inside [Some CPU] (°C)"),
        *("Vcore (V)", "Written"),
    ]
    assert len(rows) == 3600
    assert rows[0][0] == f"{datetime.fromtimestamp(NOON + 1800):%Y-%m-%d %H:%M:%S}"
    assert rows[0][2:] == ["18", "899.6", "1.234", "123456"]
    assert rows[-1][3] == ""


def test_numbers_as_windows_writes_them(recorded: Path) -> None:
    """Else Excel takes 45.3 for 453 where a point stands between thousands."""
    title, *rows = export(recorded, "hour", Style(",", ";"))
    assert title[3] == "CPU, inside [Some CPU] (°C)"
    assert rows[0][2:] == ["18", "899,6", "1,234", "123456"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows has one time zone")
def test_the_hour_that_comes_twice_in_autumn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        path = tmp_path / "sensors.sqlite3"
        begins = datetime(2026, 10, 25, 0, 59, 59, tzinfo=UTC).timestamp()
        with Store(path) as store:
            for i in range(2):
                block = Block(
                    *(Run(begins + i), (CPU,), np.zeros(1, np.int64)),
                    np.full((1, 1), 45.0),
                )
                store.save([pack(block)])
        place = tmp_path / "a.csv"
        export_csv(*(path, place, "hour", threading.Event()), lambda: begins + 9)
        _, *rows = place.read_text(encoding="utf-8-sig").splitlines()
    finally:
        monkeypatch.undo()
        time.tzset()
    assert rows == ["2026-10-25 02:59:59,2,45.0", "2026-10-25 02:00:00,1,45.0"]


def test_what_changes_during_an_export_does_not_end_it(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sensor that is new, and one that has a new name."""
    channels = Store.channels

    def before(self: Store, start_s: float, table: str = "samples") -> list[Channel]:
        found = channels(self, start_s, table)
        return [replace(c, name="Old") if c == CPU else c for c in found if c != FAN]

    monkeypatch.setattr(Store, "channels", before)
    title, *rows = export(recorded, "hour")
    assert title[2:] == ["Old [Some CPU] (°C)", "Vcore (V)", "Written"]
    assert rows[0][2:] == ["899.6", "1.234", "123456"]


def test_a_disk_that_gets_full_is_named(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(export_module, "_write", full)
    with pytest.raises(SensorFileError, match=r"^The disk is full\.$"):
        export(recorded, "hour")


@pytest.mark.parametrize(
    ("decimal", "separator", "expected"),
    [
        (".", ",", Style(".", ",")),
        (",", ";", Style(",", ";")),
        (",", ",", Style(",", ";")),
        (".", ";", Style(".", ";")),
        ("٫", "؛", Style("٫", "؛")),
        ("", "", Style(".", ",")),
        ("5", " ", Style(".", ",")),
        (",", ".", Style(",", ";")),
        (",", "\t", Style(",", "\t")),
    ],
)
def test_odd_settings_of_windows_still_give_a_file_that_can_be_read(
    decimal: str, separator: str, expected: Style
) -> None:
    assert fitting(decimal, separator) == expected


def test_this_pc_has_a_style() -> None:
    assert fitting(*astuple(style_of_this_pc())) == style_of_this_pc()


def test_every_reading_leaves_out_what_is_only_averages(recorded: Path) -> None:
    assert len(export(recorded, "readings")) == 5401


def test_averages_of_everything(recorded: Path) -> None:
    title, *rows = export(recorded, "averages")
    cpu = "CPU, inside [Some CPU] (°C)"
    assert title[2:6] == [cpu, f"{cpu} lowest", f"{cpu} highest", "Front (RPM)"]
    assert len(rows) == 12 + 18
    assert rows[0][2:] == ["1.5", "0.0", "3.0"] + [""] * 9
    assert rows[12][2:8] == ["899.6"] * 3 + ["1", "0", "3"]
    assert rows[12][8:] == ["1.234"] * 3 + ["123456"] * 3


@pytest.mark.parametrize("fraction", [0.03, 0.37, 0.5, 0.96])
@pytest.mark.parametrize("kept", [False, True])
def test_averages_begin_at_full_minutes_whenever_the_app_started(
    tmp_path: Path, fraction: float, kept: bool
) -> None:
    path, place = tmp_path / "sensors.sqlite3", tmp_path / "a.csv"
    run = Run(NOON + 100 + fraction)
    with Store(path) as store:
        block = Block(run, (CPU,), np.arange(900) * 10, np.full((900, 1), 45.0))
        store.save([pack(block)])
        if kept:
            store._average((int(NOON // 3600), 1))
    export_csv(path, place, "averages", threading.Event())
    _, *rows = place.read_text(encoding="utf-8-sig").splitlines()
    times = [row.split(",")[0] for row in rows]
    expected = [datetime.fromtimestamp(NOON + 300 * i) for i in range(4)]
    assert times == [f"{at:%Y-%m-%d %H:%M:%S}" for at in expected]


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


@pytest.mark.parametrize("sign", ["=", "+", "-", "@", "\t=", "\r="])
def test_no_name_is_a_formula_in_a_spreadsheet(sign: str) -> None:
    name = f"{sign}HYPERLINK(A1)"
    (heading,) = headings([Channel("/a/temperature/0", "Temperature", name, "")])
    assert heading == f"'{name} (°C)"
