from pathlib import Path

import pytest

from acousticurve.settings import Settings, load_settings, save_settings


def test_keeps_what_was_saved(tmp_path: Path) -> None:
    path = tmp_path / "data" / "settings.json"
    settings = Settings(
        "fahrenheit",
        "mic.txt",
        "dark",
        water_cooled=True,
        water_fans=("a",),
        has_gpu=False,
    )
    save_settings(settings, path)
    assert load_settings(path) == settings
    assert [p.name for p in path.parent.iterdir()] == ["settings.json"]


def test_missing_file_gives_the_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "none.json") == Settings()


@pytest.mark.parametrize("text", ["", "{", "[]", "null", "\udcff", '"text"'])
def test_damaged_file_gives_the_defaults(tmp_path: Path, text: str) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    assert load_settings(path) == Settings()


def test_one_damaged_value_leaves_the_others(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"temperature_unit": "kelvin", "calibration_file": "mic.txt"}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"colours": "pink", "calibration_file": "mic.txt"}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"calibration_file": "mic.txt", "water_fans": ["a", 7]}')
    assert load_settings(path) == Settings(
        calibration_file="mic.txt", water_fans=("a",)
    )
    path.write_text('{"calibration_file": "mic.txt", "water_fans": 7}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"calibration_file": "mic.txt", "water_cooled": "yes"}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"calibration_file": "mic.txt", "has_gpu": 1}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"temperature_unit": "celsius", "calibration_file": 7}')
    assert load_settings(path) == Settings(temperature_unit="celsius")
