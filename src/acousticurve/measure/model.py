"""The sound test's settings, its progress, and what it needs."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from ..analysis import FanResult
from ..dsp.arrays import Floats
from ..dsp.spectrum import Spectrum
from ..profile.store import Profile

type MicrophoneKind = Literal[
    "webcam", "headset", "bluetooth", "built-in", "desk", "measurement", "unknown"
]
"""Asked at the start. Most people have a webcam or a headset, whose own electronics may
level the volume or remove steady noise; that cannot be switched off from here, only
noticed. "built-in" is a laptop's or monitor's own."""

type Stage = Literal[
    "countdown", "microphone", "room", "background", "step", "repeat", "restoring"
]


class SoundTestError(Exception):
    """The test ended early, with every fan back on the user's config.

    The text is for the user.
    """

    def __init__(self, text: str, result: SoundTestResult | None = None) -> None:
        super().__init__(text)
        self.result = result
        """The fans that were finished before; None if there were none."""


class Microphone(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def mode(self) -> str: ...

    def record(self, seconds: float) -> tuple[Floats, int]:
        """The next seconds of sound, from -1 to 1, and the sample rate."""
        ...


@dataclass(frozen=True)
class SoundTestPlan:
    fans: tuple[str, ...]
    """Identifiers of the headers to test, in order."""
    microphone_kind: MicrophoneKind = "unknown"
    percents: tuple[float, ...] = tuple(float(p) for p in range(20, 101, 5))
    hold_percent: float = 25.0
    """The other tested fans run at this while one is swept."""
    countdown_s: int = 5
    room_s: float = 10.0
    record_s: float = 8.0


@dataclass(frozen=True)
class Heard:
    percent: float
    above_room_db: float
    at_background: bool
    """The room hides the fan at this speed."""


@dataclass(frozen=True)
class Progress:
    stage: Stage
    message: str
    """For the user, such as "Exhaust at 45 %"."""
    done: int
    total: int
    fan: str | None = None
    """The identifier of the fan being listened to."""
    percent: float | None = None
    """The speed being recorded."""
    heard: Heard | None = None
    """Set once, right after a speed was recorded."""
    finished: FanResult | None = None
    """Set once for each fan, when all its speeds are done."""


@dataclass(frozen=True)
class SoundTestResult:
    profile: Profile
    spectra: Mapping[str, Spectrum]
