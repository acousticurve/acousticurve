"""Saving a report, as the window asks for it."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest
from demo_states import session_in, until

from acousticurve.report import ABOUT
from acousticurve.ui.demo import DemoPc, demo_services, example_result
from acousticurve.ui.services import SavedResult
from acousticurve.ui.session import Session

pytestmark = pytest.mark.usefixtures("clockwork")

RESULT = {"Results 28 December.json", "Results 28 December.spectra.npz"}

type Reach = Callable[[str], Session]


@pytest.fixture
def reach(tmp_path: Path) -> Iterator[Reach]:
    sessions: list[Session] = []

    def go(state: str) -> Session:
        (tmp_path / "acousticurve.log").write_text("a line\n", encoding="utf-8")
        sessions.append(session_in(state, tmp_path))
        return sessions[-1]

    yield go
    for session in sessions:
        session.close()


def save(session: Session, place: Path) -> None:
    session.save_report(place)
    until(session, lambda: session.report_panel().state != "saving")


def inside(place: Path) -> tuple[set[str], str]:
    with ZipFile(place) as zipped:
        return {*zipped.namelist()} - {ABOUT}, zipped.read(ABOUT).decode()


def test_says_what_is_in_it_before_anything_is_saved(
    reach: Reach, tmp_path: Path
) -> None:
    session = reach("results")
    before = {*tmp_path.iterdir()}
    session.open_report()
    panel = session.report_panel()
    assert (panel.state, panel.title) == ("open", "Save a report")
    assert "never sends it itself" in panel.text and "no audio" in panel.note
    assert [part.split(":")[0] for part in panel.parts] == [
        "The result you are viewing",
        "Logs",
        "The names of your fans, microphone and FanControl config.",
    ]
    assert panel.name.startswith("AcoustiCurve report ")
    assert panel.name.endswith(".zip")
    assert {*tmp_path.iterdir()} == before
    session.close_report()
    assert session.report_panel().state == "closed"


def test_says_when_the_temperatures_are_in_it(reach: Reach) -> None:
    session = reach("results")
    session.open_report()
    assert "the temperatures during the test" in session.report_panel().parts[0]
    session.close_report()
    session.show("settings")
    session.open_report()
    assert "the temperatures during the test" in session.report_panel().parts[0]


def test_says_when_a_cooling_test_is_in_it(reach: Reach) -> None:
    session = reach("cooling-results")
    session.open_report()
    parts = session.report_panel().parts
    assert any(part.startswith("Your latest cooling test:") for part in parts)
    session = reach("results")
    session.open_report()
    assert not any("cooling" in part for part in session.report_panel().parts)


def test_an_older_result_has_none(tmp_path: Path) -> None:
    result = example_result()
    older = replace(result, profile=replace(result.profile, temperatures=None))
    pc = DemoPc(latest=SavedResult(older, tmp_path / "Results 27 December.json"))
    session = Session(demo_services(tmp_path, pc=pc), pc.clock)
    session.start()
    until(session, lambda: session.results_page().rows != ())
    session.open_report()
    assert not any("temperatures d" in p for p in session.report_panel().parts)
    session.close()


def test_a_finished_test(reach: Reach, tmp_path: Path) -> None:
    session = reach("results")
    session.open_report()
    save(session, tmp_path / "a.zip")
    panel = session.report_panel()
    assert (panel.state, panel.title) == ("saved", f"Saved in {tmp_path.name}")
    assert panel.file == str(tmp_path / "a.zip")
    files, about = inside(tmp_path / "a.zip")
    assert files == RESULT | {"acousticurve.log"}
    page = session.results_page()
    assert page.title in about
    assert page.loudest and page.loudest in about


@pytest.mark.parametrize("state", ["ended", "ended-microphone", "stopped"])
def test_an_unfinished_test(reach: Reach, tmp_path: Path, state: str) -> None:
    session = reach(state)
    until(session, lambda: session.results_page().saved_file is not None)
    session.open_report()
    save(session, tmp_path / "a.zip")
    files, about = inside(tmp_path / "a.zip")
    assert files == RESULT | {"acousticurve.log"}
    page = session.results_page()
    assert page.title in about and page.messages[0].text in about


def test_a_test_that_measured_nothing_has_the_logs(
    reach: Reach, tmp_path: Path
) -> None:
    session = reach("stopped-early")
    session.open_report()
    assert not any("result" in part for part in session.report_panel().parts)
    save(session, tmp_path / "a.zip")
    files, about = inside(tmp_path / "a.zip")
    assert files == {"acousticurve.log"}
    assert "Nothing was measured." in about


@pytest.mark.parametrize("state", ["no-fancontrol", "settings"])
def test_from_settings_without_any_result(
    reach: Reach, tmp_path: Path, state: str
) -> None:
    session = reach(state)
    session.show("settings")
    session.open_report()
    save(session, tmp_path / "a.zip")
    assert inside(tmp_path / "a.zip")[0] == {"acousticurve.log"}


def test_from_settings_with_the_latest_result(reach: Reach, tmp_path: Path) -> None:
    session = reach("results")
    session.show("settings")
    session.open_report()
    assert session.report_panel().parts[0].startswith("Your latest result")
    save(session, tmp_path / "a.zip")
    assert inside(tmp_path / "a.zip")[0] >= RESULT


def test_a_failed_save_says_so_and_can_be_tried_elsewhere(
    reach: Reach, tmp_path: Path
) -> None:
    session = reach("results")
    session.open_report()
    save(session, tmp_path / "USB stick" / "a.zip")
    panel = session.report_panel()
    assert (panel.state, panel.title) == ("failed", "The report was not saved")
    assert "to USB stick" in panel.text and str(tmp_path) not in panel.text
    save(session, tmp_path / panel.name)
    assert session.report_panel().state == "saved"


def test_closing_the_panel_while_it_saves_does_not_bring_it_back(
    reach: Reach, tmp_path: Path
) -> None:
    session = reach("results")
    session.open_report()
    session.save_report(tmp_path / "a.zip")
    session.close_report()
    until(session, (tmp_path / "a.zip").exists)
    session.pump()
    assert session.report_panel().state == "closed"


def test_not_during_a_test(reach: Reach) -> None:
    session = reach("running")
    session.open_report()
    assert session.report_panel().state == "closed"
