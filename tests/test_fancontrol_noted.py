"""FanControl's file that says which config it starts with."""

import json
from pathlib import Path

import pytest

from acousticurve.fancontrol.noted import noted_config


def written(folder: Path, content: str) -> Path | None:
    (folder / "Configurations").mkdir()
    (folder / "Configurations" / "CACHE").write_text(content, encoding="utf-8")
    return noted_config(folder)


def test_a_config_in_a_folder_of_ones_own(tmp_path: Path) -> None:
    mine = tmp_path / "mine"
    noted = {"CurrentConfigFileName": "quiet.json", "CustomConfigFolder": str(mine)}
    assert written(tmp_path, json.dumps(noted)) == mine / "quiet.json"


@pytest.mark.parametrize("folder", [{}, {"CustomConfigFolder": None}])
def test_a_config_in_fancontrols_own_folder(
    tmp_path: Path, folder: dict[str, object]
) -> None:
    noted = {"CurrentConfigFileName": "userConfig.json", **folder}
    there = tmp_path / "Configurations" / "userConfig.json"
    assert written(tmp_path, json.dumps(noted)) == there


@pytest.mark.parametrize("content", ["", "{", "[]", "{}"])
def test_nobody_can_tell(tmp_path: Path, content: str) -> None:
    assert written(tmp_path, content) is None


def test_there_is_no_such_file(tmp_path: Path) -> None:
    assert noted_config(tmp_path) is None
