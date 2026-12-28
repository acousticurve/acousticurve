"""Listen to a microphone, without Windows' own processing where possible."""

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

import numpy as np
from numpy.typing import NDArray

from ..dsp.arrays import Floats
from .devices import InputDevice

if TYPE_CHECKING:
    import sounddevice as sd

type Mode = Literal["exclusive", "shared"]

_PREFERRED_RATE = 48000
_CLIPPED = 0.999
_LONGEST_GAP_S = 2.0


class MicrophoneError(Exception):
    pass


class LiveInput:
    """A running microphone.

    Exclusive mode comes first: in shared mode Windows may suppress noise, and steady
    noise is just what is to be measured. on_block gets the samples and whether they
    clipped, on the audio library's own thread.
    """

    def __init__(
        self,
        device: InputDevice,
        on_block: Callable[[Floats, bool], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device = device
        self.mode: Mode = "exclusive"
        self.rate = _PREFERRED_RATE
        self._on_block = on_block
        self._clock = clock
        self._stream: sd.InputStream | None = None
        self._last_block = 0.0

    def start(self) -> None:
        modes: tuple[Mode, ...] = ("exclusive", "shared")
        for mode in modes:
            for rate in dict.fromkeys((_PREFERRED_RATE, self.device.default_rate)):
                for channels in dict.fromkeys((1, self.device.channels)):
                    if self._open(mode, rate, channels):
                        return
        raise MicrophoneError(
            f"Could not open {self.device.name}. Another program may be using it."
        )

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()

    @property
    def error(self) -> str | None:
        """Set once the microphone goes away by itself."""
        if self._stream is None:
            return None
        # Some drivers end the stream, others just stop delivering.
        silent_for = self._clock() - self._last_block
        if _is_active(self._stream) and silent_for <= _LONGEST_GAP_S:
            return None
        return f"{self.device.name} stopped. Was it unplugged?"

    def _open(self, mode: Mode, rate: int, channels: int) -> bool:
        import sounddevice as sd

        stream: sd.InputStream | None = None
        self._last_block = self._clock()
        try:
            stream = sd.InputStream(
                samplerate=rate,
                device=self.device.index,
                channels=channels,
                dtype="float32",
                extra_settings=sd.WasapiSettings(exclusive=mode == "exclusive"),
                callback=self._receive,
            )
            stream.start()
        except sd.PortAudioError:
            if stream is not None:
                stream.close()
            return False
        self._stream, self.mode, self.rate = stream, mode, rate
        return True

    def _receive(
        self, data: NDArray[np.float32], frames: int, when: object, status: object
    ) -> None:
        self._last_block = self._clock()
        samples: Floats = data[:, 0].astype(np.float64)
        self._on_block(samples, bool(np.any(np.abs(samples) >= _CLIPPED)))


def _is_active(stream: sd.InputStream) -> bool:
    import sounddevice as sd

    try:
        return stream.active
    except sd.PortAudioError:
        return False
