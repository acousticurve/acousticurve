import sqlite3
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from acousticurve.sensors import store as store_module
from acousticurve.sensors.samples import Block, Channel, Packed, Run, pack
from acousticurve.sensors.store import (
    DamagedError,
    NewerError,
    SensorFileError,
    Store,
)

NOON = 1_800_014_400.0
"""A full hour."""
CPU = "/amdcpu/0/temperature/2"
CHANNELS = (
    Channel(CPU, "Temperature", "Tctl", "Some CPU"),
    Channel("windows/cpu/0/core/3/power", "Power", "CPU core 3", "Windows"),
)


def minute(
    run: Run,
    number: int = 0,
    channels: tuple[Channel, ...] = CHANNELS,
    seed: int | None = None,
) -> Packed:
    """60 readings of a second each. The first sensor shows the number of the minute."""
    values = np.full((60, len(channels)), 50.0)
    values[:, 0] = number
    if seed is not None:
        values = np.random.default_rng(seed + number).uniform(20, 90, values.shape)
    return pack(Block(run, channels, (number * 60 + np.arange(60)) * 10, values))


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "sensors.sqlite3"


@pytest.fixture
def store(path: Path) -> Iterator[Store]:
    with Store(path) as opened:
        yield opened


def tidy(store: Store, limit: int = 10**9, days: float = 10) -> None:
    for _ in range(1000):
        if store.tidy(days, limit):
            return
    pytest.fail("never done")


def shown(store: Store) -> list[float]:
    """What the first sensor of each block showed."""
    return [value for b in store.readings() for value in b.values[:, 0].tolist()]


def count(path: Path, table: str) -> int:
    db = sqlite3.connect(path)
    found = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    db.close()
    return int(found)


def test_what_was_saved_comes_back(path: Path) -> None:
    run = Run(NOON)
    with Store(path) as store:
        store.save([minute(run, 0), minute(run, 1)])
        assert store.first_s == NOON
    with Store(path, is_new=False) as store:
        (block,) = store.readings()
        assert store.channels(0) == [*CHANNELS]
    np.testing.assert_allclose(block.time_s, NOON + np.arange(120))
    np.testing.assert_allclose(block.values[:, 0], np.repeat([0.0, 1.0], 60))
    assert block.channels == CHANNELS


def test_only_the_wanted_time_is_read(store: Store) -> None:
    run = Run(NOON)
    store.save([minute(run, i) for i in range(0, 300, 30)])
    assert set(shown(store)) == set(range(0, 300, 30))
    late = [b.values[0, 0] for b in store.readings(NOON + 7300)]
    assert late == [120, 180, 240]


def test_joined_hours_say_the_same_and_take_less(store: Store, path: Path) -> None:
    run = Run(NOON)
    for i in range(130):
        store.save([minute(run, i, seed=1)])
    before = [b.values for b in store.readings()]
    tidy(store)
    after = [b.values for b in store.readings()]
    np.testing.assert_array_equal(np.concatenate(after), np.concatenate(before))
    assert count(path, "samples") == 2 + 10


def test_after_ten_days_only_five_minutes_are_left(store: Store, path: Path) -> None:
    old, late, new = Run(NOON), Run(NOON + 10.5 * 86400), Run(NOON + 11 * 86400)
    store.save([minute(old, i) for i in range(70)])
    tidy(store)
    before = [(a.mean, a.low, a.high) for a in store.statistics()]
    assert count(path, "statistics") == 0
    store.save([minute(late, 7)])
    store.save([minute(new, 7)])
    tidy(store)
    assert set(shown(store)) == {7}
    assert count(path, "statistics") == 2
    after = [(a.mean, a.low, a.high) for a in store.statistics()]
    assert len(after) == 4
    for one, other in zip(before, after, strict=False):
        for a, b in zip(one, other, strict=True):
            np.testing.assert_allclose(a.time_s, b.time_s, atol=0.05)
            np.testing.assert_allclose(a.values, b.values, atol=0.051)
    mean, low, high = after[0]
    assert (mean.values[1, 0], low.values[1, 0], high.values[1, 0]) == (7, 5, 9)
    assert store.first_s == NOON
    assert store.channels(0, "statistics") == [*CHANNELS]


def test_the_oldest_makes_room_first(store: Store) -> None:
    run = Run(NOON)
    channels = tuple(Channel(f"/nvme/{i}/power/0", "Power") for i in range(40))
    for hour in range(40):
        store.save([minute(run, hour * 60, channels, seed=5)])
    tidy(store)
    full = store.size_bytes
    tidy(store, full * 3 // 4)
    assert store.size_bytes <= full * 0.85
    left = [b.time_s[0] for b in store.readings()]
    assert 0 < len(left) < 40
    assert left[-1] == NOON + 39 * 3600
    assert left == sorted(left)
    assert len(list(store.statistics())) == 40


def test_no_limit_is_too_small(store: Store) -> None:
    store.save([minute(Run(NOON), i, seed=1) for i in range(200)])
    tidy(store, 1000)
    assert shown(store) == []
    assert list(store.statistics()) == []


def test_a_new_name_is_used_from_then_on(store: Store) -> None:
    store.save([minute(Run(NOON))])
    renamed = Channel(CPU, "Temperature", "Processor", "Some CPU")
    store.save([minute(Run(NOON + 4000), channels=(renamed,))])
    assert {c.name for c in store.channels(0)} == {"Processor", "CPU core 3"}


def test_no_serial_number_is_kept(path: Path) -> None:
    secret = [
        ("/usb/hid/9C2F114400512/temperature/0", "Kraken 9C2F114400512"),
        ("Plugin/C:/Users/anna/sensors.txt", "Water"),
        ("/nvme/0/temperature/0", "SAMSUNG S64DNX0R123456"),
        ("/lpc/nct6798d/0/temperature/0", "Nuvoton NCT6798D W83627DHG"),
    ]
    channels = tuple(Channel(i, "Temperature", name, name) for i, name in secret)
    with Store(path) as store:
        store.save([minute(Run(NOON), channels=channels)])
        names = [c.name for c in store.channels(0)]
        assert len({store.key(i) for i, _ in secret}) == 4
    assert names == ["Kraken", "Water", "SAMSUNG", "Nuvoton NCT6798D W83627DHG"]
    data = path.read_bytes().lower()
    for word in (b"anna", b"9c2f", b"s64d", b"users"):
        assert word not in data


@pytest.mark.parametrize(
    "identifier",
    [
        *("/lpc/nct6798d/0/fan/3", "/lpc/it8696e/0/control/0", "/intelcpu/0/power/1"),
        *("/gpu-nvidia/0/load/0", "/gpu-intel-integrated/0/power/0", CPU),
        *("/memory/dimm/1/temperature/0", "NVApiWrapper/0-GA102-A/control/1"),
        *("NVApiWrapper/0-AD104/control/0", "windows/cpu/0/thread/5/load"),
    ],
)
def test_usual_hardware_keeps_its_identifier(store: Store, identifier: str) -> None:
    assert store.key(identifier) == identifier


def test_a_newer_file_is_left_alone(path: Path) -> None:
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    before = path.read_bytes()
    with pytest.raises(NewerError, match="newer version"):
        Store(path)
    assert path.read_bytes() == before


def test_an_older_file_is_brought_up_to_date(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Store(path) as store:
        store.save([minute(Run(NOON))])

    def next_layout(db: sqlite3.Connection) -> None:
        db.execute("ALTER TABLE recorder_runs ADD COLUMN note TEXT")

    def broken(db: sqlite3.Connection) -> None:
        next_layout(db)
        raise sqlite3.OperationalError

    first = store_module.LAYOUTS[:1]
    monkeypatch.setattr(store_module, "LAYOUTS", (*first, broken))
    with pytest.raises(SensorFileError):
        Store(path)
    monkeypatch.setattr(store_module, "LAYOUTS", (*first, next_layout))
    for _ in range(2):
        with Store(path) as store:
            assert len(shown(store)) == 60


def test_a_file_that_is_no_database(path: Path) -> None:
    path.write_bytes(b"This is no database. " * 100)
    with pytest.raises(DamagedError):
        Store(path)


def test_somebody_elses_database(path: Path) -> None:
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE theirs (a)")
    db.close()
    with pytest.raises(DamagedError):
        Store(path)


def test_a_damaged_row_costs_only_itself(path: Path, store: Store) -> None:
    run = Run(NOON)
    store.save([minute(run, i) for i in range(3)])
    db = sqlite3.connect(path)
    # As the store does it. Windows keeps others from removing a file that is open.
    db.execute("PRAGMA journal_mode = TRUNCATE").fetchall()
    db.execute("UPDATE samples SET data = x'00ff' WHERE id = 2")
    db.commit()
    db.close()
    assert set(shown(store)) == {0, 2}
    store.save([minute(run, 70)])
    tidy(store)
    assert set(shown(store)) == {0, 2, 70}


def test_a_program_that_cannot_finish_its_change_does_no_harm(
    path: Path, store: Store
) -> None:
    """Such as a database viewer, whose journal Windows does not let it remove while the
    app has that open. Here the folder does not let it."""
    run = Run(NOON)
    store.save([minute(run, i) for i in range(3)])
    path.parent.chmod(0o555)
    db = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE samples SET data = x'00ff'")
            db.commit()
        store.save([minute(run, 3)])
    finally:
        db.close()
        path.parent.chmod(0o755)
    store.save([minute(run, 4)])
    assert store._one("PRAGMA integrity_check") == "ok"
    assert set(shown(store)) == {0, 1, 2, 3, 4}


@pytest.mark.parametrize("days", [30, 300])
def test_a_clock_that_is_ahead_for_a_while_costs_no_readings(
    store: Store, days: int
) -> None:
    before, ahead = Run(NOON), Run(NOON + days * 86400)
    store.save([minute(before, i) for i in range(5)])
    store.save([minute(ahead, i) for i in range(5, 8)])
    tidy(store)
    after = Run(NOON + 1000)
    store.save([minute(after, i) for i in range(8, 10)])
    tidy(store)
    assert set(shown(store)) == set(range(10))


def test_a_long_run_ends_its_own_readings_after_ten_days(store: Store) -> None:
    run = Run(NOON)
    store.save([minute(Run(NOON - 3600), 1)])
    store.save([minute(run, 2), minute(run, 11 * 1440)])
    tidy(store)
    assert set(shown(store)) == {11 * 1440}


def test_a_sensor_that_comes_later_begins_no_second_row(store: Store) -> None:
    run = Run(NOON)
    values = np.full((30, 1), 10.0)
    store.save([pack(Block(run, CHANNELS[:1], np.arange(30) * 10, values))])
    values = np.full((60, 2), 40.0)
    store.save([pack(Block(run, CHANNELS, np.arange(30, 90) * 10, values))])
    store.save([minute(run, 60)])
    fresh = next(a.mean.values.tolist() for a in store.statistics())
    assert fresh == [[30.0, 40.0]]
    tidy(store)
    (block, _) = store.readings()
    assert block.channels == CHANNELS
    assert np.isnan(block.values[:30, 1]).all()
    store._average((int(NOON // 3600), 1))
    kept = next(iter(store.statistics()))
    assert kept.mean.values.tolist() == [[30.0, 40.0]]
    assert (kept.low.values[0, 0], kept.high.values[0, 0]) == (10, 40)


def test_hours_that_turn_into_averages_meanwhile_are_not_missed(
    path: Path, store: Store
) -> None:
    run = Run(NOON)
    store.save([minute(run, hour * 60) for hour in range(5)])
    found = store.statistics()
    hours = [next(found).mean.time_s[0]]
    with Store(path) as other:
        for hour in range(5):
            other._average((int(NOON // 3600) + hour, 1))
    hours += [a.mean.time_s[0] for a in found]
    assert hours == [NOON + 3600 * hour for hour in range(5)]


def test_a_name_that_changes_back_is_changed_back(store: Store) -> None:
    for i, name in enumerate(("One", "Two", "One")):
        renamed = Channel(CPU, "Temperature", name)
        store.save([minute(Run(NOON + i * 60), channels=(renamed,))])
    assert [c.name for c in store.channels(0)] == ["One"]


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("usb#0a1b2c3d4e5f60", "usb"),
        ("H150i 1b1c0c4c1234567890abcdef", "H150i"),
        ("SN_1234567890AB", "SN"),
        ("Corsair 00:1A:7D:DA:71:13", "Corsair"),
        ("Corsair 00-1a-7d-da-71-13", "Corsair"),
        ("Hub 550e8400-e29b-41d4-a716-446655440000", "Hub"),
        ("AB12-CD34-EF56-7890", ""),
        *((n, n) for n in ("Noctua2000rpm", "AMD Ryzen 9 9900X 12-Core Processor")),
        *((n, n) for n in ("NVIDIA GeForce RTX 3080 Ti", "Nuvoton NCT6798D", "Fan #1")),
        ("Rear 12:30", "Rear 12:30"),
    ],
)
def test_serial_numbers_in_all_their_forms(name: str, kept: str) -> None:
    assert store_module._harmless(name) == kept


def test_all_or_nothing(store: Store) -> None:
    run = Run(NOON)

    def blocks() -> Iterator[Packed]:
        yield minute(run)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        store.save(blocks())
    assert shown(store) == []
    store.save([minute(run)])
    assert len(shown(store)) == 60


def test_a_locked_file_is_no_damage(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, "_WAIT_S", 0.05)
    with Store(path) as store:
        db = sqlite3.connect(path, autocommit=True)
        db.execute("BEGIN EXCLUSIVE")
        with pytest.raises(SensorFileError, match="Another program") as caught:
            store.save([minute(Run(NOON))])
        assert not isinstance(caught.value, DamagedError)
        db.execute("ROLLBACK")
        db.close()


def test_a_full_disk_loses_nothing_that_was_saved(store: Store) -> None:
    run = Run(NOON)
    store.save([minute(run, i) for i in range(5)])
    store._db.execute(f"PRAGMA max_page_count = {store._pragma('page_count')}")
    with pytest.raises(SensorFileError, match="disk is full"):
        store.save([minute(run, i, seed=1) for i in range(5, 200)])
    assert len(shown(store)) == 300


def test_clear_leaves_nothing(path: Path) -> None:
    with Store(path) as store:
        empty = store.size_bytes
        store.save([minute(Run(NOON), i, seed=1) for i in range(100)])
        store.clear()
        assert store.size_bytes == empty
        assert store.first_s is None
        assert b"amdcpu" not in path.read_bytes()
        store.save([minute(Run(NOON))])
        assert len(shown(store)) == 60


def test_reading_makes_no_file(path: Path) -> None:
    with pytest.raises(SensorFileError, match="Nothing"):
        Store(path, is_new=False)
    assert not path.exists()
