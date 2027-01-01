"""FanControl's file that says which config it starts with."""

import json
from pathlib import Path

import pytest

from acousticurve.fancontrol.model import FanControlError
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


def test_another_fancontrol_may_note_something_else(tmp_path: Path) -> None:
    assert written(tmp_path, "{}") is None


@pytest.mark.parametrize("content", ["", "{"])
def test_a_file_that_is_being_written_can_be_read_later(
    tmp_path: Path, content: str
) -> None:
    with pytest.raises(FanControlError):
        written(tmp_path, content)


def test_a_file_that_another_program_has_for_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = Path.read_text

    def refuse(path: Path, encoding: str | None = None) -> str:
        # Only this file: threads of other tests may still read theirs.
        if path.name == "CACHE":
            raise PermissionError(13, "in use")
        return read(path, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", refuse)
    with pytest.raises(FanControlError, match="in use"):
        noted_config(tmp_path)


def test_there_is_no_such_file(tmp_path: Path) -> None:
    assert noted_config(tmp_path) is None
