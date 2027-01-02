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
    advise,
    as_hint,
    describe,
    is_better,
    judge_place,
    not_good_enough,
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
        assert not {*placement.findings} - {"no high pitches", "air unknown"}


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
    assert "Turn off" in advise(noisy, "desk")[0]
    assert "closer" in advise(poor, "desk")[0]


def test_talking_does_not_pass_as_good() -> None:
    for mic in MICS:
        assert "uneven sound" in judged(Place(talking=True), mic).findings


def test_knocks_on_the_desk_do_not_matter() -> None:
    assert judged(Place(bumps=4)).verdict == "good"


def test_too_loud_for_the_microphone() -> None:
    room, full = recordings(Place(), DESK, 1)
    placement = judge_place(room, np.clip(full / np.std(full) / 2, -1, 1), RATE)
    assert placement.findings[0] == "too loud" and placement.verdict == "usable"
    assert "further away" in advise(placement, "desk")[0]


def test_fans_without_a_tone_are_usable() -> None:
    placement = judged(Place(fans=("hum-free",)))
    assert placement.findings == ("no tones",) and placement.verdict == "usable"
    assert "RPM reading" in describe(placement, "desk")[0]


def test_what_the_microphone_check_finds_stays_valid() -> None:
    room, full = recordings(Place(), WEBCAM, 1)
    nothing = np.zeros_like(room)
    muted, gated = (judge_place(nothing, x, RATE) for x in (nothing, full))
    assert muted.findings == ("no sound",) and gated.findings == ("goes silent",)
    assert not muted.can_go_on and not gated.can_go_on
    assert "muted" in describe(muted, "webcam")[0]
    assert "noise suppression" in describe(gated, "webcam")[0]

    fading: Floats = 10 ** (-np.linspace(0, 12, len(full)) / 20)
    placement = judge_place(room * fading, full * fading, RATE)
    assert "fades" in placement.findings
    assert "fade" in " ".join(describe(placement, "webcam"))


def test_a_headset_says_that_it_leaves_out_pitches() -> None:
    placement = judged(Place(nearer_db=20), HEADSET)
    assert {"no high pitches", "air unknown"} <= {*placement.findings}
    text = " ".join(describe(placement, "headset"))
    assert "anything above about" in text and "cannot tell" in text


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
    assert "Exhaust did not speed up" in describe(placement, "desk")[0]


def test_every_finding_has_words_that_keep_to_what_is_known() -> None:
    some = judged(Place(), MEASUREMENT)
    findings: tuple[Finding, ...] = Finding.__value__.__args__
    for finding in findings:
        placement = replace(
            some, verdict="usable", findings=(finding,), ignoring=("Side",)
        )
        (text,) = describe(placement, "webcam")
        (told,) = advise(placement, "webcam")
        for words in (text, told):
            assert words[-1] in ".?" and "!" not in words
            assert "no air" not in words.lower()


def test_everything_that_limits_a_place_is_said_with_what_to_do() -> None:
    some = judged(Place())
    findings: tuple[Finding, ...] = ("too loud", "uneven sound", "no high pitches")
    found = replace(some, verdict="usable", findings=findings, cutoff_hz=7500.0)
    loud, uneven, narrow = advise(found, "webcam")
    assert "lower its input volume" in loud
    assert "intermittent noise" in uneven and "Stay quiet" in uneven
    assert "kHz" in narrow


@pytest.mark.parametrize(
    ("findings", "title", "to_do"),
    [
        (
            ("air", "too loud"),
            "Air is blowing on the microphone",
            "Move the microphone to the side, out of the airflow, then check again.",
        ),
        (
            ("perhaps air", "fans too quiet"),
            "Air may be blowing on the microphone",
            "Move the microphone to the side, out of the airflow, then check again.",
        ),
        (
            ("too loud", "noisy room"),
            "The sound is too loud for the microphone",
            (
                "Lower the microphone's input volume in Windows' sound settings, then "
                "check again."
            ),
        ),
        (
            ("noisy room", "uneven sound"),
            "The background noise is too loud",
            (
                "Turn off what makes a steady noise, such as an air conditioner, a "
                "heater or another PC, then check again."
            ),
        ),
        (
            ("fans too quiet", "no tones"),
            "The fans are too quiet at this position",
            "Move the webcam closer to the PC.",
        ),
    ],
)
def test_a_bad_position_is_told_with_the_result_first(
    findings: tuple[Finding, ...], title: str, to_do: str
) -> None:
    """Then that the check is over, the one thing to do, and what was measured."""
    place = replace(
        judged(Place()), verdict="not usable", stands_out_db=5.0, findings=findings
    )
    told, text = not_good_enough(place, "webcam")
    assert told == title
    over = "The check is finished, but this position is not good enough yet."
    moved = "If you have already moved the microphone, press Check this position."
    assert text.startswith(
        f"{over} {to_do} {moved} At the last check, the fans were 5 dB louder than "
        "the background noise."
    )
    _, text = not_good_enough(place, "webcam", "Something else is louder now.")
    assert text.startswith(f"{over} Something else is louder now. {to_do}")


def test_what_air_adds_is_not_taken_for_the_fans() -> None:
    some = replace(judged(Place()), stands_out_db=21.0)
    _, windy = not_good_enough(replace(some, findings=("perhaps air",)), "webcam")
    assert windy.endswith(
        "were 21 dB louder than the background noise. Air can raise this value."
    )
    quiet = replace(some, stands_out_db=5.0, findings=("fans too quiet",))
    _, text = not_good_enough(quiet, "webcam")
    assert text.endswith("Aim for 15 dB or more.") and "Air" not in text


def test_in_moving_air_the_only_advice_is_to_get_out_of_it() -> None:
    """The gusts overload the microphone. With a lower volume, they would only be
    harder to notice."""
    place = Place(air=Air(-75, 3, corner_hz=40, slope=1.5))
    room, full = recordings(place, WEBCAM, 1)
    gain = 1.15 / np.max(np.abs(full))
    found = judge_place(room * gain, np.clip(full * gain, -1, 1), RATE)
    assert found.findings[0] in ("air", "perhaps air") and "too loud" in found.findings
    told = advise(as_hint(found), "webcam")
    assert len(told) == len(found.findings), "every one is said"
    assert "out of the airflow, then check again" in told[0]
    for text in (*told, *not_good_enough(as_hint(found), "webcam")):
        assert "volume" not in text and "further away" not in text
        assert "closer" not in text
    assert "volume" not in " ".join(describe(as_hint(found), "webcam"))


def test_too_loud_and_too_quiet_at_once_do_not_contradict_each_other() -> None:
    """Something else is loud, so neither closer nor further away is right."""
    some = judged(Place())
    findings: tuple[Finding, ...] = ("too loud", "fans too quiet")
    both = replace(some, verdict="usable", stands_out_db=8.0, findings=findings)
    for text in (*advise(both, "webcam")[:1], not_good_enough(both, "webcam")[1]):
        assert "input volume in Windows" in text
        assert "further away" not in text and "closer" not in text
