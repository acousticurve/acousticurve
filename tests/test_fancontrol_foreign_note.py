"""A restore.json that is damaged, from another folder, or not from this app."""

import sys
from pathlib import Path
from typing import Literal

import pytest
from fake_fancontrol import EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import link, restart, restore
from acousticurve.fancontrol.link import FanControlLink, recover, remind
from acousticurve.fancontrol.model import FanControlError
from acousticurve.fancontrol.restore import (
    Session,
    give_back,
    load_session,
    run_at_full_speed,
    save_session,
    speed,
    state_path,
)


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeFanControl:
    clock = Clock()
    for module in (restart, restore):
        monkeypatch.setattr(module, "sleep", clock.sleep)
        monkeypatch.setattr(module, "monotonic", clock)
    return FakeFanControl.with_config(tmp_path / "theirs")


def restore_from(tmp_path: Path, fake: FakeFanControl, note: Session) -> None:
    """What the app does when it opens and finds this file."""
    state = state_path(tmp_path / "data")
    state.parent.mkdir(exist_ok=True)
    save_session(state, note)
    session = load_session(state)
    assert session is not None
    give_back(fake, state, session, FakeStartup())
    assert not state.exists(), "it must not come again with each start"


def test_a_foreign_note_deletes_no_file(tmp_path: Path, fake: FakeFanControl) -> None:
    other = tmp_path / "thesis.docx"
    other.write_text("years of work", encoding="utf-8")
    restore_from(tmp_path, fake, Session(fake.config, other))
    assert other.exists()


def test_a_foreign_note_does_not_climb_out_of_the_folder(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    """The parent of "data/.." is "data", so that alone is no proof either."""
    others = [tmp_path / "thesis.docx", tmp_path / "other.sensor"]
    for other in others:
        other.write_text("years of work", encoding="utf-8")
    climbing = Path(f"{tmp_path / 'data'}/../{others[0].name}")
    restore_from(tmp_path, fake, Session(fake.config, climbing))
    assert all(other.exists() for other in others)


def test_a_foreign_note_overwrites_no_file(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    other = tmp_path / "theirs" / "other.json"
    other.write_text("another config", encoding="utf-8")
    # FanControl would start with another config, so the app has it note this one.
    (tmp_path / "theirs" / "noted.txt").write_text(str(tmp_path / "gone.json"))
    restore_from(tmp_path, fake, Session(fake.config, other))
    assert other.exists()
    assert other.read_text(encoding="utf-8") == "another config"


@pytest.mark.parametrize("where", ["theirs", "data/test-1"])
def test_a_foreign_note_switches_to_no_other_config(
    tmp_path: Path, fake: FakeFanControl, where: str
) -> None:
    """The name alone is no proof of a test."""
    another = tmp_path / "another.json"
    another.write_bytes(fake.config.read_bytes())
    restore_from(tmp_path, fake, Session(another, tmp_path / where / fake.config.name))
    assert another not in fake.loads
    assert fake.current_config() == fake.config
    assert fake.config.exists()


def test_a_moved_folder_still_gives_the_fans_back(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    """The other side of it: the paths in the note are then those of the old folder."""
    old = tmp_path / "old" / "test-12ab34cd" / "acousticurve-test-12ab34cd.json"
    old.parent.mkdir(parents=True)
    old.write_bytes(fake.config.read_bytes())
    fake.load_config(old)
    restore_from(tmp_path, fake, Session(fake.config, old))
    assert fake.current_config() == fake.config


NAME = "acousticurve-test-12ab34cd.json"


def elsewhere(tmp_path: Path, fake: FakeFanControl) -> Path:
    """The config of a test in another folder, such as that of an older copy."""
    old = tmp_path / "old" / "test-12ab34cd" / NAME
    old.parent.mkdir(parents=True)
    old.write_bytes(fake.config.read_bytes())
    return old


def test_of_a_test_in_another_folder_only_its_config_goes(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    """FanControl could start with it again. Nothing else there is ours to change."""
    old = elsewhere(tmp_path, fake)
    sensor = old.with_name("fan-0.sensor")
    sensor.write_bytes(speed(20))
    restore_from(tmp_path, fake, Session(fake.config, old))
    assert not old.exists() and sensor.read_bytes() == speed(20)
    assert [*(tmp_path / "data").iterdir()] == []


@pytest.mark.parametrize(
    "path",
    [
        "test-12ab34cd/thesis.json",
        "test-12ab34cd/acousticurve-test-99999999.json",
        "test-12AB34CD/acousticurve-test-12AB34CD.json",
        "test-mine/acousticurve-test-mine.json",
        "documents/acousticurve-test-12ab34cd.json",
    ],
)
def test_a_file_that_no_test_has_made_stays(
    tmp_path: Path, fake: FakeFanControl, path: str
) -> None:
    other = tmp_path / "theirs" / path
    other.parent.mkdir()
    other.write_text("years of work", encoding="utf-8")
    restore_from(tmp_path, fake, Session(fake.config, other))
    assert other.read_text(encoding="utf-8") == "years of work"


@pytest.mark.parametrize(
    "server", ["//server/share", r"\\server\share", r"\??\UNC\server\share"]
)
@pytest.mark.parametrize("noted", ["it", "another", "nobody knows"])
def test_no_server_is_asked_that_fancontrol_does_not_use(
    fake: FakeFanControl, server: str, noted: str
) -> None:
    """Windows would sign in there."""
    config = Path(server, "test-12ab34cd", NAME)
    fake.unreadable = noted == "nobody knows"
    (fake.config.parent / "noted.txt").write_text(
        str(config if noted == "it" else fake.config), encoding="utf-8"
    )
    assert restore._is_left_over(fake, config) == (noted == "it")


@pytest.mark.parametrize("name", ["thesis.docx", NAME])
def test_a_test_folder_that_leads_elsewhere_is_not_ours(
    tmp_path: Path, fake: FakeFanControl, name: str
) -> None:
    documents = tmp_path / "documents"
    documents.mkdir()
    for file in (name, "fan-0.sensor"):
        (documents / file).write_text("years of work", encoding="utf-8")
    link_there = tmp_path / "data" / "test-12ab34cd"
    link_there.parent.mkdir()
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(documents), str(link_there))
    else:
        link_there.symlink_to(documents, target_is_directory=True)
    restore_from(tmp_path, fake, Session(fake.config, link_there / name))
    left = {file.name for file in documents.iterdir()}
    assert left == {name, "fan-0.sensor"} - {NAME}, "the name says that a test made it"
    assert all(
        f.read_text(encoding="utf-8") == "years of work" for f in documents.iterdir()
    )


@pytest.mark.parametrize("noted", ["mine.json", "gone.json"])
def test_a_file_with_a_second_name_elsewhere_is_not_written(
    tmp_path: Path, fake: FakeFanControl, noted: str
) -> None:
    """Windows calls it a hard link. noted: where FanControl would start with another
    config, the app writes a copy of the one in use."""
    folder = tmp_path / "data" / "test-12ab34cd"
    folder.mkdir(parents=True)
    others = {name: tmp_path / f"{name}.docx" for name in (NAME, "fan-0.sensor")}
    for name, other in others.items():
        other.write_text("years of work", encoding="utf-8")
        (folder / name).hardlink_to(other)
    own = folder / "fan-1.sensor"
    own.write_bytes(speed(20))
    (tmp_path / "theirs" / "noted.txt").write_text(str(fake.config.with_name(noted)))
    note = Session(fake.config, folder / NAME)
    run_at_full_speed(state_path(tmp_path / "data"), note)
    restore_from(tmp_path, fake, note)
    for other in others.values():
        assert other.read_text(encoding="utf-8") == "years of work"
    assert fake.current_config() == fake.remembered_config() == fake.config
    assert not folder.exists(), "only the second names go"


def test_a_second_name_of_one_speed_file_stops_no_other(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    folder = tmp_path / "data" / "test-12ab34cd"
    folder.mkdir(parents=True)
    linked, own = folder / "fan-0.sensor", folder / "fan-1.sensor"
    for path in (linked, own):
        path.write_bytes(speed(20))
    (tmp_path / "other").hardlink_to(linked)
    note = Session(fake.config, folder / NAME)
    run_at_full_speed(state_path(tmp_path / "data"), note)
    assert (linked.read_bytes(), own.read_bytes()) == (speed(20), speed(100))


type Note = Literal["free", "locked", "unreadable"]


class Interrupted:
    """A PC that lost power in a test. copied: the app's folder was copied then, so the
    note in it names the config in the old one.

    note: whether FanControl can write its own note of its config, and we can read it.
    """

    def __init__(
        self, folder: Path, fake: FakeFanControl, note: Note, *, copied: bool
    ) -> None:
        self.fake, self.startup, self.note = fake, FakeStartup(), note
        self.newest = fake.config
        self.work = folder / "data"
        self.work.mkdir()
        self.state = state_path(self.work)
        self.config = self.work / "test-12ab34cd" / NAME
        if copied:
            self.config = elsewhere(folder, fake)
        else:
            self.config.parent.mkdir()
            self.config.write_bytes(fake.config.read_bytes())
        fake.load_config(self.config)
        save_session(self.state, Session(fake.config, self.config))
        assert restart.prepare(self.state, self.startup)
        self._block()

    def _block(self) -> None:
        self.fake.held = 0 if self.note == "free" else 10**6
        self.fake.unreadable = 10**6 if self.note == "unreadable" else 0

    def app(self) -> None:
        recover(self.work)
        try:
            remind(self.fake, self.work, self.startup)
        except FanControlError as error:
            assert "started without your config" in str(error)
            assert not self.fake.current_config().is_file()

    def test(self) -> None:
        connected = FanControlLink(self.fake, self.work, self.startup, Watchdog)
        connected.begin([EXHAUST], 25)
        connected.end()

    def failed_test(self) -> None:
        def start(_: Path) -> Watchdog:
            raise FanControlError("The safety helper did not start.")

        connected = FanControlLink(self.fake, self.work, self.startup, start)
        with pytest.raises(FanControlError, match="helper"):
            connected.begin([EXHAUST], 25)

    def new_curves(self) -> None:
        self.newest = self.newest.with_name(f"new {self.newest.name}")
        self.newest.write_bytes(self.fake.config.read_bytes())
        self.fake.load_config(self.newest)
        remind(self.fake, self.work, self.startup, loaded=True)

    def restart(self) -> None:
        """FanControl starts with the config that it has noted, or without one."""
        self.fake.unreadable = 0
        noted = self.fake.remembered_config()
        assert noted is not None
        there = noted if noted.is_file() else noted.with_name("userConfig.json")
        self.fake.start_with(there)
        self._block()

    def sign_in(self) -> None:
        if self.startup.command is not None:
            restart.restore(self.state, lambda: self.fake, self.startup)


class Watchdog:
    def __init__(self, state_file: Path) -> None: ...

    def stop(self) -> None: ...


ORDERS = [
    "app",
    "app app",
    "restart sign_in",
    "restart app",
    "app restart sign_in",
    "app restart app",
    "app failed_test restart sign_in",
    "app failed_test restart app",
    "app test restart sign_in",
    "app test app restart app",
    "app new_curves restart sign_in",
    "app new_curves test restart app",
    "app test new_curves app restart sign_in",
]


@pytest.mark.parametrize("copied", [False, True])
@pytest.mark.parametrize("note", ["free", "locked", "unreadable"])
@pytest.mark.parametrize("order", ORDERS)
def test_no_fan_stays_at_the_speed_of_a_test(
    tmp_path: Path,
    fake: FakeFanControl,
    monkeypatch: pytest.MonkeyPatch,
    order: str,
    note: Note,
    copied: bool,
) -> None:
    """In each of these orders, and that no older config replaces a newer one.

    On 2 January 2027, all 21,230 orders of up to five such steps ended as with version
    0.1.3, which deleted whatever the note named."""
    pc = Interrupted(tmp_path, fake, note, copied=copied)
    monkeypatch.setattr(link, "connect_rpc", lambda: fake)
    monkeypatch.setattr(link, "RunKey", lambda: pc.startup)
    was_given_back = False
    for step in order.split():
        getattr(pc, step)()
        was_given_back |= step in ("app", "sign_in")
        if not was_given_back:
            continue
        now = fake.current_config()
        assert not restore.is_test_config(now)
        # While its note is locked, FanControl itself can start with the config from
        # before, or without one: the BIOS runs the fans then.
        own_note = note != "free" and "restart" in order
        assert now == pc.newest or (
            own_note and (now == fake.config or not now.exists())
        )
        assert not pc.config.exists()
        assert [*pc.work.iterdir()] == [] and pc.startup.command is None


def test_the_config_of_an_earlier_test_is_not_the_users_own(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    """FanControl started with that one, and the note is of a later test."""
    fake.load_config(elsewhere(tmp_path, fake))
    later = tmp_path / "data" / "test-99999999" / "acousticurve-test-99999999.json"
    restore_from(tmp_path, fake, Session(fake.config, later))
    assert fake.current_config() == fake.remembered_config() == fake.config


@pytest.mark.parametrize("copied", [False, True])
def test_no_test_starts_from_the_config_of_another_one(
    tmp_path: Path, fake: FakeFanControl, copied: bool
) -> None:
    """Wherever that is: the fans would go back to its speeds."""
    pc = Interrupted(tmp_path, fake, "free", copied=copied)
    connected = FanControlLink(fake, pc.work, pc.startup, Watchdog)
    with pytest.raises(FanControlError, match="from an earlier test"):
        connected.user_config()


def test_an_own_config_with_the_name_of_a_test_is_given_back(
    tmp_path: Path, fake: FakeFanControl
) -> None:
    """Nobody can start a test from it, but an older version could."""
    own = fake.config.with_name(NAME)
    own.write_bytes(fake.config.read_bytes())
    config = tmp_path / "data" / "test-1" / "acousticurve-test-1.json"
    config.parent.mkdir(parents=True)
    config.write_bytes(fake.config.read_bytes())
    fake.load_config(config)
    restore_from(tmp_path, fake, Session(own, config))
    assert fake.current_config() == fake.remembered_config() == own
    assert own.exists()
