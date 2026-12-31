"""What a result says once it leaves the PC."""

from collections.abc import Iterator
from dataclasses import fields, is_dataclass, replace

import pytest
from shared_results import (
    ARABIC,
    CPU,
    EXAMPLES,
    FRONT,
    REAR,
    STOPPED,
    TOP,
    USUAL,
    begun,
    droning,
    ended,
    fan,
    humming,
    pulsing,
    result,
)

from acousticurve.measure.miccheck import ignored_text
from acousticurve.measure.model import MicrophoneKind
from acousticurve.pairs import ListenedPair
from acousticurve.ui.card import ADDRESS, LONGEST_TEXT, Card, cards, make_card
from acousticurve.ui.results import judge

EVERY = [
    pytest.param(card, id=f"{name}-{'numbered' if i else 'named'}")
    for name, example in EXAMPLES.items()
    for i, card in enumerate(cards(example))
]

SECRETS = (" dB", "°", "2026", "December", "Anna", "HD Webcam", "!", "your")


def words(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif is_dataclass(value):
        for field in fields(value):
            yield from words(getattr(value, field.name))
    elif isinstance(value, tuple):
        for item in value:
            yield from words(item)


def test_the_approved_picture() -> None:
    card = make_card(EXAMPLES["one"])
    assert card.headline is not None and card.strip is not None
    assert (card.headline.name, card.headline.does) == (REAR, "hums")
    assert card.headline.where == "at 45\xa0to\xa055% speed"
    assert card.lead == "Run it at 40% or below, or at 60% or above."
    assert card.key == (
        "Each line up: about twice as loud. Dashed: masked by background noise."
    )
    assert [(line.verdict, line.names, line.text) for line in card.lines] == [
        ("pulses", FRONT, "pulses at 40% and above"),
        ("fine", f"{CPU} and {TOP}", "do not hum"),
    ]
    assert card.note == (
        "Measured with a webcam. Loudness is only comparable within this PC, not "
        "with other PCs."
    )
    assert card.address == ADDRESS == "github.com/acousticurve"


def test_the_approved_text() -> None:
    assert make_card(EXAMPLES["one"]).text == (
        "Rear exhaust hums at 45 to 55%. "
        "Run it at 40% or below, or at 60% or above.\n"
        "Front intake pulses at 40% and above. CPU cooler and Top exhaust do not hum.\n"
        "Measured with AcoustiCurve and a webcam. "
        "Loudness is only comparable within this PC."
    )


@pytest.mark.parametrize("card", EVERY)
def test_it_never_says_what_must_stay_out(card: Card) -> None:
    for text in words(card):
        for secret in (
            " dB",
            "°",
            "2026",
            "December",
            "Anna",
            "HD Webcam",
            "!",
            "your",
        ):
            assert secret not in text, text


@pytest.mark.parametrize("card", EVERY)
def test_it_fits_into_a_post(card: Card) -> None:
    assert len(card.text) <= LONGEST_TEXT
    assert "|" not in card.text
    assert "Measured with AcoustiCurve and a" in card.text


@pytest.mark.parametrize("name", EXAMPLES)
def test_fans_can_stay_unnamed(name: str) -> None:
    example = EXAMPLES[name]
    named, numbered = cards(example)
    names = [f.name for f in [*example.profile.fans, *example.profile.remaining]]
    for text in words(numbered):
        assert not any(fan_name in text for fan_name in names), text
    assert [r.text for r in named.rows] == [r.text for r in numbered.rows]


def test_numbers_follow_the_test_and_are_the_same_everywhere() -> None:
    _, card = cards(EXAMPLES["unfinished"])
    assert [r.name for r in card.rows] == ["Fan 1", "Fan 2", "Fan 3", "Fan 4"]
    _, one = cards(EXAMPLES["one"])
    assert one.headline is not None and one.headline.name == "Fan 2"
    assert one.text.startswith("Fan 2 hums")


def test_one_fan_without_a_hum() -> None:
    card = make_card(EXAMPLES["single-fine"])
    assert card.headline is not None
    assert (card.headline.does, card.headline.where) == ("does not hum", "at any speed")
    assert card.lead == "No hum at any speed."


def test_several_fans_get_a_row_each_and_those_with_a_problem_come_first() -> None:
    card = make_card(EXAMPLES["several"])
    assert (card.title, card.lead) == (
        "2 of 4 fans hum at some speeds",
        "Avoid the speeds marked in amber.",
    )
    assert [r.name for r in card.rows] == [REAR, FRONT, TOP, CPU]
    assert card.more == ""


def test_a_title_does_not_say_that_they_always_hum() -> None:
    """Unless one of them does."""
    both = make_card(result(humming(REAR), humming(FRONT)))
    assert both.title == "Both fans hum at some speeds"
    one_always = make_card(result(humming(REAR), droning(FRONT)))
    assert one_always.title == "Both fans hum"


def test_fans_that_do_not_fit_are_counted() -> None:
    card = make_card(EXAMPLES["several-of-many"])
    assert [r.name for r in card.rows] == [REAR, "Chassis Fan 4", FRONT]
    assert card.more == "4 more fans: 2 inconclusive, 2 do not hum"
    beside = make_card(EXAMPLES["one-of-many"])
    assert beside.lines[-1].names == "Case fan 1, Case fan 2 and 3 more"


@pytest.mark.parametrize(
    ("name", "title", "lead"),
    [
        ("no-hum", "These 4 fans do not hum", "No hum at any speed."),
        (
            "no-hum-but-one",
            "3 of 4 fans do not hum",
            "The result for the other one is inconclusive.",
        ),
        (
            "not-clear",
            "Inconclusive for all 4 fans",
            "Too much background noise.",
        ),
        ("not-clear-mixed", "Inconclusive for all 3 fans", ""),
        (
            "unfinished",
            "Test not finished",
            "2 of 4 fans tested, one with a clear result.",
        ),
        ("unfinished-many", "Test not finished", "2 of 6 fans tested."),
        (
            "microphone",
            "Test not finished",
            "The microphone picked up almost no difference.",
        ),
    ],
)
def test_titles(name: str, title: str, lead: str) -> None:
    card = make_card(EXAMPLES[name])
    assert (card.title, card.lead) == (title, lead)


def test_what_an_unfinished_test_measured() -> None:
    card = make_card(EXAMPLES["unfinished"])
    assert [(r.name, r.text) for r in card.rows] == [
        (REAR, "Hums at 45\xa0to\xa055%"),
        (CPU, "Inconclusive: too much background noise"),
        (FRONT, "Only measured up to 60%"),
        (TOP, "Not tested"),
    ]


def test_a_test_ended_by_the_microphone_shows_what_it_heard() -> None:
    card = make_card(EXAMPLES["microphone"])
    assert card.sound is not None and card.sound.text == ""
    assert card.rows == ()


def test_a_reason_that_names_the_device_is_not_passed_on() -> None:
    why = "Anna's HD Webcam stopped. Was it unplugged?"
    card = make_card(ended(result(fan(CPU)), why, "microphone", begun(FRONT)))
    assert card.lead == "There was a problem with the microphone."


def test_a_reason_that_names_a_fan_keeps_to_the_numbers() -> None:
    why = ignored_text([FRONT])
    named, numbered = cards(ended(result(), why, "microphone", waiting=[FRONT, CPU]))
    assert FRONT in named.lead
    for text in words(numbered):
        assert FRONT not in text
    assert numbered.lead == "None of 2 fans was fully tested."


@pytest.mark.parametrize(
    ("kind", "said"),
    [
        ("headset", "a headset"),
        ("bluetooth", "a Bluetooth headset"),
        ("unknown", "a microphone"),
    ],
)
def test_only_the_kind_of_microphone_is_said(kind: MicrophoneKind, said: str) -> None:
    example = EXAMPLES["one"]
    profile = replace(example.profile, microphone_kind=kind)
    card = make_card(replace(example, profile=profile))
    assert card.note.startswith(f"Measured with {said}.")


def test_a_comparison_that_does_not_hold_is_not_offered() -> None:
    card = make_card(EXAMPLES["worst-note"])
    assert "(may be filtered by Windows)" in card.note
    assert card.note.endswith("Loudness is only comparable within one fan.")
    assert "this PC" not in card.text


def test_verdicts_are_those_of_the_results_page() -> None:
    fans = EXAMPLES["several"].profile.fans
    said = {f.name: judge(f).short for f in fans}
    card = make_card(EXAMPLES["several"])
    assert {r.name: r.text.replace("\xa0", " ") for r in card.rows} == said


@pytest.mark.parametrize("name", EXAMPLES)
def test_striped_bars_are_at_the_speeds_that_the_words_name(name: str) -> None:
    example = EXAMPLES[name]
    hums = {f.name: judge(f).hums for f in example.profile.fans}
    card = make_card(example)
    strips = [(row.name, row.strip) for row in card.rows]
    if card.headline is not None and card.strip is not None:
        strips.append((card.headline.name, card.strip))
    for fan_name, strip in strips:
        for bar in strip.bars:
            within = any(a <= bar.percent <= b for a, b in hums.get(fan_name, []))
            assert (bar.state == "hums") == within, (fan_name, bar.percent)


def test_every_picture_says_what_its_bars_are() -> None:
    for example in EXAMPLES.values():
        card = make_card(example)
        assert card.sound is not None or (
            "Each line up: about twice as loud." in card.key
        )
        for strip in [card.strip, *(row.strip for row in card.rows)]:
            assert strip is None or strip.lines


def test_names_cannot_break_a_line_or_turn_it_around() -> None:
    card = make_card(result(humming("Rear\n\u202eexhaust\t 1"), fan("\n")))
    assert card.headline is not None and card.headline.name == "Rear exhaust 1"
    assert card.lines[0].names == "A fan"
    isolated = make_card(result(humming(ARABIC))).text
    assert isolated.startswith(f"\u2068{ARABIC}\u2069 hums")


def test_two_that_pulse() -> None:
    card = make_card(result(*(pulsing(name) for name in USUAL[:2]), fan(TOP)))
    assert card.title == "2 of 3 fans pulse"
    assert make_card(ended(result(), STOPPED, "stop", begun(REAR), [TOP])).lead == (
        "None of 2 fans was fully tested."
    )


def test_fans_that_only_pulse_together_are_mentioned() -> None:
    both = result(fan(CPU), fan(REAR))
    ids = tuple(f.identifier or "" for f in both.profile.fans)
    pair = ListenedPair((ids[0], ids[1]), (80, 75), 180, 2.1, 12.0)
    card = make_card(replace(both, profile=replace(both.profile, pairs=[pair])))
    assert "two of them pulse when they run together" in card.lead
    assert "pulse" not in make_card(both).lead
