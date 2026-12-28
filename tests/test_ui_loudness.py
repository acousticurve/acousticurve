"""What Results says about loudness: only what was measured."""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.measure.miccheck import TOO_LOUD, fades_text
from acousticurve.profile.store import FanToTest, Profile, load_profile, save_profile
from acousticurve.ui.loudness import fan_loudness, loudest_fan, slower_text
from acousticurve.ui.results import fan_page, results_page

TODAY = date(2026, 12, 29)
ROOM_DB = -80.0


def fan(
    name: str = "Rear",
    top_db: float = 20,
    *,
    hidden_to: float = 35,
    hums: tuple[float, float] | None = None,
) -> FanResult:
    """At full speed top_db above the room, and 1 dB less for each step below."""
    steps = [
        StepResult(
            p,
            p * 15,
            ROOM_DB + top_db - (100 - p) / 5,
            1.0,
            p <= hidden_to,
            True,
            [],
            [],
        )
        for p in range(20, 101, 5)
    ]
    one = FanResult(name, f"/{name}", steps, [], [], [], [], [])
    return one if hums is None else replace(one, bad=[BadRange(*hums, None, None)])


def hidden_at(one: FanResult, percent: float) -> FanResult:
    steps = [
        replace(s, at_background=True) if s.percent == percent else s for s in one.steps
    ]
    return replace(one, steps=steps)


def spoiled_at_full(one: FanResult) -> FanResult:
    return replace(one, steps=[*one.steps[:-1], replace(one.steps[-1], steady=False)])


def profile(*fans: FanResult) -> Profile:
    return Profile(
        "Microphone (HD Webcam)",
        "webcam",
        "exclusive",
        None,
        list(fans),
        room_db=ROOM_DB,
    )


def said(one: FanResult, result: Profile | None = None) -> str:
    return fan_loudness(result or profile(one), one)


def test_the_room_does_not_hide_a_speed_that_hums() -> None:
    """Its tone was heard, although the whole of it is no louder than the room."""
    assert said(fan(hidden_to=45, hums=(35, 60))).endswith(
        " Up to 30 % your room hides it."
    )
    assert "hides" not in said(fan(hidden_to=25, hums=(20, 40)))


def test_another_fan_in_the_background_is_not_called_the_room() -> None:
    assert said(replace(fan(), alone=False)) == (
        "At full speed 20 dB above the other sounds. "
        "Up to 35 % it cannot be told from the other sounds."
    )


def test_full_speed_and_what_the_room_hides() -> None:
    assert said(fan()) == (
        "At full speed 20 dB above your room. Up to 35 % your room hides it."
    )
    assert said(fan(hidden_to=0)) == "At full speed 20 dB above your room."


def test_a_known_level_comes_first() -> None:
    one = fan(hidden_to=0)
    known = replace(profile(one), dba_offset_db=98.4)
    assert said(one, known) == (
        "At full speed 38 dB(A), estimated, and 20 dB above your room."
    )


def test_the_fastest_speed_that_was_measured() -> None:
    slow = fan(hidden_to=0)
    slow = replace(slow, steps=slow.steps[:9])
    assert said(slow) == "At 60 % 12 dB above your room."


def test_no_number_where_the_room_hides_the_fan() -> None:
    assert said(fan(hidden_to=100)) == "At every measured speed your room hides it."
    assert said(fan(hidden_to=20)).endswith(" At 20 % your room hides it.")
    odd = hidden_at(fan(hidden_to=30), 45)
    assert said(odd).endswith(" At 20 to 30 % and 45 % your room hides it.")
    top = hidden_at(fan(hidden_to=0), 100)
    assert said(top) == "At 100 % your room hides it."


def test_a_fan_as_loud_as_the_room() -> None:
    assert said(fan(top_db=0.2, hidden_to=0)) == (
        "At full speed no louder than your room."
    )


def test_a_spoiled_recording_gives_no_number() -> None:
    spoiled = spoiled_at_full(fan(hidden_to=0))
    assert said(spoiled) == "Something spoiled the recording at full speed."
    assert slower_text(spoiled, []) == ""


def test_without_any_sound_nothing_is_said() -> None:
    muted = replace(fan(), steps=[replace(s, level_db=-200) for s in fan().steps])
    assert said(muted) == ""
    assert said(replace(fan(), steps=[])) == ""


def test_without_a_room_to_compare_with_a_fan_has_only_itself() -> None:
    """In results from before the room was kept, and where the room or the microphone
    changed between two parts of the test."""
    one = fan(hidden_to=0)
    known = replace(profile(one), dba_offset_db=98.0)
    itself = "At full speed 16 dB louder than at 20 %."
    assert said(one, replace(profile(one), room_db=None)) == itself
    assert said(one, replace(known, loudness_compares=False)) == itself
    hidden = fan()
    old = replace(profile(hidden), room_db=None)
    assert said(hidden, old).startswith(
        "At full speed at least 16 dB louder than at 20 %."
    )
    assert "dB(A)" in said(one, replace(known, room_db=None))


def test_the_loudest_fan() -> None:
    fans = [fan("Rear", 20), fan("Front", 24), fan("Top", 12)]
    assert loudest_fan(profile(*fans)) == (
        "At full speed Front is the loudest at the microphone, 4 dB louder than Rear."
    )


def test_two_fans_nearly_as_loud_have_no_loudest() -> None:
    """The same fan can differ by as much between two recordings."""
    assert loudest_fan(profile(fan("Rear", 20), fan("Front", 22.9))) == ""
    assert loudest_fan(profile(fan("Rear", 20), fan("Front", 23))) != ""


def test_a_quieter_fan_that_the_room_hides() -> None:
    hidden = fan("Top", 2.5, hidden_to=100)
    assert loudest_fan(profile(hidden, fan("Rear", 12.4))) == (
        "At full speed Rear is the loudest at the microphone, at least 9 dB louder "
        "than Top."
    )
    # At most this loud, so it may be the quieter one.
    assert loudest_fan(profile(fan("Rear", 5), fan("Top", 9, hidden_to=100))) == ""


def test_no_loudest_where_fans_do_not_compare() -> None:
    fans = profile(fan("Rear", 20), fan("Front", 30))
    assert loudest_fan(replace(fans, loudness_compares=False)) == ""
    assert loudest_fan(profile(fan())) == ""


def test_the_loudest_of_those_measured_at_full_speed() -> None:
    short = replace(fan("Top"), steps=fan("Top").steps[:3])
    some = profile(fan("Rear", 20), short, fan("Front", 30))
    text = (
        "Of the 2 fans measured at full speed, Front is the loudest at the microphone, "
        "10 dB louder than Rear."
    )
    assert loudest_fan(some) == text
    spoiled = spoiled_at_full(fan("Top"))
    assert loudest_fan(profile(fan("Rear", 20), spoiled, fan("Front", 30))) == text
    stopped = replace(
        profile(fan("Rear", 20), fan("Front", 30)), remaining=[FanToTest("/Top", "Top")]
    )
    assert loudest_fan(stopped) == text


def test_what_slowing_down_saves() -> None:
    assert slower_text(fan(hidden_to=0), []) == (
        "At 80 % it is 4 dB quieter than at full speed, at 60 % 8 dB and at 40 % 12 dB."
    )
    assert slower_text(fan(hidden_to=60), []) == (
        "At 80 % it is 4 dB quieter than at full speed and at 60 % at least 8 dB."
    )
    assert slower_text(fan(hidden_to=0), [(55, 65)]) == (
        "At 80 % it is 4 dB quieter than at full speed and at 40 % 12 dB."
    )


def test_a_fan_that_slowing_down_does_not_change() -> None:
    level = replace(
        fan(hidden_to=0),
        steps=[replace(s, level_db=-60) for s in fan(hidden_to=0).steps],
    )
    assert slower_text(level, []) == ""


@pytest.mark.parametrize(
    ("hums", "text"),
    [
        (
            (45, 55),
            "Keep it at 40 % or below, or at 60 % or above, which is 4 dB louder.",
        ),
        (
            (30, 30),
            "Keep it at 25 % or below, or at 35 % or above.",
        ),
        (
            (85, 100),
            "Keep it at 80 % or below, which is 4 dB quieter than at full speed.",
        ),
        ((20, 30), "Keep it at 35 % or above."),
        ((20, 95), "Keep it at 100 %."),
    ],
)
def test_what_each_way_around_a_hum_costs(hums: tuple[float, float], text: str) -> None:
    (row,) = results_page(profile(fan(hums=hums)), TODAY).rows
    assert row.text == text
    assert fan_page(profile(fan(hums=hums)), 0, []).text == text


def test_the_cost_where_the_room_hides_the_slower_side() -> None:
    one = fan(hums=(40, 55))
    (row,) = results_page(profile(one), TODAY).rows
    assert row.text.endswith("or at 60 % or above, which is at least 5 dB louder.")


def test_two_ways_that_are_about_as_loud() -> None:
    one = fan(hums=(45, 45), hidden_to=0)
    at_50 = one.steps[6]
    steps = [replace(s, level_db=-71) if s is at_50 else s for s in one.steps]
    one = replace(one, steps=steps)
    (row,) = results_page(profile(one), TODAY).rows
    assert row.text.endswith("or at 50 % or above, which is about as loud.")


def test_the_steps_say_what_a_jump_costs() -> None:
    jump = fan_page(profile(fan(hums=(45, 55))), 0, []).actions[1]
    assert jump.endswith(
        "so the fan jumps over the hum. At 60 % it is 4 dB louder than at 40 %."
    )
    top = fan_page(profile(fan(hums=(85, 100))), 0, []).actions[1]
    assert top.endswith("gets hot. At 80 % it is 4 dB quieter than at full speed.")


def test_results_answers_both_questions() -> None:
    page = results_page(profile(fan("Rear", 20), fan("Front", 24)), TODAY)
    assert (page.title, page.text) == (
        "None of your 2 fans hums",
        "There is no hum to avoid.",
    )
    assert page.loudest.startswith("At full speed Front is the loudest")
    assert [r.text for r in page.rows] == ["No speed hums."] * 2
    assert [r.loudness[:36] for r in page.rows] == [
        "At full speed 20 dB above your room.",
        "At full speed 24 dB above your room.",
    ]


def test_an_unfinished_fan_has_no_loudness_yet() -> None:
    begun = replace(fan("Top"), steps=fan("Top").steps[:3])
    result = replace(
        profile(fan("Rear", 20), fan("Front", 30)),
        remaining=[FanToTest("/Top", "Top"), FanToTest("/Side", "Side")],
        unfinished=begun,
        ended="You stopped the test.",
        ended_by="stop",
    )
    page = results_page(result, TODAY)
    assert page.loudest.startswith("Of the 2 fans measured at full speed, Front")
    assert [bool(r.loudness) for r in page.rows] == [True, True, False, False]


def test_the_page_of_a_fan_says_how_loud_it_is() -> None:
    page = fan_page(profile(fan(hidden_to=0)), 0, [])
    assert page.loudness == (
        "At full speed 20 dB above your room. At 80 % it is 4 dB quieter than at full "
        "speed, at 60 % 8 dB and at 40 % 12 dB."
    )
    (action,) = page.actions
    assert action == (
        "There is no hum to avoid. To make this fan quieter, let it run slower, and "
        "watch the temperatures."
    )


def test_parts_that_do_not_compare_are_named_on_the_page_of_a_fan() -> None:
    one = fan(hidden_to=0)
    moved = replace(profile(one), loudness_compares=False, dba_offset_db=98.0)
    page = fan_page(moved, 0, [])
    assert "The microphone or the room changed" in page.notes[-1].fact
    assert "dB(A), estimated" not in page.header
    assert len(page.table[0]) == len(page.header)


@pytest.mark.parametrize("note", [fades_text("webcam"), TOO_LOUD])
def test_loudness_never_comes_without_its_warning(note: str) -> None:
    doubtful = replace(fan(), notes=[note])
    page = results_page(profile(doubtful, replace(doubtful, name="Front")), TODAY)
    (warning,) = page.messages
    assert warning.mark == "problem" and warning.text.startswith(note)


def test_a_virtual_microphone_may_level_the_sound() -> None:
    virtual = replace(profile(fan()), microphone="CABLE Output (VB-Audio Virtual)")
    (warning,) = results_page(virtual, TODAY).messages
    assert warning.mark == "problem"
    assert "may remove steady noise" in warning.text
    assert warning in fan_page(virtual, 0, []).notes


def test_an_old_result_shows_what_it_can(tmp_path: Path) -> None:
    path = tmp_path / "old.json"
    save_profile(profile(fan("Rear", 20), fan("Front", 24)), {}, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    kept: Sequence[str] = (
        "format_version",
        "microphone",
        "microphone_kind",
        "mode",
        "calibration",
        "fans",
    )
    path.write_text(json.dumps({k: data[k] for k in kept}), encoding="utf-8")
    page = results_page(load_profile(path), TODAY)
    assert page.loudest.startswith("At full speed Front is the loudest")
    assert page.rows[0].loudness == (
        "At full speed at least 16 dB louder than at 20 %. Up to 35 % your room hides "
        "it."
    )
