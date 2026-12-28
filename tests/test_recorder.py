import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from itertools import count

import numpy as np
import pytest
from fake_sounddevice import FakeSoundDevice, Stream

from acousticurve.audio.capture import MicrophoneError
from acousticurve.audio.devices import InputDevice
from acousticurve.audio.recorder import Recorder
from acousticurve.dsp.arrays import Floats

MIC = InputDevice(23, "Desk Mic", 1, 48000)
BLOCK = 480


@pytest.fixture
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice({(True, 48000, 1)})
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


def deliver(stream: Stream, value: float) -> None:
    stream.deliver(np.full((BLOCK, 1), value, dtype=np.float32))


@contextmanager
def playing(stream: Stream, *values: float) -> Generator[None]:
    """Blocks keep coming, each with the next value, the last one for good."""
    done = threading.Event()

    def play() -> None:
        for i in count():
            if done.wait(0.0005):
                return
            deliver(stream, values[min(i, len(values) - 1)])

    player = threading.Thread(target=play)
    player.start()
    try:
        yield
    finally:
        done.set()
        player.join()


def test_records_the_next_seconds(sd: FakeSoundDevice) -> None:
    recorder = Recorder(MIC)
    recorder.start()
    deliver(sd.streams[0], 0.75)
    with playing(sd.streams[0], 0.25):
        samples, rate = recorder.record(0.105)
    assert rate == 48000
    assert len(samples) == 5040
    assert set(samples.tolist()) == {0.25}
    assert (recorder.name, recorder.mode) == ("Desk Mic", "exclusive")


def test_passes_every_block_on(sd: FakeSoundDevice) -> None:
    heard: list[tuple[Floats, bool]] = []
    recorder = Recorder(MIC, lambda samples, clipped: heard.append((samples, clipped)))
    recorder.start()
    deliver(sd.streams[0], 0.5)
    deliver(sd.streams[0], 1.0)
    assert [(s[0], clipped) for s, clipped in heard] == [(0.5, False), (1.0, True)]


def test_says_whether_the_last_recording_clipped(sd: FakeSoundDevice) -> None:
    recorder = Recorder(MIC)
    recorder.start()
    with playing(sd.streams[0], 1.0):
        recorder.record(0.05)
    assert recorder.clipped
    with playing(sd.streams[0], 0.1):
        recorder.record(0.05)
    assert not recorder.clipped


def test_unplugging_ends_a_recording(sd: FakeSoundDevice) -> None:
    recorder = Recorder(MIC)
    recorder.start()
    threading.Timer(0.05, sd.streams[0].unplug).start()
    with pytest.raises(
        MicrophoneError, match="Desk Mic stopped working. Was it unplugged"
    ):
        recorder.record(1)


def test_stopping_ends_a_recording(sd: FakeSoundDevice) -> None:
    recorder = Recorder(MIC)
    recorder.start()
    threading.Timer(0.05, recorder.stop).start()
    with pytest.raises(MicrophoneError, match="Desk Mic is turned off"):
        recorder.record(1)


def test_cannot_record_before_the_start() -> None:
    with pytest.raises(MicrophoneError, match="Desk Mic is turned off"):
        Recorder(MIC).record(1)
