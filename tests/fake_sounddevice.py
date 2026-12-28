"""A stand-in for sounddevice, which needs real audio hardware."""

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

type Callback = Callable[[NDArray[np.float32], int, object, object], None]


class PortAudioError(Exception):
    pass


@dataclass
class FakeSettings:
    exclusive: bool = False


class Stream:
    def __init__(self, callback: Callback) -> None:
        self.lost = False
        """The library fails even when asked whether the stream still runs."""
        self._active = False
        self._callback = callback

    @property
    def active(self) -> bool:
        if self.lost:
            raise PortAudioError("Unanticipated host error")
        return self._active

    def start(self) -> None:
        self._active = True

    def stop(self) -> None:
        self.unplug()

    def close(self) -> None:
        self._active = False

    def unplug(self) -> None:
        self._active = False

    def deliver(self, samples: NDArray[np.float32]) -> None:
        self._callback(samples, len(samples), None, None)


@dataclass
class FakeSoundDevice:
    """Takes the place of the module: monkeypatch.setitem(sys.modules, ...)."""

    accepted: set[tuple[bool, int, int]]
    """What a stream may be opened with: exclusive, sample rate, channels."""
    tried: list[tuple[bool, int, int]] = field(default_factory=list)
    streams: list[Stream] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    PortAudioError: type[Exception] = PortAudioError
    WasapiSettings: type[FakeSettings] = FakeSettings

    def InputStream(  # the library's own name
        self,
        *,
        samplerate: float,
        device: int,
        channels: int,
        dtype: str,
        extra_settings: FakeSettings,
        callback: Callback,
    ) -> Stream:
        assert device == 23 and dtype == "float32"
        wanted = (extra_settings.exclusive, int(samplerate), channels)
        self.tried.append(wanted)
        if wanted not in self.accepted:
            raise PortAudioError("Invalid device")
        self.streams.append(Stream(callback))
        return self.streams[-1]

    def query_hostapis(self) -> list[dict[str, object]]:
        return [
            {"name": "MME", "default_input_device": 1},
            {"name": "Windows WASAPI", "default_input_device": 23},
        ]

    def query_devices(self) -> list[dict[str, object]]:
        return [
            _device(1, "Desk Mic", 0, 1),
            _device(20, "Speakers", 1, 0),
            _device(22, "Webcam", 1, 1),
            _device(23, "Desk Mic", 1, 1),
        ]

    def _terminate(self) -> None:
        self.calls.append("terminate")

    def _initialize(self) -> None:
        self.calls.append("initialize")


def _device(index: int, name: str, hostapi: int, inputs: int) -> dict[str, object]:
    return {
        "index": index,
        "name": name,
        "hostapi": hostapi,
        "max_input_channels": inputs,
        "default_samplerate": 44100.0,
    }
