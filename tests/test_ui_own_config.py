"""Which config is the user's own, once one of the app's is in use."""

from datetime import date
from pathlib import Path

import pytest

from acousticurve.curves.save import save_beside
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


@pytest.mark.parametrize("why", ["never told", "damaged", "strange", "deleted"])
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
    if why == "deleted":
        mine.unlink()
    unknown = Used(ours, "", "AcoustiCurve quiet (29 December)")
    assert OwnConfigs(record).look(ours) == unknown


def test_a_name_that_is_used_again_loses_its_old_original(
    mine: Path, tmp_path: Path
) -> None:
    configs = OwnConfigs(tmp_path / "own.json")
    ours = saved_beside(mine)
    configs.remember(ours, mine)
    configs.remember(ours, None)
    assert configs.look(ours).own == ""


def test_a_record_that_cannot_be_written_counts_until_the_app_ends(
    mine: Path, tmp_path: Path
) -> None:
    ours = saved_beside(mine)
    configs = OwnConfigs(tmp_path)  # a folder
    configs.remember(ours, mine)
    assert configs.look(ours).own == "Mine"
