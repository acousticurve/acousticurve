"""What the window needs from outside. The demo gives it stand-ins."""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from ..audio.devices import InputDevice
from ..curves.plan import CurvePlan, Point
from ..dsp.arrays import Floats
from ..fancontrol.model import (
    Fan,
    FanLink,
    LongTestLink,
    Readings,
    Temperature,
    Told,
)
from ..measure.cooling import CoolingProgress
from ..measure.cooling_model import CoolingResult, CoolingTestPlan
from ..measure.model import Microphone, Progress, SoundTestPlan, SoundTestResult
from ..measure.soundtest import CheckedPlace
from ..profile.store import Profile
from ..sensors.recorder import Recorder
from ..sensors.style import Style, style_of_this_pc
from ..updates import Release
from .fit import Fit, fit_of

if TYPE_CHECKING:
    from .library import Library

type OnBlock = Callable[[Floats, bool], None]
type DevicesChanged = Callable[[bool | None], None]
"""Whether a microphone came or went. None: only that it may have."""
"""Gets each block of samples and whether it clipped, on any thread."""

type RunSoundTest = Callable[
    [
        FanLink,
        LiveMicrophone,
        SoundTestPlan,
        Callable[[Progress], None],
        threading.Event,
    ],
    SoundTestResult,
]
"""Link, microphone, plan, on_progress, cancelled. Raises SoundTestError."""
type CheckPosition = Callable[
    [
        FanLink,
        LiveMicrophone,
        SoundTestPlan,
        Callable[[Progress], None],
        threading.Event,
    ],
    CheckedPlace,
]
"""The same for the first part of it alone."""


class LiveMicrophone(Microphone, Protocol):
    """A running microphone. Its blocks keep coming while it records."""

    @property
    def rate(self) -> int: ...

    @property
    def error(self) -> str | None:
        """Set once the microphone goes away by itself."""
        ...

    def stop(self) -> None: ...


@dataclass(frozen=True)
class SavedResult:
    result: SoundTestResult
    path: Path


@dataclass(frozen=True)
class CoolingSetup:
    plan: CoolingTestPlan
    limits: Mapping[str, float]
    """By temperature, each at least 5 degrees below the maximum of the part if that is
    known. The test's config has every fan at 100% there."""
    sound: Profile
    """Which speeds are quiet, for the speeds that the test tries together at the
    end."""
    earlier: CoolingResult | None = None
    """To go on with. One with all its steps goes straight to the speeds together."""
    air_cooled: bool = False
    """People have said that there is no water cooling in the PC."""
    has_gpu: bool = True
    """A separate one, as Windows or people have said."""
    sound_file: str = ""
    """The name of the file that has the sound test. Empty if it is not saved."""


@dataclass(frozen=True)
class GpuFound:
    separate: bool | None
    """Whether Windows lists a GPU that is not a part of the CPU. None if that cannot be
    told."""
    runs_load: bool
    """Whether the cooling test can put a GPU under load."""


class CoolingRun(Protocol):
    """One cooling test, for one use."""

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: threading.Event,
        save: Callable[[CoolingResult], None],
    ) -> CoolingResult:
        """Takes hours. Raises CoolingTestError with what was measured by then.

        However this ends, the loads have stopped and link.end() was called.

        save: gets the result so far after every step. It may raise OSError, and the
        test then goes on.
        """
        ...

    def skip_everyday(self) -> None:
        """Go on with what was recorded of normal use so far. From any thread, and
        also before run()."""
        ...


@dataclass(frozen=True)
class SavedCooling:
    result: CoolingResult
    path: Path
    measured: date | None = None
    saved: datetime | None = None
    """When it was measured last, as well as anybody knows. None for one of this
    window."""


@dataclass(frozen=True)
class FanCurve:
    """One fan's new curve beside the one it has, in Celsius and percent."""

    name: str
    text: str
    """What it follows, and which speeds it skips."""
    new: tuple[Point, ...]
    """Against the temperature of the part that this fan cools most. Other parts can
    only make it faster."""
    part: str
    """That part, such as "GPU"."""
    limit_c: float
    """Of that part."""
    now: tuple[Point, ...] = ()
    """The curve in the user's config, if that follows the same part. Else empty."""
    skips: tuple[tuple[float, float], ...] = ()
    """The speeds that the new curve jumps over, from and to."""


@dataclass(frozen=True)
class ExpectedHeat:
    """One part with a limit, under the test's load with the new curves."""

    name: str
    part: str
    """Shorter, such as "GPU"."""
    limit_c: float
    celsius: float | None
    """None if the test did not measure it."""
    heated: bool
    """False: no load of the test heated it, so other programs can get it hotter."""


@dataclass(frozen=True)
class ProposedCurves:
    fans: tuple[FanCurve, ...]
    change_db: float
    """Under the test's load, all fans together, against full speed. Below zero is
    quieter."""
    expected: tuple[ExpectedHeat, ...]
    """Every part with a limit."""
    checked: bool
    """These speeds were tried together, or no fan is slower than it was then."""
    notes: tuple[str, ...]
    """For the user."""
    plan: CurvePlan | None = None
    """What save_curves saves. The demo has none."""
    config: Mapping[str, object] = field(default_factory=dict)
    """The user's own, that the plan was made for."""
    ours: str = ""
    """The name of the config that FanControl uses now, if the app has saved it. The
    plan is then made for the one that the user had before, if that is known."""
    own: str = ""
    """The name of the user's own, to go back to. Empty if nobody knows it."""
    list_is_damaged: bool = False
    """The list of saved configs could not be read, or not all of it. So both names may
    be wrong."""


@dataclass(frozen=True)
class SavedCurves:
    name: str
    """Of the new config, as FanControl lists it."""
    path: Path
    before: str
    """The name of the user's own config, to go back to. Empty if nobody knows it."""
    notes: tuple[str, ...] = ()
    """Which of the user's settings the new config does without."""


@dataclass(frozen=True)
class InUse:
    """The config that FanControl has now."""

    path: Path
    own: str
    """The name of the user's own. Empty if nobody knows it."""
    ours: bool
    """The app has saved it, and it is not the user's own."""
    fans: tuple[str, ...] = ()
    """The identifiers of those that have a new curve in it, as far as anybody knows."""


class FitOf(Protocol):
    """As fit.fit_of."""

    def __call__(
        self,
        result: CoolingResult,
        fans: Sequence[Fan],
        temperatures: Sequence[Temperature],
        readings: Readings,
        sound: Profile | None = None,
        sound_is_newer: bool | None = None,
    ) -> Fit: ...


@dataclass(frozen=True)
class CoolingServices:
    """What the cooling test and the curves need. See Services for the threads."""

    prepare_test: Callable[[LongTestLink, CoolingSetup], CoolingRun]
    """Nothing starts before run()."""
    save: Callable[[CoolingResult, Path | None], Path]
    """Like Services.save_profile. Called on the thread of the test, while it runs."""
    load_latest: Callable[[], SavedCooling | None]
    propose_curves: Callable[[FanLink, Profile, CoolingResult], ProposedCurves]
    """Raises CurveError with a text for the user."""
    save_curves: Callable[[FanLink, ProposedCurves, str, str], SavedCurves]
    """As a new config beside the user's own, which does not change. With the names of
    the files of the sound test and the cooling test that it is made from. Raises
    CurveError or OSError."""
    use_curves: Callable[[FanLink, SavedCurves], None]
    """Has FanControl load that config. Raises FanControlError."""
    use_own_config: Callable[[FanLink, str], None]
    """Has FanControl load the user's own config of that name again, while it uses one
    that the app has saved. Raises FanControlError, also if it does not."""
    in_use: Callable[[FanLink], InUse]
    """Raises FanControlError."""
    look_for_gpu: Callable[[], GpuFound]
    """Takes about a second. On a thread of its own."""
    on_battery: Callable[[], bool]
    """Asked every second or so on the window's own thread."""
    fit: FitOf = fit_of
    """Quick."""


def _nothing_changes(changed: DevicesChanged) -> Callable[[], None]:
    """For the demo and the tests."""
    return lambda: None


def _stay_offline(ended: threading.Event) -> Release | None:
    """For the demo and the tests."""
    return None


@dataclass(frozen=True)
class Services:
    """All but settings_path, cooling.prepare_test and cooling.on_battery may be slow,
    and are called on worker threads.

    FanControl, both tests and the curves share one thread, so their calls never
    overlap. So do the calls about microphones, and those about saved results.
    """

    list_microphones: Callable[[], list[InputDevice]]
    refresh_microphones: Callable[[], list[InputDevice]]
    """Called only while no microphone is open."""
    open_microphone: Callable[[InputDevice, OnBlock], LiveMicrophone]
    """Returns it running, or raises MicrophoneError."""
    connect: Callable[[Told], LongTestLink]
    """Raises FanControlError."""
    run_sound_test: RunSoundTest
    check_position: CheckPosition
    save_profile: Callable[[SoundTestResult, Path | None], Path]
    """Where it was saved before, or None for a new file. Returns where it is now."""
    load_latest: Callable[[], SavedResult | None]
    save_report: Callable[[Path, Path | None, Sequence[str]], None]
    """Where to, the file of the result, and what Results says. Raises OSError."""
    cooling: CoolingServices
    library: Library
    """Everything that is saved."""
    recorder: Recorder
    """Hears what the connection reads. It has a thread of its own."""
    settings_path: Path
    style_of_this_pc: Callable[[], Style] = style_of_this_pc
    """How it writes numbers. Quick."""
    look_for_update: Callable[[threading.Event], Release | None] = _stay_offline
    """Goes online, until the event is set. On a thread of its own. Raises
    UpdateError."""
    watch_microphones: Callable[[DevicesChanged], Callable[[], None]] = _nothing_changes
    """Calls what it is given, on another thread, when audio devices come or go. Returns
    what ends that. Both are quick."""
