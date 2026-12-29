from datetime import date

import pytest

from acousticurve.audio.devices import InputDevice
from acousticurve.fancontrol.model import UnusedHeader
from acousticurve.measure.model import MicrophoneKind, SoundTestPlan
from acousticurve.measure.soundtest import estimate_range
from acousticurve.ui.state import (
    KINDS,
    advice,
    day_text,
    device_labels,
    duration_text,
    guess_kind,
    hours_range_text,
    is_virtual,
    listed,
    range_text,
    ranges_text,
    short_name,
    unused_text,
)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Microphone (HD Pro Webcam C920)", "webcam"),
        ("Microphone (Logitech BRIO)", "webcam"),
        ("Headset Microphone (Arctis 7)", "headset"),
        ("Headset (WH-1000XM4 Hands-Free AG Audio)", "bluetooth"),
        ("Microphone Array (Realtek(R) Audio)", "built-in"),
        ("Microphone (Umik-1  Gain: 18dB)", "measurement"),
        ("Microphone (Blue Yeti)", "desk"),
        ("Desktop Microphone (RØDE VideoMic GO II)", "desk"),
        ("Microphone (Shure MV7)", "desk"),
        ("Microphone (Elgato Wave:3)", "desk"),
        ("Microphone (Realtek(R) Audio)", None),
        ("Line In (Camden Audio)", None),
    ],
)
def test_guesses_only_what_the_name_says(
    name: str, kind: MicrophoneKind | None
) -> None:
    assert guess_kind(name) == kind


@pytest.mark.parametrize(
    ("name", "virtual"),
    [
        ("Voicemeeter Out B1 (VB-Audio Voicemeeter VAIO)", True),
        ("CABLE Output (VB-Audio Virtual Cable)", True),
        ("Microphone (NVIDIA Broadcast)", True),
        ("Microphone (Steam Streaming Microphone)", True),
        ("Line 1 (Virtual Audio Cable)", True),
        ("OBS Virtual Input", True),
        ("Some Program's Virtual Microphone", True),
        ("Microphone (Krisp Audio)", True),
        ("SteelSeries Sonar - Microphone (SteelSeries Sonar)", True),
        ("Stereo Mix (Realtek(R) Audio)", True),
        ("Headset Microphone (SteelSeries Arctis 7)", False),
        ("Microphone (Logitech StreamCam)", False),
        ("Microphone (USB Cable Mic)", False),
        ("Microphone (NVIDIA High Definition Audio)", False),
    ],
)
def test_knows_the_inputs_that_other_programs_make(name: str, virtual: bool) -> None:
    assert is_virtual(name) == virtual


def test_every_answer_has_one_line_of_advice() -> None:
    assert [k.label for k in KINDS] == [
        "Webcam",
        "Headset",
        "Bluetooth headset",
        "Built into the laptop or monitor",
        "Desk microphone",
        "Measurement microphone",
        "Not sure",
    ]
    assert all(k.advice and "\n" not in k.advice for k in KINDS)
    assert advice("headset") == (
        "Take it off and put it next to the PC, with the microphone facing the case."
    )
    assert advice(None) == advice("unknown")


@pytest.mark.parametrize(
    ("name", "short"),
    [
        ("Microphone (HD Webcam)", "HD Webcam"),
        ("Mikrofon (HD Webcam)", "HD Webcam"),
        ("Micrófono (2- HD Webcam)", "HD Webcam"),
        ("Headsetmikrofon (USB Headset)", "USB Headset"),
        ("Line In (Realtek(R) Audio)", "Line In (Realtek(R) Audio)"),
        ("Headset Microphone (2- USB Headset)", "USB Headset"),
        ("Microphone (Realtek(R) Audio)", "Realtek(R) Audio"),
        ("Blue Yeti", "Blue Yeti"),
    ],
)
def test_short_names(name: str, short: str) -> None:
    assert short_name(name) == short


def test_devices_with_one_name_can_be_told_apart() -> None:
    names = ["Microphone (A)", "B", "Microphone (2- A)"]
    devices = [InputDevice(i, n, 1, 48000) for i, n in enumerate(names)]
    assert device_labels(devices) == ["A", "B", "A (2)"]


def test_names_the_headers_that_look_unused() -> None:
    headers = [UnusedHeader(str(i), f"System Fan #{i}") for i in (2, 3)]
    assert unused_text([]) == ""
    assert unused_text(headers[:1]) == (
        "Not listed because it looks unused: System Fan #2."
    )
    assert unused_text(headers) == (
        "Not listed because they look unused: System Fan #2 and System Fan #3."
    )


def test_lists_of_words() -> None:
    assert listed([]) == ""
    assert listed(["A"]) == "A"
    assert listed(["A", "B", "C"]) == "A, B and C"
    assert listed(["A", "B", "C"], "or") == "A, B or C"
    assert ranges_text([(45, 55), (80, 80)]) == "45 to 55% and 80%"


@pytest.mark.parametrize(
    ("fans", "text"),
    [
        (1, "about 8 to 15 minutes"),
        (2, "about 14 to 30 minutes"),
        (4, "about 25 to 55 minutes"),
        (6, "about 40 to 80 minutes"),
    ],
)
def test_ranges_of_time(fans: int, text: str) -> None:
    plan = SoundTestPlan(tuple(str(i) for i in range(fans)))
    assert range_text(estimate_range(plan)) == text


def test_a_range_of_one_length_is_a_duration() -> None:
    assert range_text((295, 310)) == "about 5 minutes"
    assert range_text((20, 50)) == "about 1 minute"


def test_the_shortest_duration_is_a_minute() -> None:
    assert duration_text(20) == "about 1 minute"


def test_days_are_written_without_the_year_when_it_is_this_one() -> None:
    today = date(2026, 12, 28)
    assert day_text(date(2026, 12, 28), today) == "today"
    assert day_text(date(2026, 12, 8), today) == "on 8 December"
    assert day_text(date(2025, 12, 28), today) == "on 28 December 2025"


@pytest.mark.parametrize(
    ("minutes", "text"),
    [
        ((102, 162), "about 1.5 to 2.5 hours"),
        ((115, 125), "about 2 hours"),
        ((21, 62), "about 21 minutes to 1 hour"),
        ((21, 50), "about 20 to 50 minutes"),
    ],
)
def test_a_range_of_hours(minutes: tuple[int, int], text: str) -> None:
    shortest, longest = minutes
    assert hours_range_text((shortest * 60, longest * 60)) == text
