"""The page about the recorded sensors, with a whole session behind it."""

import threading
from collections.abc import Iterator
from pathlib import Path
from queue import SimpleQueue
from typing import override

import pytest
from test_ui_session import FakeLink, Rig

from acousticurve.assistant.live import status
from acousticurve.fancontrol.model import FanControlError, Readings
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.report import save_report
from acousticurve.sensors.recorder import Recorder
from acousticurve.sensors.style import Style
from acousticurve.settings import Settings, load_settings, save_settings
from acousticurve.ui import recording as recording_module
from acousticurve.ui.fans import Fans
from acousticurve.ui.pages import Message
from acousticurve.ui.worker import Action, Worker


def look() -> list[Sensor]:
    return [Sensor("/amdcpu/0/temperature/2", "Temperature", "Tctl", "", 50.0)]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    rig = Rig(tmp_path)
    rig.connected()
    yield rig
    rig.session.close()


def recorder(rig: Rig) -> Recorder:
    return rig.session._recording.recorder


def recorded(rig: Rig) -> None:
    """Switched on, with a reading in the file."""
    rig.session.show("recording")
    rig.session.record_sensors(True)
    recorder(rig).hear(look())
    assert recorder(rig).save()


def file(tmp_path: Path) -> Path:
    return tmp_path / "sensors.sqlite3"


def test_it_is_off_until_people_switch_it_on(rig: Rig, tmp_path: Path) -> None:
    rig.session.show("recording")
    page = rig.session.recording_page()
    assert (page.on, page.has_data, page.can_change) == (False, False, False)
    assert page.kept == "Nothing recorded yet."
    rig.session.record_sensors(False)
    assert not file(tmp_path).exists()


def test_the_choice_is_remembered(rig: Rig, tmp_path: Path) -> None:
    recorded(rig)
    rig.until(lambda: load_settings(tmp_path / "settings.json").recording)
    rig.session.close()
    again = Rig(tmp_path)
    again.session.start()
    assert again.session.recording_page().on
    again.session.record_sensors(False)
    again.until(lambda: not load_settings(tmp_path / "settings.json").recording)
    again.session.close()


def test_it_says_that_it_works(rig: Rig) -> None:
    recorded(rig)
    page = rig.session.recording_page()
    assert page.message == Message("good", "Recording.", "1 sensors, once a second.")
    assert " MB, since " in page.kept
    assert page.has_data and page.can_change


def test_it_leads_back_to_where_people_were(rig: Rig) -> None:
    rig.session.show("fans")
    rig.session.show("recording")
    rig.session.show("settings")
    rig.session.back()
    assert rig.session.page == "fans"


def test_exporting_and_deleting(rig: Rig, tmp_path: Path) -> None:
    recorded(rig)
    place = tmp_path / "Sensors.csv"
    rig.session.export_sensors(place)
    assert rig.session.recording_page().exporting
    rig.until(lambda: not rig.session.recording_page().exporting)
    page = rig.session.recording_page()
    assert page.news == Message("good", "Exported.", "Sensors.csv has 1 rows.")
    assert page.file == str(place)
    rig.session.delete_sensors()
    assert rig.session.recording_page().has_data, "nobody asked for it"
    rig.session.ask_to_delete(True)
    assert rig.session.recording_page().asks_delete
    rig.session.delete_sensors()
    rig.until(lambda: rig.session.recording_page().news is not None)
    page = rig.session.recording_page()
    assert page.news is not None and page.news.fact == "Deleted."
    assert not page.has_data and not page.asks_delete


def test_an_export_that_fails_says_why(rig: Rig, tmp_path: Path) -> None:
    recorded(rig)
    rig.session.export_sensors(tmp_path / "none" / "Sensors.csv")
    rig.until(lambda: rig.session.recording_page().news is not None)
    news = rig.session.recording_page().news
    assert news is not None and (news.mark, news.fact) == ("problem", "Not exported.")


def test_a_test_stops_an_export_and_keeps_recording(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    began = threading.Event()

    def export(
        _: Path, place: Path, period: str, stopped: threading.Event, *, style: Style
    ) -> int:
        began.set()
        assert stopped.wait(10)
        raise recording_module.StoppedError("The export was stopped.")

    monkeypatch.setattr(recording_module, "export_csv", export)
    recorded(rig)
    rig.session.export_sensors(tmp_path / "Sensors.csv")
    rig.until(began.is_set)
    rig.listen()
    rig.session.show("test")
    rig.session.start_test()
    rig.until(lambda: rig.session.testing)
    rig.session.show("recording")
    assert rig.session.page == "recording"
    rig.until(lambda: rig.session.recording_page().news is not None)
    page = rig.session.recording_page()
    assert page.news == Message("unknown", "", "The export was stopped.")
    assert page.on and not page.can_change
    assert page.waits == "Export and Delete are available again after the test."
    rig.session.ask_to_delete(True)
    assert not rig.session.recording_page().asks_delete


def test_it_starts_when_fancontrol_comes_after_the_app(tmp_path: Path) -> None:
    save_settings(Settings(recording=True), tmp_path / "settings.json")
    rig = Rig(tmp_path)
    rig.connect_error = FanControlError("FanControl isn't running.")
    rig.session.start()
    rig.until(lambda: rig.session.status().lamp == "lost")
    rig.connect_error = None
    rig.ahead_s += 20
    rig.until(lambda: rig.session.status().lamp == "own")
    rig.session.close()


def test_every_page_says_that_recording_has_stopped(rig: Rig) -> None:
    recorded(rig)
    assert rig.session.recording_alert == ""
    recorder(rig)._free_bytes = lambda folder: 0
    recorder(rig).look()
    rig.session.show("fans")
    rig.until(lambda: rig.session.recording_alert == "Recording stopped")
    rig.session.record_sensors(False)
    assert rig.session.recording_alert == ""


def test_the_file_can_be_written_as_windows_has_it(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.session.show("recording")
    assert rig.session.recording_page().numbers == ""
    monkeypatch.setattr(
        rig.session._recording, "_style_of_this_pc", lambda: Style(",", ";")
    )
    recorded(rig)
    recorder(rig).look()
    rig.session.show("fans")
    rig.session.show("recording")
    assert "45,3" in rig.session.recording_page().numbers
    for point, expected in ((False, "50,0"), (True, "50.0")):
        rig.session.choose_point(point)
        assert rig.session.recording_page().point is point
        rig.session.export_sensors(tmp_path / "Sensors.csv")
        rig.until(lambda: not rig.session.recording_page().exporting)
        text = (tmp_path / "Sensors.csv").read_text(encoding="utf-8-sig")
        assert text.strip().endswith(expected)


@pytest.mark.parametrize("on", [True, False])
def test_it_goes_on_when_fancontrol_is_back(rig: Rig, on: bool) -> None:
    """Only then, as else nothing needs FanControl."""
    rig.session.record_sensors(on)
    rig.link.broken = True
    rig.ahead_s += 2
    rig.until(lambda: rig.session.status().lamp == "lost")
    rig.link.broken = False
    connects = rig.connects
    for _ in range(20):
        rig.ahead_s += 10
        rig.session.pump()
    if on:
        rig.until(lambda: rig.session.status().lamp == "own")
    else:
        assert rig.connects == connects


@pytest.mark.parametrize(
    ("steadily", "answer_s", "least", "most"),
    [
        (True, 0.3, 28, 31),
        (True, 1.0, 14, 16),
        (True, 2.5, 8, 9),
        (False, 0.3, 21, 24),
        (False, 2.5, 8, 9),
    ],
)
def test_a_quick_answer_costs_no_reading_and_a_slow_one_gets_a_pause(
    steadily: bool, answer_s: float, least: int, most: int
) -> None:
    now, asked = [100.0], list[float]()

    class SlowLink(FakeLink):
        @override
        def read(self) -> Readings:
            asked.append(now[0])
            now[0] += answer_s
            return super().read()

    inbox = SimpleQueue[Action]()
    link = SlowLink()
    fans = Fans(lambda told: link, Worker("fans", inbox), lambda: now[0])
    fans.connect()
    inbox.get(timeout=10)()
    while now[0] < 130:
        fans.ask_for_readings(steadily=steadily)
        if fans._reading:
            inbox.get(timeout=10)()
        now[0] += 0.05
    assert least <= len(asked) <= most


def test_assistants_see_only_whether_it_works(rig: Rig) -> None:
    recorded(rig)
    assert status(rig.session)["sensor_recording"] == {
        "on": True,
        "text": "Recording. 1 sensors, once a second.",
    }


def test_a_report_never_holds_the_recording(tmp_path: Path) -> None:
    file(tmp_path).write_bytes(b"what was recorded")
    place = tmp_path / "out" / "report.zip"
    place.parent.mkdir()
    save_report(place, tmp_path, None, [])
    assert b"sensors.sqlite3" not in place.read_bytes()
