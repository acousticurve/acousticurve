"""Which config is the user's own, once one of the app's is in use."""

import json
import os
from collections.abc import Mapping
from datetime import date
from pathlib import Path

import pytest
from fake_fancontrol import user_config

from acousticurve.curves.save import save_beside
from acousticurve.ui import own_config
from acousticurve.ui.own_config import OwnConfigs, Used


@pytest.fixture
def mine(tmp_path: Path) -> Path:
    path = tmp_path / "Configurations" / "Mine.json"
    path.parent.mkdir()
    path.write_text("{}", encoding="utf-8")
    return path


def saved_beside(own: Path, config: Mapping[str, object] | None = None) -> Path:
    return save_beside(own, config or {}, date(2026, 12, 29))


def faster(path: Path) -> None:
    """As people change a curve in FanControl, which saves it then."""
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("50,30", "50,80"), encoding="utf-8")


def hold(monkeypatch: pytest.MonkeyPatch, held: Path) -> None:
    """As another program does on Windows, such as a virus scanner."""
    read = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        if path == held:
            raise PermissionError(13, "held")
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


def test_a_config_of_the_user_is_their_own(mine: Path, tmp_path: Path) -> None:
    configs = OwnConfigs(tmp_path / "own.json")
    assert configs.look(mine) == Used(mine, "Mine")


def test_the_original_is_known_after_a_restart(mine: Path, tmp_path: Path) -> None:
    ours = saved_beside(mine)
    OwnConfigs(tmp_path / "own.json").remember(ours, mine)
    known = Used(mine, "Mine", "AcoustiCurve quiet (29 December)")
    assert OwnConfigs(tmp_path / "own.json").look(ours) == known


def test_each_config_has_its_own_original(mine: Path, tmp_path: Path) -> None:
    gaming = mine.with_name("Gaming.json")
    gaming.write_text("{}", encoding="utf-8")
    configs = OwnConfigs(tmp_path / "own.json")
    first, second = saved_beside(mine), saved_beside(gaming)
    configs.remember(first, mine)
    configs.remember(second, gaming)
    assert configs.look(first).own == "Mine"
    assert configs.look(second).own == "Gaming"


@pytest.mark.parametrize("why", ["never told", "damaged", "strange", "odd", "deleted"])
def test_an_unknown_original_is_not_guessed(
    mine: Path, tmp_path: Path, why: str
) -> None:
    record = tmp_path / "own.json"
    ours = saved_beside(mine)
    if why != "never told":
        OwnConfigs(record).remember(ours, mine)
    if why == "damaged":
        record.write_text("{", encoding="utf-8")
    if why == "strange":
        record.write_text('{"a": 1}', encoding="utf-8")
    if why == "odd":
        text = record.read_text(encoding="utf-8")
        record.write_text(text.replace(json.dumps(str(mine)), "1"), encoding="utf-8")
    if why == "deleted":
        mine.unlink()
    unknown = Used(ours, "", "AcoustiCurve quiet (29 December)")
    assert OwnConfigs(record).look(ours) == unknown


def test_a_name_that_is_used_again_loses_its_old_original(
    mine: Path, tmp_path: Path
) -> None:
    configs = OwnConfigs(tmp_path / "own.json")
    ours = saved_beside(mine)
    configs.remember(ours, mine, "Results 1.json", "Cooling 2.json")
    configs.remember(ours, None, "Results 3.json", "Cooling 4.json")
    assert configs.look(ours).own == ""
    assert configs.made_from(ours) == ("Results 3.json", "Cooling 4.json")


def test_both_tests_of_a_config_are_known_after_a_restart(
    mine: Path, tmp_path: Path
) -> None:
    record = tmp_path / "own.json"
    ours, other = saved_beside(mine), saved_beside(mine)
    configs = OwnConfigs(record)
    configs.remember(ours, mine, "Results 1.json", "Cooling 2.json")
    configs.remember(other, None, "Results 3.json")
    again = OwnConfigs(record)
    assert again.made_from(ours) == ("Results 1.json", "Cooling 2.json")
    assert again.look(ours).own == "Mine"
    assert again.made_from(other) == ("Results 3.json", "")
    assert again.look(other).own == "", "nobody knows it"
    assert again.made_from(mine) == ("", "")


def test_the_file_of_an_older_version_still_counts(mine: Path, tmp_path: Path) -> None:
    record = tmp_path / "own.json"
    ours, other = saved_beside(mine), saved_beside(mine)
    OwnConfigs(record).remember(ours, mine)
    key = next(iter(json.loads(record.read_text(encoding="utf-8"))))
    record.write_text(json.dumps({key: str(mine)}), encoding="utf-8")
    configs = OwnConfigs(record)
    assert configs.look(ours).own == "Mine" and configs.made_from(ours) == ("", "")
    configs.remember(other, mine, "Results 1.json", "Cooling 2.json")
    assert OwnConfigs(record).look(ours).own == "Mine", "the others stay"


def test_all_saved_configs_that_still_exist_are_listed(
    mine: Path, tmp_path: Path
) -> None:
    record = tmp_path / "own.json"
    first, second, gone = (saved_beside(mine) for _ in range(3))
    configs = OwnConfigs(record)
    assert configs.saved() == []
    configs.remember(first, mine)
    configs.remember(second, None, "Results 1.json", "Cooling 2.json")
    configs.remember(gone, mine)
    gone.unlink()
    assert configs.saved() == OwnConfigs(record).saved() == [first, second]


def test_they_keep_their_capitals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record of an older version only has names as Windows compares them."""

    def as_windows(path: Path) -> str:
        return str(path).lower()

    monkeypatch.setattr(own_config, "_key", as_windows)
    monkeypatch.chdir(tmp_path)
    old, new = Path("AcoustiCurve quiet.json"), Path("AcoustiCurve quiet (2).json")
    for path in (old, new):
        path.write_text("{}", encoding="utf-8")
    record = Path("own.json")
    record.write_text(json.dumps({str(old).lower(): "Mine.json"}), encoding="utf-8")
    OwnConfigs(record).remember(new, None)
    assert OwnConfigs(record).saved() == [old, new]


def test_a_record_that_cannot_be_written_counts_until_the_app_ends(
    mine: Path, tmp_path: Path
) -> None:
    ours = saved_beside(mine)
    configs = OwnConfigs(tmp_path)  # a folder
    configs.remember(ours, mine)
    assert configs.look(ours).own == "Mine"


def test_a_config_that_people_changed_is_told(mine: Path, tmp_path: Path) -> None:
    record = tmp_path / "own.json"
    ours = saved_beside(mine, user_config())
    configs = OwnConfigs(record)
    configs.remember(ours, mine, "Results 1.json", "Cooling 2.json")
    assert configs.is_changed(ours) is False
    again = json.loads(ours.read_text(encoding="utf-8"))
    again["FanControl"] = dict(reversed(again["FanControl"].items()))
    ours.write_text(json.dumps(again), encoding="utf-8-sig")
    assert OwnConfigs(record).is_changed(ours) is False, "only saved again"
    faster(ours)
    for one in (configs, OwnConfigs(record)):
        assert one.is_changed(ours) is True
        assert one.made_from(ours) == ("Results 1.json", "Cooling 2.json")
        assert one.look(ours).own == "Mine" and one.saved() == [ours]


@pytest.mark.parametrize("why", ["not ours", "older", "later", "deleted", "deep"])
def test_nobody_claims_to_know_whether_it_changed(
    mine: Path, tmp_path: Path, why: str
) -> None:
    record = tmp_path / "own.json"
    ours = saved_beside(mine, user_config())
    OwnConfigs(record).remember(ours, mine)
    made = json.loads(record.read_text(encoding="utf-8"))
    (entry,) = made.values()
    if why == "older":
        del entry["checksum"]
    if why == "later":  # it may compare something else
        entry["checksum"] = f"2{entry['checksum'][1:]}"
    record.write_text(json.dumps(made), encoding="utf-8")
    if why == "deleted":
        ours.unlink()
    if why == "deep":
        ours.write_text("[" * 100_000, encoding="utf-8")
    configs = OwnConfigs(record)
    assert configs.is_changed(mine if why == "not ours" else ours) is None
    assert configs.look(ours).own == "Mine"


def test_a_config_that_cannot_be_read_when_it_is_saved_is_remembered(
    mine: Path, tmp_path: Path
) -> None:
    ours = saved_beside(mine, {"FanControl": 1})
    ours.write_text("{", encoding="utf-8")
    configs = OwnConfigs(tmp_path / "own.json")
    configs.remember(ours, mine)
    assert configs.look(ours).own == "Mine" and configs.is_changed(ours) is None


@pytest.mark.parametrize("how", ["cut", "deep", "a list", "one of them"])
def test_a_damaged_record_is_kept_beside_the_new_one(
    mine: Path, tmp_path: Path, how: str
) -> None:
    record = tmp_path / "own.json"
    first, second, third = (saved_beside(mine) for _ in range(3))
    OwnConfigs(record).remember(first, mine)
    whole = json.loads(record.read_text(encoding="utf-8"))
    damaged = {
        "cut": json.dumps(whole)[:-5],
        "deep": "[" * 100_000,
        "a list": "[]",
        "one of them": json.dumps({**whole, "other.json": {"path": 1}}),
    }[how]
    for number, ours in ((1, second), (2, third)):
        record.write_text(damaged, encoding="utf-8")
        configs = OwnConfigs(record)
        assert len([*tmp_path.glob("own*")]) == number, "nothing is saved yet"
        configs.remember(ours, mine)
        assert OwnConfigs(record).look(ours).own == "Mine"
        configs.remember(ours, mine)
    kept = {path for path in tmp_path.glob("own*") if path != record}
    assert {path.name for path in kept} == {
        "own (damaged).json",
        "own (damaged) (2).json",
    }
    assert {path.read_text(encoding="utf-8") for path in kept} == {damaged}
    known = OwnConfigs(record).look(first).own
    assert known == ("Mine" if how == "one of them" else "")


def test_a_record_that_is_held_is_not_written_over(
    mine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "own.json"
    first, second, third = (saved_beside(mine) for _ in range(3))
    OwnConfigs(record).remember(first, mine)
    before = record.read_bytes()
    with monkeypatch.context() as patch:
        hold(patch, record)
        configs = OwnConfigs(record)
        configs.remember(second, mine)
        assert configs.look(second).own == "Mine"
        assert configs.look(first).own == "", "nobody knows it for now"
    assert record.read_bytes() == before
    assert configs.look(first).own == "Mine", "as soon as it can be read"
    again = OwnConfigs(record)
    assert again.saved() == [first, second] and again.look(second).own == "Mine"
    configs.remember(third, mine)
    assert OwnConfigs(record).saved() == [first, second, third]


def test_a_record_that_could_not_be_written_is_written_later(
    mine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "own.json"
    first, second = saved_beside(mine), saved_beside(mine)
    configs = OwnConfigs(record)
    configs.remember(first, mine)

    def held(path: Path, write: object) -> None:
        raise PermissionError(13, "held")

    with monkeypatch.context() as patch:
        patch.setattr(own_config, "write_whole", held)
        configs.remember(second, mine)
    assert OwnConfigs(record).saved() == [first]
    configs.look(mine)
    assert OwnConfigs(record).saved() == [first, second]


def test_the_sensors_of_the_app_are_known_after_a_restart(
    mine: Path, tmp_path: Path
) -> None:
    record = tmp_path / "own.json"
    ours, older = saved_beside(mine), saved_beside(mine)
    configs = OwnConfigs(record)
    configs.remember(older, mine)
    configs.remember(ours, None, sensors=["Time/CPU (averaged)", "Mix/RAM (hottest)"])
    made = json.loads(record.read_text(encoding="utf-8"))
    del made[os.path.normcase(older)]["sensors"]  # as version 0.1.2 wrote it
    record.write_text(json.dumps(made), encoding="utf-8")
    again = OwnConfigs(record)
    known = ("Time/CPU (averaged)", "Mix/RAM (hottest)")
    assert configs.sensors_of(ours) == again.sensors_of(ours) == known
    assert again.sensors_of(older) == again.sensors_of(mine) == ()
    assert again.look(older).own == "Mine"
