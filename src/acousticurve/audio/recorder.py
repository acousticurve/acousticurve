"""Record from a running microphone while others go on listening to it."""

import threading
from collections.abc import Callable

import numpy as np

from ..dsp.arrays import Floats
from .capture import LiveInput, MicrophoneError
from .devices import InputDevice

_LOOK_EVERY_S = 0.1


class _Take:
    def __init__(self, wanted: int) -> None:
        self.wanted = wanted
        self.blocks: list[Floats] = []
        self.clipped = False
        self.full = threading.Event()
        self._length = 0

    def add(self, samples: Floats, clipped: bool) -> None:
        if self.full.is_set():
            return
        self.blocks.append(samples)
        self.clipped |= clipped
        self._length += len(samples)
        if self._length >= self.wanted:
            self.full.set()


class Recorder:
    """A microphone that is on from start to stop, and records when asked.

    listener gets every block, recording or not, on the audio library's own thread.
    """

    def __init__(
        self,
        device: InputDevice,
        listener: Callable[[Floats, bool], None] | None = None,
    ) -> None:
        self.clipped = False
        """Whether the last recording was too loud for the microphone."""
        self._live = LiveInput(device, self._receive)
        self._listener = listener
        self._on = False
        # An abandoned recording may still be running when the next one starts.
        self._takes: tuple[_Take, ...] = ()
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return self._live.device.name

    @property
    def mode(self) -> str:
        return self._live.mode

    @property
    def rate(self) -> int:
        return self._live.rate

    @property
    def error(self) -> str | None:
        """Set once the microphone goes away by itself."""
        return self._live.error

    def start(self) -> None:
        self._live.start()
        self._on = True

    def stop(self) -> None:
        self._on = False
        self._live.stop()

    def record(self, seconds: float) -> tuple[Floats, int]:
        """The next seconds of sound, and the sample rate. Waits until they are in."""
        rate = self._live.rate
        take = _Take(round(seconds * rate))
        with self._lock:
            self._takes = (*self._takes, take)
        try:
            while not take.full.wait(_LOOK_EVERY_S):
                if not self._on:
                    raise MicrophoneError(f"{self.name} is switched off.")
                if (error := self._live.error) is not None:
                    raise MicrophoneError(error)
        finally:
            with self._lock:
                self._takes = tuple(t for t in self._takes if t is not take)
        self.clipped = take.clipped
        return np.concatenate(take.blocks)[: take.wanted], rate

    def _receive(self, samples: Floats, clipped: bool) -> None:
        for take in self._takes:
            take.add(samples, clipped)
        if self._listener is not None:
            self._listener(samples, clipped)
