"""Telling a microphone that is moved from everything else that happens beside it."""

import time
from dataclasses import replace

import numpy as np
import pytest
from placement_sounds import (
    DESK,
    HEADSET,
    RATE,
    Air,
    Mic,
    Place,
    carried,
    running,
    suppressed,
    warming,
    with_door,
    with_voice,
)

from acousticurve.dsp.airflow import MOMENTS_PER_S, hear_moments
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.moving import SURE_S, Stillness, may_be_moved
from acousticurve.measure.moving import is_moved as is_moved_by
from acousticurve.measure.placement import PlaceGuide

NEAR, FAR = Place(), Place(nearer_db=-10)
CLOSER, AWAY = Place(nearer_db=6), Place(nearer_db=-6)
WINDY = Place(air=Air(-55, 6))
MIC = pytest.mark.parametrize("mic", [DESK, HEADSET], ids=lambda m: m.kind)


def is_moved(sound: Floats) -> bool:
    """Of 3 seconds before a recording, the 8 of it, and SURE_S."""
    heard = hear_moments(sound, RATE)
    first, last = 3 * MOMENTS_PER_S, 11 * MOMENTS_PER_S
    recorded, before = heard[first:last], heard[first - 2 * MOMENTS_PER_S : first]
    return may_be_moved(recorded, before) and is_moved_by(
        recorded, before, heard[last:]
    )


@MIC
@pytest.mark.parametrize(
    "places",
    [(NEAR, CLOSER), (NEAR, AWAY), (FAR, NEAR), (WINDY, NEAR), (NEAR, WINDY)],
    ids=["closer", "away", "from far", "out of the air", "into the air"],
)
@pytest.mark.parametrize("at_s", [3.5, 7])
def test_a_move_is_noticed(places: tuple[Place, Place], mic: Mic, at_s: float) -> None:
    for quietly in (False, True):
        assert is_moved(carried(places, mic, 1, 11 + SURE_S, at_s, quietly=quietly))


@MIC
@pytest.mark.parametrize("place", [NEAR, FAR], ids=["near", "far"])
def test_what_people_do_beside_it_is_no_move(place: Place, mic: Mic) -> None:
    for seed in range(2):
        windy = replace(place, air=WINDY.air)
        assert not is_moved(running(windy, mic, seed, 11 + SURE_S))
        assert not is_moved(running(place, mic, seed, 11 + SURE_S))
        assert not is_moved(with_voice(place, mic, seed, 11 + SURE_S, 4.5, 7))
        assert not is_moved(with_door(place, mic, seed, 11 + SURE_S, 6))
        assert not is_moved(warming(place, mic, seed, 11 + SURE_S, 2))


@MIC
def test_somebody_who_talks_from_the_end_of_it_on_is_no_move(mic: Mic) -> None:
    for seed in range(3):
        assert not is_moved(with_voice(NEAR, mic, seed, 11 + SURE_S, 8, 11 + SURE_S))


def is_moved_later(sound: Floats) -> bool:
    """After the 8 seconds of the recording."""
    heard = hear_moments(sound, RATE)
    stillness = Stillness()
    stillness.keep(heard[: 8 * MOMENTS_PER_S])
    for i in range(8 * MOMENTS_PER_S, len(heard)):
        stillness.add(heard[i : i + 1])
    return stillness.moved


@pytest.mark.parametrize("seed", [0, 1])
def test_talking_while_the_pc_cools_is_no_move(seed: int) -> None:
    """Speech can fill most of two seconds, but not their quietest moments."""
    assert not is_moved_later(with_voice(FAR, DESK, seed, 14, 8, 14))


def test_gusts_while_the_pc_cools_are_no_move() -> None:
    assert not is_moved_later(running(Place(air=Air(-45, 6)), DESK, 6, 14))


@MIC
@pytest.mark.parametrize("fades_s", [0.5, 2, 4, 8])
def test_noise_suppression_is_no_move(mic: Mic, fades_s: float) -> None:
    """From when the fans were loud enough for it, 4 seconds before people are asked."""
    sound = suppressed(running(NEAR, mic, 1, 30), 20, fades_s, since_s=4)
    stillness = Stillness()
    heard = hear_moments(sound, RATE)
    begins = next(
        i
        for i in range(len(heard))
        if stillness.add(heard[i : i + 1]) or stillness.still_s
    )
    recorded = heard[begins : begins + 8 * MOMENTS_PER_S]
    afterwards = heard[begins + len(recorded) :][: SURE_S * MOMENTS_PER_S]
    before = stillness.latest
    assert not (
        may_be_moved(recorded, before) and is_moved_by(recorded, before, afterwards)
    )
    stillness.keep(recorded)
    for i in range(begins + len(recorded), len(heard)):
        stillness.add(heard[i : i + 1])
    assert not stillness.moved


def test_a_move_after_the_recording_is_noticed_within_seconds() -> None:
    heard = hear_moments(carried((NEAR, AWAY), DESK, 1, 20, 12), RATE)
    stillness = Stillness()
    stillness.keep(heard[: 8 * MOMENTS_PER_S])
    noticed = None
    for i in range(8 * MOMENTS_PER_S, len(heard)):
        stillness.add(heard[i : i + 1])
        if stillness.moved and noticed is None:
            noticed = i / MOMENTS_PER_S
    assert noticed is not None and 12 < noticed < 12 + 1.5 + 4


def test_it_is_still_three_seconds_after_the_move() -> None:
    heard = hear_moments(carried((NEAR, AWAY), DESK, 1, 14, 6), RATE)
    stillness = Stillness()
    still: list[float] = []
    for i in range(len(heard)):
        stillness.add(heard[i : i + 1])
        still.append(stillness.still_s)
    assert still[6 * MOMENTS_PER_S - 1] == pytest.approx(6, abs=0.2)
    assert still[7 * MOMENTS_PER_S] == 0
    again = next(i for i in range(7 * MOMENTS_PER_S, len(still)) if still[i])
    assert 2 <= again / MOMENTS_PER_S - 7.5 <= 3.5


@pytest.mark.parametrize("fades_s", [1, 4, 8])
def test_a_fade_while_people_position_it_is_remembered(fades_s: float) -> None:
    """The recording itself begins later, and may not show it any more."""
    room = running(Place(fans=()), HEADSET, 2, 5)
    guide = PlaceGuide(room, RATE, "headset", at_least=True)
    guide.add(suppressed(running(NEAR, HEADSET, 1, 12), 20, fades_s))
    assert guide.faded


@pytest.mark.parametrize(
    "sound", ["steady", "moved at once", "moved away", "moved closer", "talking"]
)
def test_nothing_else_is_a_fade(sound: str) -> None:
    guide = PlaceGuide(None, RATE, "webcam", at_least=True)
    guide.add(
        {
            "steady": lambda: running(NEAR, DESK, 1, 12),
            "moved at once": lambda: carried(
                (NEAR, AWAY), DESK, 1, 12, 1, quietly=True
            ),
            "moved away": lambda: carried((NEAR, AWAY), DESK, 1, 12, 4),
            "moved closer": lambda: carried((NEAR, CLOSER), DESK, 1, 12, 4),
            "talking": lambda: with_voice(NEAR, DESK, 1, 12, 0, 4),
        }[sound]()
    )
    assert not guide.faded


@pytest.mark.parametrize("percent", [25, 40, 55, 75])
@pytest.mark.parametrize("nearer_db", [-10, 0])
def test_the_bar_shows_no_more_than_there_is(nearer_db: float, percent: float) -> None:
    """Before the fans have stopped, it compares with how they usually run."""
    place = Place(nearer_db=nearer_db)
    full = running(place, DESK, 1, 4)
    shown: list[float] = []
    for room in (
        running(Place(fans=()), DESK, 2, 5),
        running(place, DESK, 3, 5, percent),
    ):
        guide = PlaceGuide(room, RATE, "desk", at_least=True)
        guide.add(full)
        assert guide.now.advice in ("closer", "stay"), "nor does it call that air"
        assert "Air" not in guide.now.hint
        shown.append(guide.now.stands_out_db)
    exact, at_least = shown
    assert at_least < exact + 0.5
    assert at_least > (4 if percent == 75 else 8)


def test_air_is_heard_before_the_fans_have_stopped() -> None:
    room = running(WINDY, DESK, 2, 5, 40)
    guide = PlaceGuide(room, RATE, "desk", at_least=True)
    guide.add(running(WINDY, DESK, 1, 6))
    assert guide.now.advice == "out of the air" and not guide.now.good


def test_a_steady_rumble_is_no_air_before_the_fans_have_stopped() -> None:
    """Another fan, or the room, can make it, and only the background tells."""
    guide = PlaceGuide(running(NEAR, DESK, 2, 5, 40), RATE, "desk", at_least=True)
    guide.add(running(Place(air=Air(-72, 0)), DESK, 1, 4))
    assert guide.now.good


def test_a_place_is_not_called_good_before_air_is_judged() -> None:
    """Gusts come and go: after the first second, it said so in the air too."""
    room = running(NEAR, DESK, 2, 5, 40)
    guide = PlaceGuide(room, RATE, "desk", at_least=True)
    sound = running(NEAR, DESK, 1, 4)
    guide.add(sound[: int(2.4 * RATE)])
    assert guide.now.advice == "listening" and not guide.now.good
    guide.add(sound[int(2.4 * RATE) : 3 * RATE])
    assert guide.now.good


def test_a_microphone_that_cuts_out_shows_no_level_yet() -> None:
    guide = PlaceGuide(None, RATE, "desk", at_least=True)
    guide.add(running(NEAR, DESK, 1, 4))
    assert abs(guide.now.stands_out_db) < 1 and not guide.now.good
    assert "known once the fans have stopped" in guide.now.sentence


def test_watching_costs_little() -> None:
    heard = hear_moments(running(NEAR, DESK, 1, 8), RATE)
    stillness = Stillness()
    stillness.keep(heard)
    started = time.process_time()
    for i in range(len(heard)):
        stillness.add(heard[i : i + 1])
    assert time.process_time() - started < 0.05 * 8
    assert np.isfinite(stillness.still_s)
