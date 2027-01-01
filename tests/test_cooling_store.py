import json
import os
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
    TemperatureLog,
)
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.measure.cooling_store import load_cooling, save_cooling

RESULT = CoolingResult(
    plan=CoolingTestPlan(
        ("/control/1", "/control/2"), (("cpu", "ram"), ("gpu",)), (20.0, 50.0), 60, 300
    ),
    fans={"/control/1": "Front", "/control/2": "Exhaust"},
    names={
        "/amdcpu/0/temperature/2": "Core (Tctl/Tdie)",
        "/gpu/0": "GPU Core",
        "/lpc/0": "Board",
    },
    limits={"/amdcpu/0/temperature/2": 85.0, "/gpu/0": 80.5},
    steps=[
        CoolingStep(
            ("cpu", "ram"),
            {"/control/1": 100.0, "/control/2": 25.0},
            {"/amdcpu/0/temperature/2": 71.25, "/gpu/0": 40.0},
            True,
            {"cpu": 141.5, "gpu": 22.0},
            fan="/control/2",
            asked=20.0,
            power_change="own",
            part=1,
        ),
        CoolingStep(
            ("gpu",), {"/control/1": 50.0}, {"/gpu/0": 66.0}, False, steady=False
        ),
    ],
    everyday=TemperatureLog(
        1.0,
        {"/gpu/0": np.array([35.0, 35.5, 36.0])},
        {"gpu": np.array([20.0, np.nan, 21.0])},
    ),
    load_rises=[TemperatureLog(1.0, {"/gpu/0": np.array([36.0, 50.0])})],
    left_out=[
        LeftOutStep(("gpu",), "/control/2", 20.0, "too-warm", "/gpu/0"),
        LeftOutStep(("cpu", "ram"), "/control/1", 50.0, "no-change"),
    ],
    notes=["Exhaust at 25%: left out"],
    own_names={"/lpc/0": "Temperature #3"},
)


def same(one: TemperatureLog, other: TemperatureLog) -> bool:
    return (
        one.interval_s == other.interval_s
        and one.values.keys() == other.values.keys()
        and all(np.array_equal(one.values[k], other.values[k]) for k in one.values)
        and one.power_w.keys() == other.power_w.keys()
        and all(
            np.array_equal(one.power_w[k], other.power_w[k], equal_nan=True)
            for k in one.power_w
        )
    )


def test_result_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "result.cooling.json"
    save_cooling(RESULT, path)
    loaded = load_cooling(path)
    assert loaded.plan == RESULT.plan
    assert loaded.left_out == RESULT.left_out
    assert loaded.fans == RESULT.fans
    assert loaded.names == RESULT.names
    assert loaded.limits == RESULT.limits
    assert loaded.steps == RESULT.steps
    assert loaded.notes == RESULT.notes
    assert "NaN" not in path.read_text(encoding="utf-8")
    assert same(loaded.everyday, RESULT.everyday)
    assert len(loaded.load_rises) == 1
    assert same(loaded.load_rises[0], RESULT.load_rises[0])
    assert [p.name for p in tmp_path.iterdir()] == ["result.cooling.json"]


def test_what_all_fans_did_together_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    plan = CoolingTestPlan.quick(("/control/1", "/control/2"))
    speeds = {"/control/1": 60.0, "/control/2": 30.0}
    left = LeftOutStep(
        ("gpu",), "/control/2", 40, "too-warm", "/gpu/0", speeds, 78.5, 2
    )
    save_cooling(replace(RESULT, plan=plan, left_out=[left]), path)
    loaded = load_cooling(path)
    assert loaded.plan == plan and loaded.plan.shared == (80, 60)
    (found,) = loaded.left_out
    assert (found.percents, found.reached_c, found.part) == (speeds, 78.5, 2)


def test_a_file_from_before_fans_were_slowed_together_still_loads(
    tmp_path: Path,
) -> None:
    path = tmp_path / "result.json"
    save_cooling(RESULT, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["plan"][0]["shared"]
    for left in data["left_out"]:
        del left["percents"], left["reached_c"], left["part"]
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_cooling(path)
    assert loaded.plan == RESULT.plan and not loaded.plan.slows_together
    assert loaded.left_out == RESULT.left_out


def test_a_crash_while_saving_leaves_the_file_from_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "result.json"
    save_cooling(RESULT, path)

    def lose_power(descriptor: int) -> None:
        raise OSError("the power went")

    monkeypatch.setattr(os, "fsync", lose_power)
    with pytest.raises(OSError, match="power"):
        save_cooling(replace(RESULT, notes=["new"]), path)
    assert load_cooling(path).notes == RESULT.notes
    monkeypatch.undo()
    save_cooling(replace(RESULT, notes=["new"]), path)
    assert load_cooling(path).notes == ["new"]


def test_other_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"format_version": 3}), encoding="utf-8")
    with pytest.raises(ValueError, match="version 3"):
        load_cooling(path)


def version_1(notes: list[str]) -> str:
    """As the first version of the app wrote it."""
    step = {
        "loads": ["cpu"],
        "percents": [
            {"identifier": "/control/1", "value": 100.0},
            {"identifier": "/control/2", "value": 25.0},
        ],
        "temperatures": [{"identifier": "/gpu/0", "value": 40.0}],
        "settled": True,
        "power_w": [{"identifier": "cpu", "value": 141.5}],
        "steady": True,
    }
    log = {
        "interval_s": 1.0,
        "sensors": [{"identifier": "/gpu/0", "celsius": [35.0]}],
        "power": list[object](),
    }
    return json.dumps(
        {
            "format_version": 1,
            "temperatures": [
                {"identifier": "/gpu/0", "name": "GPU Core", "limit_c": 80.5}
            ],
            "steps": [step],
            "everyday": [log],
            "load_rises": [log],
            "notes": notes,
        }
    )


def test_files_of_version_1_still_load(tmp_path: Path) -> None:
    path = tmp_path / "old.json"
    path.write_text(version_1([]), encoding="utf-8")
    loaded = load_cooling(path)
    assert loaded.steps[0].percents == {"/control/1": 100.0, "/control/2": 25.0}
    assert (loaded.steps[0].fan, loaded.steps[0].asked) == ("/control/2", 25)
    assert loaded.plan == CoolingTestPlan(("/control/1", "/control/2"), (("cpu",),))


def test_an_old_file_of_a_stopped_test_may_miss_loads(tmp_path: Path) -> None:
    path = tmp_path / "old.json"
    path.write_text(version_1(["The test ended early. Stopped."]), encoding="utf-8")
    assert set(load_cooling(path).plan.loads) == set(CoolingTestPlan.loads)


@pytest.mark.parametrize(
    ("good", "bad"),
    [
        ('"cpu"', '"disk"'),
        ("36.0, 50.0", '36.0, "warm"'),
        ("36.0, 50.0", "36.0, true"),
        ('"settled": true', '"settled": 1'),
        ('"everyday"', '"weekend"'),
        ("20.0, null", '20.0, "off"'),
        ('"identifier": "gpu", "value"', '"identifier": "ram", "value"'),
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


def test_what_was_checked_and_how_a_step_was_measured(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    step = MeasuredStep(
        ("cpu",),
        {"/control/1": 40.0, "/control/2": 0.0},
        {"/gpu/0": 66.0},
        True,
        shares={"cpu": 0.7, "ram": 0.0},
        rpm={"/control/1": 610.0, "Some Card GPU Fan 1": 1200.0},
        others={"/control/3": 55.0},
        pauses=True,
    )
    result = replace(
        RESULT,
        steps=[step, *RESULT.steps],
        checks=[step],
        checked={"/control/1": 40.0, "/control/2": 65.0},
        load_shares={"cpu": 0.7, "ram": 0.0},
    )
    save_cooling(result, path)
    loaded = load_cooling(path)
    assert loaded.steps == result.steps and loaded.checks == result.checks
    assert loaded.checked == result.checked and loaded.load_shares == result.load_shares


def test_a_file_that_does_not_say_how_the_load_was_lowered_is_an_older_one(
    tmp_path: Path,
) -> None:
    path = tmp_path / "result.json"
    step = MeasuredStep(("cpu",), {}, {}, True, shares={"cpu": 0.5}, pauses=True)
    save_cooling(replace(RESULT, steps=[step]), path)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    del data["steps"][0]["measured"]["pauses"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_cooling(path).steps == [replace(step, pauses=False)]


def test_files_from_before_the_check_still_load(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    save_cooling(RESULT, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    for new in ("checks", "checked", "load_shares", "has_gpu"):
        del data[new]
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_cooling(path)
    assert loaded.steps == RESULT.steps
    assert (loaded.checks, loaded.checked, loaded.load_shares) == ([], {}, {})
    assert loaded.has_gpu is None


def test_what_was_known_of_the_maximums_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "cooling.json"
    each: list[dict[str, float] | None] = [None, {}, {"/gpu/0": 93.0}]
    for known in each:
        save_cooling(replace(RESULT, maximums=known), path)
        assert load_cooling(path).maximums == known
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["maximums"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_cooling(path).maximums is None, "a file from before this"


def test_whether_the_speeds_use_the_limits_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    save_cooling(replace(RESULT, up_to_limits=True), path)
    assert load_cooling(path).up_to_limits
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["up_to_limits"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert not load_cooling(path).up_to_limits, "a file from before this"


def test_the_file_of_the_sound_test_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    when = "2026-12-28T14:32:05"
    saved = replace(RESULT, sound_file="Results 28 December.json", measured=when)
    save_cooling(saved, path)
    assert load_cooling(path).measured == when
    assert load_cooling(path).sound_file == "Results 28 December.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["sound_file"], data["measured"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_cooling(path).sound_file == "", "a file from before this"
    assert load_cooling(path).measured == ""


@pytest.mark.parametrize("has_gpu", [True, False, None])
def test_whether_there_is_a_gpu_is_kept(tmp_path: Path, has_gpu: bool | None) -> None:
    path = tmp_path / "result.json"
    save_cooling(replace(RESULT, has_gpu=has_gpu), path)
    assert load_cooling(path).has_gpu is has_gpu
    text = path.read_text(encoding="utf-8")
    kept = f'"has_gpu": {json.dumps(has_gpu)}'
    path.write_text(text.replace(kept, '"has_gpu": "yes"'), encoding="utf-8")
    with pytest.raises(ValueError, match="has_gpu"):
        load_cooling(path)
