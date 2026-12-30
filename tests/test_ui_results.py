from dataclasses import replace
from datetime import date
from itertools import combinations

import numpy as np
import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange, FixedTone
from acousticurve.dsp.pulsing import Pulse
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import Tone
from acousticurve.fancontrol.model import UnusedHeader
from acousticurve.measure.model import SoundTestResult
from acousticurve.pairs import ListenedPair
from acousticurve.profile.store import FanToTest, HeatAtEnd, Profile
from acousticurve.ui.pages import Message
from acousticurve.ui.results import (
    BACK,
    back_text,
    fan_page,
    judge,
    results_page,
    sound_curves,
)

TODAY = date(2026, 12, 28)
PULSE = [Pulse(200, 1.5, 6)]
HEADER = UnusedHeader("/fan/2", "System Fan #3")


def step(percent: float, *, hidden: bool = False) -> StepResult:
    return StepResult(
        percent, percent * 15, -80 + percent / 5, 1.0, hidden, True, [], []
    )


def fan(name: str = "Exhaust", *bad: tuple[float, float]) -> FanResult:
    steps = [step(p, hidden=p < 30) for p in range(20, 101, 5)]
    ranges = [BadRange(low, high, None, None) for low, high in bad]
    return FanResult(name, f"/{name}", steps, [], ranges, [], [], [])


def pulsing(name: str, lowest: float, highest: float = 100) -> FanResult:
    quiet = fan(name)
    steps = [
        replace(s, pulses=PULSE) if lowest <= s.percent <= highest else s
        for s in quiet.steps
    ]
    return replace(quiet, steps=steps)


def droning(name: str, *steps: int) -> FanResult:
    return replace(fan(name), unavoidable=[FixedTone(113, steps, True)])


def short(name: str) -> FanResult:
    return replace(fan(name), steps=fan(name).steps[:3])


def hidden(name: str) -> FanResult:
    """By the room, at 12 of its 17 speeds."""
    steps = [replace(s, at_background=i < 12) for i, s in enumerate(fan(name).steps)]
    return replace(fan(name), steps=steps)


def profile(*fans: FanResult) -> Profile:
    return Profile(
        "Microphone (HD Webcam)",
        "webcam",
        "exclusive",
        None,
        list(fans),
        measured="2026-12-28T14:32",
        room_db=-82.0,
    )


@pytest.mark.parametrize(
    ("bad", "title", "text"),
    [
        ([], "Exhaust does not hum", "No hum found."),
        (
            [(45, 55)],
            "Exhaust hums at 45 to 55%",
            "Run it at 40% or below, or at 60% or above.",
        ),
        (
            [(20, 30), (80, 80)],
            "Exhaust hums at 20 to 30% and 80%",
            "Run it at 35 to 75%, or at 85% or above.",
        ),
        ([(90, 100)], "Exhaust hums at 90 to 100%", "Run it at 85% or below."),
        ([(20, 95)], "Exhaust hums at 20 to 95%", "Run it at 100%."),
        ([(20, 100)], "Exhaust hums at every speed", "No fan speed avoids it."),
    ],
)
def test_one_answer_and_what_to_do(
    bad: list[tuple[float, float]], title: str, text: str
) -> None:
    judged = judge(fan("Exhaust", *bad))
    assert (judged.title, judged.text) == (title, text)
    assert judged.verdict == ("hums" if bad else "fine")


def test_a_tone_at_most_speeds_cannot_be_avoided() -> None:
    judged = judge(droning("Exhaust", *range(17)))
    assert judged.verdict == "hums"
    assert judged.title == "Exhaust hums at every speed"
    assert judged.text == "No fan speed avoids it. The tone is at 113 Hz."
    assert judge(droning("Exhaust", *range(2, 14))).title == (
        "Exhaust hums at most speeds"
    )


@pytest.mark.parametrize(
    ("highest", "title"),
    [(100, "Intake pulses at 40% and above"), (60, "Intake pulses at 40 to 60%")],
)
def test_pulsing(highest: float, title: str) -> None:
    judged = judge(pulsing("Intake", 40, highest))
    assert (judged.verdict, judged.title) == ("pulses", title)
    assert (
        judged.text
        == "Two fans running at almost the same speed create a pulsing sound."
    )


def test_one_pulsing_speed_is_only_a_note() -> None:
    once = pulsing("Intake", 40, 40)
    assert judge(once).verdict == "fine"
    page = fan_page(profile(once), 0, [])
    assert "The sound pulses at 40%." in [n.fact for n in page.notes]


def test_too_few_speeds_is_not_a_clean_result() -> None:
    judged = judge(short("Top"))
    assert judged.verdict == "unknown"
    assert judged.title == "Top: not enough data"
    assert judged.text == "At least 5 speeds are needed, but only 3 could be measured."
    stalled = [replace(s, rpm=0.0) for s in fan().steps[:14]]
    mostly_stalled = replace(fan(), steps=[*stalled, *fan().steps[14:]])
    assert judge(mostly_stalled).verdict == "unknown"


def test_a_fan_that_could_not_be_followed_is_not_called_fine() -> None:
    silent_signal = [replace(s, rpm=None) for s in fan().steps]
    unclear = replace(fan("Card"), steps=silent_signal, followed=False)
    judged = judge(unclear)
    assert (judged.verdict, judged.title) == ("unknown", "Card: inconclusive")
    assert "pair it in FanControl" in judged.text
    page = results_page(profile(unclear), TODAY)
    assert page.title == "The results are inconclusive"


def test_a_faint_tone_that_may_be_its_usual_sound() -> None:
    judged = judge(replace(fan("Rear"), followed=False))
    assert (judged.verdict, judged.title) == ("unknown", "Rear: inconclusive")
    assert judged.text == (
        "There is a faint tone at some speeds. It may be a hum or the fan's "
        "normal sound."
    )


def test_a_fan_that_the_room_hides_is_not_called_fine() -> None:
    quiet = hidden("Top")
    judged = judge(quiet)
    assert (judged.verdict, judged.title) == ("unknown", "Top: inconclusive")
    assert judged.text == (
        "Background noise was louder than this fan at most speeds, so a hum may "
        "have been missed."
    )
    assert fan_page(profile(quiet), 0, []).actions == (
        "Wait until the room is quieter, or move the microphone closer.",
        "Run the sound test again.",
    )
    stray = [replace(s, tones=[Tone(1664, -60, 9)]) for s in quiet.steps]
    assert judge(replace(quiet, steps=stray)).verdict == "unknown"


def test_a_fan_that_keeps_one_speed_is_not_called_fine() -> None:
    stuck = replace(fan("Top"), steps=[replace(s, rpm=1500.0) for s in fan().steps])
    judged = judge(stuck)
    assert (judged.verdict, judged.title) == (
        "unknown",
        "Top: not enough data",
    )
    assert judged.text == (
        "At least 5 different speeds are needed, but FanControl could only set 1 "
        "on this fan."
    )


@pytest.mark.parametrize(
    ("fans", "title", "text"),
    [
        (
            [fan("A"), fan("B", (45, 55)), pulsing("C", 40), fan("D")],
            "1 of your 4 fans hums, and 1 pulses",
            "Avoid running B at 45 to 55%.",
        ),
        (
            [fan("A"), fan("B"), fan("C")],
            "None of your 3 fans hums",
            "No speeds to avoid.",
        ),
        (
            [fan("A", (45, 55)), fan("B", (45, 55)), fan("C")],
            "2 of your 3 fans hum",
            "Avoid the humming speeds listed for each fan.",
        ),
        (
            [pulsing("A", 40), fan("B")],
            "1 of your 2 fans pulses",
            "Two fans running at almost the same speed create a pulsing sound.",
        ),
        (
            [fan("A")],
            "Your fan does not hum",
            "No speeds to avoid.",
        ),
        (
            [fan("A"), short("B"), fan("C")],
            "None of the 2 fans with a clear result hums",
            "No speeds to avoid with these fans.",
        ),
        (
            [fan("A"), hidden("B")],
            "The one fan with a clear result does not hum",
            "No speeds to avoid with this fan.",
        ),
        (
            [hidden("A"), short("B")],
            "The results are inconclusive",
            "Open each fan's page for details.",
        ),
        (
            [short("A")],
            "Not enough data to check for hums",
            "Run the sound test again.",
        ),
        (
            [droning("A", *range(17)), fan("B", (45, 55))],
            "Both of your fans hum",
            "Open each fan's page to see what you can do.",
        ),
    ],
)
def test_the_title_is_the_answer(fans: list[FanResult], title: str, text: str) -> None:
    page = results_page(profile(*fans), TODAY)
    assert (page.title, page.text) == (title, text)


def test_problems_come_first() -> None:
    result = profile(
        fan("A"), short("B"), pulsing("C", 40), fan("D", (45, 55)), fan("E")
    )
    result = replace(result, remaining=[FanToTest("/f", "F")])
    rows = results_page(result, TODAY).rows
    assert [r.verdict for r in rows] == [
        "hums",
        "pulses",
        "unknown",
        "fine",
        "fine",
        "not-tested",
    ]
    assert [r.index for r in rows] == [3, 2, 1, 0, 4, -1]
    assert [r.link for r in rows] == [
        "How to avoid it",
        "What you can do",
        "Details",
        "Details",
        "Details",
        "",
    ]
    assert rows[-1].title == "F was not tested"
    assert {b.state for b in rows[-1].strip.bars} == {"waiting"}


def test_strips_share_one_scale_above_the_room() -> None:
    loud = replace(
        fan("B"), steps=[replace(s, level_db=s.level_db + 30) for s in fan().steps]
    )
    quiet, louder = results_page(profile(fan("A"), loud), TODAY).rows
    # From -82 dB in the room, the loud fan reaches -30 dB.
    assert louder.strip.bars[-1].height == 1
    assert quiet.strip.bars[-1].height == pytest.approx(22 / 52)
    assert [b.state for b in quiet.strip.bars[:3]] == ["hidden", "hidden", "measured"]


def test_lines_every_10_db_fit_the_scale_of_the_bars() -> None:
    """Ten dB sound about twice as loud, twice the height does not."""
    (alone,) = results_page(profile(fan("A")), TODAY).rows
    assert alone.strip.lines == pytest.approx([10 / 24, 20 / 24])
    loud = replace(
        fan("B"), steps=[replace(s, level_db=s.level_db + 30) for s in fan().steps]
    )
    for row in results_page(profile(fan("A"), loud), TODAY).rows:
        assert row.strip.lines == pytest.approx([db / 52 for db in range(10, 52, 10)])


def test_a_strip_reads_as_one_sentence() -> None:
    (row,) = results_page(profile(fan("Exhaust", (45, 55))), TODAY).rows
    assert row.strip.spoken == (
        "Exhaust, loudness from 20 to 100% speed. Exhaust hums at 45 to 55%."
    )
    hums = [b.percent for b in row.strip.bars if b.state == "hums"]
    assert hums == [45, 50, 55]


def test_a_speed_that_was_left_out_keeps_its_place() -> None:
    card = replace(fan("Card"), steps=fan().steps[2:])
    rows = results_page(profile(fan("A"), card), TODAY).rows
    assert len(rows[1].strip.bars) == 17
    assert [b.state for b in rows[1].strip.bars[:3]] == [
        "waiting",
        "waiting",
        "measured",
    ]


def test_a_fan_that_stands_still_is_silent_and_not_missing() -> None:
    slow = replace(fan("Slow"), steps=fan().steps[2:], silent=[20, 25])
    page = results_page(profile(slow), TODAY)
    assert [(b.percent, b.height, b.state) for b in page.rows[0].strip.bars[:3]] == [
        (20, 0, "hidden"),
        (25, 0, "hidden"),
        (30, pytest.approx(8 / 24), "measured"),
    ]
    alone = fan_page(profile(slow), 0, [])
    assert [(p.percent, p.db, p.rpm) for p in alone.points[:2]] == [
        (20, 0, 0),
        (25, 0, 0),
    ]
    assert alone.table[:2] == (("20%", "0", "0.0", ""), ("25%", "0", "0.0", ""))
    assert len(alone.table) == 17
    assert "room" not in " ".join(note.fact for note in alone.notes)


def test_messages_about_the_whole_test() -> None:
    result = profile(fan("A"))
    assert results_page(result, TODAY).messages == ()
    doubtful = replace(result, mode="shared", loudness_compares=False)
    filtered, moved = results_page(doubtful, TODAY).messages
    assert "Windows may be filtering this microphone" in filtered.text
    assert "Loudness is not comparable" in moved.text


@pytest.mark.parametrize(
    ("measured", "text"),
    [
        ("2026-12-28T14:32", "Measured today with HD Webcam"),
        ("2026-12-01T14:32", "Measured on 1 December with HD Webcam"),
        (None, "Measured with HD Webcam"),
        ("someday", "Measured with HD Webcam"),
    ],
)
def test_says_when_it_was_measured(measured: str | None, text: str) -> None:
    result = replace(profile(fan("A")), measured=measured)
    assert results_page(result, TODAY).measured == text


def test_steps_to_avoid_a_hum() -> None:
    page = fan_page(profile(fan("Rear", (45, 55))), 0, [])
    assert page.title == "Rear hums at 45 to 55%"
    assert page.actions == (
        "In FanControl, open the curve assigned to Rear.",
        (
            "Add a point at 40% and another at 60%, one degree apart, so the "
            "fan skips the humming speeds. At 60% it is 4 dB louder than at 40%."
        ),
        "Save the curve, then listen while the PC warms up.",
    )
    assert page.hums == ((42.5, 57.5),)
    assert page.hums_label == "Hums 45 to 55%"


def test_a_hum_at_the_top_never_asks_for_less_cooling() -> None:
    top = fan_page(profile(fan("Rear", (90, 100))), 0, []).actions
    assert top[1] == (
        "Keep the curve at 85% or below, and only go to 100% when "
        "the PC gets hot. At 85% it is 3 dB quieter than at full speed."
    )
    low = fan_page(profile(fan("Rear", (20, 30))), 0, []).actions
    assert low[1] == "Start the curve at 35% so the fan never runs slower than that."


def test_a_fan_that_hums_and_pulses_gets_both() -> None:
    both = replace(pulsing("Intake", 40), bad=[BadRange(45, 55, None, None)])
    page = fan_page(profile(both), 0, [HEADER])
    assert page.title == "Intake hums at 45 to 55%"
    assert page.actions[0].startswith("In FanControl, open")
    assert page.actions[3:] == (
        (
            "Move one of the two fans to System Fan #3, which looks unused. "
            "Then you can run them at different speeds."
        ),
        (
            "First check that nothing is plugged into that header, and that your "
            "motherboard's manual allows a fan on it."
        ),
        "Run the sound test again afterwards.",
    )


def test_pulsing_without_a_free_header() -> None:
    page = fan_page(profile(pulsing("Intake", 40)), 0, [])
    assert "System Fan" not in " ".join(page.actions)
    assert page.actions[-1] == "Run the sound test again afterwards."


def test_the_chart_is_above_the_quiet_room() -> None:
    muted = replace(step(15), level_db=-200, at_background=True)
    shown = replace(fan("Rear", (45, 55)), steps=[muted, *fan().steps])
    page = fan_page(profile(shown), 0, [])
    assert len(page.points) == 17
    assert page.points[0].db == pytest.approx(6)
    assert [p.state for p in page.points[:3]] == ["hidden", "hidden", "measured"]
    assert page.points[5].state == "hums"
    assert page.top_db == 24
    assert page.header == ("Speed", "RPM", "dB above background noise", "Hums")
    assert page.table[0] == ("20%", "300", "at most 6.0", "")
    assert page.table[5] == ("45%", "675", "11.0", "Yes")


def test_older_results_take_the_quietest_speed_for_the_room() -> None:
    page = fan_page(replace(profile(fan("A")), room_db=None), 0, [])
    assert page.points[0].db == 0


def test_a_calibrated_microphone_adds_dba() -> None:
    page = fan_page(replace(profile(fan("A")), dba_offset_db=120.0), 0, [])
    assert page.header[-1] == "dB(A), estimated"
    assert page.table[-1][-1] == "60"


def test_notes_are_for_everybody() -> None:
    steps = fan().steps
    steps[6] = replace(steps[6], tones=[Tone(113, -60, 16.2), Tone(226, -70, 9)])
    noted = replace(
        fan("Rear", (45, 55)),
        steps=steps,
        notes=["The recording at 20% was unsteady"],
        fixed=[FixedTone(1920, (12,), False), FixedTone(600, (2,), True)],
        unavoidable=[FixedTone(120, (1, 2), True)],
    )
    assert fan_page(replace(profile(noted), mode="shared"), 0, []).notes == (
        Message(
            "unknown",
            "The hum is a 113 Hz tone at 50% speed.",
            "It is 16 dB louder than the surrounding frequencies.",
        ),
        Message(
            "unknown",
            "A 1,920 Hz tone was detected only once, at 80%.",
            "It may be background noise, so it is not counted as a hum.",
        ),
        Message(
            "unknown",
            "There is a 120 Hz tone at most speeds.",
            "No fan speed avoids it.",
        ),
        Message(
            "unknown",
            "Background noise masks this fan up to 25%.",
            "Its real loudness there is lower than or equal to the level shown, "
            "and a quiet hum may have been missed.",
        ),
        Message("unknown", "", "The recording at 20% was unsteady."),
        Message(
            "problem",
            "",
            "Windows may be filtering this microphone, so loudness and steady "
            "hums may measure too low.",
        ),
    )


HOT = "The test stopped because the CPU got too hot. Wait."


def test_says_only_what_is_known_about_fans_without_a_speed() -> None:
    assert back_text([]) == BACK
    assert back_text(["Rear"]) == (
        "Your fan settings are restored. FanControl shows no RPM for Rear, so "
        "check that it is spinning."
    )
    assert back_text(["Rear", "Top"]).endswith(
        "for Rear and Top, so check that they are spinning."
    )


def ended(profile: Profile, why: str = HOT, by: str = "heat") -> Profile:
    return replace(profile, ended=why, ended_by=by)


def test_an_ended_test_shows_every_fan_as_far_as_it_got() -> None:
    begun = replace(fan("B"), steps=fan("B").steps[:3], identifier="b")
    result = ended(
        replace(
            profile(fan("A", (45, 55))),
            remaining=[FanToTest("b", "B"), FanToTest("c", "C")],
            unfinished=begun,
        )
    )
    page = results_page(result, TODAY)
    assert page.title == "The test stopped: the CPU got too hot"
    assert page.messages == (Message("problem", "", "Wait."),)
    assert [(r.verdict, r.title, r.index, r.link) for r in page.rows] == [
        ("hums", "A hums at 45 to 55%", 0, "How to avoid it"),
        ("unfinished", "B was not finished", -1, ""),
        ("not-tested", "C was not tested", -1, ""),
    ]
    _, row, _ = page.rows
    assert row.text == (
        "Measured at 20 to 30%. All speeds are needed to check for a hum."
    )
    states = [b.state for b in row.strip.bars]
    assert states == ["hidden", "hidden", "measured", *["waiting"] * 14]
    assert "Not finished" in row.strip.spoken


def test_a_test_that_heard_no_fan_still_has_all_speeds_as_places() -> None:
    result = ended(replace(profile(), remaining=[FanToTest("b", "B")]))
    (row,) = results_page(result, TODAY).rows
    assert [b.state for b in row.strip.bars] == ["waiting"] * 17


@pytest.mark.parametrize(
    ("why", "title", "fact", "text"),
    [
        (
            "The microphone picked up almost no difference. Move it.",
            "The test stopped: the microphone picked up almost no difference",
            "",
            "Move it.",
        ),
        (
            "The test stopped because FanControl switched to another config.",
            "The test stopped: FanControl switched to another config",
            "",
            "",
        ),
        (
            "There is no sound from the microphone. Is it muted?",
            "The test stopped: there is no sound from the microphone",
            "",
            "Is it muted?",
        ),
        (
            "The microphone goes silent when the sound is steady. Look for that.",
            "The test stopped",
            "The microphone goes silent when the sound is steady.",
            "Look for that.",
        ),
        ("oops", "The test stopped", "oops", ""),
        (
            "Could not open HD Webcam. Another program may be using it.",
            "The test stopped",
            "Could not open HD Webcam.",
            "Another program may be using it.",
        ),
    ],
)
def test_a_short_reason_is_said_once_in_the_title(
    why: str, title: str, fact: str, text: str
) -> None:
    page = results_page(ended(profile(fan("A")), why, "fault"), TODAY, back=BACK)
    assert page.title == title and len(title) <= 63, "as much as Windows shows"
    assert page.messages == (Message("problem", fact, f"{BACK} {text}".strip()),)
    without = results_page(ended(profile(fan("A")), why, "fault"), TODAY)
    assert without.messages == (
        (Message("problem", fact, text),) if fact or text else ()
    )


def test_a_stopped_test_is_no_fault() -> None:
    result = ended(profile(fan("A")), "You stopped the test.", "stop")
    page = results_page(result, TODAY)
    assert (page.title, page.messages) == ("You stopped the test", ())


def test_the_heat_that_ended_a_test() -> None:
    parts = [
        HeatAtEnd("/amdcpu/0/temperature/0", "Some CPU", 86.4, 90),
        HeatAtEnd("/memory/dimm/1/temperature/0", "DIMM A2", 49, 70),
    ]
    result = ended(replace(profile(fan("A")), heat=parts))
    cpu, memory = results_page(result, TODAY).heat
    assert (cpu.name, cpu.reading, cpu.warm) == ("CPU", "86 °C", True)
    assert cpu.limit_text == "Fans at full speed at 90 °C"
    assert (memory.name, memory.warm) == ("RAM", False)
    (warm, _) = results_page(result, TODAY, fahrenheit=True).heat
    assert warm.reading == "188 °F"


def spectrum(level_db: float) -> Spectrum:
    freqs = np.arange(0, 24000, 1.5)
    return Spectrum(freqs, np.full_like(freqs, level_db))


def test_what_the_microphone_heard() -> None:
    result = SoundTestResult(
        replace(profile(), room_db=-52.1, full_speed_db=-51.0),
        {"room": spectrum(-90), "full speed": spectrum(-88)},
    )
    curves = sound_curves(result)
    assert curves is not None
    assert np.ptp(curves.now.down) == np.ptp(curves.peaks.down) == 0
    assert 0 < curves.now.down[0] < curves.peaks.down[0] <= 1
    assert curves.text == (
        "Fans stopped: -52.1 dB. Fans at full speed: -51.0 dB. Difference: "
        "1.1 dB. The test needs a difference of at least 3 dB."
    )


def test_the_difference_fits_the_levels_that_are_shown() -> None:
    spectra = {"room": spectrum(-90), "full speed": spectrum(-90)}
    for room, full, difference in ((-74.24, -74.25, "0.0"), (-74.24, -40.46, "33.7")):
        levels = replace(profile(), room_db=room, full_speed_db=full)
        curves = sound_curves(SoundTestResult(levels, spectra))
        assert curves is not None
        assert f"Difference: {difference} dB." in curves.text


def test_what_the_test_needs_is_only_said_when_it_was_not_there() -> None:
    spectra = {"room": spectrum(-90), "full speed": spectrum(-90)}
    for full, needed in ((-50.0, True), (-47.1, True), (-47.0, False)):
        levels = replace(profile(), room_db=-50.0, full_speed_db=full)
        curves = sound_curves(SoundTestResult(levels, spectra))
        assert curves is not None
        assert ("needs a difference of at least 3 dB" in curves.text) == needed


def test_no_chart_without_both_recordings() -> None:
    heard = replace(profile(), full_speed_db=-51.0)
    for name in ("room", "full speed"):
        one = SoundTestResult(heard, {name: spectrum(-90)})
        assert sound_curves(one) is None
    muted = {"room": spectrum(-300), "full speed": spectrum(-np.inf)}
    silent = replace(heard, room_db=-300.0, full_speed_db=-300.0)
    assert sound_curves(SoundTestResult(silent, muted)) is None


def together(*rates: float | None) -> Profile:
    """Two fans that were listened to, once for each rate."""
    both = profile(fan("Exhaust"), fan("Intake"))
    names = [f.identifier for f in both.fans]
    one, other = names[0] or "", names[1] or ""
    return replace(
        both,
        pairs=[
            ListenedPair((one, other), (80, 77.5), 183, rate, rate and 14.0)
            for rate in rates
        ],
    )


def test_fans_that_pulse_together_are_named() -> None:
    page = results_page(together(2.4), date(2026, 12, 28))
    assert "None of your 2 fans" in page.title
    assert "some pulse together" in page.text
    (message,) = page.messages
    assert message.fact == "Exhaust and Intake pulse when they run together."
    assert "Exhaust at 80% and Intake at 77.5%" in message.text
    assert "2.4 times a second" in message.text
    notes = fan_page(together(2.4), 0, ()).notes
    assert message.fact in [note.fact for note in notes]


def test_a_faint_swell_is_no_problem_to_solve() -> None:
    """A microphone picks up 2 dB, but the app counts pulsing from 3 dB."""
    pulse = together(2.4)
    faint = replace(pulse, pairs=[replace(pulse.pairs[0], depth_db=2.0)])
    page = results_page(faint, date(2026, 12, 28))
    assert "pulse" not in page.text
    (message,) = page.messages
    assert message.mark == "unknown" and "only faintly" in message.fact
    assert "Exhaust and Intake by 2.0 dB" in message.text
    assert message in fan_page(faint, 0, ()).notes


def test_a_pair_that_was_not_heard_to_pulse_needs_no_words() -> None:
    page = results_page(together(None), date(2026, 12, 28))
    assert page.messages == () and "pulse" not in page.text


def test_many_pairs_share_one_message() -> None:
    names = "Exhaust", "Intake", "Top"
    three = profile(*(fan(name) for name in names))
    found = [
        ListenedPair((f"/{one}", f"/{other}"), (80, 75), 183, 2.4, 9.0)
        for one, other in combinations(names, 2)
    ]
    three = replace(three, pairs=found)
    (message,) = results_page(three, date(2026, 12, 28)).messages
    assert message.fact == "3 pairs of fans pulse when they run together."
    assert message.text.startswith("Exhaust and Intake; Exhaust and Top; Intake and")
    assert len(fan_page(three, 0, ()).notes) >= 2
