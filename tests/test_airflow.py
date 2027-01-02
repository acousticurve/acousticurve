import numpy as np
import pytest
from placement_sounds import (
    DESK,
    HEADSET,
    MEASUREMENT,
    MICS,
    RATE,
    WEBCAM,
    Air,
    Mic,
    Place,
    recordings,
)

from acousticurve.dsp.airflow import (
    Airflow,
    Moments,
    detect_airflow,
    judge_airflow,
)
from acousticurve.dsp.thresholds import Thresholds

SEEDS = range(2)
WIDE = (MEASUREMENT, DESK)
NARROW = tuple(m for m in MICS if m not in WIDE)


def found(place: Place, mic: Mic, seed: int) -> Airflow:
    room, full = recordings(place, mic, seed)
    return detect_airflow(full, room, RATE, Thresholds())


@pytest.mark.parametrize("mic", WIDE, ids=lambda m: m.kind)
@pytest.mark.parametrize("rumble_db", [-65, -55, -45])
@pytest.mark.parametrize("gusts_db", [2, 6])
def test_air_is_found(mic: Mic, rumble_db: float, gusts_db: float) -> None:
    place = Place(air=Air(rumble_db, gusts_db))
    assert [found(place, mic, s).state for s in SEEDS] == ["blowing"] * len(SEEDS)


@pytest.mark.parametrize("mic", NARROW, ids=lambda m: m.kind)
def test_strong_air_is_found_without_the_lowest_pitches(mic: Mic) -> None:
    states = [found(Place(air=Air(-50, 6)), mic, s).state for s in SEEDS]
    assert "none" not in states
    assert states.count("blowing") >= len(SEEDS) - 1


# A headset that hears nothing below 150 Hz misses weaker steady air: "unknown".
@pytest.mark.parametrize(
    ("mic", "rumble_db"), [(WEBCAM, -65), (WEBCAM, -45), (HEADSET, -45)]
)
def test_even_steady_air_is_not_overlooked_without_the_lowest_pitches(
    mic: Mic, rumble_db: float
) -> None:
    states = {found(Place(air=Air(rumble_db, 2)), mic, s).state for s in SEEDS}
    assert states <= {"possible", "blowing"}


@pytest.mark.parametrize("mic", MICS, ids=lambda m: m.kind)
@pytest.mark.parametrize(
    "place",
    [
        Place(),
        Place(nearer_db=-10),
        Place(nearer_db=20),
        Place(big_fan=True, nearer_db=10),
        Place(conditioner_db=-85),
        Place(conditioner_db=-85, conditioner_stops=True),
        Place(bumps=6),
        Place(talking=True),
        Place(volume=0.6),
    ],
    ids=str,
)
def test_what_looks_alike_is_not_air(mic: Mic, place: Place) -> None:
    assert "blowing" not in [found(place, mic, s).state for s in SEEDS]


@pytest.mark.parametrize("mic", NARROW, ids=lambda m: m.kind)
@pytest.mark.parametrize("air", [None, Air(-85, 3), Air(-60, 5)])
def test_a_microphone_without_low_pitches_never_rules_air_out(
    mic: Mic, air: Air | None
) -> None:
    assert "none" not in [found(Place(air=air), mic, s).state for s in SEEDS]


@pytest.mark.parametrize("mic", WIDE, ids=lambda m: m.kind)
def test_a_weak_steady_rumble_may_be_air(mic: Mic) -> None:
    states = {found(Place(air=Air(-75, 2)), mic, s).state for s in SEEDS}
    assert states <= {"possible", "blowing"}


@pytest.mark.parametrize("mic", WIDE, ids=lambda m: m.kind)
def test_beside_the_airflow_there_is_none(mic: Mic) -> None:
    assert [found(Place(), mic, s).state for s in SEEDS] == ["none"] * len(SEEDS)


def test_strong_air_reaches_the_pitches_of_fans_and_a_breath_does_not() -> None:
    assert found(Place(air=Air(-50, 5)), DESK, 1).reaches_fans
    assert not found(Place(air=Air(-82, 5)), DESK, 1).reaches_fans


def test_the_microphones_volume_does_not_matter() -> None:
    place = Place(air=Air(-65))
    quiet, loud = (found(place.louder(g), DESK, 1) for g in (0.1, 3.0))
    assert quiet.state == loud.state == "blowing"
    assert quiet.rise_db == pytest.approx(loud.rise_db)


def test_silence_says_nothing_about_air() -> None:
    silence = np.zeros(8 * RATE)
    assert detect_airflow(silence, silence, RATE, Thresholds()).state == "unknown"


def steady(lowest_db: float, middle_db: float) -> Moments:
    """Levels that hardly change from one moment to the next."""
    spread = np.random.default_rng(1).normal(0, 1, (64, 15))
    middle = np.full(64, middle_db)
    return Moments(
        lowest_db + spread,
        lowest_db + spread,
        middle,
        middle,
        np.tile(middle, (6, 1)).T,
    )


# Steady air need not be recognised for sure, but it must not be overlooked. 21.4 and
# 8.4 are the lowest values of one microphone in one airstream; others may be lower.
@pytest.mark.parametrize(
    ("rise_db", "falls_db"), [(26.4, 11.0), (21.4, 8.4), (21.4, 6.0), (14.0, 6.0)]
)
def test_a_steady_airstream_is_not_overlooked(rise_db: float, falls_db: float) -> None:
    room = steady(-59, -75)
    full = steady(-59 + rise_db, -59 + rise_db - falls_db)
    assert judge_airflow(full, room, Thresholds()).state in ("possible", "blowing")
