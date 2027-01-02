"""The sound test's settings, its progress, and what it needs."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from queue import SimpleQueue
from typing import TYPE_CHECKING, Literal, Protocol

from ..analysis import FanResult, Recording
from ..dsp.arrays import Floats
from ..dsp.spectrum import Correction, Spectrum
from ..profile.store import Profile
from .disturbance import Surroundings
from .heat_history import HeatHistory

if TYPE_CHECKING:
    from .so_far import SoFar

type MicrophoneKind = Literal[
    "webcam", "headset", "bluetooth", "built-in", "desk", "measurement", "unknown"
]
"""Asked at the start. Most people have a webcam or a headset, whose own electronics may
level the volume or remove steady noise; that cannot be switched off from here, only
noticed. "built-in" is a laptop's or monitor's own."""

type Stage = Literal[
    "countdown",
    "position",
    "microphone",
    "flush",
    "room",
    "place",
    "background",
    "step",
    "repeat",
    "pair",
    "restoring",
]
"""pair: two fans run together, to hear whether they pulse. flush: the ticked fans run
at full speed, to cool the PC. position: they do so while people may position the
microphone. place: the same, after a check found that its place is not good enough."""

type Wish = Literal["check", "go on", "skip"]
"""What people press while they look for one, and to leave out the rest of the pairs."""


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


@dataclass(frozen=True, eq=False)
class HeardBefore:
    """What the start of a test learnt with the fans at full speed. The next one can go
    on from it while the microphone is still in the same place."""

    recording: Recording
    around: Surroundings
    samples: Floats
    room: Floats
    """The background then. Later ones are compared with this one, so that many small
    changes do not go unnoticed."""
    rate: int
    linked: frozenset[str]
    """Other speeds that follow the tested fans."""
    ignoring: tuple[str, ...]
    """The fans by name that stayed as they were."""
    usable: bool
    """Else people went on all the same, although the fans were hardly heard."""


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
    most_pairs: int = 9
    """Of fans that run together at the end. At 20 seconds each, three minutes."""
    calibration: MicrophoneCalibration | None = None
    earlier: SoundTestResult | None = None
    """A result with at least one finished fan to go on with. These are not tested
    again; the one that was being tested begins afresh. If all are finished, the test
    only records the background and listens to the pairs that are left."""

    air_cooled: bool = False
    """People have said that there is no water cooling in the PC."""

    wishes: SimpleQueue[Wish] | None = field(default=None, compare=False)
    """None where nobody can press anything. The test then ends if the microphone hears
    too little, rather than help to find a better place."""

    heard: HeardBefore | None = field(default=None, compare=False)
    """People have said that the microphone is still where it was then. Only the
    background noise is recorded again, and the PC is only cooled if it is warm."""
    on_heard: Callable[[HeardBefore], None] | None = field(default=None, compare=False)
    """Gets that once the microphone has its place, on the test's own thread."""

    on_heat: Callable[[HeatHistory], None] | None = field(default=None, compare=False)
    """Gets the temperatures so far, about once a second, on the test's own thread."""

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
class Place:
    """The microphone's, as it is right now."""

    advice: str
    share: float
    """How far the fans stand out from the room, for a bar from 0 to 1."""
    good: bool
    can_go_on: bool
    """The fans are heard at least a little."""
    hint: str
    """About air, where that is not sure."""
    minutes_left: int
    """Until the test ends by itself."""
    at_least: bool = False
    """The fans may stand out by more: that is known once they have stopped."""
    starts_in_s: int | None = None
    """Until the fans are recorded, if the microphone stays where it is. None if that
    waits for a better place, or for the fans."""


@dataclass(frozen=True)
class Progress:
    stage: Stage
    message: str
    """For the user, such as "Measuring Exhaust at 45%"."""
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
    place: Place | None = None
    """Set while people look for a better one."""
    finished: FanResult | None = None
    """Set once for each fan, when all its speeds are done."""
    result: SoundTestResult | None = None
    """Comes with finished: everything so far, to be saved against a crash."""
    slow: bool = False
    """The test has taken more than twice the estimate, and ends at three times."""
    lost: bool = False
    """FanControl does not take the fans back, so they may be standing still."""
    to_repeat: int = 0
    """Speeds of this fan still to be recorded again, with the present one."""
    so_far: SoFar | None = None
    """Of the check of the microphone's position, from its first recording on."""


@dataclass(frozen=True)
class SoundTestResult:
    profile: Profile
    spectra: Mapping[str, Spectrum]
