from dataclasses import replace

import pytest

from acousticurve.advice import header_advice
from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange, FixedTone
from acousticurve.dsp.pulsing import Pulse
from acousticurve.fancontrol.model import UnusedHeader
from acousticurve.ui.results import fan_view, loudness_label


def step(percent: float, level: float, *, hidden: bool = False) -> StepResult:
    return StepResult(percent, percent * 15, level, 1.0, hidden, True, [], [])


def fan(*bad: tuple[float, float]) -> FanResult:
    steps = [step(p, -60 + p / 5, hidden=p < 30) for p in range(20, 101, 5)]
    ranges = [BadRange(low, high, None, None) for low, high in bad]
    return FanResult("Exhaust", "/fan/1", steps, [], ranges, [], [], [])


@pytest.mark.parametrize(
    ("bad", "sentence"),
    [
        ([], "No humming speeds found"),
        ([(45, 55)], "Exhaust hums at 45-55 %"),
        ([(45, 55), (80, 80)], "Exhaust hums at 45-55 % and 80 %"),
        ([(25, 30), (45, 55), (80, 80)], "Exhaust hums at 25-30 %, 45-55 % and 80 %"),
    ],
)
def test_one_plain_sentence(bad: list[tuple[float, float]], sentence: str) -> None:
    assert fan_view(fan(*bad)).sentence == sentence


def test_too_few_speeds_is_not_a_clean_result() -> None:
    few = fan()
    few = replace(few, steps=few.steps[:4])
    assert fan_view(few).sentence == "Too few speeds to tell if Exhaust hums"
    stalled = [replace(s, rpm=0.0) for s in fan().steps[:14]]
    mostly_stalled = replace(fan(), steps=[*stalled, *fan().steps[14:]])
    assert "Too few speeds" in fan_view(mostly_stalled).sentence


def test_points_hidden_by_the_background_are_apart() -> None:
    view = fan_view(fan())
    assert view.hidden_percent == [20, 25]
    assert view.percent[0] == 30
    assert view.level_db[0] == -54
    assert len(view.percent) == len(view.level_db) == 15


def test_a_muted_step_does_not_stretch_the_chart() -> None:
    muted = replace(fan(), steps=[step(15, -200, hidden=True), *fan().steps])
    view = fan_view(muted)
    assert view.hidden_percent == [20, 25]
    assert view.level_limits == (-60, -35)


def test_ranges_reach_halfway_to_the_next_speed() -> None:
    assert fan_view(fan((45, 55), (100, 100))).hums == [(42.5, 57.5), (97.5, 100)]


def test_levels_move_by_the_offset() -> None:
    view = fan_view(fan(), offset_db=100)
    assert view.level_db[0] == 46
    assert loudness_label(None) == "Loudness, relative dB"
    assert loudness_label(100) == "Loudness, dB(A), estimated"


def test_notes_are_for_everybody() -> None:
    steps = fan().steps
    steps[4] = replace(steps[4], pulses=[Pulse(200, 1.5, 6)])
    noted = replace(
        fan(),
        steps=steps,
        notes=["The recording at 20 % was unsteady"],
        fixed=[FixedTone(500, (1,), False), FixedTone(600, (2,), True)],
        unavoidable=[FixedTone(120, (1, 2), True)],
    )
    assert fan_view(noted).notes == [
        "The recording at 20 % was unsteady",
        "A tone at 500 Hz was heard once. It may be something else in the room.",
        "A tone at 120 Hz is there at most speeds, so no speed avoids it.",
        "Two fans on this header pulse against each other at 40 %.",
    ]


def test_neighbouring_speeds_that_pulse_are_one_range() -> None:
    steps = [
        replace(s, pulses=[Pulse(200, 1.5, 6)] if s.percent in (40, 45, 50, 70) else [])
        for s in fan().steps
    ]
    (note,) = fan_view(replace(fan(), steps=steps)).notes
    assert note.endswith("at 40-50 % and 70 %.")


def test_worth_trying_is_the_header_advice() -> None:
    free = [UnusedHeader("/fan/2", "System Fan #2")]
    pulse = [Pulse(200, 1.5, 6)]
    pulsing = replace(fan(), steps=[replace(s, pulses=pulse) for s in fan().steps])
    assert fan_view(fan(), free).worth_trying == []
    assert fan_view(pulsing, free).worth_trying == header_advice(pulsing, free) != []


def test_says_when_the_room_was_louder_than_the_fan() -> None:
    hidden = replace(fan(), steps=[replace(s, at_background=True) for s in fan().steps])
    assert fan_view(hidden).notes == [
        "The room was louder than this fan at most speeds, so a hum can be missed."
    ]
