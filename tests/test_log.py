import logging
import os
import runpy
from collections.abc import Iterator
from pathlib import Path

import pytest

from acousticurve.log import clean, log_to

USER = "Zoë Tester"
_logger = logging.getLogger("acousticurve.somewhere")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    home = tmp_path / USER
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("USERNAME", USER)
    yield home


def test_an_exception_from_the_users_folder_does_not_name_the_user(home: Path) -> None:
    script = home / "My apps" / "broken.py"
    script.parent.mkdir()
    script.write_text("open(__file__ + '.missing')", encoding="utf-8")
    log = home / "acousticurve.log"
    with log_to(log):
        try:
            runpy.run_path(str(script))
        except OSError as error:
            _logger.exception("It failed for %s", USER)
            _logger.warning("%s, %r, %s", error, error, script.as_uri())
    text = log.read_text(encoding="utf-8")
    assert "FileNotFoundError" in text and "broken.py.missing" in text
    assert "Traceback" in text and "line 1" in text
    for private in (USER, "Zo%C3%AB", str(home.parent), home.parent.as_posix()):
        assert private not in text


@pytest.mark.parametrize(
    ("line", "cleaned"),
    [
        (r'File "C:\Users\Bo Li\App\_internal\a.py", line 3', 'File "a.py", line 3'),
        (r"No such file: 'C:\\Users\\Bo Li\\x.json'", "No such file: 'x.json'"),
        ("file:///C:/Users/Bo%20Li/App/qml/Main.qml:96:5: bad", "Main.qml:96:5: bad"),
        (r"C:\Users\BOLI~1\AppData\Local\Temp\y.tmp is in use", "y.tmp is in use"),
        (r"'D:\Bo\a.json' -> 'D:\Bo\b.json'", "'a.json' -> 'b.json'"),
        (r"\\server\bo\z.json is gone", "z.json is gone"),
        ("/lpc/it8689e/0/control/1 at 25 %", "/lpc/it8689e/0/control/1 at 25 %"),
        ("See https://example.org/a/b", "See https://example.org/a/b"),
        ("CPU 45 °C, 09:12:33", "CPU 45 °C, 09:12:33"),
    ],
)
def test_a_path_becomes_its_file_name(line: str, cleaned: str) -> None:
    assert clean(line) == cleaned


@pytest.mark.usefixtures("home")
def test_a_device_named_after_the_user() -> None:
    assert clean("Microphone (zoë tester's Buds)") == "Microphone (<user>'s Buds)"


def test_a_log_that_cannot_be_written_disturbs_nobody(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    for impossible in (tmp_path, tmp_path / "missing" / "a.log"):
        with log_to(impossible):
            _logger.warning("Nobody reads this")
    assert capfd.readouterr() == ("", "")


def test_the_log_stays_small_and_goes_on_after_a_restart(tmp_path: Path) -> None:
    log = tmp_path / "a.log"
    for start in range(3):
        with log_to(log, most_bytes=2000):
            for number in range(20):
                _logger.info("Start %d, line %d", start, number)
    assert "Start 2, line 19" in log.read_text(encoding="utf-8")
    assert len(os.listdir(tmp_path)) == 2
    assert all(file.stat().st_size <= 2000 for file in tmp_path.iterdir())


def test_nothing_is_left_behind(tmp_path: Path) -> None:
    root = logging.getLogger()
    before = root.level, [*root.handlers]
    with log_to(tmp_path / "a.log"):
        pass
    assert (root.level, [*root.handlers]) == before
