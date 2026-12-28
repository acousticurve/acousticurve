import sys
from pathlib import Path

import pytest

from acousticurve.paths import DataFolderError, data_folder


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    return here


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the packaged program pretends to be."""
    program = tmp_path / "My apps" / "AcoustiCurve"
    program.mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(program / "AcoustiCurve.exe"))
    return program


def test_from_source_it_is_in_the_current_folder(here: Path) -> None:
    assert data_folder() == here / "data"
    assert (here / "data").is_dir()


def test_packaged_it_is_beside_the_program(here: Path, program: Path) -> None:
    assert data_folder() == program / "data"
    assert (program / "data").is_dir()
    assert not (here / "data").exists()


def test_leaves_what_is_there_alone(here: Path) -> None:
    kept = data_folder() / "profile.json"
    kept.write_text("{}", encoding="utf-8")
    assert list(data_folder().iterdir()) == [kept]


def test_says_so_when_it_cannot_be_made(program: Path) -> None:
    (program / "data").write_text("a file in the way", encoding="utf-8")
    with pytest.raises(DataFolderError) as caught:
        data_folder()
    assert str(program / "data") in str(caught.value)
    assert "\n" not in str(caught.value)


def test_says_so_when_it_cannot_be_written(
    program: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (program / "data").mkdir()

    def refuse(path: Path, mode: int = 0o666, exist_ok: bool = True) -> None:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "touch", refuse)
    with pytest.raises(DataFolderError, match="cannot save"):
        data_folder()
