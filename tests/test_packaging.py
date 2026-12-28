import runpy
import sys
from pathlib import Path

import pytest

from acousticurve import cli

ENTRY = Path(__file__).parents[1] / "packaging" / "entry_window.py"


@pytest.mark.parametrize(
    ("given", "passed_on"),
    [
        (["--watchdog", "state.json"], ["--watchdog", "state.json"]),
        (["--restore", "state.json"], ["--restore", "state.json"]),
        (["--load", "cpu", "1", "5"], ["--load", "cpu", "1", "5"]),
        (["analyse", "sweep.csv"], []),
        ([], []),
    ],
)
def test_the_window_program_is_also_its_own_helper(
    monkeypatch: pytest.MonkeyPatch, given: list[str], passed_on: list[str]
) -> None:
    seen: list[list[str]] = []

    def main(arguments: list[str]) -> int:
        seen.append(arguments)
        return 0

    monkeypatch.setattr(cli, "main", main)
    monkeypatch.setattr(sys, "argv", ["AcoustiCurve.exe", *given])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ENTRY), run_name="__main__")
    assert ended.value.code == 0
    assert seen == [passed_on]
