"""The names of new results."""

import json
from pathlib import Path

import pytest
from cooling_results import CHECKED
from test_ui_real import result

from acousticurve.measure.cooling_store import save_cooling
from acousticurve.ui.free_name import free_path
from acousticurve.ui.own_config import OWN_CONFIGS, OwnConfigs
from acousticurve.ui.real import real_services


def test_a_name_is_taken_once(tmp_path: Path) -> None:
    names: list[str] = []
    for _ in range(3):
        path = free_path(tmp_path, "Cooling 1 May")
        path.write_text("{}", encoding="utf-8")
        names.append(path.name)
    assert names == [
        "Cooling 1 May.json",
        "Cooling 1 May (2).json",
        "Cooling 1 May (3).json",
    ]


def test_a_deleted_test_keeps_its_name(tmp_path: Path) -> None:
    """Else the curves of the old one would count as made from the new one."""
    services = real_services(tmp_path)
    cooling = services.cooling
    assert cooling is not None
    sound = services.save_profile(result("2026-05-01T09:00"), None)
    test = cooling.save(CHECKED, None)
    config = tmp_path / "AcoustiCurve quiet.json"
    config.write_text("{}", encoding="utf-8")
    OwnConfigs(tmp_path / OWN_CONFIGS).remember(config, None, sound.name, test.name)
    sound.unlink()
    test.unlink()
    new_sound = services.save_profile(result("2026-05-01T15:00"), None)
    new_test = cooling.save(CHECKED, None)
    assert new_sound.name == "Results 1 May (2).json"
    assert new_test.stem == f"{test.stem} (2)"


@pytest.mark.parametrize("who", ["names", "opened", "cooling", "damaged"])
def test_whoever_mentions_it(tmp_path: Path, who: str) -> None:
    name = "Results 1 May.json"
    saved = tmp_path / "saved-results.json"
    if who == "names":
        text = json.dumps({"names": {name: "Old case"}, "opened": {}})
        saved.write_text(text, encoding="utf-8")
    if who == "opened":
        text = json.dumps({"names": {}, "opened": {"sound": name}}, indent=2)
        saved.write_text(text, encoding="utf-8")
    if who == "cooling":
        path = tmp_path / "Cooling 2 May.json"
        save_cooling(CHECKED, path)
        data = json.loads(path.read_text(encoding="utf-8"))
        text = json.dumps({**data, "sound_file": name})
        path.write_text(text, encoding="utf-8")
    if who == "damaged":
        text = f'{{"a": {{"sound": "{name}", "cool'
        (tmp_path / "own-configs (damaged).json").write_text(text, encoding="utf-8")
    assert free_path(tmp_path, "Results 1 May").name == "Results 1 May (2).json"
    assert free_path(tmp_path, "Results 1 Ma").name == "Results 1 Ma.json"


def test_a_file_that_cannot_be_read_does_not_stop_a_save(tmp_path: Path) -> None:
    (tmp_path / "strange.json").mkdir()
    assert free_path(tmp_path, "Results 1 May").name == "Results 1 May.json"
