import json
import os
from datetime import date
from pathlib import Path

import pytest

from acousticurve.curves.plan import CurveError
from acousticurve.curves.save import save_beside

DAY = date(2026, 12, 29)
NAME = "AcoustiCurve quiet (29 December)"
CONFIG: dict[str, object] = {"FanControl": {"Controls": [{"NickName": "Lüfter"}]}}


@pytest.fixture
def own(tmp_path: Path) -> Path:
    """The user's, beside FanControl's own settings."""
    (tmp_path / "CACHE").write_text('{"CurrentConfigFileName": "mine.json"}')
    path = tmp_path / "mine.json"
    path.write_text("{}")
    return path


def test_the_new_config_is_saved_beside_the_users_own(own: Path) -> None:
    before = {path: path.read_bytes() for path in own.parent.iterdir()}
    place = save_beside(own, CONFIG, DAY)
    assert place == own.parent / f"{NAME}.json"
    assert json.loads(place.read_text(encoding="utf-8")) == CONFIG
    assert {path: path.read_bytes() for path in before} == before
    assert {*own.parent.iterdir()} == {*before, place}


def test_a_name_is_never_used_twice(own: Path) -> None:
    first = save_beside(own, CONFIG, DAY)
    # Windows does not tell capitals apart.
    first = first.rename(first.with_name(first.name.upper()))
    second = save_beside(own, {}, DAY)
    third = save_beside(own, {}, DAY)
    assert (second.name, third.name) == (f"{NAME} 2.json", f"{NAME} 3.json")
    assert json.loads(first.read_text(encoding="utf-8")) == CONFIG


@pytest.mark.parametrize("fails", ["fsync", "rename"])
def test_a_save_that_fails_leaves_nothing_behind(
    own: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    def fail(*args: object) -> None:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(os if fails == "fsync" else Path, fails, fail)
    before = {*own.parent.iterdir()}
    with pytest.raises(CurveError, match="could not be saved in"):
        save_beside(own, CONFIG, DAY)
    assert {*own.parent.iterdir()} == before


def test_what_a_crash_left_is_not_in_the_way(own: Path) -> None:
    (own.parent / f"{NAME}.tmp").write_text("{ half")
    assert save_beside(own, CONFIG, DAY).name == f"{NAME}.json"


def test_a_folder_that_is_gone_gives_a_plain_message(tmp_path: Path) -> None:
    with pytest.raises(CurveError, match="could not be saved"):
        save_beside(tmp_path / "gone" / "mine.json", CONFIG, DAY)
