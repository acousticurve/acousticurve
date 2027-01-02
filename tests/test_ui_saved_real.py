"""The page Saved results with the real list of files and the real comparison."""

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
import test_ui_session
from cooling_results import CHECKED
from test_ui_saved import NEW_SOUND, OLD_SOUND, SavedRig, counted
from test_ui_session import FakeLink

from acousticurve.fancontrol.model import Readings
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.measure.model import SoundTestResult
from acousticurve.profile.store import load_profile, save_profile
from acousticurve.ui import real, real_cooling
from acousticurve.ui.comparison import Comparison
from acousticurve.ui.fans import Found
from acousticurve.ui.fit import fit_of
from acousticurve.ui.library import DataFolder
from acousticurve.ui.own_config import OWN_CONFIGS, OwnConfigs
from acousticurve.ui.services import SavedCooling, SavedResult

__all__ = ("counted",)


@pytest.fixture
def rig(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, counted: None
) -> Iterator[SavedRig]:
    configs = tmp_path / OWN_CONFIGS

    def library() -> DataFolder:
        return DataFolder(tmp_path, lambda: OwnConfigs(configs))

    monkeypatch.setattr(test_ui_session, "DemoLibrary", library)
    sounds: list[tuple[SoundTestResult, str, str]] = [
        (OLD_SOUND, "Results 3 April", "2026-04-03T09:05"),
        (NEW_SOUND, "Results 9 July", "2026-07-09T18:30"),
    ]
    for result, name, measured in sounds:
        profile = replace(result.profile, measured=measured)
        save_profile(profile, result.spectra, tmp_path / f"{name}.json")
        cooling = replace(CHECKED, sound_file=f"{name}.json", measured=measured)
        save_cooling(cooling, tmp_path / f"{name.replace('Results', 'Cooling')}.json")
    config = tmp_path / "AcoustiCurve quiet (3 April).json"
    config.write_text("{}", encoding="utf-8")
    OwnConfigs(configs).remember(
        config, None, "Results 3 April.json", "Cooling 3 April.json"
    )
    rig = SavedRig(tmp_path)
    newest = tmp_path / "Results 9 July.json"
    rig.latest = SavedResult(replace(NEW_SOUND, profile=load_profile(newest)), newest)
    path = tmp_path / "Cooling 9 July.json"
    rig.latest_cooling = SavedCooling(load_cooling(path), path, datetime.now().date())
    yield rig
    rig.let_go.set()
    rig.session.close()


def test_files_are_listed_named_opened_and_remembered(rig: SavedRig) -> None:
    rig.open_page()
    session = rig.session
    page = session.saved_page()
    assert {row.kind for row in page.rows} == {"Sound test", "Cooling test", "Curves"}
    assert len(page.rows) == 5
    key = "Cooling 3 April.json"
    session.rename_entry(key, "Old case")
    rig.settle()
    rig.open_entry(key)
    assert session.page == "cooling"
    line = session.opened_line()
    assert line is not None and "Old case" in line.text
    again = DataFolder(rig.folder, lambda: OwnConfigs(rig.folder / OWN_CONFIGS))
    assert again.opened() == ("Results 3 April.json", key)
    session.open_newest()
    rig.settle()
    assert again.opened() == ("", "")


@pytest.mark.parametrize("gone", [True, False])
def test_a_file_that_cannot_be_opened_is_named_for_people(
    rig: SavedRig, caplog: pytest.LogCaptureFixture, *, gone: bool
) -> None:
    rig.open_page()
    path = rig.folder / "Results 3 April.json"
    rig.choose(path.name)
    if gone:
        path.unlink()
    else:
        path.write_text("{", encoding="utf-8")
    rig.session.open_entry(path.name)
    rig.settle()
    news = rig.session.saved_page().news
    assert news is not None and news.fact == "This result could not be opened."
    assert path.name in news.text
    assert "Errno" not in news.text and "went wrong" not in news.text
    assert "Traceback" not in caplog.text


class _Now:
    def __init__(self) -> None:
        link = FakeLink()
        shown = link.temperatures()
        names = CHECKED.names
        self.found: Found | None = Found(
            link,
            [
                replace(f, name=CHECKED.fans[f.identifier])
                for f in link.fans()
                if f.identifier in CHECKED.fans
            ],
            [],
            [replace(t, name=names.get(t.identifier, t.name)) for t in shown],
            [],
            [],
            fahrenheit=False,
        )
        self.readings: Readings | None = None


def _with_rpm(result: CoolingResult) -> CoolingResult:
    """At 10 RPM for each percent."""
    steps = [
        MeasuredStep(
            one.loads,
            one.percents,
            one.temperatures,
            one.settled,
            rpm={fan: 10 * percent for fan, percent in one.percents.items()},
        )
        for one in result.steps
    ]
    return replace(result, steps=tuple(steps))


@pytest.mark.parametrize(
    ("rpm", "answer"), [(800.0, "fits"), (830.0, "fits"), (1100.0, "check")]
)
def test_half_a_minute_of_steady_readings_tells_the_fans(
    rpm: float, answer: str
) -> None:
    now = _Now()
    seconds = 0.0
    comparison = Comparison(fit_of, now, lambda: seconds)
    result = SavedCooling(_with_rpm(CHECKED), Path("Cooling 1 May.json"))
    answers: list[str] = []
    for _ in range(40):
        now.readings = Readings({"a": rpm, "b": 800.0}, {"a": 80.0, "b": 80.0}, {})
        comparison.look()
        fit = comparison.of(result, None)
        assert fit is not None
        answers.append(fit.answer)
        seconds += 1
    assert answers[:25] == ["cannot-tell"] * 25, "a fan may still be changing"
    assert answers[-1] == answer


@pytest.mark.parametrize("content", [b"[" * 200_000, b"{", b"\xff\xfe"])
def test_one_strange_file_does_not_hide_the_newest(
    tmp_path: Path, content: bytes
) -> None:
    for name in ("Results 9 July", "Cooling 9 July"):
        (tmp_path / f"{name}.json").write_bytes(content)
    (tmp_path / "Results 8 July.json").mkdir()
    save_profile(NEW_SOUND.profile, {}, tmp_path / "Results 3 April.json")
    cooled = replace(CHECKED, measured="2026-04-03T10:00")
    save_cooling(cooled, tmp_path / "Cooling 3 April.json")
    sound, cooling = real._load_latest(tmp_path), real_cooling._load_latest(tmp_path)
    assert sound is not None and sound.path.name == "Results 3 April.json"
    assert cooling is not None and cooling.path.name == "Cooling 3 April.json"


def test_a_cooling_test_keeps_its_time_when_its_file_is_copied(tmp_path: Path) -> None:
    services = real_cooling.real_cooling(tmp_path, tmp_path, lambda: tmp_path / "x")
    before = datetime.now().replace(microsecond=0)
    path = services.save(CHECKED, None)
    os.utime(path, (1, 1))
    older = replace(CHECKED, measured="2026-05-01T10:00")
    save_cooling(older, tmp_path / "Cooling 1 May.json")
    found = services.load_latest()
    assert found is not None and found.path == path
    assert found.saved is not None and found.measured == found.saved.date()
    assert before <= found.saved <= datetime.now()
