"""What is said while the microphone's position is still being checked."""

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
    running,
)

from acousticurve.analysis import record
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.dsp.tones import find_tones
from acousticurve.measure.placement import judge_place
from acousticurve.measure.so_far import (
    Ear,
    Heard,
    SoFar,
    air_text,
    background_text,
    fans_text,
    recording_text,
)


class Check:
    """One from start to end, as the window sees it."""

    def __init__(self, place: Place, mic: Mic, before: Floats | None = None) -> None:
        self.room, self.full = recordings(place, mic, 3)
        self.ear = Ear(self.room[: 2 * RATE] if before is None else before, RATE)
        self.so_far = SoFar()

    def hear(self, samples: Floats) -> None:
        for second in range(len(samples) // RATE):
            now = samples[second * RATE : (second + 1) * RATE]
            tones = find_tones(record(samples[: 2 * RATE], RATE).spectrum, 10.0)
            self.ear.hear(now, tones)

    def full_speed(self) -> None:
        self.so_far = SoFar(recording=True)
        self.ear.hear_full_speed()
        self.hear(self.full)

    def stopped(self) -> None:
        self.so_far = SoFar(recording=True, full=record(self.full, RATE))
        self.ear.hear_room()
        self.hear(self.room)

    def judged(self) -> None:
        place = judge_place(self.room, self.full, RATE)
        self.so_far = SoFar(full=record(self.full, RATE), place=place)

    def fans(self, *, stopping: bool = False) -> str:
        return fans_text(self.so_far, self.ear.heard, stopping=stopping)

    def air(self) -> str:
        return air_text(self.so_far, self.ear.heard)


def test_before_anything_is_heard_nothing_is_said_about_it() -> None:
    now, heard = SoFar(), Heard()
    assert fans_text(now, heard, stopping=False) == "Recorded first, at full speed."
    assert air_text(now, heard) == "Known once the fans have stopped."
    assert air_text(SoFar(recording=True), heard) == "Listening."
    assert background_text(now, stopping=False) == "Known once the fans have stopped."
    starts = "Starts as soon as the fans keep their speed."
    assert recording_text(now, clipped=False) == starts


@pytest.mark.parametrize("mic", MICS, ids=lambda m: m.kind)
def test_the_fans_from_first_to_last(mic: Mic) -> None:
    check = Check(Place(), mic)
    check.full_speed()
    assert check.fans().startswith("At least ")
    check.stopped()
    early = check.fans(stopping=True)
    assert early.startswith("About ") and "louder than the background, " in early
    check.judged()
    last = check.fans(stopping=True)
    assert "dB louder than the background noise" in last
    decibels = [int(text.removeprefix("About ").split()[0]) for text in (early, last)]
    assert abs(decibels[0] - decibels[1]) <= 1, "the same measure"


def test_fans_that_were_as_loud_before_do_not_count_as_heard() -> None:
    """Their everyday speed may already have been the full one."""
    place = Place()
    check = Check(place, DESK, before=recordings(place, DESK, 4)[1][: 2 * RATE])
    check.full_speed()
    assert "How loud they are is known once they have stopped." in check.fans()
    assert "louder" not in check.fans()


@pytest.mark.parametrize("silent_s", [0.5, 1.5, 2.0])
def test_silence_before_the_first_sound_is_nothing_to_compare_with(
    silent_s: float,
) -> None:
    before = recordings(Place(), DESK, 4)[0][: 2 * RATE].copy()
    before[: int(silent_s * RATE)] = 0
    check = Check(Place(), DESK, before)
    check.full_speed()
    assert check.ear.heard.rise_db is None
    assert "How loud they are is known once they have stopped." in check.fans()


@pytest.mark.parametrize("mic", [MEASUREMENT, DESK], ids=lambda m: m.kind)
def test_a_rumble_is_not_called_air_before_the_background_is_known(mic: Mic) -> None:
    place = Place(air=Air(-65))
    check = Check(place, mic, before=running(place, mic, 4, 2, 75))
    check.full_speed()
    assert check.air() == (
        "A low rumble that comes and goes. It may be air on the microphone, or a sound "
        "of the room."
    ), "the fans may have made it before too"
    check.stopped()
    assert check.air().endswith("It may be air on the microphone.")
    check.judged()
    assert check.air() == "May be blowing on the microphone."


@pytest.mark.parametrize("mic", [MEASUREMENT, DESK], ids=lambda m: m.kind)
def test_a_rumble_that_came_with_the_fans_is_said_at_once(mic: Mic) -> None:
    place = Place(air=Air(-55))
    check = Check(place, mic, before=running(place, mic, 4, 2, 40))
    check.full_speed()
    assert check.air().startswith("The fans make a low rumble that the room doesn't")


def rumbling_room(samples: Floats) -> Floats:
    """A strong low rumble that has nothing to do with the fans."""
    rng = np.random.default_rng(11)
    parts = np.fft.rfft(rng.normal(size=len(samples)))
    parts /= 1 + (np.fft.rfftfreq(len(samples), 1 / RATE) / 35) ** 4
    return samples + 0.3 * np.fft.irfft(parts, len(samples))


@pytest.mark.parametrize("mic", [MEASUREMENT, DESK], ids=lambda m: m.kind)
def test_a_room_that_rumbles_by_itself_is_not_air(mic: Mic) -> None:
    room, _ = recordings(Place(), mic, 3)
    check = Check(Place(), mic, before=rumbling_room(room)[: 2 * RATE])
    check.room, check.full = rumbling_room(check.room), rumbling_room(check.full)
    check.full_speed()
    assert check.air().startswith("A low rumble. It may be air on the microphone, or a")
    check.stopped()
    assert "goes on without the fans, so the room makes it" in check.air()
    check.judged()
    assert check.air() == "No sign of air on the microphone."


def test_no_rumble_says_only_that() -> None:
    check = Check(Place(), MEASUREMENT)
    check.full_speed()
    assert check.air() == "No strong low rumble."
    check.stopped()
    assert check.air() == "No sign of air."


@pytest.mark.parametrize("mic", [WEBCAM, HEADSET], ids=lambda m: m.kind)
def test_a_microphone_that_cannot_hear_air_says_so(mic: Mic) -> None:
    check = Check(Place(), mic)
    check.full_speed()
    check.stopped()
    assert check.air() == "This microphone doesn't pick up very low pitches."
    check.judged()
    assert check.air().startswith("This microphone can't tell")


@pytest.mark.parametrize("mic", [DESK, HEADSET], ids=lambda m: m.kind)
@pytest.mark.parametrize(
    "place",
    [
        Place(),
        Place(nearer_db=-12),
        Place(air=Air(-65)),
        Place(air=Air(-80)),
        Place(conditioner_db=-85),
        Place(talking=True),
        Place(bumps=4),
    ],
)
def test_the_last_words_are_those_of_the_judgement(place: Place, mic: Mic) -> None:
    check = Check(place, mic)
    check.judged()
    found = check.so_far.place
    assert found is not None
    said = recording_text(check.so_far, clipped=False)
    clean = {"uneven sound", "too loud", "fades"}.isdisjoint(found.findings)
    assert (said == "Clean, no disturbing noise, not too loud.") == clean
    noisy = "steady noise" in background_text(check.so_far, stopping=True)
    assert noisy == ("noisy room" in found.findings)
    assert ("May be" in check.air()) == (found.airflow.state in ("blowing", "possible"))
    assert len(found.tones_hz) == found.tones


def test_the_recording_of_the_fans_is_judged_by_itself() -> None:
    _, full = recordings(Place(), DESK, 3)
    _, spoken = recordings(Place(nearer_db=-12, talking=True), DESK, 3)
    clean = SoFar(full=record(full, RATE))
    assert recording_text(clean, clipped=False).startswith("Clean, ")
    loud = SoFar(full=record(full, RATE), too_loud=True)
    assert "too loud" in recording_text(loud, clipped=False)
    spoiled = SoFar(full=record(spoken, RATE))
    assert recording_text(spoiled, clipped=False).startswith("There was a noise")
    again = "There was a noise. This is being recorded again."
    repeated = SoFar(recording=True, again=again)
    assert recording_text(repeated, clipped=False) == again
    now = recording_text(SoFar(recording=True), clipped=True)
    assert now == "Too loud for the microphone right now."


def test_says_that_there_is_no_tone_only_after_a_while() -> None:
    _, full = recordings(Place(), DESK, 3)
    ear = Ear(full[: 2 * RATE], RATE)
    ear.hear_full_speed()
    said: list[tuple[float, ...] | None] = []
    for _ in range(6):
        ear.hear(full[:RATE], ())
        said.append(ear.heard.tones_hz)
    assert said == [None] * 4 + [()] * 2
    now = fans_text(SoFar(recording=True), ear.heard, stopping=False)
    assert now.startswith("No steady tone. ")


def test_one_look_costs_little() -> None:
    _, full = recordings(Place(), DESK, 3)
    ear = Ear(full[: 2 * RATE], RATE)
    ear.hear_full_speed()
    tones = find_tones(record(full, RATE).spectrum, Thresholds().tone_excess_db)
    for _ in range(20):
        ear.hear(full[:RATE], tones)
    assert len(ear.heard.tones_hz or ()) == len(tones)
