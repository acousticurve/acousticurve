"""The sound test's settings, its progress, and what it needs."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from ..analysis import FanResult
from ..dsp.arrays import Floats
from ..dsp.spectrum import Correction, Spectrum
from ..profile.store import Profile

type MicrophoneKind = Literal[
    "webcam", "headset", "bluetooth", "built-in", "desk", "measurement", "unknown"
]
"""Asked at the start. Most people have a webcam or a headset, whose own electronics may
level the volume or remove steady noise; that cannot be switched off from here, only
noticed. "built-in" is a laptop's or monitor's own."""

type Stage = Literal[
    "countdown",
    "microphone",
    "flush",
    "room",
    "background",
    "step",
    "repeat",
    "restoring",
]
"""flush: the ticked fans run at full speed, to cool the PC."""


STOPPED = "You stopped the test."


class SoundTestError(Exception):
    """The test ended early. The text is for the user."""

    def __init__(
        self,
        text: str,
        result: SoundTestResult | None = None,
        *,
        fans_back: bool = True,
        by_microphone: bool = False,
    ) -> None:
        super().__init__(text)
        self.result = result
        """What was measured before; None if nothing was recorded."""
        self.fans_back = fans_back
        """Whether every fan is on the user's own config again."""
        self.by_microphone = by_microphone
        """Whether the microphone is what to look at next."""


class Microphone(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def mode(self) -> str: ...

    def record(self, seconds: float) -> tuple[Floats, int]:
        """The next seconds of sound, from -1 to 1, and the sample rate."""
        ...


@dataclass(frozen=True, eq=False)
class MicrophoneCalibration:
    name: str
    """Of the file."""
    correction_db: Correction
    dba_offset_db: float | None
    """What to add to a level to get dB(A), where that is known."""


@dataclass(frozen=True)
class SoundTestPlan:
    fans: tuple[str, ...]
    """Identifiers of the headers to test, in order."""
    microphone_kind: MicrophoneKind = "unknown"
    percents: tuple[float, ...] = tuple(float(p) for p in range(20, 101, 5))
    hold_percent: float = 25.0
    """The other tested fans stand still while one is swept. On a PC that gets too warm
    for that they run at this."""
    countdown_s: int = 5
    room_s: float = 10.0
    record_s: float = 8.0
    calibration: MicrophoneCalibration | None = None
    earlier: SoundTestResult | None = None
    """A result with at least one finished fan to go on with. These are not tested
    again; the one that was being tested begins afresh."""

    @property
    def still_to_test(self) -> tuple[str, ...]:
        done = () if self.earlier is None else self.earlier.profile.fans
        return tuple(i for i in self.fans if i not in {f.identifier for f in done})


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
    """For the user, such as "Listening to Exhaust at 45 %"."""
    done: int
    total: int
    detail: str = ""
    """A second sentence, where there is more to say."""
    fan: str | None = None
    """The identifier of the fan being listened to."""
    percent: float | None = None
    """The speed being recorded."""
    heard: Heard | None = None
    """Set once, right after a speed was recorded."""
    finished: FanResult | None = None
    """Set once for each fan, when all its speeds are done."""
    result: SoundTestResult | None = None
    """Comes with finished: everything so far, to be saved against a crash."""
    slow: bool = False
    """The test has taken more than twice the estimate, and ends at three times."""
    lost: bool = False
    """FanControl does not take the fans back, so they may be standing still."""


@dataclass(frozen=True)
class SoundTestResult:
    profile: Profile
    spectra: Mapping[str, Spectrum]
