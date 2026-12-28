import pytest

from acousticurve.fancontrol.model import Readings
from acousticurve.measure.disturbance import (
    Spread,
    Surroundings,
    busy_with,
    disturbance,
    summarise,
)

CARD = "Card fan"


def steady(rpm: float = 900, **more: float) -> Surroundings:
    return Surroundings(
        {CARD: Spread(rpm, rpm, rpm)},
        {k: Spread(v, v, v) for k, v in more.items() if k in ("cpu", "gpu")},
        {k[:3]: Spread(v, v, v) for k, v in more.items() if k.endswith("_w")},
    )


def moving(low: float, high: float) -> Surroundings:
    return Surroundings({CARD: Spread(low, low, high)}, {}, {})


@pytest.mark.parametrize(
    ("now", "what"),
    [
        (steady(920), None),
        (steady(1000), "Card fan changed its speed"),
        (steady(0), "Card fan changed its speed"),
        (moving(900, 1000), "Card fan changed its speed"),
        (moving(900, 925), None),
    ],
)
def test_a_fan_that_moves_spoils_a_recording(
    now: Surroundings, what: str | None
) -> None:
    assert disturbance(now, steady(900)) == what


def test_small_changes_of_slow_and_fast_fans_do_not_matter() -> None:
    assert disturbance(steady(330), steady(300)) is None, "30 rpm are 10 %"
    assert disturbance(steady(3100), steady(3000)) is None, "100 rpm are 3 %"


def test_without_a_background_only_movement_counts() -> None:
    assert disturbance(steady(900, cpu=100), None) is None
    assert disturbance(moving(900, 1000), None) == "Card fan changed its speed"


@pytest.mark.parametrize(
    ("now", "what"),
    [
        (steady(cpu=30), None),
        (steady(cpu=60), "The CPU got busier"),
        (steady(gpu=60), "The graphics card got busier"),
        (steady(gpu_w=60), None),
        (steady(gpu_w=120), "The graphics card used more power"),
        (steady(cpu_w=90), "The CPU used more power"),
    ],
)
def test_a_busier_pc_spoils_a_recording(now: Surroundings, what: str | None) -> None:
    before = steady(cpu=15, gpu=5, cpu_w=50, gpu_w=45)
    assert disturbance(now, before) == what
    assert disturbance(before, now) is None, "a quieter PC is no fault"


def test_what_is_not_known_never_spoils() -> None:
    nothing = Surroundings({}, {}, {})
    assert disturbance(nothing, steady(cpu=5)) is None
    assert disturbance(steady(cpu=100), nothing) is None


def test_one_odd_reading_does_not_count() -> None:
    values = [900.0, 905, 0, 900, 902, 903]
    seen = [Readings({}, {}, {}, other_rpm={CARD: v}) for v in values]
    around = summarise(seen, {})
    assert around.fans[CARD].low == 900
    assert disturbance(around, steady(900)) is None


def test_leaves_out_the_fan_being_swept_and_what_has_no_value() -> None:
    readings = Readings(
        {"/rear": 750, "/front": 400, "/dead": None},
        {},
        {},
        {"cpu": 50.0, "gpu": 33.0},
        {"cpu": 12.0, "gpu": None},
        {CARD: 900},
    )
    names = {"/front": "Front", "/dead": "Dead"}
    around = summarise([readings, readings], names)
    assert set(around.fans) == {"Front", CARD}
    assert around.usage == {"cpu": Spread(12, 12, 12)}
    assert {k: v.typical for k, v in around.power_w.items()} == {"cpu": 50, "gpu": 33}


@pytest.mark.parametrize(
    ("usage", "text"),
    [
        ({"cpu": 98.4, "gpu": 3.0}, "CPU at 98 %"),
        ({"cpu": 20.0, "gpu": 90.0}, "graphics card at 90 %"),
        ({"cpu": 80.0, "gpu": 90.0}, "CPU at 80 %, graphics card at 90 %"),
        ({"cpu": 20.0, "gpu": None}, ""),
        ({}, ""),
    ],
)
def test_a_busy_pc_has_a_name(usage: dict[str, float | None], text: str) -> None:
    assert busy_with(usage) == text
