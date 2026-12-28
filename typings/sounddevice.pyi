"""The parts of sounddevice 0.5 that AcoustiCurve uses."""

from collections.abc import Callable, Sequence
from typing import TypedDict

import numpy as np
from numpy.typing import NDArray

class PortAudioError(Exception): ...

class _Device(TypedDict):
    name: str
    index: int
    hostapi: int
    max_input_channels: int
    default_samplerate: float

class _HostApi(TypedDict):
    name: str
    default_input_device: int

class WasapiSettings:
    def __init__(self, exclusive: bool = False) -> None: ...

class InputStream:
    def __init__(
        self,
        *,
        samplerate: float,
        device: int,
        channels: int,
        dtype: str,
        extra_settings: WasapiSettings,
        callback: Callable[[NDArray[np.float32], int, object, object], None],
    ) -> None: ...
    @property
    def active(self) -> bool: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...

def query_devices() -> Sequence[_Device]: ...
def query_hostapis() -> Sequence[_HostApi]: ...
def _initialize() -> None: ...
def _terminate() -> None: ...
