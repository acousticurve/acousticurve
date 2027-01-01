"""The saved results in the app's folder, and the configs that were made from them."""

import logging
import os
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from cooling_results import CHECKED, HALF, LIMITS, WHOLE
from test_ui_session import EXHAUST, INTAKE, result_with

from acousticurve.analysis import FanResult
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.cooling_store import save_cooling
from acousticurve.profile import store
from acousticurve.profile.store import (
    FanToTest,
    Profile,
    save_profile,
    spectra_path,
)
from acousticurve.ui import library as module
from acousticurve.ui.library import DataFolder, SavedEntry, sound_is_newer

SPECTRA = {"room": Spectrum(np.arange(3.0), np.array([-90.0, -80.0, -85.0]))}
FANS = (("a", "Exhaust"), ("b", "Intake"))


@dataclass
class Configs:
    """Of FanControl, as OwnConfigs remembers them."""

    made: dict[Path, tuple[str, str]] = field(default_factory=dict)
    changed: dict[Path, bool | None] = field(default_factory=dict)
    compared: int = 0

    def saved(self) -> Sequence[Path]:
        return [path for path in self.made if path.exists()]

    def made_from(self, saved: Path) -> tuple[str, str]:
        return self.made[saved]

    def is_changed(self, saved: Path) -> bool | None:
        self.compared += 1
        return self.changed.get(saved, False)


class Folder:
    def __init__(self, path: Path) -> None:
        self.path = path / "data"
        self.path.mkdir()
        self.configs = Configs()
        self.library = self.opened_again()

    def opened_again(self) -> DataFolder:
        """As after a restart of the app."""
        return DataFolder(self.path, lambda: self.configs)

    def sound(
        self,
        name: str,
        measured: str,
        fans: Sequence[FanResult] = (EXHAUST, INTAKE),
        left: Sequence[FanToTest] = (),
        ended: str | None = None,
    ) -> str:
        path = self.path / f"{name}.json"
        profile = replace(result_with(*fans).profile, measured=measured)
        profile = replace(profile, remaining=[*left], ended=ended)
        save_profile(profile, SPECTRA, path)
        return path.name

    def cooling(
        self,
        name: str,
        saved: str,
        result: CoolingResult = CHECKED,
        sound: str = "",
        measured: str = "",
    ) -> str:
        """saved: the time of the file. measured: the one inside it."""
        path = self.path / f"{name}.json"
        save_cooling(replace(result, sound_file=sound, measured=measured), path)
        at(path, saved)
        return path.name

    def config(self, name: str, saved: str, sound: str = "", cooling: str = "") -> str:
        path = self.path.parent / "Configurations" / f"{name}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text("{}", encoding="utf-8")
        at(path, saved)
        self.configs.made[path] = sound, cooling
        return str(path)

    def entries(self) -> Mapping[str, SavedEntry]:
        return {one.key: one for one in self.library.entries()}


def at(path: Path, when: str) -> None:
    seconds = datetime.fromisoformat(when).timestamp()
    os.utime(path, (seconds, seconds))


@pytest.fixture
def folder(tmp_path: Path) -> Folder:
    return Folder(tmp_path)


def test_an_empty_or_missing_folder_has_no_entries(
    folder: Folder, tmp_path: Path
) -> None:
    assert folder.library.entries() == []
    assert DataFolder(tmp_path / "gone", Configs).entries() == []


def test_everything_is_listed_with_the_newest_first(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    half = folder.cooling("Cooling 28 December", "2026-12-28T20:00", HALF)
    whole = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    config = folder.config(
        "AcoustiCurve quiet (29 December)", "2026-12-29T20:10", sound, whole
    )
    found = folder.library.entries()
    assert [one.key for one in found] == [config, whole, half, sound]
    assert [one.kind for one in found] == ["curves", "cooling", "cooling", "sound"]
    assert found[3] == SavedEntry(
        sound, "sound", datetime(2026, 12, 28, 14, 32), "", FANS, {}, True, False
    )
    measured = datetime(2026, 12, 29, 20)
    assert found[1] == SavedEntry(
        whole, "cooling", measured, "", FANS, LIMITS, True, True, sound
    )
    assert (found[2].finished, found[2].checked) == (False, False)
    assert found[0] == SavedEntry(
        config,
        "curves",
        datetime(2026, 12, 29, 20, 10),
        "",
        FANS,
        LIMITS,
        True,
        True,
        sound,
        whole,
    )


def test_a_test_that_was_stopped_is_not_finished(folder: Folder) -> None:
    left = [FanToTest("c", "Side")]
    one = folder.sound("Results 1 May", "2026-05-01T10:00", left=left)
    two = folder.sound("Results 2 May", "2026-05-02T10:00", ended="You stopped it.")
    three = folder.cooling("Cooling 3 May", "2026-05-03T10:00", WHOLE)
    found = folder.entries()
    assert [found[key].finished for key in (one, two, three)] == [False, False, True]
    assert not found[three].checked


def test_the_first_names_of_sound_tests_are_found_too(folder: Folder) -> None:
    key = folder.sound("sound-test-2026-04-01", "2026-04-01T10:00")
    assert [*folder.entries()] == [key]


def test_times_with_and_without_a_zone_can_be_sorted(folder: Folder) -> None:
    for number, measured in enumerate(
        ("2026-05-01T10:00+00:00", "2026-05-01T10:00", "nonsense", "")
    ):
        folder.sound(f"Results {number}", measured)
    assert len(folder.library.entries()) == 4


STRANGE = {
    "damaged": b'{"format_version": 1, "fans": [',
    "empty": b"",
    "no text": b"\xff\xfe\x00",
    "a list": b"[]",
    "another program's": b'{"name": "Cooling"}',
    "of a later version": b'{"format_version": 99}',
    "far too deep": b"[" * 200_000,
}


@pytest.mark.parametrize("what", [*STRANGE, "a folder"])
def test_a_strange_file_never_hides_the_others(
    folder: Folder, what: str, caplog: pytest.LogCaptureFixture
) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    for name in ("Results 30 December.json", "Cooling 30 December.json"):
        if what == "a folder":
            (folder.path / name).mkdir()
        else:
            (folder.path / name).write_bytes(STRANGE[what])
    with caplog.at_level(logging.WARNING):
        assert {*folder.entries()} == {sound, cooling}
        folder.library.entries()
    if what != "a folder":
        assert len(caplog.records) == 2, "each is told once"
    with pytest.raises((OSError, ValueError)):
        folder.library.open_sound("Results 30 December.json")
    with pytest.raises((OSError, ValueError)):
        folder.library.open_cooling("Cooling 30 December.json")


def test_a_file_that_is_held_for_a_moment_comes_back(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")

    def held(path: Path) -> Profile:
        raise PermissionError(f"{path.name} is in use")

    with monkeypatch.context() as now:
        now.setattr(module, "load_profile", held)
        assert folder.library.entries() == []
    assert [*folder.entries()] == [sound]


def test_configs_that_cannot_be_listed_hide_nothing(folder: Folder) -> None:
    def gone() -> Configs:
        raise OSError("no such drive")

    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    library = DataFolder(folder.path, gone)
    assert [one.key for one in library.entries()] == [sound]


def test_the_list_opens_no_spectra_and_reads_each_file_once(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    spectra_path(folder.path / sound).write_bytes(b"never read for the list")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00", HALF)
    assert len(folder.library.entries()) == 2

    def never(path: Path) -> CoolingResult:
        raise AssertionError(path)

    monkeypatch.setattr(module, "load_cooling", never)
    monkeypatch.setattr(module, "load_profile", never)
    assert len(folder.library.entries()) == 2
    monkeypatch.undo()
    folder.cooling("Cooling 29 December", "2026-12-29T21:00", WHOLE)
    assert folder.entries()[cooling].finished, "it has changed"


def test_a_copied_result_keeps_its_time(folder: Folder) -> None:
    """All files of a copied folder can have the same one."""
    now = "2027-01-01T13:00"
    old = folder.cooling("Cooling 1 May", now, measured="2026-05-01T10:00:09")
    new = folder.cooling("Cooling 9 July", now, measured="2026-07-09T10:00:09")
    assert [one.key for one in folder.library.entries()] == [new, old]
    opened = folder.library.open_cooling(old)
    assert opened.saved == folder.entries()[old].made == datetime(2026, 5, 1, 10, 0, 9)
    assert str(opened.measured) == "2026-05-01"


def test_a_config_that_was_changed_is_not_confirmed(folder: Folder) -> None:
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    key = folder.config("Mine", "2026-12-29T20:10", "", cooling)
    for known, changed, checked in (
        (False, False, True),
        (True, True, False),
        (None, False, False),
    ):
        folder.configs.changed[Path(key)] = known
        folder.library = folder.opened_again()
        found = folder.entries()[key]
        assert (found.changed, found.checked) == (changed, checked)


def test_a_config_is_compared_once_as_long_as_its_file_stays(folder: Folder) -> None:
    key = folder.config("Mine", "2026-12-29T20:10")
    for _ in range(3):
        folder.library.entries()
    assert folder.configs.compared == 1
    folder.configs.changed[Path(key)] = True
    at(Path(key), "2026-12-30T10:00")
    assert folder.entries()[key].changed


# Which of two tests is the newer one


def order(folder: Folder, cooling: str, sound: str) -> bool | None:
    library = folder.library
    return sound_is_newer(library.open_cooling(cooling), library.open_sound(sound))


def test_a_cooling_test_is_newer_than_the_sound_test_that_it_names(
    folder: Folder,
) -> None:
    """Also if somebody has set the clock back in between."""
    sound = folder.sound("Results 9 July", "2026-07-09T10:00")
    cooling = folder.cooling(
        "Cooling 1 May", "2026-05-01T10:00", sound=sound, measured="2026-05-01T10:00"
    )
    assert order(folder, cooling, sound) is False


@pytest.mark.parametrize(
    ("measured", "newer"), [("2026-05-01T10:00", True), ("2026-05-01T14:00", False)]
)
def test_the_times_inside_count_before_those_of_the_files(
    folder: Folder, measured: str, newer: bool
) -> None:
    sound = folder.sound("Results 1 May", "2026-05-01T12:00")
    cooling = folder.cooling("Cooling 1 May", "2027-01-01T10:00", measured=measured)
    assert order(folder, cooling, sound) is newer


@pytest.mark.parametrize(
    ("cooling", "sound", "newer"),
    [
        ("Cooling 30 April", "Results 1 May", True),
        ("Cooling 30 December (2)", "Results 1 January", True),
        ("Cooling 2 May", "Results 1 May", False),
        ("Cooling 1 January", "Results 31 December", False),
    ],
)
def test_the_days_in_the_names_count_for_older_files(
    folder: Folder, cooling: str, sound: str, newer: bool
) -> None:
    """They were copied in one second."""
    now = "2027-02-01T13:00"
    day = {"Results 31 December": "2026-12-31", "Results 1 January": "2027-01-01"}
    heard = folder.sound(sound, f"{day.get(sound, '2026-05-01')}T10:00")
    at(folder.path / heard, now)
    assert order(folder, folder.cooling(cooling, now), heard) is newer


@pytest.mark.parametrize(
    ("cooled", "heard", "newer"),
    [
        ("2026-05-01T18:00", "2026-05-01T12:00", False),
        ("2026-05-01T12:00", "2026-05-01T18:00", True),
        ("2026-05-01T12:00", "2026-05-01T12:00:30", None),
        ("2027-01-01T18:00", "2027-01-01T12:00", None),
    ],
)
def test_the_times_of_the_files_count_on_that_day_only(
    folder: Folder, cooled: str, heard: str, newer: bool | None
) -> None:
    """A copy is from later, and then nobody can tell."""
    sound = folder.sound("Results 1 May", "2026-05-01T10:00")
    at(folder.path / sound, heard)
    assert order(folder, folder.cooling("Cooling 1 May", cooled), sound) is newer


# The same fans, as people say

INTAKE_FAN = ("b", "Intake")
MAY = datetime(2026, 5, 1, 10)
"""When the result was made at which people said it."""


def test_what_people_say_about_their_fans_stays(folder: Folder) -> None:
    assert folder.library.same_fans() == {}
    before = datetime.now()
    folder.library.remember_same_fans([INTAKE_FAN], MAY)
    folder.library.remember_same_fans([("c", "Für vorne")], MAY)
    sound = folder.sound("Results 1 May", "2026-05-01T10:00")
    folder.library.rename(sound, "Old case")
    folder.library.remember_opened(sound, "")
    found = folder.opened_again().same_fans()
    assert found.keys() == {INTAKE_FAN, ("c", "Für vorne")}
    for one in found.values():
        assert one.result == MAY and before <= one.said <= datetime.now()
    assert folder.opened_again().opened() == (sound, "")


def test_people_can_say_it_again_at_another_result(folder: Folder) -> None:
    folder.library.remember_same_fans([INTAKE_FAN], MAY)
    (first,) = folder.library.same_fans().values()
    folder.library.remember_same_fans([INTAKE_FAN], datetime(2026, 7, 9))
    (second,) = folder.library.same_fans().values()
    assert second.said > first.said and second.result == datetime(2026, 7, 9)


def test_what_turned_out_to_be_wrong_is_forgotten(folder: Folder) -> None:
    side = ("c", "Side")
    folder.library.remember_same_fans([INTAKE_FAN, side], MAY)
    folder.library.forget_same_fans([INTAKE_FAN, ("d", "Nobody")])
    assert [*folder.opened_again().same_fans()] == [side]


@pytest.mark.parametrize(
    "same",
    [
        "5",
        "[5]",
        '[{"identifier": "a", "name": "A", "result": "", "said": "soon"}]',
        '[{"identifier": "a", "name": "A", "said": "2026-05-01T10:00"}]',
        "[{}]",
        "null",
    ],
)
def test_strange_answers_lose_no_names(folder: Folder, same: str) -> None:
    sound = folder.sound("Results 1 May", "2026-05-01T10:00")
    text = (
        f'{{"names": {{"{sound}": "Old case"}}, "opened": {{}}, "same_fans": {same}}}'
    )
    (folder.path / "saved-results.json").write_text(text, encoding="utf-8")
    assert folder.library.same_fans() == {}
    assert folder.entries()[sound].name == "Old case"


def test_answers_that_cannot_be_read_now_are_no_answers(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder.library.remember_same_fans([INTAKE_FAN], MAY)

    def locked(path: Path) -> bytes:
        raise PermissionError("in use")

    with monkeypatch.context() as held:
        held.setattr(Path, "read_bytes", locked)
        assert folder.library.same_fans() == {}
        with pytest.raises(PermissionError):
            folder.library.remember_same_fans([("c", "Side")], MAY)
    assert [*folder.library.same_fans()] == [INTAKE_FAN]


# What belongs together


def test_a_result_names_its_sound_test(folder: Folder) -> None:
    first = folder.sound("Results 28 December", "2026-12-28T14:32")
    folder.sound("Results 28 December (2)", "2026-12-28T16:00")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00", sound=first)
    assert folder.entries()[cooling].sound == first


def test_a_sound_test_that_is_gone_is_not_replaced_by_another(folder: Folder) -> None:
    folder.sound("Results 28 December", "2026-12-28T14:32")
    cooling = folder.cooling(
        "Cooling 29 December", "2026-12-29T20:00", sound="Results 27 December.json"
    )
    assert folder.entries()[cooling].sound == ""


def test_an_older_result_gets_the_newest_sound_test_before_it(folder: Folder) -> None:
    folder.sound("Results 26 December", "2026-12-26T10:00")
    right = folder.sound("Results 27 December", "2026-12-27T10:00")
    folder.sound("Results 28 December", "2026-12-28T10:00", fans=[EXHAUST])
    folder.sound("Results 30 December", "2026-12-30T10:00")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    assert folder.entries()[cooling].sound == right


def test_an_older_result_without_a_fitting_sound_test_has_none(folder: Folder) -> None:
    folder.sound("Results 28 December", "2026-12-28T10:00", fans=[EXHAUST])
    folder.sound("Results 30 December", "2026-12-30T10:00")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    assert folder.entries()[cooling].sound == ""


def test_a_later_check_of_an_old_file_does_not_change_its_sound_test(
    folder: Folder,
) -> None:
    """Earlier versions wrote it into the same file. Its name has the first day."""
    right = folder.sound("Results 31 December", "2026-12-31T10:00")
    folder.sound("Results 1 January", "2027-01-01T10:00")
    cooling = folder.cooling("Cooling 31 December (2)", "2027-01-02T20:00")
    assert folder.entries()[cooling].sound == right


def test_a_config_from_before_its_tests_were_remembered(folder: Folder) -> None:
    folder.sound("Results 28 December", "2026-12-28T14:32")
    folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    config = folder.config("AcoustiCurve quiet (29 December)", "2026-12-29T20:10")
    found = folder.entries()[config]
    assert (found.sound, found.cooling, found.fans, found.limits) == ("", "", (), {})
    assert found.finished and not found.checked


def test_a_config_whose_tests_are_gone_is_still_listed(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    config = folder.config("Mine", "2026-12-29T20:10", sound, "Cooling 5 May.json")
    found = folder.entries()[config]
    assert (found.sound, found.cooling) == (sound, "")


# Opening


def test_a_result_opens_by_its_key(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    opened = folder.library.open_sound(sound)
    assert opened.path == folder.path / sound
    assert opened.result.profile.measured == "2026-12-28T14:32"
    assert opened.result.spectra.keys() == SPECTRA.keys()
    cooled = folder.library.open_cooling(cooling)
    assert cooled.path == folder.path / cooling
    assert cooled.result.checked == CHECKED.checked
    assert str(cooled.measured) == "2026-12-29"


def test_a_sound_test_opens_without_its_spectra(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    spectra_path(folder.path / sound).write_bytes(b"damaged")
    assert folder.library.open_sound(sound).result.spectra == {}
    with zipfile.ZipFile(spectra_path(folder.path / sound), "w") as damaged:
        damaged.writestr("room.npy", b"no array")
    assert folder.library.open_sound(sound).result.spectra == {}
    spectra_path(folder.path / sound).unlink()
    assert folder.library.open_sound(sound).result.spectra == {}


@pytest.mark.parametrize(
    "key",
    ["", ".", "..", "../secret.json", "C:\\secret.json", "a/b.json", "settings.json"],
)
def test_only_results_of_the_folder_open(folder: Folder, key: str) -> None:
    """An assistant can ask for any name."""
    (folder.path.parent / "secret.json").write_text("{}", encoding="utf-8")
    (folder.path / "settings.json").write_text("{}", encoding="utf-8")
    for open_it in (folder.library.open_sound, folder.library.open_cooling):
        with pytest.raises(ValueError, match="no saved"):
            open_it(key)
    with pytest.raises(ValueError, match="no saved"):
        folder.library.rename(key, "New")


def test_a_deleted_result_says_so(folder: Folder) -> None:
    with pytest.raises(FileNotFoundError):
        folder.library.open_sound("Results 1 May.json")
    with pytest.raises(FileNotFoundError):
        folder.library.open_cooling("Cooling 1 May.json")
    with pytest.raises(FileNotFoundError):
        folder.library.rename("Cooling 1 May.json", "New")


# Names, and what was opened


def test_names_stay_after_a_restart(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    config = folder.config("AcoustiCurve quiet (29 December)", "2026-12-29T20:10")
    before = (folder.path / sound).stat().st_mtime_ns
    folder.library.rename(sound, "  Old case,\n closed  ")
    folder.library.rename(config, "Für Spiele 🎮")
    folder.library = folder.opened_again()
    found = folder.entries()
    assert found[sound].name == "Old case, closed"
    assert found[config].name == "Für Spiele 🎮"
    assert (folder.path / sound).stat().st_mtime_ns == before
    folder.library.rename(sound, " ")
    assert folder.entries()[sound].name == ""


def test_a_new_file_does_not_get_the_name_of_a_deleted_one(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    config = folder.config("Mine", "2026-12-29T20:10")
    folder.library.rename(sound, "Old fans")
    folder.library.rename(config, "Games")
    (folder.path / sound).unlink()
    Path(config).unlink()
    folder.library.entries()
    folder.sound("Results 28 December", "2026-12-28T18:00")
    folder.config("Mine", "2026-12-30T20:10")
    assert [one.name for one in folder.library.entries()] == ["", ""]


def test_a_full_drive_hides_no_name(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    gone = folder.sound("Results 29 December", "2026-12-29T14:32")
    folder.library.rename(sound, "Old case")
    folder.library.rename(gone, "Gone")
    (folder.path / gone).unlink()

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(module, "write_whole", full)
    assert folder.entries()[sound].name == "Old case"


def test_names_stay_while_a_folder_cannot_be_reached(folder: Folder) -> None:
    """FanControl may be on a drive that is not there today."""
    config = folder.config("Mine", "2026-12-29T20:10")
    folder.library.rename(config, "Games")
    away = Path(config).parent
    away.rename(away.with_name("away"))
    assert folder.library.entries() == []
    away.with_name("away").rename(away)
    assert folder.entries()[config].name == "Games"


def test_what_was_opened_last_is_remembered(folder: Folder) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    assert folder.library.opened() == ("", "")
    for pair in ((sound, cooling), (sound, ""), ("", cooling), ("", "")):
        folder.library.remember_opened(*pair)
        assert folder.opened_again().opened() == pair


@pytest.mark.parametrize("gone", ["sound", "cooling"])
def test_if_one_of_them_is_gone_the_newest_open(folder: Folder, gone: str) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    cooling = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    folder.library.remember_opened(sound, cooling)
    (folder.path / (sound if gone == "sound" else cooling)).unlink()
    assert folder.library.opened() == ("", "")


def test_only_saved_results_are_remembered_as_opened(folder: Folder) -> None:
    with pytest.raises(ValueError, match="no saved"):
        folder.library.remember_opened("../secret.json", "")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        '{"names": 1, "opened": 2}',
        '{"names": {"Results 28 December.json": 5}, "opened": ["../x", 3]}',
        "[" * 200_000,
    ],
)
def test_a_damaged_record_only_loses_itself(folder: Folder, text: str) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    (folder.path / "saved-results.json").write_text(text, encoding="utf-8")
    assert folder.entries()[sound].name == ""
    assert folder.library.opened() == ("", "")
    folder.library.rename(sound, "New")
    assert folder.entries()[sound].name == "New"


def test_a_crash_while_writing_keeps_the_old_record(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    folder.library.rename(sound, "Old case")

    def crash(*_: object) -> None:
        raise OSError("the power went out")

    with monkeypatch.context() as broken:
        broken.setattr(store.os, "replace", crash)
        with pytest.raises(OSError, match="power"):
            folder.library.rename(sound, "New case")
        assert folder.entries()[sound].name == "Old case"
    assert folder.opened_again().entries()[0].name == "Old case"


def test_a_record_that_cannot_be_read_now_is_not_overwritten(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as while a virus scanner holds it."""
    sound = folder.sound("Results 28 December", "2026-12-28T14:32")
    other = folder.cooling("Cooling 29 December", "2026-12-29T20:00")
    folder.library.rename(sound, "Old case")
    record = folder.path / "saved-results.json"
    read = Path.read_bytes

    def locked(path: Path) -> bytes:
        if path == record:
            raise PermissionError("in use")
        return read(path)

    with monkeypatch.context() as held:
        held.setattr(Path, "read_bytes", locked)
        assert folder.entries()[sound].name == ""
        assert folder.library.opened() == ("", "")
        with pytest.raises(PermissionError):
            folder.library.rename(other, "New")
    assert folder.entries()[sound].name == "Old case"
