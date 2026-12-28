import sys

import numpy as np
import pytest
from fake_sounddevice import FakeSoundDevice

from acousticurve.audio.capture import LiveInput, MicrophoneError
from acousticurve.audio.devices import InputDevice, list_inputs, refresh_inputs
from acousticurve.dsp.arrays import Floats

MIC = InputDevice(23, "Desk Mic", 2, 44100)
EXCLUSIVE, SHARED = (True, 48000, 1), (False, 48000, 1)


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


class Setup:
    def __init__(self, sd: FakeSoundDevice) -> None:
        self.sd = sd
        self.clock = Clock()
        self.blocks: list[tuple[Floats, bool]] = []
        self.input = LiveInput(MIC, self.receive, self.clock)

    def receive(self, samples: Floats, clipped: bool) -> None:
        self.blocks.append((samples, clipped))


def install(
    monkeypatch: pytest.MonkeyPatch, *accepted: tuple[bool, int, int]
) -> FakeSoundDevice:
    fake = FakeSoundDevice(set(accepted))
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


def test_lists_only_wasapi_inputs_with_windows_default_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch)
    assert list_inputs() == [
        InputDevice(23, "Desk Mic", 1, 44100),
        InputDevice(22, "Webcam", 1, 44100),
    ]


def test_refresh_restarts_the_library(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(monkeypatch)
    assert refresh_inputs() == list_inputs()
    assert fake.calls == ["terminate", "initialize"]


def test_prefers_exclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE, SHARED))
    setup.input.start()
    assert (setup.input.mode, setup.input.rate) == ("exclusive", 48000)


def test_falls_back_to_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, SHARED))
    setup.input.start()
    assert setup.input.mode == "shared"


def test_falls_back_to_the_devices_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, (True, 44100, 1), SHARED))
    setup.input.start()
    assert (setup.input.mode, setup.input.rate) == ("exclusive", 44100)


def test_falls_back_to_the_devices_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, (True, 48000, 2)))
    setup.input.start()
    left_only = np.array([[0.5, 9], [0.25, 9]], dtype=np.float32)
    setup.sd.streams[0].deliver(left_only)
    assert setup.blocks[0][0].tolist() == [0.5, 0.25]


def test_says_so_when_nothing_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch))
    with pytest.raises(MicrophoneError, match="Could not open Desk Mic"):
        setup.input.start()
    assert len(setup.sd.tried) == 8


def test_reports_clipping(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE))
    setup.input.start()
    for peak in (0.9, -1.0):
        setup.sd.streams[0].deliver(np.array([[0], [peak]], dtype=np.float32))
    assert [clipped for _, clipped in setup.blocks] == [False, True]


def test_stopping_is_no_error(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE))
    setup.input.start()
    setup.input.stop()
    setup.clock.now += 60
    assert setup.input.error is None


def test_unplugging_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE))
    setup.input.start()
    assert setup.input.error is None
    setup.sd.streams[0].unplug()
    assert setup.input.error == "Desk Mic stopped working. Was it unplugged?"


def test_a_library_that_fails_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE))
    setup.input.start()
    setup.sd.streams[0].lost = True
    assert setup.input.error == "Desk Mic stopped working. Was it unplugged?"


def test_silence_from_the_driver_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup(install(monkeypatch, EXCLUSIVE))
    setup.input.start()
    setup.clock.now += 1
    assert setup.input.error is None
    setup.clock.now += 2
    assert setup.input.error == "Desk Mic stopped working. Was it unplugged?"
