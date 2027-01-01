"""Which config is the user's own, once one of the app's is in use."""

import json
from datetime import date
from pathlib import Path

import pytest

from acousticurve.curves.save import save_beside
from acousticurve.ui import own_config
from acousticurve.ui.own_config import OwnConfigs, Used


@pytest.fixture
def mine(tmp_path: Path) -> Path:
    path = tmp_path / "Configurations" / "Mine.json"
    path.parent.mkdir()
    path.write_text("{}", encoding="utf-8")
    return path


def saved_beside(own: Path) -> Path:
    return save_beside(own, {}, date(2026, 12, 29))


def test_a_config_of_the_user_is_their_own(mine: Path, tmp_path: Path) -> None:
    configs = OwnConfigs(tmp_path / "own.json")
    assert configs.look(mine) == Used(mine, "Mine")


def test_the_original_is_known_after_a_restart(mine: Path, tmp_path: Path) -> None:
    ours = saved_beside(mine)
    OwnConfigs(tmp_path / "own.json").remember(ours, mine)
    known = Used(mine, "Mine", "AcoustiCurve quiet (29 December)")
    assert OwnConfigs(tmp_path / "own.json").look(ours) == known


def test_each_config_has_its_own_original(mine: Path, tmp_path: Path) -> None:
    gaming = mine.with_name("Gaming.json")
    gaming.write_text("{}", encoding="utf-8")
    configs = OwnConfigs(tmp_path / "own.json")
    first, second = saved_beside(mine), saved_beside(gaming)
    configs.remember(first, mine)
    configs.remember(second, gaming)
    assert configs.look(first).own == "Mine"
    assert configs.look(second).own == "Gaming"


@pytest.mark.parametrize("why", ["never told", "damaged", "strange", "odd", "deleted"])
def test_an_unknown_original_is_not_guessed(
    mine: Path, tmp_path: Path, why: str
) -> None:
    record = tmp_path / "own.json"
    ours = saved_beside(mine)
    if why != "never told":
        OwnConfigs(record).remember(ours, mine)
    if why == "damaged":
        record.write_text("{", encoding="utf-8")
    if why == "strange":
        record.write_text('{"a": 1}', encoding="utf-8")
    if why == "odd":
        text = record.read_text(encoding="utf-8")
        record.write_text(text.replace(json.dumps(str(mine)), "1"), encoding="utf-8")
    if why == "deleted":
        mine.unlink()
    unknown = Used(ours, "", "AcoustiCurve quiet (29 December)")
    assert OwnConfigs(record).look(ours) == unknown


def test_a_name_that_is_used_again_loses_its_old_original(
    mine: Path, tmp_path: Path
) -> None:
    configs = OwnConfigs(tmp_path / "own.json")
    ours = saved_beside(mine)
    configs.remember(ours, mine, "Results 1.json", "Cooling 2.json")
    configs.remember(ours, None, "Results 3.json", "Cooling 4.json")
    assert configs.look(ours).own == ""
    assert configs.made_from(ours) == ("Results 3.json", "Cooling 4.json")


def test_both_tests_of_a_config_are_known_after_a_restart(
    mine: Path, tmp_path: Path
) -> None:
    record = tmp_path / "own.json"
    ours, other = saved_beside(mine), saved_beside(mine)
    configs = OwnConfigs(record)
    configs.remember(ours, mine, "Results 1.json", "Cooling 2.json")
    configs.remember(other, None, "Results 3.json")
    again = OwnConfigs(record)
    assert again.made_from(ours) == ("Results 1.json", "Cooling 2.json")
    assert again.look(ours).own == "Mine"
    assert again.made_from(other) == ("Results 3.json", "")
    assert again.look(other).own == "", "nobody knows it"
    assert again.made_from(mine) == ("", "")


def test_the_file_of_an_older_version_still_counts(mine: Path, tmp_path: Path) -> None:
    record = tmp_path / "own.json"
    ours, other = saved_beside(mine), saved_beside(mine)
    OwnConfigs(record).remember(ours, mine)
    key = next(iter(json.loads(record.read_text(encoding="utf-8"))))
    record.write_text(json.dumps({key: str(mine)}), encoding="utf-8")
    configs = OwnConfigs(record)
    assert configs.look(ours).own == "Mine" and configs.made_from(ours) == ("", "")
    configs.remember(other, mine, "Results 1.json", "Cooling 2.json")
    assert OwnConfigs(record).look(ours).own == "Mine", "the others stay"


def test_all_saved_configs_that_still_exist_are_listed(
    mine: Path, tmp_path: Path
) -> None:
    record = tmp_path / "own.json"
    first, second, gone = (saved_beside(mine) for _ in range(3))
    configs = OwnConfigs(record)
    assert configs.saved() == []
    configs.remember(first, mine)
    configs.remember(second, None, "Results 1.json", "Cooling 2.json")
    configs.remember(gone, mine)
    gone.unlink()
    assert configs.saved() == OwnConfigs(record).saved() == [first, second]


def test_they_keep_their_capitals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record of an older version only has names as Windows compares them."""

    def as_windows(path: Path) -> str:
        return str(path).lower()

    monkeypatch.setattr(own_config, "_key", as_windows)
    monkeypatch.chdir(tmp_path)
    old, new = Path("AcoustiCurve quiet.json"), Path("AcoustiCurve quiet (2).json")
    for path in (old, new):
        path.write_text("{}", encoding="utf-8")
    record = Path("own.json")
    record.write_text(json.dumps({str(old).lower(): "Mine.json"}), encoding="utf-8")
    OwnConfigs(record).remember(new, None)
    assert OwnConfigs(record).saved() == [old, new]


def test_a_record_that_cannot_be_written_counts_until_the_app_ends(
    mine: Path, tmp_path: Path
) -> None:
    ours = saved_beside(mine)
    configs = OwnConfigs(tmp_path)  # a folder
    configs.remember(ours, mine)
    assert configs.look(ours).own == "Mine"
