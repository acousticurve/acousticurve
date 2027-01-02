import time

import numpy as np
import pytest
from placement_sounds import DESK, HEADSET, RATE, WEBCAM, Air, Mic, Place, recordings

from acousticurve.dsp.arrays import Floats
from acousticurve.measure.placement import (
    GOOD_SHARE,
    Finding,
    LivePlace,
    PlaceGuide,
)

BLOCK = RATE // 20
QUIET = Place(fans=())
FAR, NEAR = Place(nearer_db=-14), Place()
WINDY = Place(air=Air(-55, 6))


def guide_through(
    *places: Place, seconds: float = 5, mic: Mic = DESK, seed: int = 1
) -> list[LivePlace]:
    """What it showed after each block, while the microphone went through the places."""
    room, _ = recordings(QUIET, mic, seed)
    guide = PlaceGuide(room, RATE, mic.kind)
    seen: list[LivePlace] = []
    for i, place in enumerate(places):
        _, full = recordings(place, mic, seed + i, seconds)
        for start in range(0, len(full), BLOCK):
            guide.add(full[start : start + BLOCK])
            seen.append(guide.now)
    return seen


def advice(seen: list[LivePlace]) -> list[str]:
    """Without what stayed as it was."""
    return [
        s.advice for i, s in enumerate(seen) if i == 0 or s.advice != seen[i - 1].advice
    ]


def test_from_far_to_near() -> None:
    seen = guide_through(FAR, NEAR)
    assert advice(seen) == ["listening", "closer", "stay"]
    assert seen[90].share < GOOD_SHARE <= seen[-1].share
    assert "closer" in seen[90].sentence


def test_into_the_air_and_out_again() -> None:
    seen = guide_through(NEAR, WINDY, NEAR, seconds=6)
    assert advice(seen) == ["listening", "stay", "out of the air", "stay"]


@pytest.mark.parametrize(
    ("nearer_db", "air"),
    [
        (0, Air(-55, 6)),
        (0, Air(-65, 5)),
        (0, Air(-75, 2)),
        (7, Air(-55, 6)),
        (7, Air(-65, 5)),
        (15, Air(-55, 6)),
        (15, Air(-60, 5)),
    ],
    ids=str,
)
def test_never_good_while_air_blows(nearer_db: float, air: Air) -> None:
    """After the three seconds it takes to notice gusts. Weaker air than this, beside
    louder fans, is not noticed by the check either."""
    for seed in range(3):
        calm = Place(nearer_db=nearer_db)
        blown = Place(nearer_db=nearer_db, air=air)
        seen = guide_through(calm, blown, seconds=8, seed=seed)
        half = len(seen) // 2
        assert any(s.good for s in seen[:half])
        assert not any(s.good for s in seen[half + 3 * 20 :])


def test_a_microphone_that_cannot_hear_air_says_so() -> None:
    last = guide_through(Place(nearer_db=15), seconds=8, mic=HEADSET)[-1]
    assert last.good and "cannot" in last.hint
    assert guide_through(NEAR, seconds=8)[-1].hint == ""


def test_air_does_not_raise_the_bar_for_long() -> None:
    seen = guide_through(FAR, Place(nearer_db=-14, air=Air(-50, 6)), seconds=6)
    assert seen[-1].advice == "out of the air"
    assert max(s.advice == "stay" for s in seen) == 0


@pytest.mark.parametrize("nearer_db", [-9, -8, -7])
def test_no_flicker_where_good_begins(nearer_db: float) -> None:
    for seed in range(2):
        seen = guide_through(Place(nearer_db=nearer_db), seconds=10, seed=seed)
        assert len(advice(seen)) <= 3


def test_every_advice_stays_for_two_seconds() -> None:
    seen = guide_through(FAR, NEAR, WINDY, FAR, WINDY, NEAR, seconds=2.5)
    changes = [i for i in range(1, len(seen)) if seen[i].advice != seen[i - 1].advice]
    assert np.min(np.diff(changes)) * BLOCK / RATE >= 1.9


@pytest.mark.parametrize("finding", ["too loud", "perhaps air", "uneven sound"])
def test_never_good_while_the_last_check_found_what_only_a_check_can_clear(
    finding: Finding,
) -> None:
    room, full = recordings(NEAR, DESK, 1)
    guide = PlaceGuide(room, RATE, "desk", [finding])
    seen: list[LivePlace] = []
    for start in range(0, len(full), BLOCK):
        guide.add(full[start : start + BLOCK])
        seen.append(guide.now)
    assert seen[-1].advice == "stay"
    assert not any(s.good or "good spot" in s.sentence for s in seen)
    assert "Check this position" in seen[-1].sentence
    assert ("out of the airflow" in seen[-1].sentence) == (finding == "perhaps air")
    assert "Move" not in seen[-1].sentence, "people may have done that already"


@pytest.mark.parametrize("finding", ["fans too quiet", "noisy room", "air unknown"])
def test_what_can_be_heard_live_does_not_stay_open(finding: Finding) -> None:
    room, full = recordings(NEAR, DESK, 1)
    guide = PlaceGuide(room, RATE, "desk", [finding])
    guide.add(full)
    assert guide.now.good and "good spot" in guide.now.sentence


def test_no_good_spot_beside_a_hint_about_air() -> None:
    for seed in range(3):
        for air in (Air(-75, 2), Air(-75, 3), Air(-80, 5)):
            for now in guide_through(NEAR, Place(air=air), seconds=8, seed=seed):
                assert not ("good spot" in now.sentence and "rumble" in now.hint)
                assert now.good == ("good spot" in now.sentence)


def test_talking_asks_for_quiet() -> None:
    seen = guide_through(Place(nearer_db=-14, talking=True), seconds=8)
    assert "hold still" in advice(seen)


def test_clipping_asks_for_distance() -> None:
    room, full = recordings(NEAR, DESK, 1)
    guide = PlaceGuide(room, RATE, "desk")
    for start in range(0, len(full), BLOCK):
        guide.add(full[start : start + BLOCK], clipped=True)
    assert guide.now.advice == "further away"


def test_clipping_in_the_air_does_not_ask_for_a_lower_volume() -> None:
    room, full = recordings(NEAR, DESK, 1)
    guide = PlaceGuide(room, RATE, "desk", ["perhaps air"])
    for start in range(0, len(full), BLOCK):
        guide.add(full[start : start + BLOCK], clipped=True)
    assert guide.now.advice == "further away"
    assert "out of the airflow" in guide.now.sentence
    assert "volume" not in guide.now.sentence


def test_blocks_of_any_size_give_the_same() -> None:
    room, full = recordings(NEAR, WEBCAM, 1)
    shown: list[LivePlace] = []
    for size in (441, BLOCK, len(full)):
        guide = PlaceGuide(room, RATE, "webcam")
        for start in range(0, len(full), size):
            guide.add(full[start : start + size])
        shown.append(guide.now)
    assert shown[0] == shown[1] == shown[2]


def test_it_costs_little() -> None:
    room, full = recordings(NEAR, DESK, 1)
    guide = PlaceGuide(room, RATE, "desk")
    blocks: list[Floats] = np.split(
        full[: len(full) // BLOCK * BLOCK], len(full) // BLOCK
    )
    started = time.process_time()
    for block in blocks:
        guide.add(block)
    assert time.process_time() - started < 0.1 * len(full) / RATE
