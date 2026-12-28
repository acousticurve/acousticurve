from pathlib import Path

import numpy as np
import pytest

from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import Tone
from acousticurve.fancontrol.model import Fan, Readings, UnusedHeader
from acousticurve.measure.model import MicrophoneKind, SoundTestPlan
from acousticurve.ui.live import LiveSnapshot
from acousticurve.ui.state import (
    CLIPPING,
    KINDS,
    SHARED_MODE,
    SILENCE,
    advice,
    choose_fans,
    chosen_file,
    device_labels,
    duration_text,
    estimate_seconds,
    fan_text,
    guess_kind,
    level_text,
    microphone_notices,
    tone_label,
    unused_text,
    why_not_start,
)


def snapshot(*, silent: bool = False, clipped: bool = False) -> LiveSnapshot:
    nothing = np.zeros(1)
    return LiveSnapshot(Spectrum(nothing, nothing), nothing, -60.0, silent, clipped, ())


def fan(identifier: str, *, maybe_pump: bool = False) -> Fan:
    return Fan(identifier, identifier.title(), True, maybe_pump)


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
        ("Microphone (Realtek(R) Audio)", None),
        ("Line In (Camden Audio)", None),
    ],
)
def test_guesses_only_what_the_name_says(
    name: str, kind: MicrophoneKind | None
) -> None:
    assert guess_kind(name) == kind


def test_every_answer_has_one_line_of_advice() -> None:
    assert [k.label for k in KINDS] == [
        "Webcam",
        "Headset",
        "Bluetooth headset",
        "Built into the laptop or monitor",
        "Microphone on the desk",
        "Measurement microphone",
        "Not sure",
    ]
    assert all(k.advice and "\n" not in k.advice for k in KINDS)
    assert advice("headset") == (
        "Take it off and put it near the PC, microphone towards the case."
    )
    assert advice(None) == ""


def test_devices_with_one_name_can_be_told_apart() -> None:
    devices = [InputDevice(i, n, 1, 48000) for i, n in enumerate(["A", "B", "A"])]
    assert device_labels(devices) == ["A", "B", "A (2)"]


def test_microphone_notices() -> None:
    assert microphone_notices("exclusive", snapshot()) == []
    assert microphone_notices("shared", None) == [SHARED_MODE]
    assert microphone_notices("exclusive", snapshot(clipped=True)) == [CLIPPING]
    silent = snapshot(silent=True)
    assert microphone_notices("shared", silent) == [SILENCE, SHARED_MODE]


def test_levels_are_relative_unless_known() -> None:
    assert level_text(-61.6, None) == "-62 relative dB"
    assert level_text(-61.6, 95.0) == "33 dB(A), estimated"


def test_a_tone_is_not_called_a_fan_tone() -> None:
    assert tone_label(Tone(242.7, -50.0, 12.0)) == "tone 243 Hz"


def test_a_pump_is_not_ticked_until_the_user_does() -> None:
    fans = [fan("exhaust"), fan("pump", maybe_pump=True)]
    first = choose_fans(fans, {})
    assert [(c.ticked, c.hint) for c in first] == [
        (True, ""),
        (False, "This may be a pump. Tick it only if it is a fan."),
    ]
    again = choose_fans(fans, {"exhaust": False, "pump": True})
    assert [c.ticked for c in again] == [False, True]


def test_the_file_a_dialog_gives() -> None:
    picked = {"selections": {"mic.txt": "C:\\mic.txt"}, "file_path_name": "C:\\mic.*"}
    typed = {"file_path_name": "C:\\typed.txt"}
    assert chosen_file(picked) == Path("C:\\mic.txt")
    assert chosen_file(typed) == Path("C:\\typed.txt")
    assert chosen_file(None) is None


def test_fan_readings() -> None:
    readings = Readings({"a": 812.4, "b": None}, {"a": 45.2, "b": 30.0}, {})
    assert fan_text(readings, "a") == "45 %, 812 rpm"
    assert fan_text(readings, "b") == "30 %"
    assert fan_text(readings, "c") == ""
    assert fan_text(None, "a") == ""


def test_names_the_headers_that_look_unused() -> None:
    headers = [UnusedHeader(str(i), f"System Fan #{i}") for i in (2, 3)]
    assert unused_text([]) == ""
    assert unused_text(headers[:1]) == "This header looks unused: System Fan #2."
    assert unused_text(headers) == (
        "These headers look unused: System Fan #2, System Fan #3."
    )


def test_a_fan_takes_about_six_minutes() -> None:
    one = estimate_seconds(SoundTestPlan(("a",)))
    two = estimate_seconds(SoundTestPlan(("a", "b")))
    assert two - one == pytest.approx(6 * 60, abs=45)


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(20, "about 1 minute"), (400, "about 7 minutes"), (4000, "about 67 minutes")],
)
def test_durations(seconds: float, text: str) -> None:
    assert duration_text(seconds) == text


def test_says_what_is_missing_before_a_test() -> None:
    ticked = choose_fans([fan("a")], {})
    unticked = choose_fans([fan("a")], {"a": False})
    assert why_not_start(connected=True, listening=True, fans=ticked) is None
    for connected, listening, fans, text in (
        (False, True, ticked, "FanControl"),
        (True, False, ticked, "microphone"),
        (True, True, unticked, "Tick at least one fan"),
    ):
        reason = why_not_start(connected=connected, listening=listening, fans=fans)
        assert reason is not None
        assert text in reason
