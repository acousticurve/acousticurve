from dataclasses import replace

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
from scipy.signal import resample_poly

from acousticurve.dsp.arrays import Floats
from acousticurve.measure.placement import (
    Finding,
    Placement,
    describe,
    is_better,
    judge_place,
    next_step,
)

SEEDS = range(2)


def judged(place: Place, mic: Mic = DESK, seed: int = 1) -> Placement:
    room, full = recordings(place, mic, seed)
    return judge_place(room, full, RATE)


@pytest.mark.parametrize("mic", MICS, ids=lambda m: m.kind)
@pytest.mark.parametrize("nearer_db", [0, 15])
def test_near_the_fans_and_out_of_the_air_is_good(mic: Mic, nearer_db: float) -> None:
    for seed in SEEDS:
        placement = judged(Place(nearer_db=nearer_db), mic, seed)
        assert placement.verdict == "good"
        assert placement.tones > 0
        assert next_step(placement, mic.kind) is None


def test_further_away_is_usable_and_then_not() -> None:
    verdicts = [judged(Place(nearer_db=x)).verdict for x in (-13, -24)]
    assert verdicts == ["usable", "not usable"]


@pytest.mark.parametrize("mic", MICS, ids=lambda m: m.kind)
@pytest.mark.parametrize("rumble_db", [-75, -60, -45])
def test_a_place_in_the_airflow_is_never_good(mic: Mic, rumble_db: float) -> None:
    for seed in SEEDS:
        placement = judged(Place(air=Air(rumble_db, 6)), mic, seed)
        noticed = {"air", "perhaps air", "air unknown"} & {*placement.findings}
        assert noticed
        assert placement.verdict != "good" or placement.findings == ("air unknown",)


@pytest.mark.parametrize("mic", MICS, ids=lambda m: m.kind)
def test_louder_in_the_airflow_loses_against_quieter_beside_it(mic: Mic) -> None:
    for seed in SEEDS:
        inside = judged(Place(nearer_db=6, air=Air(-50, 6)), mic, seed)
        beside = judged(Place(), mic, seed)
        assert inside.stands_out_db > beside.stands_out_db + 5
        assert is_better(beside, inside) and not is_better(inside, beside)
        assert inside.verdict == "not usable" and inside.can_go_on


def test_a_higher_volume_of_the_microphone_changes_nothing() -> None:
    quiet, loud = (judged(Place().louder(g)) for g in (0.3, 2.0))
    assert quiet.verdict == loud.verdict == "good"
    assert quiet.stands_out_db == pytest.approx(loud.stands_out_db)
    assert quiet.tones == loud.tones


def test_an_air_conditioner_is_told_from_a_poor_place() -> None:
    noisy = judged(Place(conditioner_db=-82))
    poor = judged(Place(nearer_db=-13))
    assert noisy.findings[0] == "noisy room" and noisy.verdict != "good"
    assert poor.findings[0] == "fans too quiet"
    assert "air conditioner" in describe(noisy, "desk")[0]
    assert "Switch off" in str(next_step(noisy, "desk"))
    assert "closer" in str(next_step(poor, "desk"))


def test_talking_does_not_pass_as_good() -> None:
    for mic in MICS:
        assert "uneven sound" in judged(Place(talking=True), mic).findings


def test_knocks_on_the_desk_do_not_matter() -> None:
    assert judged(Place(bumps=4)).verdict == "good"


def test_too_loud_for_the_microphone() -> None:
    room, full = recordings(Place(), DESK, 1)
    placement = judge_place(room, np.clip(full / np.std(full) / 2, -1, 1), RATE)
    assert placement.findings[0] == "too loud" and placement.verdict == "usable"
    assert "further away" in str(next_step(placement, "desk"))


def test_fans_without_a_tone_are_usable() -> None:
    placement = judged(Place(fans=("hum-free",)))
    assert placement.findings == ("no tones",) and placement.verdict == "usable"
    assert "speed signal" in describe(placement, "desk")[0]


def test_what_the_microphone_check_finds_stays_valid() -> None:
    room, full = recordings(Place(), WEBCAM, 1)
    nothing = np.zeros_like(room)
    muted, gated = (judge_place(nothing, x, RATE) for x in (nothing, full))
    assert muted.findings == ("no sound",) and gated.findings == ("goes silent",)
    assert not muted.can_go_on and not gated.can_go_on
    assert "muted" in describe(muted, "webcam")[0]
    assert "noise removal" in describe(gated, "webcam")[0]

    fading: Floats = 10 ** (-np.linspace(0, 12, len(full)) / 20)
    placement = judge_place(room * fading, full * fading, RATE)
    assert "fades" in placement.findings
    assert "fade" in " ".join(describe(placement, "webcam"))


def test_a_headset_says_that_it_leaves_out_pitches() -> None:
    placement = judged(Place(nearer_db=20), HEADSET)
    assert {"no high pitches", "air unknown"} <= {*placement.findings}
    text = " ".join(describe(placement, "headset"))
    assert "nothing above about" in text and "cannot tell" in text


@pytest.mark.parametrize("slower", [3, 6])
def test_low_sample_rates_work(slower: int) -> None:
    room, full = (
        resample_poly(x, 1, slower) for x in recordings(Place(nearer_db=5), DESK, 1)
    )
    placement = judge_place(room, full, RATE // slower)
    assert placement.verdict == "good"
    assert placement.cutoff_hz == RATE / slower / 2


def test_a_fan_that_did_not_turn_is_named() -> None:
    room, _ = recordings(Place(), DESK, 1)
    _, same = recordings(Place(fans=()), DESK, 2)
    placement = judge_place(room, same, RATE, ["Exhaust"])
    assert placement.findings[0] == "fans ignored"
    assert "Exhaust did not change its speed" in describe(placement, "desk")[0]


def test_every_finding_has_words_that_keep_to_what_is_known() -> None:
    some = judged(Place(), MEASUREMENT)
    findings: tuple[Finding, ...] = Finding.__value__.__args__
    for finding in findings:
        placement = replace(
            some, verdict="usable", findings=(finding,), ignoring=("Side",)
        )
        (text,) = describe(placement, "webcam")
        step = next_step(placement, "webcam")
        assert step is not None
        for words in (text, step):
            assert words[-1] in ".?" and "!" not in words
            assert "no air" not in words.lower()
