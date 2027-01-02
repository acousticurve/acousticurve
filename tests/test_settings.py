from pathlib import Path

import pytest

from acousticurve.assistant.folder import is_allowed
from acousticurve.fancontrol.model import NotPump
from acousticurve.settings import Settings, UpdateState, load_settings, save_settings


def test_keeps_what_was_saved(tmp_path: Path) -> None:
    path = tmp_path / "data" / "settings.json"
    settings = Settings(
        "fahrenheit",
        "mic.txt",
        "dark",
        water_cooled=True,
        water_fans=("a",),
        not_pumps=(NotPump("b", "Pump Fan", turned=True),),
        has_gpu=False,
        assistants=True,
        level="high",
        part_limits={"CPU": 87},
        maximums={"Some card": 90},
        recording=True,
        updates=UpdateState(
            False, "2026-12-28T11:00", "2026-12-27T10:00", "0.1.3", "https://x", "0.1.2"
        ),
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
    path.write_text(
        '{"calibration_file": "mic.txt", "not_pumps": ["p", null, {"identifier": "p"}, '
        '{"identifier": "q", "name": "Pump", "turned": 1}, '
        '{"identifier": "r", "name": "Pump", "turned": false}]}'
    )
    assert load_settings(path) == Settings(
        calibration_file="mic.txt", not_pumps=(NotPump("r", "Pump", turned=False),)
    )
    path.write_text('{"calibration_file": "mic.txt", "water_cooled": "yes"}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"calibration_file": "mic.txt", "has_gpu": 1}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"calibration_file": "mic.txt", "assistants": "false"}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text(
        '{"calibration_file": "mic.txt", "level": "hot", "part_limits": {"CPU": true, '
        '"GPU": 80, "RAM": 6.5}, "maximums": {"A": "95", "B": 95, "C": NaN}}'
    )
    assert load_settings(path) == Settings(
        calibration_file="mic.txt", part_limits={"GPU": 80}, maximums={"B": 95}
    )
    long = "1" + "0" * 400, "1" + "0" * 5000, "1e999"
    for number in long:
        path.write_text(
            f'{{"calibration_file": "mic.txt", "part_limits": {{"CPU": {number}, '
            f'"GPU": 80}}, "maximums": {{"A": {number}}}}}'
        )
        assert load_settings(path) == Settings(
            calibration_file="mic.txt", part_limits={"GPU": 80}
        )
    path.write_text('{"calibration_file": "mic.txt", "part_limits": 7, "maximums": []}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
    path.write_text('{"temperature_unit": "celsius", "calibration_file": 7}')
    assert load_settings(path) == Settings(temperature_unit="celsius")


@pytest.mark.parametrize("allowed", [True, False])
def test_the_server_reads_the_same_setting(tmp_path: Path, allowed: bool) -> None:
    assert not is_allowed(tmp_path), "nobody has turned it on"
    save_settings(Settings(assistants=allowed), tmp_path / "settings.json")
    assert is_allowed(tmp_path) == allowed


@pytest.mark.parametrize("text", ["", "[]", '{"assistants": 1}', "[" * 100_000])
def test_a_damaged_file_lets_no_assistant_in(tmp_path: Path, text: str) -> None:
    (tmp_path / "settings.json").write_text(text, encoding="utf-8")
    assert not is_allowed(tmp_path)


@pytest.mark.parametrize(
    "value", ['"yes"', "[]", "null", '{"allowed": 1, "looked": 7}']
)
def test_damaged_updates_ask_again(tmp_path: Path, value: str) -> None:
    """Nobody has said yes then, so the app stays offline."""
    path = tmp_path / "settings.json"
    path.write_text(f'{{"calibration_file": "mic.txt", "updates": {value}}}')
    assert load_settings(path) == Settings(calibration_file="mic.txt")
