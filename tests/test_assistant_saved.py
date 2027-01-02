"""Saved results as an assistant gets them, against what the window says of them."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from demo_states import session_in

from acousticurve.assistant import saved
from acousticurve.assistant.protocol import RefusedError, plain
from acousticurve.measure.cooling_model import FewCores
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.profile.store import load_profile
from acousticurve.ui.demo import DemoSession, example_result
from acousticurve.ui.demo import DemoState as State
from acousticurve.ui.results import results_page

pytestmark = pytest.mark.usefixtures("clockwork")

SOUND = "Results 28 December"


def left_by(state: State, folder: Path) -> Path:
    """The files of the demo, which has them before it starts."""
    session = DemoSession(folder, state)
    cooling = vars(session)["_pc"].cooling.latest
    if cooling is not None:
        save_cooling(cooling.result, folder / "Cooling 29 December.json")
    session.close()
    return folder


def fan(result: dict[str, object], name: str) -> dict[str, object]:
    fans = result["fans"]
    assert isinstance(fans, list)
    return next(one for one in fans if one["name"] == name)


def test_a_sound_test_reads_as_in_the_window(tmp_path: Path) -> None:
    left_by("results", tmp_path)
    found = saved.sound_result(tmp_path, None, values=False)
    page = results_page(load_profile(tmp_path / f"{SOUND}.json"), date.today())
    assert (found["name"], found["title"]) == (SOUND, page.title)
    fans = found["fans"]
    assert isinstance(fans, list)
    texts = {one["title"]: one["text"] for one in fans}
    assert texts == {row.title: row.text for row in page.rows}


def test_hums_come_as_numbers(tmp_path: Path) -> None:
    left_by("results", tmp_path)
    rear = fan(saved.sound_result(tmp_path, None, values=False), "Rear exhaust")
    assert rear["verdict"] == "hums"
    assert rear["hums"] == [
        {"from_percent": 45, "to_percent": 55, "from_rpm": 675, "to_rpm": 825}
    ]
    assert "speeds" not in rear, "only when it is asked for"


def test_every_speed_says_whether_noise_masked_it(tmp_path: Path) -> None:
    left_by("results", tmp_path)
    rear = fan(saved.sound_result(tmp_path, None, values=True), "Rear exhaust")
    speeds = rear["speeds"]
    assert isinstance(speeds, list)
    measured = next(f for f in example_result().profile.fans if f.name == rear["name"])
    assert [one["percent"] for one in speeds] == [s.percent for s in measured.steps]
    assert [one["masked_by_background_noise"] for one in speeds] == [
        s.at_background for s in measured.steps
    ]
    assert [one["percent"] for one in speeds if one["hums"]] == [45, 50, 55]
    assert {one["estimated_dba"] for one in speeds} == {None}, "no calibration file"


def test_dba_is_called_estimated_and_only_there_with_a_calibration(
    tmp_path: Path,
) -> None:
    without = saved.sound_result(left_by("results", tmp_path), None, values=False)[
        "about_dba"
    ]
    assert "calibration file" in str(without)
    found = saved.sound_result(left_by("calibrated", tmp_path), None, values=True)
    assert found["about_dba"] == "Estimated."
    speeds = fan(found, "Rear exhaust")["speeds"]
    assert isinstance(speeds, list)
    assert all(isinstance(one["estimated_dba"], float) for one in speeds)


def test_a_cooling_test_tells_what_was_measured(tmp_path: Path) -> None:
    left_by("curves", tmp_path)
    found = saved.cooling_result(tmp_path, None, values=True)
    assert found["finished"] is True and found["new_speeds_tried_together"] is True
    assert found["test"] == "quick"
    steps = found["steps"]
    assert isinstance(steps, list)
    assert [one["all_new_speeds_together"] for one in steps][-1] is True
    fans = found["fans"]
    assert isinstance(fans, list) and all(one["text"] for one in fans)
    warmer = [part for one in fans for part in one["warmer"]]
    assert warmer and all("with_the_other_fans_at_percent" in part for part in warmer)


def test_a_few_busy_cores_are_told_with_their_numbers(tmp_path: Path) -> None:
    left_by("curves", tmp_path)
    path = tmp_path / "Cooling 29 December.json"
    result = load_cooling(path)
    few = result.few_cores
    assert few is not None and few.sensors
    sensor = few.sensors[0]

    def told(now: FewCores | None) -> object:
        save_cooling(replace(result, few_cores=now), path)
        return saved.cooling_result(tmp_path, None, values=False)["a_few_busy_cores"]

    found = told(few)
    assert isinstance(found, dict)
    assert (found["busy_cores"], found["text"]) == (4, "")
    assert found["hotter_than_with_all_cores_busy_by_c"] == 5
    hot = told(FewCores(few.loads, 4, few.sensors, too_hot=sensor, reached_c=88.2))
    assert isinstance(hot, dict)
    assert hot["stopped_before_it_was_as_hot_as_it_gets"] is True
    assert "can't prevent that" in str(hot["text"])
    lower = result.limits[sensor] - 4
    raised = told(FewCores(few.loads, 4, few.sensors, too_hot=sensor, reached_c=lower))
    assert isinstance(raised, dict)
    assert raised["new_speeds_confirmed_for_this"] is False
    assert "only confirmed for all cores" in str(raised["text"])
    assert "does not get hotter" in str(told(FewCores(few.loads)))
    assert told(None) == "Not tested."


def test_a_lowered_load_is_told_by_part(tmp_path: Path) -> None:
    left_by("curves", tmp_path)
    path = tmp_path / "Cooling 29 December.json"
    result = load_cooling(path)
    whole = saved.cooling_result(tmp_path, None, values=False)
    assert whole["load_percent"] == {"cpu": 100, "gpu": 100, "ram": 100}
    assert whole["less_load"] == ""
    sensor = next(iter(result.limits))
    save_cooling(
        replace(
            result, load_shares={"cpu": 1.0, "gpu": 0.35, "ram": 0.0}, gpu_sensor=sensor
        ),
        path,
    )
    less = saved.cooling_result(tmp_path, None, values=False)
    assert less["load_percent"] == {"cpu": 100, "gpu": 35, "ram": 0}
    assert less["less_load"] == "35% of the GPU load and no RAM load"
    limits = less["limits"]
    assert isinstance(limits, list)
    named = next(one for one in limits if one["id"] == sensor)
    assert named["part"] == "GPU", "as the person said"


def test_an_unfinished_cooling_test_has_no_answer_yet(tmp_path: Path) -> None:
    session_in("cooling-stopped", tmp_path).close()
    found = saved.cooling_result(tmp_path, None, values=False)
    assert found["finished"] is False
    assert found["title"] == "The test is not finished" and found["text"]


def test_everything_can_be_sent(tmp_path: Path) -> None:
    left_by("curves", tmp_path)
    for found in (
        saved.list_results(tmp_path),
        saved.sound_result(tmp_path, None, values=True),
        saved.cooling_result(tmp_path, None, values=True),
        saved.known_fans(tmp_path),
        saved.known_temperatures(tmp_path),
    ):
        json.dumps(plain(found), allow_nan=False)


def test_the_newest_comes_first(tmp_path: Path) -> None:
    left_by("results", tmp_path)
    data = json.loads((tmp_path / f"{SOUND}.json").read_text("utf-8"))
    for name, at in (
        ("Results 1 May", "2020-05-01T10:00"),
        ("Results 2", "2999-01-01"),
    ):
        text = json.dumps({**data, "measured": at})
        (tmp_path / f"{name}.json").write_text(text, "utf-8")
    listed = saved.list_results(tmp_path)["results"]
    assert isinstance(listed, list)
    assert [one["name"] for one in listed] == ["Results 2", SOUND, "Results 1 May"]
    assert saved.sound_result(tmp_path, None, values=False)["name"] == "Results 2"
    named = saved.sound_result(tmp_path, "Results 1 May", values=False)
    assert named["measured"] == "2020-05-01 10:00"


@pytest.mark.parametrize(
    "name", ["../secret", "settings", "/etc/passwd", "Results 28 December.json", ""]
)
def test_a_name_only_leads_to_a_result(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    left_by("results", folder)
    (tmp_path / "secret.json").write_text("{}", "utf-8")
    (folder / "settings.json").write_text("{}", "utf-8")
    with pytest.raises(RefusedError, match="list_results"):
        saved.sound_result(folder, name, values=False)


def test_without_results_it_says_so(tmp_path: Path) -> None:
    assert saved.list_results(tmp_path) == {"results": []}
    assert saved.list_results(tmp_path / "none") == {"results": []}
    with pytest.raises(RefusedError, match="no saved result of a sound test"):
        saved.sound_result(tmp_path, None, values=False)
    with pytest.raises(RefusedError, match="no saved result of a cooling test"):
        saved.cooling_result(tmp_path, None, values=False)


@pytest.mark.parametrize("text", ["", "{", "[]", '{"format_version": 99}'])
def test_a_damaged_result_is_told(tmp_path: Path, text: str) -> None:
    (tmp_path / "Results 1 May.json").write_text(text, "utf-8")
    (tmp_path / "Cooling 1 May.json").write_text(text, "utf-8")
    saved.list_results(tmp_path)
    with pytest.raises(RefusedError):
        saved.sound_result(tmp_path, None, values=False)
    with pytest.raises(RefusedError):
        saved.cooling_result(tmp_path, None, values=False)


@pytest.mark.parametrize("at", ["2026-12-01T10:00:00+00:00", "0001-01-01T00:00+14:00"])
def test_a_time_with_a_time_zone_is_sorted_with_the_others(
    tmp_path: Path, at: str
) -> None:
    left_by("curves", tmp_path)
    data = json.loads((tmp_path / f"{SOUND}.json").read_text("utf-8"))
    text = json.dumps({**data, "measured": at})
    (tmp_path / "Results elsewhere.json").write_text(text, "utf-8")
    listed = saved.list_results(tmp_path)["results"]
    assert isinstance(listed, list)
    assert SOUND in [one["name"] for one in listed]
    assert all("+" not in one["measured"] for one in listed)
    assert saved.sound_result(tmp_path, None, values=False)["fans"]


def test_a_time_with_a_time_zone_is_told_in_that_of_the_pc(tmp_path: Path) -> None:
    left_by("results", tmp_path)
    here = datetime(2026, 12, 1, 10, 0)
    data = json.loads((tmp_path / f"{SOUND}.json").read_text("utf-8"))
    at = here.astimezone(timezone(timedelta(hours=-7))).isoformat()
    text = json.dumps({**data, "measured": at})
    (tmp_path / "Results elsewhere.json").write_text(text, "utf-8")
    found = saved.sound_result(tmp_path, "Results elsewhere", values=False)
    assert found["measured"] == "2026-12-01 10:00"


def test_why_a_file_cannot_be_read_is_told_without_its_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The folder is often below that of the Windows user, so it has their name."""

    def locked(path: Path) -> object:
        raise PermissionError(13, "Permission denied", str(path))

    left_by("curves", tmp_path)
    monkeypatch.setattr(saved, "load_profile", locked)
    monkeypatch.setattr(saved, "load_cooling", locked)
    for read in (saved.sound_result, saved.cooling_result):
        with pytest.raises(RefusedError, match="Permission denied") as why:
            read(tmp_path, None, values=False)
        assert str(tmp_path) not in str(why.value)
    for look in (saved.known_fans, saved.known_temperatures):
        with pytest.raises(RefusedError, match="Permission denied") as why:
            look(tmp_path)
        assert str(tmp_path) not in str(why.value)
    assert tmp_path.name in caplog.text
