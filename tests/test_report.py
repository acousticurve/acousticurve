import logging
import os
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from acousticurve.dsp.spectrum import Spectrum
from acousticurve.log import log_to
from acousticurve.profile.store import Profile, load_profile, load_spectra, save_profile
from acousticurve.report import ABOUT, save_report

PROFILE = Profile("HD Webcam", "webcam", "shared", None, [], room_db=-60.0)
SPECTRA = {"room": Spectrum(np.arange(3.0), np.array([-90.0, -80.0, -85.0]))}
_logger = logging.getLogger("acousticurve.somewhere")


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    return folder


@pytest.fixture
def place(tmp_path: Path) -> Path:
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    return downloads / "AcoustiCurve report 28 December.zip"


def names(place: Path) -> set[str]:
    with ZipFile(place) as zipped:
        assert zipped.testzip() is None
        return {*zipped.namelist()}


def about(place: Path) -> str:
    with ZipFile(place) as zipped:
        return zipped.read(ABOUT).decode()


def test_it_has_the_latest_cooling_test(data: Path, place: Path) -> None:
    for day, changed in (("27 December", 2000), ("28 December", 1000)):
        path = data / f"Cooling {day}.json"
        path.write_text(day, encoding="utf-8")
        os.utime(path, (changed, changed))
    save_report(place, data, None, [])
    assert names(place) == {ABOUT, "Cooling 27 December.json"}


def test_it_has_the_result_and_every_log(
    data: Path, place: Path, tmp_path: Path
) -> None:
    result = data / "Results 28 December.json"
    save_profile(PROFILE, SPECTRA, result)
    logs = ["acousticurve.log", "acousticurve-helper.log"]
    logs += [f"{log}.1" for log in logs]
    for log in logs:
        (data / log).write_text(f"this is {log}\n", encoding="utf-8")
    (data / "settings.json").write_text("{}", encoding="utf-8")
    save_report(place, data, result, ["You stopped the test"])
    spectra = "Results 28 December.spectra.npz"
    assert names(place) == {ABOUT, result.name, spectra, *logs}
    with ZipFile(place) as zipped:
        zipped.extractall(tmp_path / "there")
    there = tmp_path / "there"
    assert load_profile(there / result.name) == PROFILE
    assert load_spectra(there / result.name).keys() == SPECTRA.keys()
    assert all((there / log).read_text() == f"this is {log}\n" for log in logs)
    assert [p.name for p in place.parent.iterdir()] == [place.name]


def test_without_a_result_it_still_has_the_logs(data: Path, place: Path) -> None:
    with log_to(data / "acousticurve.log"):
        _logger.warning("Shown: FanControl was not found.")
        save_report(place, data, None, ["No results yet"])
    assert names(place) == {ABOUT, "acousticurve.log"}


def test_before_anything_was_written_it_says_what_it_can(
    data: Path, place: Path
) -> None:
    save_report(place, data, data / "gone.json", [])
    assert names(place) == {ABOUT}


def test_the_text_says_what_was_used_and_how_it_ended(data: Path, place: Path) -> None:
    (data / "acousticurve.log.1").write_text(
        "2026-12-27 09:00:00 INFO FanControl 268.0.0.0 answers\n", encoding="utf-8"
    )
    (data / "acousticurve.log").write_text(
        "2026-12-28 09:00:00 INFO FanControl 269.0.0.0 answers\n"
        "2026-12-28 09:00:01 INFO FanControl switched to Quiet.json\n",
        encoding="utf-8",
    )
    result = data / "Results 28 December.json"
    save_profile(PROFILE, {}, result)
    save_report(
        place, data, result, ["The test stopped: the CPU got too hot", "Let it cool."]
    )
    lines = about(place).splitlines()
    assert lines[0].startswith("AcoustiCurve 0.")
    assert lines[1].startswith(("Linux", "Windows"))
    assert lines[2:4] == ["FanControl 269.0.0.0", "Microphone: webcam, shared mode"]
    assert lines[-2:] == ["The test stopped: the CPU got too hot", "Let it cool."]


def test_the_text_finds_the_version_of_fancontrol_as_it_is_logged_now(
    data: Path, place: Path
) -> None:
    (data / "acousticurve.log").write_text(
        "2026-12-28 09:00:00 INFO Connected to FanControl 271.0.0.0\n"
        "2026-12-28 09:00:01 INFO FanControl switched to Quiet.json\n",
        encoding="utf-8",
    )
    save_report(place, data, None, [])
    assert about(place).splitlines()[2] == "FanControl 271.0.0.0"


def test_the_text_names_neither_the_user_nor_a_folder(
    data: Path, place: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("USERNAME", "Zoë Tester")
    said = r"Could not write C:\Users\Zoë Tester\Apps\x.json for Zoë Tester."
    save_report(place, data, None, [said])
    assert "Could not write x.json for <user>." in about(place)
    assert "Zoë" not in about(place) and "Users" not in about(place)


def test_a_damaged_result_is_sent_as_it_is(data: Path, place: Path) -> None:
    result = data / "Results 28 December.json"
    result.write_text("{ half of", encoding="utf-8")
    save_report(place, data, result, [])
    assert names(place) == {ABOUT, result.name}
    assert "Microphone" not in about(place)


def test_a_place_that_cannot_be_written_is_an_error_and_leaves_nothing(
    data: Path, place: Path
) -> None:
    with pytest.raises(OSError):
        save_report(place.parent / "not there" / place.name, data, None, [])
    place.mkdir()
    (place / "something").touch()
    with pytest.raises(OSError):
        save_report(place, data, None, [])
    assert [p.name for p in place.parent.iterdir()] == [place.name]


def test_an_older_report_of_that_name_is_replaced(data: Path, place: Path) -> None:
    place.write_text("an old one", encoding="utf-8")
    save_report(place, data, None, ["new"])
    assert about(place).endswith("new\n")
