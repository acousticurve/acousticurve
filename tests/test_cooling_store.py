import json
from pathlib import Path

import numpy as np
import pytest

from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    TemperatureLog,
)
from acousticurve.measure.cooling_store import load_cooling, save_cooling

RESULT = CoolingResult(
    names={"/amdcpu/0/temperature/2": "Core (Tctl/Tdie)", "/gpu/0": "GPU Core"},
    limits={"/amdcpu/0/temperature/2": 85.0, "/gpu/0": 80.5},
    steps=[
        CoolingStep(
            ("cpu", "ram"),
            {"/control/1": 100.0, "/control/2": 25.0},
            {"/amdcpu/0/temperature/2": 71.25, "/gpu/0": 40.0},
            True,
        ),
        CoolingStep(("gpu",), {"/control/1": 50.0}, {"/gpu/0": 66.0}, False),
    ],
    everyday=TemperatureLog(1.0, {"/gpu/0": np.array([35.0, 35.5, 36.0])}),
    load_rises=[TemperatureLog(1.0, {"/gpu/0": np.array([36.0, 50.0])})],
)


def same(one: TemperatureLog, other: TemperatureLog) -> bool:
    return (
        one.interval_s == other.interval_s
        and one.values.keys() == other.values.keys()
        and all(np.array_equal(one.values[k], other.values[k]) for k in one.values)
    )


def test_result_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "result.cooling.json"
    save_cooling(RESULT, path)
    loaded = load_cooling(path)
    assert loaded.names == RESULT.names
    assert loaded.limits == RESULT.limits
    assert loaded.steps == RESULT.steps
    assert same(loaded.everyday, RESULT.everyday)
    assert len(loaded.load_rises) == 1
    assert same(loaded.load_rises[0], RESULT.load_rises[0])
    assert [p.name for p in tmp_path.iterdir()] == ["result.cooling.json"]


def test_other_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"format_version": 2}), encoding="utf-8")
    with pytest.raises(ValueError, match="version 2"):
        load_cooling(path)


@pytest.mark.parametrize(
    ("good", "bad"),
    [
        ('"cpu"', '"disk"'),
        ("36.0, 50.0", '36.0, "warm"'),
        ("36.0, 50.0", "36.0, true"),
        ('"settled": true', '"settled": 1'),
        ('"everyday"', '"weekend"'),
    ],
)
def test_damaged_result_is_refused(tmp_path: Path, good: str, bad: str) -> None:
    path = tmp_path / "result.json"
    save_cooling(RESULT, path)
    text = path.read_text(encoding="utf-8")
    assert good in text
    path.write_text(text.replace(good, bad), encoding="utf-8")
    with pytest.raises(ValueError, match=r"result\.json"):
        load_cooling(path)
