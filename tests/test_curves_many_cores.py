"""A made-up PC whose CPU reports each core. Its results come from a simulation."""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from exported import curves_of, missing, sensors_of
from planned import never_slower, percents
from test_curves_samples import FRONT, profile, sound

from acousticurve.curves import fewer
from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import identifier
from acousticurve.curves.export import export_config
from acousticurve.curves.fewer import with_fewer_cards
from acousticurve.curves.plan import CurvePlan
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.cooling_store import load_cooling
from acousticurve.profile.store import Profile

LOUD_DB = (-44.3, -48.6, -46.9, -42.6)
"""At full speed, of each fan. The first and the last hum."""


@pytest.fixture(scope="module")
def result() -> CoolingResult:
    return load_cooling(Path(__file__).parent / "data" / "many-cores.json")


@pytest.fixture(scope="module")
def sounds(result: CoolingResult) -> Profile:
    fans = [
        replace(
            sound(FRONT, loud=loud, bad=[(65, 70)] if at in (0, 3) else ()),
            identifier=fan,
            name=result.fans[fan],
        )
        for at, (fan, loud) in enumerate(zip(result.fans, LOUD_DB, strict=True))
    ]
    return profile(*fans)


@pytest.fixture(scope="module")
def plan(sounds: Profile, result: CoolingResult) -> CurvePlan:
    return build_plan(sounds, result, {})


def cards(plan: CurvePlan) -> int:
    return len(plan.curves) + len(plan.sensors)


def saved(
    plan: CurvePlan, result: CoolingResult, base: Mapping[str, object] | None = None
) -> dict[str, object]:
    nothing: list[object] = []
    own = {
        "FanControl": {
            "Controls": [{"Identifier": fan} for fan in result.fans],
            "FanCurves": nothing,
            "CustomSensors": nothing,
        }
    }
    return export_config(plan, base or own, {**result.names, **result.fans}).config


def faster_under_load(plan: CurvePlan, config: Mapping[str, object]) -> float:
    """Percent, by which the shared curves speed up a fan at most: at the temperatures
    that are expected under full load, and in a warmer room. config: has averages that
    the plan uses."""
    made = with_fewer_cards(plan)
    by = [0.0]
    for warmer in range(6):
        warm = dict.fromkeys(plan.names, 30.0)
        for one in plan.temperatures:
            if one.predicted_c is not None:
                warm |= dict.fromkeys(one.sensors, one.predicted_c + warmer)
        for name, sensor in sensors_of(config).items():
            if name.startswith("Time/"):
                warm[name] = warm[identifier(sensor["SelectedTempSource"])]
        usual, now = percents(plan, warm), percents(made, warm)
        by += [now[fan] - percent for fan, percent in usual.items()]
    return max(by)


def test_cores_share_curves_and_no_fan_gets_slower(plan: CurvePlan) -> None:
    made = with_fewer_cards(plan)
    assert cards(made) < cards(plan)
    assert "CPU (hottest)" in {sensor.name for sensor in made.sensors}
    never_slower(plan, made)


def test_no_fan_gets_faster_under_full_load(
    plan: CurvePlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert faster_under_load(plan, {}) < 1
    monkeypatch.setattr(fewer, "_FASTER", 100.0)
    assert faster_under_load(plan, {}) > 1, "this PC needs the rule"


def test_averages_that_the_config_already_has_change_nothing(
    plan: CurvePlan, sounds: Profile, result: CoolingResult
) -> None:
    """Of the user, or of an earlier config of the app."""
    config = saved(plan, result)
    again = build_plan(sounds, result, config)
    assert len(again.sensors) < len(plan.sensors), "it uses what is there"
    never_slower(again, with_fewer_cards(again))
    assert faster_under_load(again, config) < 1
    assert curves_of(saved(again, result, config)).keys() == curves_of(config).keys()


def test_the_config_has_all_that_it_names(
    plan: CurvePlan, result: CoolingResult
) -> None:
    made = saved(plan, result)
    shown = [Sensor(one, "Temperature", "", "", 40.0) for one in result.names]
    assert not missing(made, shown)
    assert len(curves_of(made)) + len(sensors_of(made)) == cards(with_fewer_cards(plan))
