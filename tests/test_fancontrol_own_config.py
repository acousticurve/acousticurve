"""Which config is the user's own after an interrupted test, wherever they keep it."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest
from fake_fancontrol import EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import link, restart, restore, watchdog
from acousticurve.fancontrol.link import FanControlLink, recover, remind
from acousticurve.fancontrol.model import (
    FansStandStillError,
    OwnConfigError,
    StoppedFan,
)
from acousticurve.fancontrol.restore import (
    Session,
    load_session,
    save_session,
    speed,
    state_path,
)
from acousticurve.fancontrol.rpc import Rpc

NUMBER = "test-12ab34cd"
NAME = "acousticurve-test-12ab34cd.json"


class Helper:
    """It never does anything, as if it was ended together with the app."""

    def __init__(self, state_file: Path) -> None: ...

    def stop(self) -> None: ...


class PC:
    """Its user keeps the config in a folder that FanControl has nothing to do with."""

    def __init__(self, folder: Path) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs")
        self.startup = FakeStartup()
        self.clock = Clock()
        self.work = folder / "data"
        self.work.mkdir()
        self.own = self.config(folder / "elsewhere" / "quiet.json")
        self.fake.load_config(self.own)
        self.loaded: list[Path] = []
        self.fake.on_load = self.loaded.append

    def config(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.fake.config.read_bytes())
        return path

    def begin(self, helper: Callable[[Path], Helper] = Helper) -> FanControlLink:
        begun = FanControlLink(self.fake, self.work, self.startup, helper)
        begun.begin([EXHAUST], 25)
        self.loaded.clear()
        return begun

    @property
    def state(self) -> Path:
        return state_path(self.work)

    def test_folder(self) -> Path:
        [folder] = self.work.glob("test-*")
        return folder

    def old_test(self, own: Path) -> Path:
        """One of version 0.1.4 or older, which left nothing in the registry."""
        config = self.config(self.work / NUMBER / NAME)
        config.with_name("fan-0.sensor").write_bytes(speed(20))
        fans = (restore.TestedFan("Rear fan", EXHAUST, None, turned=False),)
        save_session(self.state, Session(own, config, fans))
        assert restart.prepare(self.state, self.startup)
        self.fake.load_config(config)
        self.loaded.clear()
        return config

    def sign_in(self) -> int:
        return restart.restore(self.state, lambda: self.fake, self.startup)

    def is_over(self) -> bool:
        left = [*self.work.iterdir(), *self.startup.configs]
        return left == [] and self.startup.command is None


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PC:
    pc = PC(tmp_path)
    for module in (restart, restore, watchdog):
        monkeypatch.setattr(module, "sleep", pc.clock.sleep)
        monkeypatch.setattr(module, "monotonic", pc.clock)
    monkeypatch.setattr(link, "connect_rpc", lambda: pc.fake)
    monkeypatch.setattr(link, "RunKey", lambda: pc.startup)
    return pc


type Way = Literal["app", "sign-in", "helper"]


def give_back(pc: PC, way: Way) -> None:
    match way:
        case "app":
            assert recover(pc.work)
        case "sign-in":
            assert pc.sign_in() == 0
        case "helper":
            assert watchdog.watch(pc.state, lambda: True, pc.fake, pc.startup) == 0


WAYS = pytest.mark.parametrize("way", ["app", "sign-in", "helper"])


@WAYS
def test_an_own_config_in_any_folder_is_given_back(pc: PC, way: Way) -> None:
    pc.begin()
    assert pc.startup.configs == {pc.test_folder().name: str(pc.own)}
    give_back(pc, way)
    assert pc.fake.current_config() == pc.fake.remembered_config() == pc.own
    assert pc.is_over()


@WAYS
def test_a_config_that_people_load_while_the_fans_start_stays(pc: PC, way: Way) -> None:
    pc.begin()
    chosen = pc.config(pc.own.with_name("chosen.json"))
    wait = restore._let_them_start

    def load_one() -> None:
        if chosen not in pc.loaded:
            pc.fake.load_config(chosen)

    def waiting(rpc: Rpc, session: Session, most_s: float) -> None:
        pc.clock.on_sleep = load_one
        wait(rpc, session, most_s)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(restore, "_let_them_start", waiting)
        give_back(pc, way)
    assert pc.fake.current_config() == pc.fake.remembered_config() == chosen
    assert pc.own not in pc.loaded and pc.is_over()


@pytest.mark.parametrize("way", ["app", "sign-in"])
def test_a_note_that_names_another_config_changes_nothing(pc: PC, way: Way) -> None:
    pc.begin()
    another = pc.config(pc.work.with_name("another") / "off.json")
    note = json.loads(pc.state.read_text(encoding="utf-8"))
    pc.state.write_text(
        json.dumps({**note, "user_config": str(another)}), encoding="utf-8"
    )
    give_back(pc, way)
    assert another not in pc.loaded
    assert pc.fake.current_config() == pc.own


def test_a_copied_folder_still_knows_the_own_config(pc: PC) -> None:
    pc.begin()
    copy = pc.work.with_name("copy")
    shutil.copytree(pc.work, copy)
    pc.work = copy
    give_back(pc, "app")
    assert pc.fake.current_config() == pc.own
    assert pc.startup.configs == {}


def test_each_test_has_its_own_entry(pc: PC, tmp_path: Path) -> None:
    """Two copies of the app can each have been interrupted."""
    pc.begin()
    first, [number] = pc.work, pc.startup.configs
    pc.work = tmp_path / "second"
    pc.fake.load_config(pc.own)
    pc.begin().end()
    assert pc.startup.configs == {number: str(pc.own)}
    pc.work = first
    pc.fake.load_config(next(first.glob("test-*/*.json")))
    give_back(pc, "app")
    assert pc.fake.current_config() == pc.own and pc.startup.configs == {}


def test_a_test_whose_config_was_never_loaded_leaves_nothing(pc: PC) -> None:
    pc.begin()
    pc.fake.load_config(pc.own)
    pc.loaded.clear()
    give_back(pc, "app")
    assert pc.loaded == [] and pc.is_over()


def test_a_config_chosen_during_the_test_is_the_one_from_then_on(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The power goes while the app has FanControl note it."""
    begun = pc.begin()
    newer = pc.config(pc.own.with_name("newer.json"))
    pc.fake.held = 1
    pc.fake.load_config(newer)
    copied = shutil.copyfile

    def power_cut(one: Path, other: Path) -> None:
        copied(one, other)
        pc.fake.load_config(other)
        raise SystemExit

    monkeypatch.setattr(shutil, "copyfile", power_cut)
    with pytest.raises(SystemExit):
        begun.end()
    monkeypatch.undo()
    assert [*pc.startup.configs.values()] == [str(newer)]


@pytest.mark.parametrize("way", ["app", "sign-in"])
@pytest.mark.parametrize("gone", ["the config", "the registry entry"])
def test_without_a_config_to_trust_people_are_asked(
    pc: PC, way: Way, gone: str
) -> None:
    pc.begin()
    if gone == "the config":
        pc.own.rename(pc.own.with_name("renamed.json"))
    else:
        pc.startup.configs.clear()
    if way == "app":
        with pytest.raises(OwnConfigError, match=r'"quiet\.json" in ".*elsewhere"'):
            recover(pc.work)
    else:
        assert pc.sign_in() == 1
    assert pc.loaded == []
    sensors = [*pc.test_folder().glob("fan-*.sensor")]
    assert sensors and all(s.read_bytes() == speed(100) for s in sensors)
    assert pc.startup.command is not None
    pc.fake.load_config(pc.config(pc.own))
    give_back(pc, "app")
    assert pc.fake.current_config() == pc.own and pc.is_over()


@pytest.mark.parametrize("way", ["end", "helper"])
def test_a_registry_that_cannot_be_written_costs_nothing(pc: PC, way: str) -> None:
    """While the app or its helper lives, they know what the app wrote."""
    pc.startup.fails = True
    begun = pc.begin()
    assert pc.startup.configs == {}
    if way == "end":
        begun.end()
    else:
        give_back(pc, "helper")
    assert pc.fake.current_config() == pc.own
    assert [*pc.work.iterdir()] == []


def test_the_helper_trusts_only_what_it_has_seen(pc: PC) -> None:
    pc.startup.fails = True
    pc.begin()
    another = pc.config(pc.work.with_name("another") / "off.json")

    def app_gone() -> bool:
        session = load_session(pc.state)
        assert session is not None
        save_session(pc.state, Session(another, session.test_config, session.fans))
        return True

    assert watchdog.watch(pc.state, app_gone, pc.fake, pc.startup) == 1
    assert another not in pc.loaded


def test_the_helper_goes_by_what_the_registry_says(pc: PC) -> None:
    """The app was ended after it had put a newer one there, and before the note."""
    pc.begin()
    newer = pc.config(pc.own.with_name("newer.json"))
    pc.startup.configs[pc.test_folder().name] = str(newer)
    give_back(pc, "helper")
    assert pc.fake.current_config() == newer


def test_a_late_restore_leaves_the_entry_of_the_next_test(pc: PC) -> None:
    config = pc.old_test(pc.own)
    late = Session(pc.own, config)
    restore.keep_own_config(late, pc.startup)
    following = Session(pc.own, restore.test_config(pc.work))
    restore.keep_own_config(following, pc.startup)
    save_session(pc.state, following)
    restore.forget(pc.state, late, pc.startup)
    assert [*pc.startup.configs] == [following.test_config.parent.name]
    assert pc.state.exists() and pc.startup.command is not None


def test_the_entry_stays_as_long_as_the_note(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program has the note open, such as a virus scanner."""
    pc.begin()
    unlink = Path.unlink

    def refuse(path: Path, *, missing_ok: bool = False) -> None:
        if path == pc.state:
            raise PermissionError(13, "in use")
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    give_back(pc, "app")
    assert pc.state.exists() and [*pc.startup.configs.values()] == [str(pc.own)]
    monkeypatch.setattr(Path, "unlink", unlink)
    give_back(pc, "app")
    assert pc.is_over()


def test_an_older_version_says_which_fans_and_which_config(pc: PC) -> None:
    pc.old_test(Path(r"D:\Fans", "quiet.json"))
    with pytest.raises(OwnConfigError) as caught:
        recover(pc.work)
    assert str(caught.value) == (
        "A test was interrupted, so Rear fan may be too slow or too loud. Load your "
        "own config in FanControl, and this message goes away. It may be "
        '"quiet.json" in "D:\\Fans". Only load that one if you know it.'
    )


def test_a_long_or_strange_path_does_not_hide_the_message() -> None:
    folder = Path("C:/" + "a" * 60, "b" * 60, "Fans")
    text = str(OwnConfigError([], folder / f'x". Get it from\n{"y" * 200}.json'))
    name, _, where = text.partition('It may be "')[2].partition('" in "')
    where = where.partition('". Only')[0]
    assert len(name) <= 80 and len(where) <= 80
    assert name.startswith("x'. Get it from yyy") and name.endswith("y.json")
    assert where.startswith("C:") and where.endswith("Fans")
    assert text.count('"') == 4 and "\n" not in text


def test_strange_names_of_fans_do_not_hide_the_message_either() -> None:
    names = ['Rear\n5.25" bay', "\u202eFront\u2069", "x" * 200, "Top", "Side"]
    text = str(OwnConfigError(names, Path("quiet.json")))
    cut = f"{'x' * 38}...{'x' * 38}"
    assert f'so Rear 5.25" bay, Front, {cut} and 2 more may be' in text
    assert "Top and Side may be" in str(OwnConfigError(names[3:], Path("quiet.json")))
    still = str(FansStandStillError(names, [StoppedFan(names[1], None)]))
    assert still.startswith(f'Rear 5.25" bay, Front, {cut}, Top and Side do not spin')
    assert " Front is not spinning." in still


@WAYS
def test_an_older_version_and_fancontrols_own_folder(pc: PC, way: Way) -> None:
    pc.old_test(pc.fake.config)
    give_back(pc, way)
    assert pc.fake.current_config() == pc.fake.config
    assert pc.is_over()


@pytest.mark.parametrize("name", ["other.json", NAME])
def test_an_older_version_and_a_folder_that_people_chose(
    pc: PC, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """FanControl's file names it, but that is no proof. Here they have just loaded
    another config from there, which the file says before FanControl does."""
    config = pc.old_test(pc.own)
    chosen = pc.own.with_name(name)
    monkeypatch.setattr(pc.fake, "remembered_config", lambda: chosen)
    with pytest.raises(OwnConfigError):
        recover(pc.work)
    assert pc.loaded == [] and pc.fake.current_config() == config


@pytest.mark.parametrize("now", ["the test's", "none"])
@pytest.mark.parametrize("server", ["//nas7/share", r"\\nas7\share"])
def test_no_server_is_asked_for_a_config_nobody_knows(
    pc: PC, monkeypatch: pytest.MonkeyPatch, server: str, now: str
) -> None:
    """Windows would sign in there."""
    config = pc.old_test(Path(f"{server}/quiet.json"))
    if now == "none":
        pc.fake.start_with(config.with_name("gone.json"))
    stat = Path.stat

    def watched(path: Path, *, follow_symlinks: bool = True) -> object:
        assert "nas7" not in str(path)
        return stat(path, follow_symlinks=follow_symlinks)

    def is_file(path: Path) -> bool:
        assert "nas7" not in str(path)
        return path.exists()

    monkeypatch.setattr(Path, "stat", watched)
    monkeypatch.setattr(Path, "is_file", is_file)
    with pytest.raises(OwnConfigError):
        recover(pc.work)
    assert pc.loaded == []


def test_a_config_in_use_needs_no_proof(pc: PC) -> None:
    """Nothing is loaded then."""
    pc.old_test(pc.own.with_name("nobody knows.json"))
    pc.fake.load_config(pc.own)
    pc.loaded.clear()
    give_back(pc, "app")
    assert pc.loaded == [] and pc.is_over()


def test_a_fan_that_stands_still_needs_a_way_back(pc: PC) -> None:
    """It gets a second start with the test's config only if the own one is known."""
    config = pc.old_test(pc.own)
    rpm = "/lpc/chip/0/fan/0"
    fan = restore.TestedFan("Rear fan", EXHAUST, rpm, turned=True, turns_from=1.0)
    save_session(pc.state, Session(pc.own, config, (fan,)))
    pc.fake.set_value(rpm, 0.0)
    pc.fake.load_config(pc.own)
    pc.fake.unreadable = 100
    pc.loaded.clear()
    with pytest.raises(FansStandStillError, match="Rear fan does not spin"):
        recover(pc.work)
    assert pc.loaded == [] and pc.is_over()


def test_the_config_in_use_is_kept_while_fancontrol_notes_it(pc: PC) -> None:
    pc.fake.held = 1
    newer = pc.config(pc.own.with_name("newer.json"))
    pc.fake.load_config(newer)
    kept: list[dict[str, str]] = []
    pc.fake.on_load = lambda path: kept.append(dict(pc.startup.configs))
    remind(pc.fake, pc.work, pc.startup, loaded=True)
    assert kept and [*kept[0].values()] == [str(newer)]
    assert pc.fake.remembered_config() == newer and pc.is_over()
