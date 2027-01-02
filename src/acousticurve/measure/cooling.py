"""The cooling test: how warm each part gets when one fan runs slower."""

import logging
import math
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from itertools import pairwise
from threading import Event
from types import MappingProxyType
from typing import Literal, override

import numpy as np

from ..dsp.arrays import Floats
from ..fancontrol.board import is_board
from ..fancontrol.guards import (
    GUARD_BAND_C,
    LONG_TEST_BAND_C,
    full_speed_at,
    guard_percent,
    is_believable,
    is_memory,
)
from ..fancontrol.model import (
    FanControlError,
    FansStandStillError,
    LongTestLink,
    NoAnswerError,
    Readings,
    Temperature,
    TooWarmError,
)
from ..fancontrol.options import device_of
from ..fancontrol.warmth import part_of, separate_gpus, starts_below_c
from ..limits import AT_ONCE_C, FULL_SPEED_C, TOO_WARM_C
from ..profile.store import HeatAtEnd
from . import system
from .board_sensors import BoardSensor, without, wrong_sensors
from .cooling_fans import SpeedRecord, number
from .cooling_heat import (
    SOURCE_NAMES,
    busy_sources,
    compare_with_full,
    compare_with_last,
    heat_sources,
    judge,
    power_changes,
    power_notes,
)
from .cooling_model import (
    ALL_AT_FULL,
    ENDED_EARLY,
    ENDED_EARLY_0_0_1,
    LESS_LOAD,
    MATTERS_C,
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    FewCores,
    HeatSource,
    LeftOutStep,
    Load,
    LoadRunner,
    PowerMeter,
    ProcessorMeter,
    Shares,
    SpeedCheck,
    TemperatureLog,
    WhyLeftOut,
    full_load,
    joined,
    less_load,
    load_name,
)
from .cooling_resume import FULL, open_steps, slower_percents, what_changed
from .cooling_step import SHARES, LessLoad, MeasuredStep, least_shares, shares_of
from .cooling_time import (
    BEFORE_LOAD_S,
    CHECK_LASTS_S,
    COOL_DOWN_S,
    FULL_SPEED_S,
    TimeLeft,
    steps_with_all,
)
from .cooling_together import (
    expected_at,
    is_shared,
    leaves_room,
    may_slow_all,
    own_speed,
    tells_enough,
)
from .few_cores import (
    BOOSTS_S,
    COOLS_S,
    HOTTER_C,
    JUMPS_IN_S,
    REST_S,
    SETTLES_S,
    TRY_S,
    WARMS_S,
    after_boost,
    ends_at,
    has_more_room,
    hotter_c,
    in_which,
    slowness_s,
)
from .gpu_sensor import TRIED_C, GpuSensor
from .load_check import AFTER, stayed_idle, warmed
from .model import STOPPED
from .power import NvidiaPower
from .settling import INTERVAL_S, WINDOW, Recording

type CoolingStage = Literal[
    "checking",
    "everyday",
    "cool-down",
    "find-load",
    "load-rise",
    "few-cores",
    "shared",
    "step",
    "repeat",
    "check",
    "restoring",
]
type EndedBy = Literal["stop", "heat", "fault", "gpu"]
"""As a sound test's profile says it, and what GpuTrouble tells more about."""
type GpuTrouble = Literal[
    "not-listed", "no-value", "no-load", "not-in-test", "lost", "wrong-sensor"
]
"""Why there can be no curves for this PC's GPU, so its test does not go on. FanControl
does not list its temperature, or shows no value even while the GPU works. The GPU load
does not run. An earlier test, to go on with, did not have the GPU under load. Or the
temperature was lost during the test."""
type MakeCheck = Callable[[CoolingResult], SpeedCheck]

_TAKES_OVER_S = 3
"""Until a chip shows the lowered load, not the one before."""
_RISES_IN_S, _RISES_BY_C = 20, 1.0
_FALLS_IN_S, _FALLS_BY_C = 60, 0.2
"""A part that has less load now is still too warm if it rises, or falls no more. Slow
ones, such as RAM, take some minutes to cool down."""
_FOUND_AFTER_S = 90
"""Of a load that nothing gets too hot under. Before, nobody can tell where a part on a
slow cooler ends up."""
_COOLS_FOR_TRY_C, _COOLS_FOR_TRY_S = 12.0, 240.0
"""How far a part cools down before a try that shows which load heats it, and how long
that takes at most."""
_STILL_RISING_C = 1.0
"""Warmer than this in the minute at full speed, and the fans do not help."""
_NEW_READING_S = 10.0
"""How late a sensor that is seldom read can be."""
_LONGEST_READING_S = 600.0
_LOOKS_FOR = 30
"""Readings of the board's sensors before the test."""
_NOT_WITHOUT_LOAD_C = 80.0
"""No part of the board is that hot before the test, and also stays exactly there."""
_MATTERS_BELOW_C = 15.0
"""So far below its limit, a sensor of the board needs no exact value."""
_JUMP_C = 10.0
"""More than a drive heats up between two readings, as no load of the test uses it."""
_COOL_ENOUGH_C = 1.5
"""So far below its limit every part has to be before a fan gets slower. Under a slow
cooler it would else be too warm again at once, whatever that fan does."""
_NEARLY_C = 1.0
"""Warmer than with all fans at the shared speed is cool enough too: a part that is
always close to its limit would else need all fans at 100% before every step."""
_LONGEST_COOLING_S = 600.0
_PEAK_S = 10
"""A processor's reading can jump by some degrees from second to second."""
_RISES_FOR = 5
"""Readings in a row that each are higher than the one before: no jumping does that for
long."""
_SHOWN_LATE_S = 3
"""Once a load has stopped: FanControl can show temperatures that are a few seconds old,
and a chip can heat up by far more than a degree in that time."""
_BUSY_AFTER_S = 30
"""What a program does for a moment does not count."""
_MOST_NAMED = 3
"""Parts in one note."""
_PASSES_S = 90, 240
"""How long all fans keep a speed, at least and at most, to see whether there is room
for the next slower one. That saves a step, which takes two or three times as long."""
_CHECKED_WINDOWS = 3
"""How many windows have to be steady in the check, as nothing comes after it."""
_CHECKED_PER_MINUTE = 0.05
"""Below that they are. On a slow cooler, half a degree can still be missing then."""
_CORES_WINDOWS = 2
"""The same for a chip with several sensors, in the steps of the test. Even the average
of cores that jump can hide a slow rise for one window."""
_FAR_BELOW_C = 2.0
"""A part that stays so far below its limit decides nothing in the check."""
_HAS_RISEN_C, _GOES_ON = 0.3, 1.5
"""A part that got this much warmer in the second half of a round can get warmer by so
many times as much again."""
_SLOWEST_MIN = 25.0
"""How long the slowest coolers, big water loops, take for 63% of a change. What a part
still warms in a minute, times this, is the most that it can still warm."""
_LONGEST_GAP_S = 10
"""Without a temperature, or without any answer from FanControl."""
_LONGEST_PAUSE_S = 30.0
_NAP_S = 0.25
_WAKE_S = 20.0
_TRY_S = 10.0
"""For the GPU load to start, and to end again with an error if it cannot run here."""
_SPARE_S = 10.0
"""A load that nobody stops ends so much later than it had to."""
_STILL_WARM_C = 3.0
"""Warmer than before that try. The test must not refuse to start because of it."""
_COOL_FOR_START_S = 600.0
"""How long a PC that is warm from everyday use gets to cool down."""
_COOLER_C = 2.0
"""Below where the test may start, so that it does not refuse again."""
_STARTS_BY_ITSELF = 60.0
"""Percent. Below that, a fan that has stopped may need a push."""
_PUSH_S = 3
"""At full speed, for the command to arrive and the fan to start."""
_STARTS_IN_S = 60.0
"""At full speed. A board can take most of that to give a fan more."""
_STILL_WARMS_C = 0.5
_SLOWEST_TRIED = 25.0
"""Percent, of any fan in the check: nobody knows how much slower ones cool."""
_WARMED_C = 5.0
"""A GPU that gets this much warmer under a load is the one that it runs on."""

OVER_LIMIT = "above its limit"
"""In every text about heat that ended the test or its check, after the name of what got
hot. What people can do about it is for the window to say, as it knows how high it lets
them set a limit."""
_OLDER_WORDS = "close to its limit"
"""Of tests that ended some degrees below a limit."""


def is_about_heat(text: str) -> bool:
    """The words that a test ended with, also an older one."""
    return OVER_LIMIT in text or _OLDER_WORDS in text


_CHECKING = "Checking the new speeds together"
_NO_CPU_LOAD = (
    " Half of the CPU load was still too much. Other programs can make your CPU hotter "
    "than this test did."
)
_NO_RAM_LOAD = " The other loads still warm your RAM."
_NOT_CHECKED = "The new speeds were not checked"
_NOT_CONFIRMED = "The new speeds are not confirmed"
_COMPARED_WITH_END = (
    "the power draw was different at the start and the end, so its steps were compared "
    "with the end."
)
_UNMEASURED = " showed no temperature when the test began, so it was not measured."

_NOTHING: Mapping[str, float] = MappingProxyType({})

_logger = logging.getLogger(__name__)


class CoolingTestError(Exception):
    """The test ended early, or something went wrong after it. The loads are stopped.

    The text is for the user, and says all of it.
    """

    def __init__(
        self,
        text: str,
        result: CoolingResult | None = None,
        *,
        fans_back: bool = True,
        ended: str = "",
        ended_by: EndedBy | None = None,
        still: str = "",
        heat: Sequence[HeatAtEnd] = (),
        gpu: GpuTrouble | None = None,
    ) -> None:
        super().__init__(text)
        self.result = result
        """What was measured by then; None if no part of the test was finished."""
        self.fans_back = fans_back
        """Whether every fan is on the user's own config again."""
        self.ended = ended
        """The part of the text that says why the test did not finish. Empty if it did,
        and the trouble came afterwards."""
        self.ended_by = ended_by
        """None if the test finished."""
        self.still = still
        """That a fan does not spin, although the user's settings are back."""
        self.heat = tuple(heat)
        """When heat ended the test: every part with a limit."""
        self.gpu = gpu
        """When ended_by is "gpu": what is wrong with it."""


@dataclass(frozen=True)
class CoolingProgress:
    stage: CoolingStage
    message: str
    """For the user, such as "CPU load, Exhaust at 50%"."""
    done: int
    total: int
    """Steps, also those from before a stop and those left out. Everyday use and cooling
    down are not counted."""
    seconds_left: float | None = 0.0
    """Until the whole test is over, everyday use included. Told again whenever its
    minutes change. None if nobody can tell."""
    everyday_left_s: float = 0.0
    """Until the PC must be left alone."""
    loads: tuple[Load, ...] = ()
    """That run now, or next while the PC cools down."""
    fan: str | None = None
    """The identifier of the one that runs slower."""
    percent: float | None = None
    """Its speed. Without a fan, that of all of them, if that is not 100%."""
    round: int = 0
    """Of the check, from 1."""
    lost: bool = False
    """FanControl does not take the fans back, so they may be stopped."""
    others: float = FULL
    """Percent of the tested fans that this step is not about."""
    cores: int = 0
    """On how many cores the CPU load runs, if not on all."""


class _StoppedError(Exception):
    """The test cannot go on. The text is for the user."""


class _HotError(_StoppedError):
    """Something is too hot even with every tested fan at full speed."""

    def __init__(self, text: str, sensor: str) -> None:
        super().__init__(text)
        self.sensor = sensor


class _GpuError(_StoppedError):
    """Nothing would be known about the heat of a separate GPU."""

    def __init__(self, text: str, trouble: GpuTrouble) -> None:
        super().__init__(text)
        self.trouble: GpuTrouble = trouble


class _TooWarmError(Exception):
    """A temperature got above its limit while a fan ran slower."""

    def __init__(self, sensor: str) -> None:
        super().__init__(sensor)
        self.sensor = sensor


@dataclass(frozen=True)
class _TooHot:
    """What ended the load on a few cores."""

    sensor: str
    reached_c: float


class _LoadTooHotError(_TooWarmError):
    """The load leaves no room for a slower fan."""

    ends_c: float | None = None
    """Where the sensor would have ended up, if that is known."""


class _AsEvent(Event):
    """What the test asks to know if somebody has stopped it, for the link."""

    def __init__(self, cancelled: Callable[[], bool]) -> None:
        super().__init__()
        self._cancelled = cancelled

    @override
    def is_set(self) -> bool:
        return self._cancelled()


@dataclass(frozen=True)
class _Afterwards:
    """What went wrong while the fans were given back, for the user."""

    lost: str = ""
    """They are still on the test's config."""
    still: str = ""
    load: str = ""


class CoolingTest:
    def __init__(
        self,
        link: LongTestLink,
        loads: LoadRunner,
        plan: CoolingTestPlan,
        limits: Mapping[str, float],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        graphics_power: PowerMeter | None = None,
        earlier: CoolingResult | None = None,
        *,
        processor_power: ProcessorMeter | None = None,
        air_cooled: bool = False,
        spins_from: Mapping[str, float] = _NOTHING,
        has_gpu: bool | None = None,
    ) -> None:
        """Guarded temperatures without a limit here keep the one of FanControl's guard,
        and the memory gets its usual one, as the test heats it.

        All others are only measured.

        earlier: of a test that was stopped, or whose speeds were not checked, to go on
        with it. The plan is then the earlier result's own.

        air_cooled: people have said that there is no water cooling in the PC.

        spins_from: the slowest percent at which each fan is known to spin. It runs no
        slower in the test. One of which nothing is known is not in it.

        has_gpu: a separate one, as graphics_load.has_separate_gpu tells, or people if
        that cannot. Unless it is False, the test needs its temperature and its load. If
        it is None, what is known from the earlier result counts.
        """
        self._link = link
        self._loads = loads
        self._plan = plan
        self._given_limits = limits
        self._limits = dict(limits)
        self._clock = clock
        self._sleep = sleep
        self._meter = graphics_power or NvidiaPower()
        self._processor_meter = processor_power
        self._earlier = earlier
        self._air_cooled = air_cooled
        self._spins_from = spins_from
        if has_gpu is None and earlier is not None:
            has_gpu = earlier.has_gpu
        self._has_gpu = has_gpu
        self._everyday_over = Event()

        self._on_progress: Callable[[CoolingProgress], None] = lambda progress: None
        self._cancelled: Callable[[], bool] = lambda: False
        self._save: Callable[[CoolingResult], None] = lambda result: None
        self._now = CoolingProgress("checking", "", 0, 0)
        self._told: tuple[str, int | None] | None = None
        self._total = 0
        self._time = TimeLeft(plan, {}, 0)

        self._fans: dict[str, str] = {}
        self._percents: dict[str, float] = {}
        """That the tested fans are asked for. Empty while they are not the test's."""
        self._slowed: tuple[str | None, float] | None = None
        """The one that is to run slower in this step, and its speed in the plan. None:
        all of them."""
        self._shared = FULL
        """The speed of all fans but the one that is measured."""
        self._others: Mapping[str, float] = _NOTHING
        """What each of them runs at then. Empty at 100%."""
        self._usual: Mapping[str, float] = _NOTHING
        """The temperatures with all fans at that speed."""
        self._moved = False
        """One of them may still be on its way to a new speed."""
        self._spun: set[str] = set()
        """Those that have shown an RPM."""
        self._stopped_s: dict[str, float] = {}
        """How long a fan at full speed has shown 0 RPM."""
        self._names: dict[str, str] = {}
        self._unmeasured: dict[str, tuple[str, float]] = {}
        """Names and limits of the guarded temperatures that show nothing."""
        self._guard_limits: dict[str, float] = {}
        """The protection in the test's config has every fan at 100% at the limit, or
        here if that is lower."""
        self._maximums: dict[str, float] = {}
        """Of the parts for which one is known."""
        self._own_names: dict[str, str] = {}
        self._board: dict[str, BoardSensor] = {}
        """The sensors of the motherboard, without those under the user's own curves.
        FanControl does not protect them, as any of them can be wrong."""
        self._wrong: set[str] = set()
        """Those of them that nothing relies on any more. The limit is infinite, as
        some of what runs then may still ask for it."""
        self._new_check = False
        """One was found wrong, so the check has to be made again without it."""
        self._heated_by: dict[str, HeatSource] = {}
        """The guarded temperatures of the processor and graphics cards."""
        self._chips: dict[str, str] = {}
        """Which processor or graphics card each of their temperatures belongs to."""
        self._gpus: set[str] = set()
        """Every temperature of any GPU, also those that are only measured."""
        self._cards: set[str] = set()
        """Those that the GPU load has to warm. One in the processor is not among them
        if there may be a card besides."""
        self._gpu_sensor: GpuSensor | None = None
        """The one that people named for their GPU, if they did."""
        self._why_again = ""
        """Why the load starts again with less, for the time until then."""
        self._read_every_s: dict[str, float] = {}
        self._latest: dict[str, float] = {}
        self._before: dict[str, float] = {}
        """The reading before the latest one."""
        self._recent: dict[str, deque[float]] = {}
        """The last readings of each, for an average."""
        self._read_at: dict[str, float] = {}
        """When each temperature was last seen to be a new reading."""
        self._warmed: set[HeatSource] = set()
        """What a load has warmed in this run, so its temperature is not stuck."""
        self._missed: dict[str, int] = {}
        self._readings: Readings | None = None
        self._silent_since: float | None = None
        """When FanControl did not answer for the first time."""
        self._due = 0.0
        self._can: list[Load] = []
        self._active: tuple[Load, ...] = ()
        """The loads that run now."""
        self._started_at: dict[str, float] = {}
        """What each GPU showed when the latest load started."""
        self._busy_cards: set[str] = set()
        """Of the GPUs, those that a load has warmed."""
        self._waking = False
        self._shares: Shares = {}
        self._tries = 0
        """The most steps that the load of now can take."""
        self._warm_to: dict[str, float] = {}
        """In a load's first step: what each part must stay below, or it is too much."""
        self._room: dict[str, float] = {}
        """The same, kept for the search for a lower load."""
        self._metered = False
        self._processor_metered = False

        self._part = 0
        self._everyday = TemperatureLog(INTERVAL_S, {})
        self._steps: list[CoolingStep] = []
        self._rises: list[TemperatureLog] = []
        self._left_out: list[LeftOutStep] = []
        self._notes: list[str] = []
        self._checks: list[CoolingStep] = []
        self._checked: dict[str, float] = {}
        self._up_to_limits = False
        self._few: FewCores | None = None

    def skip_everyday(self) -> None:
        """Go on with what was recorded so far. Any thread may call this."""
        self._everyday_over.set()

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: Callable[[], bool],
        save: Callable[[CoolingResult], None] | None = None,
        make_check: MakeCheck | None = None,
    ) -> CoolingResult:
        """Takes hours. For one use.

        save gets the result so far after every step, on the thread of the test. It may
        raise OSError; the test then goes on.

        make_check gets the finished result, and says which speeds to try together. What
        it raises is only noted. An earlier result that is complete goes straight to it.
        """
        self._on_progress = on_progress
        self._cancelled = cancelled
        if save is not None:
            self._save = save
        why: Exception | None = None
        system.keep_awake()
        try:
            self._measure(make_check)
        except Exception as error:  # hours of measurements must not be lost
            if not isinstance(error, _StoppedError | FanControlError):
                _logger.exception("unexpected failure")
            why = error
        finally:
            try:
                after = self._give_back()
            finally:
                system.let_sleep()
        return self._outcome(why, after)

    def _give_back(self) -> _Afterwards:
        """The heat stops before the fans are let go."""
        lost = still = load = ""
        self._active = ()
        self._percents = {}
        try:
            self._tell("restoring", "Restoring your fan settings")
        except Exception:  # only the window's
            _logger.exception("the progress could not be told")
        try:
            self._loads.stop()
        except Exception as error:  # the fans cannot wait for it
            _logger.exception("the load did not stop")
            load = f"The heat load did not stop: {error}. Restart the PC to end it."
        try:
            self._link.end(self._tell_lost)
        except FansStandStillError as error:
            still = str(error)
        except FanControlError as error:
            lost = str(error)
        except Exception as error:
            _logger.exception("the fans could not be given back")
            lost = f"Your fan settings may not be restored: {error}"
        for meter in filter(None, (self._meter, self._processor_meter)):
            with suppress(Exception):
                meter.stop()
        return _Afterwards(lost, still, load)

    def _tell_lost(self) -> None:
        self._tell(
            "restoring",
            "Your fans may be stopped. FanControl is not responding. If it is closed, "
            "start it now. AcoustiCurve keeps trying to restore your fan settings.",
            lost=True,
        )

    def _outcome(self, why: Exception | None, after: _Afterwards) -> CoolingResult:
        ended = ""
        if isinstance(why, _StoppedError | FanControlError):
            ended = str(why)
        elif why is not None:
            ended = f"Something went wrong: {why}"
        text = " ".join(t for t in (after.lost, after.still, after.load, ended) if t)
        if not text:
            return self._result()
        ended_by = _ended_by(why)
        result: CoolingResult | None = None
        if self._steps or self._has_everyday():
            if why is not None:
                self._notes.append(f"{ENDED_EARLY} {ended}")
            result = self._result()
        raise CoolingTestError(
            text,
            result,
            fans_back=not after.lost,
            ended=ended,
            ended_by=ended_by,
            still=after.still,
            heat=self._heat_at_end(why) if ended_by == "heat" else (),
            gpu=why.trouble if isinstance(why, _GpuError) else None,
        ) from why

    def _heat_at_end(self, why: Exception | None) -> list[HeatAtEnd]:
        latest = dict(self._latest)
        if isinstance(why, TooWarmError):
            latest[why.temperature.identifier] = why.celsius
        return [
            HeatAtEnd(sensor, self._names[sensor], latest[sensor], limit)
            for sensor, limit in self._real_limits().items()
            if sensor in latest and sensor in self._names
        ]

    def _measure(self, make_check: MakeCheck | None) -> None:
        # As far as it is known before anything was looked at.
        self._time = TimeLeft(
            self._plan,
            open_steps(self._plan, self._earlier),
            self._plan.everyday_s if self._earlier is None else 0.0,
            check=make_check is not None,
            earlier=self._earlier,
        )
        self._prepare()
        missing = open_steps(self._plan, self._earlier)
        if self._checked and not missing:
            make_check = None
        everyday_s = 0.0
        if missing:
            # What was checked before belongs to an unfinished result.
            self._checks.clear()
            self._checked.clear()
            everyday_s = 0.0 if self._has_everyday() else self._plan.everyday_s
        self._time = TimeLeft(
            self._plan,
            missing,
            everyday_s,
            check=make_check is not None,
            earlier=self._earlier,
        )
        if not self._loads.few_cores():
            self._time.few_cores_finished(0)
        if missing or make_check:
            self._look_at_the_board()
        check: SpeedCheck | None = None
        if not missing:
            # The fans need not be touched if there is nothing to try.
            check = self._made(make_check)
            if check is None:
                return
        if everyday_s:
            # Nobody should learn after half an hour that the test cannot start.
            self._tell("checking", "Checking that your fans are safe during the test")
            self._take_over(patient=False)
            self._hand_back()
            self._everyday = self._record_everyday()
            self._time.everyday_over()
            self._keep()
        self._take_over(patient=everyday_s > 0)
        for loads, fans in missing.items():
            self._test_loads(loads, fans)
        if missing:
            check = self._made(make_check)
        if check is not None:
            self._try_together(check, make_check)

    def _look_at_the_board(self) -> None:
        """Before anything relies on the limit of one of its sensors."""
        limits = {s: c for s, c in self._real_limits().items() if s in self._board}
        if not limits:
            return
        self._tell("checking", "Checking the sensors of your motherboard")
        self._start_clock()
        spare = self._new_recording()
        while spare.step_length < _LOOKS_FOR:
            self._read_into(spare)
        for sensor, limit in limits.items():
            hot = max(limit - GUARD_BAND_C, _NOT_WITHOUT_LOAD_C)
            if self._latest[sensor] >= hot and not self._board[sensor].has_moved:
                self._do_without(sensor, "always shows the same high value")

    def _take_over(self, *, patient: bool) -> None:
        """patient: a warm PC may cool down first, on the user's own curves."""
        until = self._clock() + _COOL_FOR_START_S
        while (warm := self._begin()) is not None:
            if not patient or self._clock() >= until:
                raise warm
            self._wait_until_cooler(warm.temperature, until)
        self._percents = dict.fromkeys(self._plan.fans, FULL)
        self._something_changed()
        self._start_clock()
        if not self._link.restart_covered:
            raise _StoppedError(
                "If the PC restarted during this long test, your fans might "
                "stay slow, so the test did not start. This can happen when "
                "the path of the AcoustiCurve folder is too long. Move it to "
                "a shorter one, such as C:\\AcoustiCurve, and try again."
            )

    def _begin(self) -> TooWarmError | None:
        """What is too warm for that, or None once the fans are the test's."""
        cards = [s for s, source in self._heated_by.items() if source == "gpu"]
        try:
            # FanControl can only protect what shows a temperature when this begins.
            self._wake(cards)
            if self._needs_gpu and self._shows_nothing(self._cards):
                raise _no_gpu_value()
            self._link.begin(
                self._plan.fans,
                FULL,
                {**self._limits_for_fancontrol(), **self._real_limits()},
                air_cooled=self._air_cooled,
                cancelled=_AsEvent(self._cancelled),
            )
        except TooWarmError as error:
            return error
        except FanControlError:
            self._check_cancelled()
            raise
        finally:
            self._end_wake()
        return None

    def _limits_for_fancontrol(self) -> dict[str, float]:
        """Also of what showed nothing at the start."""
        return {s: c for s, c in self._given_limits.items() if s not in self._limits}

    def _real_limits(self) -> dict[str, float]:
        return {s: c for s, c in self._limits.items() if s not in self._wrong}

    def _wait_until_cooler(self, temperature: Temperature, until: float) -> None:
        self._tell("cool-down", "Letting the PC cool down")
        self._start_clock()
        spare = self._new_recording()
        while self._clock() < until:
            shown = self._read_into(spare).temperatures.get(temperature.identifier)
            celsius = _celsius(shown)
            if celsius is None or celsius < starts_below_c(temperature) - _COOLER_C:
                return

    def _hand_back(self) -> None:
        """For everyday use."""
        self._percents = {}
        try:
            self._link.end(self._tell_lost)
        except FansStandStillError as error:
            if error.names:
                raise
            # Its own curve may well stop it.
            self._note(f"Before normal use was recorded: {error}")

    @property
    def _needs_gpu(self) -> bool:
        return self._has_gpu is not False

    def _look_for_gpu(self, listed: Sequence[Temperature]) -> None:
        """Raises _GpuError if the test could not show how warm a separate GPU gets."""
        gpus = [t for t in listed if part_of(t).source == "gpu"]
        cards = separate_gpus(gpus) if self._needs_gpu else gpus
        self._gpus = {t.identifier for t in gpus}
        self._cards = {t.identifier for t in cards if t.guarded}
        if not self._needs_gpu:
            return
        if not self._cards:
            unsure = self._has_gpu is None
            raise _GpuError(
                (
                    "AcoustiCurve could not find out whether your PC has a separate "
                    "GPU, and FanControl shows no temperature of one. "
                    if unsure
                    else "FanControl shows no temperature of your separate GPU. "
                )
                + "The cooling test needs it to protect the GPU and to calculate new "
                "curves. Turn on GPU, NvAPI or ADLX in FanControl's settings, restart "
                "FanControl, then try again.",
                "not-listed",
            )
        if "gpu" not in self._can:
            raise _no_gpu_load()
        said = next((t for t in cards if t.shows_gpu), None)
        if said is not None:
            self._gpu_sensor = GpuSensor(said.identifier, said.name)
        if self._earlier is not None and (
            not _loads_gpu(self._plan.loads)
            or self._earlier.gpu_sensor != (said.identifier if said else "")
        ):
            raise _gpu_not_in_test()

    def _shows_nothing(self, sensors: Collection[str]) -> bool:
        shown = self._read().temperatures
        return all(_celsius(shown.get(sensor)) is None for sensor in sensors)

    def _wake(self, sensors: Collection[str], *, least_s: float = 0.0) -> None:
        """A GPU in sleep mode shows no temperature. If a load is going to run on it, it
        gets something to do until it shows one. Call _end_wake afterwards.

        least_s: how long the load runs in any case, to see whether it can."""
        if "gpu" not in self._can or not _loads_gpu(self._plan.loads):
            return

        def asleep() -> bool:
            return any(self._shows_nothing([sensor]) for sensor in sensors)

        said = self._gpu_sensor if least_s else None
        cold = None if said is None else self._shown_by(said.identifier)

        def follows() -> bool:
            """Whether the sensor that people named gets warmer by this load alone."""
            if said is None or cold is None:
                return True
            now = self._shown_by(said.identifier)
            return now is not None and now >= cold + TRIED_C

        if not (least_s or asleep()):
            return
        self._tell("checking", "Trying the GPU load")
        self._waking = True
        try:
            # A little is enough, and the fans are on the user's own curves.
            self._loads.start({"gpu": SHARES["gpu"][-1]}, _WAKE_S + _SPARE_S)
        except OSError as error:
            _logger.warning("the GPU load could not start", exc_info=True)
            if self._needs_gpu:
                raise _no_gpu_load() from error
            return
        began = self._clock()
        while (passed := self._clock() - began) < _WAKE_S and (
            passed < least_s or asleep() or not follows()
        ):
            self._pause(INTERVAL_S)
            if not self._loads.running():
                if self._needs_gpu:
                    raise _no_gpu_load()
                return
        if said is not None and not follows():
            raise _GpuError(
                f"{said.name} did not get warmer while your GPU was under load, so it "
                "does not show your GPU temperature. Select another sensor, or turn on "
                "GPU, NvAPI or ADLX in FanControl's settings and restart FanControl.",
                "wrong-sensor",
            )

    def _called(self, sensor: str) -> str:
        """What people know it as. The sensor that they named for their GPU can have any
        name, such as that of a plugin."""
        said = self._gpu_sensor
        if said is not None and sensor == said.identifier:
            return "Your GPU"
        return self._names[sensor]

    def _shown_by(self, sensor: str) -> float | None:
        return _celsius(self._read().temperatures.get(sensor))

    def _end_wake(self) -> None:
        if self._waking:
            self._waking = False
            self._stop_load()

    def _read_once_cool(self, before: Mapping[str, float | None]) -> Readings:
        """After the GPU load was tried. A card that slept is not waited for, as it
        would sleep again."""
        until = self._clock() + _WAKE_S
        while True:
            readings = self._read()
            warm = [
                card
                for card in self._cards
                if (now := _celsius(readings.temperatures.get(card))) is not None
                and (old := _celsius(before.get(card))) is not None
                and now >= old + _STILL_WARM_C
            ]
            if not warm or self._clock() >= until:
                return readings
            self._pause(INTERVAL_S)

    def _start_clock(self) -> None:
        """Something took its time, and nobody had to read meanwhile."""
        self._due = self._clock()

    def _result(self) -> CoolingResult:
        # Also what showed nothing: the new curves have to protect it all the same.
        unmeasured = {
            sensor: known
            for sensor, known in self._unmeasured.items()
            if sensor not in self._names
        }
        result = CoolingResult(
            self._plan,
            self._fans,
            self._names | {sensor: name for sensor, (name, _) in unmeasured.items()},
            self._limits | {sensor: limit for sensor, (_, limit) in unmeasured.items()},
            tuple(self._steps),
            self._everyday,
            tuple(self._rises),
            tuple(self._left_out),
            checks=tuple(self._checks),
            checked=dict(self._checked),
            load_shares=least_shares(
                s for s in self._steps if s.loads in self._plan.loads
            ),
            has_gpu=self._has_gpu,
            gpu_sensor=self._gpu_sensor.identifier if self._gpu_sensor else "",
            maximums=dict(self._maximums),
            few_cores=self._few,
            up_to_limits=self._up_to_limits,
            own_names=self._own_names,
        )
        result = without(result, self._wrong)
        silent = [f"{name}{_UNMEASURED}" for name, _ in unmeasured.values()]
        return replace(result, notes=(*self._notes, *silent, *power_notes(result)))

    def _keep(self) -> None:
        try:
            self._save(self._result())
        except OSError as error:
            self._note(f"Not every step could be saved during the test: {error}")

    def _has_everyday(self) -> bool:
        return any(map(len, self._everyday.values.values()))

    def _prepare(self) -> None:
        fans = {fan.identifier: fan.name for fan in self._link.fans()}
        if not self._plan.fans:
            raise _StoppedError("Select at least one fan to test.")
        if any(fan not in fans for fan in self._plan.fans):
            raise _StoppedError(
                "FanControl no longer shows one of the fans you selected."
            )
        self._fans = {fan: fans[fan] for fan in self._plan.fans}

        listed = self._link.temperatures()
        self._maximums = {
            t.identifier: t.maximum_c for t in listed if t.maximum_c is not None
        }
        self._own_names = {t.identifier: t.own_name for t in listed if t.own_name}
        self._can = self._loads.available()
        self._look_for_gpu(listed)
        before = self._read().temperatures if self._needs_gpu else {}
        try:
            self._wake(self._cards, least_s=_TRY_S if self._needs_gpu else 0.0)
            readings = self._read()
        finally:
            self._end_wake()
        if any(_celsius(before.get(card)) is not None for card in self._cards):
            readings = self._read_once_cool(before)
        first = readings.temperatures
        if number(readings.power_w.get("gpu")) is None or self._gpu_sensor:
            self._metered = True
            self._meter.start()
        if self._processor_meter and number(readings.power_w.get("cpu")) is None:
            self._processor_metered = True
            self._processor_meter.start()
        for temperature in listed:
            sensor = temperature.identifier
            value = _celsius(first.get(sensor))
            source = part_of(temperature).source
            if value is not None:
                self._names[sensor] = temperature.name
                self._latest[sensor] = self._before[sensor] = value
                self._recent[sensor] = deque([value], maxlen=_PEAK_S)
                self._read_at[sensor] = self._clock()
                self._read_every_s[sensor] = temperature.read_every_s
                if is_board(sensor) and not temperature.guarded:
                    self._board[sensor] = BoardSensor(value)
                if temperature.guarded or is_memory(sensor):
                    usual = temperature.limit_c - FULL_SPEED_C
                    limit = self._limits.setdefault(sensor, usual)
                    self._guard_limits[sensor] = full_speed_at(temperature, limit)
                    if source is not None:
                        self._heated_by[sensor] = source
                if source is not None and (chip := device_of(sensor)):
                    self._chips[sensor] = chip
            else:
                if temperature.guarded:
                    usual = temperature.limit_c - FULL_SPEED_C
                    limit = self._limits.get(sensor, usual)
                    self._unmeasured[sensor] = temperature.name, limit
                if source == "gpu":
                    # Asleep. FanControl's side ends the test if it wakes up too warm.
                    self._limits.pop(sensor, None)
                if is_board(sensor):
                    # Many boards list one that nothing is connected to.
                    self._limits.pop(sensor, None)
        if self._needs_gpu and not self._cards & self._heated_by.keys():
            raise _no_gpu_value()
        if not self._names:
            raise _StoppedError("FanControl shows no temperatures.")
        if self._limits.keys() - self._names.keys():
            raise _StoppedError(
                "FanControl shows no value for a temperature that has a limit."
            )
        self._missed = dict.fromkeys(self._names, 0)

        self._plan = replace(self._plan, loads=self._possible_loads())
        slower = len(self._fans) * len(slower_percents(self._plan))
        self._total = len(self._plan.loads) * (slower + steps_with_all(self._plan))
        if self._earlier is not None:
            self._go_on_from(self._earlier)
            if self._needs_gpu and not self._cards & self._heated_by.keys():
                raise _gpu_not_in_test()

    def _possible_loads(self) -> tuple[tuple[Load, ...], ...]:
        """Without those that heat a part whose temperature nobody knows."""
        chosen = [
            load for load in self._can if any(load in s for s in self._plan.loads)
        ]
        if not chosen:
            raise _StoppedError("This PC cannot run any of the selected loads.")
        known = self._heated_by.values()
        unknown = [load for load in chosen if _heats(load) not in known]
        parts = " or ".join(
            dict.fromkeys(SOURCE_NAMES[_heats(load)] for load in unknown)
        )
        no_value = f"FanControl shows no temperature of your {parts}"
        if len(unknown) == len(chosen):
            raise _StoppedError(f"{no_value}, so no load can run safely.")
        if unknown:
            self._note(f"The {load_name(unknown)} was skipped because {no_value}.")
        safe = [load for load in chosen if load not in unknown]
        possible = [
            tuple(load for load in loads if load in safe) for loads in self._plan.loads
        ]
        return tuple(loads for loads in dict.fromkeys(possible) if loads)

    def _go_on_from(self, earlier: CoolingResult) -> None:
        never = {
            sensor
            for sensor, name in earlier.names.items()
            if f"{name}{_UNMEASURED}" in earlier.notes
        }
        for sensor in never & self._limits.keys():
            # It shows a value today, but the steps before have none to compare with.
            self._unmeasured[sensor] = self._names.pop(sensor), self._limits.pop(sensor)
            self._heated_by.pop(sensor, None)
        earlier = replace(
            earlier,
            names={s: name for s, name in earlier.names.items() if s not in never},
            limits={s: limit for s, limit in earlier.limits.items() if s not in never},
        )
        self._wrong |= wrong_sensors(earlier) & self._board.keys()
        for sensor in self._limits.keys() & self._board.keys():
            if sensor not in earlier.names or sensor in self._wrong:
                del self._limits[sensor]
        changed = what_changed(
            earlier, self._plan, self._fans, self._names, self._limits.keys()
        )
        if changed is not None:
            raise _StoppedError(
                f"The test cannot continue from where it stopped. {changed} "
                "Start a new cooling test."
            )
        self._names = {
            sensor: name
            for sensor, name in earlier.names.items()
            if self._names.get(sensor) == name
        }
        self._part = max((step.part + 1 for step in earlier.steps), default=0)
        self._everyday = earlier.everyday
        self._steps = [*earlier.steps]
        self._rises = [*earlier.load_rises]
        self._left_out = [*earlier.left_out]
        self._checks = [*earlier.checks]
        self._checked = dict(earlier.checked)
        self._up_to_limits = earlier.up_to_limits
        self._few = earlier.few_cores
        # These are made anew from the steps, and by the next check.
        old = power_notes(earlier)
        over = (
            ENDED_EARLY,
            ENDED_EARLY_0_0_1,
            _CHECKING,
            _NOT_CHECKED,
            _NOT_CONFIRMED,
            ALL_AT_FULL,
        )
        self._notes = [
            note
            for note in earlier.notes
            if note not in old
            and not note.startswith(over)
            and not note.endswith(_UNMEASURED)
        ]

    def _record_everyday(self) -> TemperatureLog:
        recording = self._new_recording()
        seconds = round(self._plan.everyday_s / INTERVAL_S)
        self._start_clock()
        while recording.step_length < seconds and not self._everyday_over.is_set():
            minutes = math.ceil((seconds - recording.step_length) * INTERVAL_S / 60)
            left = "1 minute" if minutes == 1 else f"{minutes} minutes"
            self._tell("everyday", f"Use your PC as usual for {left}")
            self._read_into(recording)
        return recording.log()

    def _test_loads(
        self, loads: tuple[Load, ...], missing: Mapping[str, Sequence[float]]
    ) -> None:
        name = load_name(loads)
        name = name[0].upper() + name[1:]
        full = f"{name}, all fans at 100%"
        begin = shares_of(self._steps, loads) or full_load(loads)
        search = LessLoad(begin)
        shares: Shares | None = begin
        first: CoolingStep | None = None
        hot: list[str] = []
        why = ""
        while shares is not None:
            if hot:
                *others, one = dict.fromkeys(map(self._called, hot))
                why = f"{', '.join(others)} and {one} each" if others else one
                why += f" got {OVER_LIMIT} even with all fans at 100%"
                self._why_again = f". {why}, so there is less load now"
                self._time.load_again()
                missing = self._begin_afresh(name, loads, missing, hot[-1])
            try:
                first = self._first_step(name, full, loads, missing, shares)
                break
            except _LoadTooHotError as too_hot:
                hot.append(too_hot.sensor)
                shares = self._find_shares(loads, search, hot, too_hot.ends_c)
                self._stop_load()
        if first is None or shares is None:
            self._recover(hot[-1])
            self._leave_out_load(name, loads, missing, hot[-1])
            return
        if hot:
            self._notes = [
                note
                for note in self._notes
                if not (note.startswith(name) and LESS_LOAD in note)
            ]
            note = f"{name}: {why}{LESS_LOAD}{less_load(shares)}."
            if shares.get("cpu") == 0:
                note += _NO_CPU_LOAD
            if shares.get("ram") == 0:
                note += _NO_RAM_LOAD
            self._note(note)
        self._keep()
        self._find_few_cores(name, loads, first)
        compared = self._slow_together(name, loads, first)

        for fan, percents in missing.items():
            to_do = [*percents]
            while to_do:
                percent = to_do.pop(0)
                if self._was_too_warm(loads, fan, percent):
                    # The test was stopped before it tried a faster speed.
                    self._try_halfway(name, loads, fan, percent, compared)
                    self._keep()
                    continue
                step = self._slower_step(name, loads, fan, percent, compared)
                speed = self._own_speed(fan, percent)
                same = [p for p in to_do if self._own_speed(fan, p) == speed]
                self._same_speed(same, step)
                to_do = to_do[len(same) :]
                if step is None and not to_do:
                    self._total += 1
                    self._time.steps += 1
                    self._try_halfway(name, loads, fan, [percent, *same][-1], compared)
                if step is not None and _changed_nothing(
                    compared, step, self._has_to_settle
                ):
                    # The guard may have held the fan at a higher speed than asked.
                    held = step.percents[fan]
                    for percent in to_do:
                        if self._own_speed(fan, percent) >= held:
                            self._leave_out(loads, fan, percent, "no-change")
                    to_do = [p for p in to_do if self._own_speed(fan, p) < held]
                self._keep()

        last = self._last_step(name, loads, compared)
        if last is None:
            pass
        elif last.power_change == "own":
            self._compare_with_last(compared, last)
            self._note(f"{name}: {_COMPARED_WITH_END}")
        self._keep()
        if compared is not first:
            self._slow_few_cores(name, loads)
        self._slow_no_more()
        if compared is not first:
            self._check_first(name, loads, first)
        self._stop_load()

    # The CPU load on a few cores

    def _find_few_cores(
        self, name: str, loads: tuple[Load, ...], first: CoolingStep
    ) -> None:
        """Whether that heats the CPU more than the load on all cores, which first shows
        with all fans at 100%."""
        known = self._few is not None and not has_more_room(self._few, self._limits)
        if known or loads != in_which(self._plan.loads):
            return
        shares, tries = self._shares, self._tries
        found = FewCores(loads)
        hottest, cpus = HOTTER_C, tuple(self._cpus())
        # Without any CPU load in the test, there is nothing to compare with.
        some = self._loads.few_cores() if shares.get("cpu", 1.0) else []
        for cores in some:
            tried = self._on_few_cores("few-cores", name, loads, shares, cores)
            if isinstance(tried, _TooHot):
                found = FewCores(
                    loads,
                    cores,
                    cpus,
                    too_hot=tried.sensor,
                    reached_c=tried.reached_c,
                )
                break
            if (hotter := hotter_c(first, tried, cpus)) >= hottest:
                found, hottest = FewCores(loads, cores, cpus, (tried,)), hotter
        if some:
            self._back_to_all_cores(name, loads, shares, tries)
        self._few = found
        self._time.few_cores_finished(2 if found.steps else 0)
        if some:
            self._keep()

    def _back_to_all_cores(
        self, name: str, loads: tuple[Load, ...], shares: Shares, tries: int
    ) -> None:
        """With all fans at 100% until that has settled. A CPU that had less to do may
        draw more power for a minute, and must not meet slow fans with that."""
        self._tell("few-cores", f"{name}, all fans at 100%", loads)
        self._start(loads, shares, tries)
        recording = self._new_recording()
        try:
            self._settle_at_full(recording)
        except _HotError as hot:
            # It could cool this load when that began with a cool PC.
            self._stop_load()
            self._recover(hot.sensor)
            cooling = self._new_recording()
            while cooling.step_length < COOL_DOWN_S / INTERVAL_S and any(
                map(cooling.falls, self._cpus())
            ):
                self._read_into(cooling)
                self._check_limits()
            self._start(loads, shares, tries)
            self._settle_at_full(self._new_recording())

    def _settle_at_full(self, recording: Recording) -> None:
        self._set_fans({})
        while recording.step_length < SETTLES_S / INTERVAL_S or (
            self._still_cools(recording)
        ):
            self._read_into(recording)
            self._check_limits()

    def _still_cools(self, recording: Recording) -> bool:
        """The CPU, for as long as is worth waiting for."""
        return recording.step_length < COOLS_S / INTERVAL_S and any(
            map(recording.falls, self._cpus())
        )

    def _slow_few_cores(self, name: str, loads: tuple[Load, ...]) -> None:
        """The same at the speed that all fans share, to see how much of what they do
        reaches the hottest core."""
        few = self._few
        if few is None or few.loads != loads or len(few.steps) != 1:
            return
        shares, tries = self._shares, self._tries
        tried = self._on_few_cores("few-cores", name, loads, shares, few.cores)
        if isinstance(tried, CoolingStep) and tried.percents == self._percents:
            self._few = replace(few, steps=(*few.steps, tried))
        self._set_fans({})
        self._start(loads, shares, tries)
        self._time.few_cores_finished(1)
        self._keep()

    def _on_few_cores(
        self,
        stage: CoolingStage,
        name: str,
        loads: tuple[Load, ...],
        shares: Shares,
        cores: int,
        which: int = 0,
    ) -> CoolingStep | _TooHot:
        """With the fans as they are. The caller starts the next load. which: round of
        the check.

        If something gets above its limit, that can be the heat that the load on all
        cores has left in the cooler. So only a second try counts, after a cooldown."""
        speeds = dict(self._percents)
        tried = self._once_on_few_cores(stage, name, loads, shares, cores, which)
        if isinstance(tried, _TooHot):
            self._set_fans(speeds)
            tried = self._once_on_few_cores(
                stage, name, loads, shares, cores, which, cold=True
            )
        return tried

    def _once_on_few_cores(
        self,
        stage: CoolingStage,
        name: str,
        loads: tuple[Load, ...],
        shares: Shares,
        cores: int,
        which: int,
        *,
        cold: bool = False,
    ) -> CoolingStep | _TooHot:
        """It stops as soon as something gets above its limit. The RAM load does not
        run meanwhile, as it keeps a third of the threads busy. cold: only once the CPU
        gets no cooler."""
        rest: Shares = {k: v for k, v in shares.items() if k not in ("cpu", "ram")}
        few: Shares = {
            k: 1.0 if k == "cpu" else v for k, v in shares.items() if k != "ram"
        }
        some = "1 core" if cores == 1 else f"{cores} cores"
        where = "" if which else f", all fans at {self._shared:.0f}%"
        self._tell(
            stage,
            f"{name}, CPU load on {some}{where}",
            loads,
            percent=self._shared if self._others else None,
            which=which,
            cores=cores,
        )
        self._time.few_cores_started()
        boosts = any(after_boost(self._rise(s)) is not None for s in self._cpus())
        not_yet_s = WARMS_S if cold else BOOSTS_S if boosts else 0.0
        recording, speeds = self._new_recording(), SpeedRecord()
        try:
            if any(rest.values()):
                self._start(loads, rest, 1)
            else:
                self._stop_load()
            while recording.step_length < REST_S / INTERVAL_S or (
                cold and self._still_cools(recording)
            ):
                self._read_into(recording)
                self._check_limits()
            self._start(loads, few, 1, cores)
            recording.start_step()
            while recording.step_length < not_yet_s / INTERVAL_S:
                self._read_into(recording)
                self._check_the_jump(recording)
                self._check_limits()
            recording.start_step()
            while recording.step_length < TRY_S / INTERVAL_S:
                speeds.add(self._read_into(recording))
                self._check_the_jump(recording)
                self._check_limits()
        except (_TooWarmError, _HotError) as hot:
            reached_c = self._latest[hot.sensor]
            self._stop_load()
            if isinstance(hot, _HotError) and hot.sensor not in self._cpus():
                raise
            self._recover(hot.sensor)
            return _TooHot(hot.sensor, reached_c)
        step = CoolingStep(
            loads,
            speeds.percents(self._percents, self._spun),
            recording.averages() | self._ends_on_few(recording),
            recording.settled(),
            recording.power(),
            asked=self._shared,
            part=self._part,
        )
        self._log_step(self._now.message, step)
        return step

    def _ends_on_few(self, recording: Recording) -> dict[str, float]:
        """Where the temperatures of the CPU end up, by how slow its cooler was in the
        last step that began with a cool PC."""
        found: dict[str, float] = {}
        for sensor in self._cpus():
            rise = self._rise(sensor)
            _, seen = recording.around_start(sensor, 0, recording.step_length)
            later = after_boost(rise)
            slowness = slowness_s(rise if later is None else later)
            found[sensor] = ends_at(np.array(seen, float), slowness)
        return found

    def _rise(self, sensor: str) -> Floats:
        """From the start of the last load that began with a cool PC."""
        rise = self._rises[-1].values.get(sensor, np.empty(0))
        return rise[round(BEFORE_LOAD_S / INTERVAL_S) :]

    def _check_the_jump(self, recording: Recording) -> None:
        """A core is as hot as it gets within seconds, too soon for an average."""
        if recording.step_length > JUMPS_IN_S / INTERVAL_S:
            return
        for sensor in self._cpus():
            latest = self._latest[sensor]
            if latest >= self._limits[sensor] + FULL_SPEED_C > self._before[sensor]:
                raise _TooWarmError(sensor)

    def _cpus(self) -> list[str]:
        """The temperatures of the CPU that have a limit."""
        return [s for s in self._limits if self._heated_by.get(s) == "cpu"]

    def _check_first(
        self, name: str, loads: tuple[Load, ...], first: CoolingStep
    ) -> None:
        """All fans at 100% once more, if the power was another one when they all ran
        slower: only that tells whether they or another program changed it."""
        shared = [
            step
            for step in self._steps
            if (step.part, step.loads) == (first.part, loads)
            and is_shared(step)
            and step.power_change != "disturbed"
        ]
        if not shared or not power_changes(first, shared[-1]):
            return
        self._total += 1
        self._time.steps += 1
        # Stays if the test is stopped now: when it goes on, nothing is left to measure.
        doubt = (
            f"{name}: the power draw changed during the test, probably because of "
            "another program, so the expected temperatures are less reliable."
        )
        self._note(doubt)
        self._keep()
        again = self._last_step(name, loads, first)
        if again is None or again.power_change == "disturbed":
            return
        self._notes.remove(doubt)
        if again.power_change == "own":
            self._steps = compare_with_full(self._steps, first, again)
            self._note(f"{name}: {_COMPARED_WITH_END}")
        self._keep()

    def _slow_together(
        self, name: str, loads: tuple[Load, ...], full: CoolingStep
    ) -> CoolingStep:
        """All fans to the slowest shared speed that leaves room to slow one of them
        further. The step with all fans at the speed that the others then keep: full if
        that is 100%."""
        if not self._plan.slows_together:
            return full
        before = self._time.steps
        found: CoolingStep | None = None
        if may_slow_all(full, self._limits):
            found = self._find_shared(name, loads, full)
        if (measured := before - self._time.steps) == 0:
            self._time.step_left_out()
        else:
            # One was planned.
            self._total += measured - 1
            self._time.steps = before - 1
        if found is None:
            _logger.info("no room for a shared speed below 100%%")
            return full
        self._shared = found.asked
        self._others = self._all_at(found.asked)
        self._usual = found.temperatures
        return found

    def _find_shared(
        self, name: str, loads: tuple[Load, ...], full: CoolingStep
    ) -> CoolingStep | None:
        """The step with all fans at the slowest shared speed that has room."""
        percents = sorted(self._plan.shared, reverse=True)
        found: CoolingStep | None = None
        passed: float | None = None
        for percent, slower in zip(percents, [*percents[1:], None], strict=True):
            if slower is not None:
                goes_on = self._has_room_below(name, loads, full, percent, slower)
                if goes_on is None:
                    break
                if goes_on:
                    passed = percent
                    continue
            step = self._shared_step(name, loads, full, percent)
            if step is None or not self._has_room(full, step.temperatures, percent):
                break
            found, passed = step, None
            if slower is None:
                break
            expected = expected_at(slower, full, step.temperatures, percent)
            if not self._has_room(full, expected, slower):
                break
        if found is None and passed is not None:
            # The slower one had no room after all.
            step = self._shared_step(name, loads, full, passed)
            if step is not None and self._has_room(full, step.temperatures, passed):
                found = step
        return found

    def _has_room(
        self, full: CoolingStep, now: Mapping[str, float], shared: float
    ) -> bool:
        # On simulated PCs, making room for the slowest of two speeds gave louder curves
        # in more time. One that gets a part too warm is only left out.
        slowed = own_speed(max(slower_percents(self._plan)), shared)
        return leaves_room(full, now, self._limits, shared, slowed)

    def _has_room_below(
        self,
        name: str,
        loads: tuple[Load, ...],
        full: CoolingStep,
        percent: float,
        slower: float,
    ) -> bool | None:
        """Whether the temperatures at this speed show early that there is room at the
        slower one. None if a part got too warm."""
        least_s, longest_s = _PASSES_S
        self._begin_shared(name, loads, percent)
        recording = self._new_recording()
        try:
            while recording.step_length < longest_s / INTERVAL_S:
                self._read_into(recording)
                self._check_limits()
                if recording.step_length < least_s / INTERVAL_S:
                    continue
                now = {s: recording.ends_at()[s] for s in self._limits}
                expected = expected_at(slower, full, now, percent)
                if self._has_room(full, expected, slower):
                    return True
        except _TooWarmError as warm:
            self._recover(warm.sensor)
            return None
        return False

    def _shared_step(
        self,
        name: str,
        loads: tuple[Load, ...],
        full: CoolingStep,
        percent: float,
    ) -> CoolingStep | None:
        """None if a part got too warm, or something else changed the load."""
        message = self._begin_shared(name, loads, percent)
        self._slowed = None, percent
        try:
            step = self._measured("shared", message, loads, self._new_recording(), full)
        except _TooWarmError as warm:
            self._recover(warm.sensor)
            return None
        finally:
            self._slowed = None
        self._keep()
        return None if step.power_change == "disturbed" else step

    def _begin_shared(self, name: str, loads: tuple[Load, ...], percent: float) -> str:
        message = f"{name}, all fans at {percent:.0f}%"
        self._make_room()
        self._tell("shared", message, loads, percent=percent)
        self._set_fans(self._all_at(percent))
        return message

    def _all_at(self, percent: float) -> dict[str, float]:
        return {fan: self._no_slower(fan, percent) for fan in self._fans}

    def _last_step(
        self, name: str, loads: tuple[Load, ...], first: CoolingStep
    ) -> CoolingStep | None:
        """With the same speeds as first, to see what else has changed since. None if
        that got a part too warm now."""
        message = f"{name}, all fans at {self._shared:.0f}%"
        self._make_room()
        percent = self._shared if self._others else None
        self._tell("repeat", f"{message} again", loads, percent=percent)
        self._slowed = (None, self._shared) if self._others else None
        try:
            self._set_fans(self._others)
            return self._measured(
                "repeat", message, loads, self._new_recording(), first
            )
        except _TooWarmError as warm:
            self._note(
                f"{message} again: left out, because {self._names[warm.sensor]} got "
                f"{OVER_LIMIT}. It was cooler at the start with the same fan "
                "speeds, so the room may have got warmer."
            )
            self._recover(warm.sensor)
            self._time.step_left_out()
            return None
        finally:
            self._slowed = None

    def _slow_no_more(self) -> None:
        self._shared = FULL
        self._others = self._usual = _NOTHING
        self._set_fans({})

    def _first_step(
        self,
        name: str,
        message: str,
        loads: tuple[Load, ...],
        missing: Mapping[str, Sequence[float]],
        shares: Shares,
    ) -> CoolingStep:
        """With all fans at full speed. Raises _LoadTooHotError if a part gets so warm
        that slower fans could not be measured."""
        self._cool_down(name, loads)
        rise = self._new_recording()
        self._tell("load-rise", message, loads)
        for _ in range(BEFORE_LOAD_S):
            self._read_into(rise)
            self._check_limits()
        # Every step may need two more tries, and those at the end come as well.
        steps = sum(map(len, missing.values())) + 2 + len(self._plan.shared)
        self._start(loads, shares, 3 * (steps + steps_with_all(self._plan)))
        self._time.load_started()
        self._warm_to = self._room = {
            # What was warm before is not the load's doing.
            sensor: limit + (0.0 if self._lately(sensor) < limit else TOO_WARM_C)
            for sensor, limit in self._limits.items()
        }
        rise.start_step()
        rises = len(self._rises)
        try:
            return self._measured("load-rise", message, loads, rise)
        except _LoadTooHotError as too_hot:
            del self._rises[rises:]
            too_hot.ends_c = rise.about_ends_at(too_hot.sensor)
            raise
        finally:
            self._warm_to = {}

    def _find_shares(
        self,
        loads: tuple[Load, ...],
        search: LessLoad,
        hot: list[str],
        ends_c: float | None,
    ) -> Shares | None:
        """How much of the loads this PC can cool with all fans at full speed, so that
        there is room for what slower fans do. None if even the least is too much.

        Each part gets less load until it stays cool enough, without a cooldown before
        each try. The step itself then begins from cold again.

        hot: the sensors that got too warm. The last one just did; more are added.
        ends_c: where that one would have ended up."""
        while True:
            shares = search.lower(hot[-1], self._load_that_heats(hot[-1]), ends_c)
            if shares is None:
                return None
            _logger.info("less load: %s", less_load(shares))
            compares = search.compares(self._load_that_heats(hot[-1]))
            too_hot = self._try_shares(loads, shares, hot[-1], compares=compares)
            if too_hot is None:
                return shares
            sensor, ends_c = too_hot
            hot.append(sensor)

    def _try_shares(
        self,
        loads: tuple[Load, ...],
        shares: Shares,
        last: str,
        *,
        compares: bool,
    ) -> tuple[str, float | None] | None:
        """What still gets too warm with them, and where that would end up.

        last: what got too warm before. compares: it counts where that ends up. So it
        first cools down, or it would be too warm again before anybody can tell."""
        self._tell(
            "find-load",
            f"Finding a load that your PC can cool. {self._called(last)} got "
            f"{OVER_LIMIT} even with all fans at 100%",
            loads,
        )
        self._stop_load()
        for _ in range(_SHOWN_LATE_S):
            # Else the heat of the load before would count against this one.
            self._read_into(self._new_recording())
        if self._lately(last) >= self._limits[last] + TOO_WARM_C:
            self._recover(last)
        if compares:
            self._cool_for_try(last)
        self._start(loads, shares, 1)
        recording = self._new_recording()
        levels: list[dict[str, float]] = []
        while recording.step_length < self._plan.longest_step_s / INTERVAL_S:
            self._read_into(recording)
            late = recording.step_length <= _TAKES_OVER_S
            if not late:
                levels.append({sensor: self._level(sensor) for sensor in self._limits})
            warm = [s for s in self._limits if self._lately(s) >= self._room[s]]
            unknown = compares and recording.step_length < _FOUND_AFTER_S
            for sensor in warm:
                most = self._limits[sensor] + (AT_ONCE_C if late else TOO_WARM_C)
                if self._lately(sensor) >= most:
                    return sensor, recording.about_ends_at(sensor)
                if not (unknown and sensor == last) and _stays_warm(
                    [level[sensor] for level in levels], self._read_every_s[sensor]
                ):
                    return sensor, recording.about_ends_at(sensor)
            if warm or recording.step_length < _FOUND_AFTER_S:
                continue
            ends = recording.ends_at()
            if recording.settled() or all(ends[s] < c for s, c in self._room.items()):
                return None
        for sensor in self._limits:
            if self._lately(sensor) >= self._room[sensor]:
                return sensor, recording.about_ends_at(sensor)
        return None

    def _cool_for_try(self, sensor: str) -> None:
        recording = self._new_recording()
        start = self._warmth()
        while (
            recording.step_length < _COOLS_FOR_TRY_S
            and self._lately(sensor) >= self._room[sensor] - _COOLS_FOR_TRY_C
        ):
            self._read_into(recording)
            self._check_that_it_cools(start)
        hot = [s for s, c in self._limits.items() if self._lately(s) >= c + TOO_WARM_C]
        if hot:
            self._recover(hot[0])

    def _load_that_heats(self, sensor: str) -> Load | None:
        if is_memory(sensor):
            return "ram"
        source = self._heated_by.get(sensor)
        # The GPU in a CPU gets its heat from there.
        return "cpu" if source == "gpu" and sensor not in self._cards else source

    def _begin_afresh(
        self,
        name: str,
        loads: tuple[Load, ...],
        missing: Mapping[str, Sequence[float]],
        hot: str,
    ) -> Mapping[str, Sequence[float]]:
        """What to measure under these loads now that they are lowered: also what an
        earlier part of the test did, as temperatures under other loads do not
        compare."""
        if all(step.loads != loads for step in self._steps):
            return missing
        # Such as "CPU load, Exhaust at 25%: left out".
        self._notes = [n for n in self._notes if not n.startswith(f"{name}, ")]
        self._note(
            f"{name}: this time {self._called(hot)} got {OVER_LIMIT} even with "
            "all fans at 100%, so what was measured before the test was stopped no "
            "longer counts."
        )
        self._steps = [step for step in self._steps if step.loads != loads]
        self._left_out = [left for left in self._left_out if left.loads != loads]
        if self._few is not None and self._few.loads == loads:
            self._few = None
        percents = slower_percents(self._plan)
        known = sum(map(len, missing.values()))
        self._time.steps += len(self._fans) * len(percents) - known
        return dict.fromkeys(self._fans, percents)

    def _leave_out_load(
        self,
        name: str,
        loads: tuple[Load, ...],
        missing: Mapping[str, Sequence[float]],
        sensor: str,
    ) -> None:
        """It is no longer part of the plan, so the test can finish without it."""
        missing = self._begin_afresh(name, loads, missing, sensor)
        rest = tuple(one for one in self._plan.loads if one != loads)
        even = (
            f"{self._called(sensor)} got {OVER_LIMIT} even with "
            f"{less_load(self._shares)} and all fans at 100%"
        )
        if self._needs_gpu and rest and not _loads_gpu(rest):
            # It stays in the plan, to be tried again when the test goes on.
            raise _HotError(
                f"{even}, so the GPU could not be tested under load. Without that, "
                "AcoustiCurve cannot create new curves.",
                sensor,
            )
        around = steps_with_all(self._plan)
        self._total -= len(self._fans) * len(slower_percents(self._plan)) + around
        self._time.load_left_out(sum(map(len, missing.values())) + around)
        self._plan = replace(self._plan, loads=rest)
        if not rest:
            raise _HotError(f"{even}, so nothing could be measured.", sensor)
        self._note(f"{name}: left out, because {even}.")
        self._keep()

    def _try_halfway(
        self,
        name: str,
        loads: tuple[Load, ...],
        fan: str,
        percent: float,
        full: CoolingStep,
    ) -> None:
        """Between a speed that got something too warm and that of the others. Without a
        speed that is known to do, the fan would have to stay at 100%."""
        speed, others = self._own_speed(fan, percent), self._others.get(fan, FULL)
        halfway = min(float(round((speed + others) / 2)), others - 1)
        if self._others and halfway <= speed:
            self._time.step_left_out()
            return
        self._slower_step(name, loads, fan, percent, full, halfway)

    def _was_too_warm(self, loads: tuple[Load, ...], fan: str, percent: float) -> bool:
        """Before the test was stopped, with no fan slower than it would be now."""
        now = {**self._others, fan: self._own_speed(fan, percent)}
        return any(
            (one.loads, one.fan, one.percent, one.why)
            == (loads, fan, percent, "too-warm")
            and all(
                speed >= now.get(other, FULL) for other, speed in one.percents.items()
            )
            for one in self._left_out
        )

    def _slower_step(
        self,
        name: str,
        loads: tuple[Load, ...],
        fan: str,
        percent: float,
        full: CoolingStep,
        halfway: float | None = None,
    ) -> CoolingStep | None:
        """None if it was left out for heat. halfway: the speed to run at in place of
        the plan's, which got something too warm."""
        speed = halfway or self._own_speed(fan, percent)
        message = f"{name}, {self._fans[fan]} at {speed:.0f}%"
        self._make_room()
        self._tell("step", message, loads, fan, speed)
        self._slowed = fan, percent
        try:
            if speed < _STARTS_BY_ITSELF and self._may_have_stopped(fan):
                self._push(fan)
            self._set_fans({**self._others, fan: speed})
            return self._measured("step", message, loads, self._new_recording(), full)
        except _TooWarmError as warm:
            part = self._names[warm.sensor]
            self._notes.append(f"{message}: left out, because {part} got {OVER_LIMIT}.")
            self._leave_out(loads, fan, halfway or percent, "too-warm", warm.sensor)
            self._recover(warm.sensor)
            return None
        finally:
            self._slowed = None

    def _own_speed(self, fan: str, percent: float) -> float:
        """What it runs at for this speed of the plan, while the others keep theirs."""
        others = self._others.get(fan)
        if others is None:
            return self._no_slower(fan, percent)
        speed = self._no_slower(fan, own_speed(percent, self._shared))
        return speed if tells_enough(speed, others) else FULL

    def _no_slower(self, fan: str, percent: float) -> float:
        """Than it is known to spin at."""
        return min(max(percent, self._spins_from.get(fan, 0.0)), FULL)

    def _same_speed(self, percents: Sequence[float], step: CoolingStep | None) -> None:
        """Other speeds of the plan at which the fan would run as in the last step."""
        for percent in percents:
            if step is not None:
                self._steps.append(replace(step, asked=percent))
            else:
                self._left_out.append(replace(self._left_out[-1], percent=percent))
            self._time.step_left_out()

    def _may_have_stopped(self, fan: str) -> bool:
        """At the slow speed that it had before. Without an RPM nobody can tell."""
        rpm = None if self._readings is None else self._readings.rpm.get(fan)
        return self._percents[fan] < FULL and not rpm

    def _push(self, fan: str) -> None:
        """At full speed until it spins: many fans keep running at speeds at which they
        do not start."""
        self._set_fans({})
        speeds, spare = SpeedRecord(), self._new_recording()
        while True:
            readings = self._read_into(spare)
            self._check_limits()
            speeds.add(readings)
            stopped = fan in self._spun and readings.rpm.get(fan) == 0
            if (
                spare.step_length >= _PUSH_S
                and speeds.arrived(self._percents)
                and not stopped
            ):
                return

    def _leave_out(
        self,
        loads: tuple[Load, ...],
        fan: str,
        percent: float,
        why: WhyLeftOut,
        sensor: str | None = None,
    ) -> None:
        left = LeftOutStep(loads, fan, percent, why, sensor, part=self._part)
        if sensor is not None:
            # It can have turned out to be wrong meanwhile.
            limit = self._real_limits().get(sensor, self._latest[sensor])
            reached_c = limit + TOO_WARM_C
            speeds = dict(self._percents)
            left = replace(left, percents=speeds, reached_c=reached_c)
        self._left_out.append(left)
        self._time.step_left_out()

    def _measured(
        self,
        stage: CoolingStage,
        name: str,
        loads: tuple[Load, ...],
        recording: Recording,
        full: CoolingStep | None = None,
    ) -> CoolingStep:
        """The step, or another try if the heat was not steady or not that of full."""
        longest_s = self._plan.longest_step_s
        step = self._step(loads, recording, longest_s, starts=stage == "load-rise")
        self._steps.append(step)
        if stage == "load-rise":
            self._rises.append(recording.log())
        if not step.steady:
            step = self._try_again(f"{name} again: the load changed", loads)
        if full is not None and power_changes(full, step):
            # A stop during the second try must not leave it as the fan's doing.
            self._steps[-1] = replace(step, power_change="disturbed")
            if step.steady:
                again = self._try_again(f"{name} again: the power changed", loads)
                change = judge(full, step, again)
                self._steps[-1] = replace(again, power_change=change)
            step = self._steps[-1]
        if not step.steady and step.power_change == "none":
            self._notes.append(
                f"{name}: the load kept changing, so this step is less reliable."
            )
        self._note_stopped(name, step)
        self._log_step(name, step)
        self._time.step_finished()
        return step

    def _log_step(self, name: str, step: CoolingStep) -> None:
        degrees = [f"{self._names[s]} {c:.1f} °C" for s, c in step.temperatures.items()]
        watts = [f"{SOURCE_NAMES[part]} {w:.0f} W" for part, w in step.power_w.items()]
        _logger.info(
            "%s: %s, %s; %s",
            name,
            "settled" if step.settled else "not settled",
            less_load(self._shares) or "full load",
            ", ".join([*degrees, *watts]),
        )

    def _note_stopped(self, name: str, step: CoolingStep) -> None:
        for fan, percent in step.percents.items():
            if percent == 0:
                self._note(
                    f"{name}: {self._fans[fan]} had stopped (0 RPM), so this shows "
                    "what happens without it."
                )

    def _try_again(self, message: str, loads: tuple[Load, ...]) -> CoolingStep:
        """In place of the last step."""
        self._now = replace(self._now, message=message)
        self._report()
        try:
            self._steps[-1] = self._step(
                loads, self._new_recording(), self._plan.longest_step_s
            )
        except _TooWarmError:
            self._steps.pop()
            raise
        return self._steps[-1]

    def _compare_with_last(self, first: CoolingStep, last: CoolingStep) -> None:
        """The steps so far were compared with one that was disturbed."""
        self._steps = compare_with_last(self._steps, first, last)
        doubtful = {
            (step.loads, step.fan)
            for step in self._steps
            if step.part == self._part and step.power_change == "disturbed"
        }
        self._left_out = [
            left
            for left in self._left_out
            if left.why != "no-change" or (left.loads, left.fan) not in doubtful
        ]

    def _cool_down(self, name: str, loads: tuple[Load, ...]) -> None:
        """So that a load's rise does not start with the heat of the one before.

        Waits longer for a busy PC, so that somebody can close what keeps it busy.
        """
        cooling = "Letting the PC cool down"
        recording = self._new_recording()
        busy = ""
        while recording.step_length < COOL_DOWN_S and (busy or not recording.settled()):
            said = f". Already under load: {busy}. Close demanding programs"
            why = said if busy else self._why_again
            self._tell("cool-down", cooling + why, loads)
            self._read_into(recording)
            self._check_limits()
            if recording.step_length >= _BUSY_AFTER_S:
                sources = busy_sources(recording.power(), self._everyday)
                busy = " and ".join(SOURCE_NAMES[source] for source in sources)
        self._why_again = ""
        if busy:
            self._notes.append(
                f"{name}: other programs kept the {busy} under load before it "
                "started, so the results are less reliable."
            )

    def _start(
        self, loads: Sequence[Load], shares: Shares, tries: int, cores: int = 0
    ) -> None:
        """tries: the most steps that this load can take. cores: the CPU load runs on
        only so many of them."""
        longest = max(CHECK_LASTS_S, self._plan.longest_step_s, self._recovery_s())
        try:
            longest = (longest + 2 * FULL_SPEED_S) * tries
            if cores:
                self._loads.start(shares, longest, cores)
            else:
                self._loads.start(shares, longest)
        except OSError as error:
            raise _StoppedError("The heat load could not start.") from error
        self._active = tuple(loads)
        self._something_changed()
        self._shares, self._tries = shares, tries
        for sensor, source in self._heated_by.items():
            if source == "gpu":
                self._started_at[sensor] = self._lately(sensor)
                if self._missed[sensor]:
                    # One that sleeps takes a while to wake up.
                    self._missed[sensor] = _LONGEST_GAP_S - round(_WAKE_S)

    def _sources(self, loads: Sequence[Load]) -> set[HeatSource]:
        """What gets hot under them, now that some may be lowered to nothing."""
        return heat_sources([load for load in loads if self._shares.get(load, 1.0)])

    def _stop_load(self) -> None:
        self._active = ()
        self._something_changed()
        try:
            self._loads.stop()
        except OSError as error:
            # At the end the test tries again, and says so if that does not help either.
            raise _StoppedError(
                "The heat load did not end when it should, so the test stopped."
            ) from error

    def _check_that_it_warms(
        self, loads: tuple[Load, ...], recording: Recording
    ) -> None:
        for source in self._sources(loads):
            if warmed(recording, source, self._warmed_by(source)):
                self._warmed.add(source)
                continue
            sensors = self._warmed_by(source)
            if not self._shares.get(source, 1.0) and any(
                recording.moved(sensor) for sensor in sensors
            ):
                # The RAM load can warm a processor by hardly a degree.
                continue
            if source == "gpu" and self._needs_gpu and stayed_idle(recording, source):
                raise _idle_gpu()
            names = " and ".join(self._names[sensor] for sensor in sensors)
            raise _StoppedError(
                f"The {load_name(loads)} ran for two minutes, but {names} did "
                "not heat up. The reading may be wrong or outdated and "
                "cannot protect your PC, so the test stopped. Compare it "
                "with another program, or restart FanControl, then try again."
            )

    def _warmed_by(self, source: HeatSource) -> list[str]:
        return [
            sensor
            for sensor, heat in self._heated_by.items()
            if heat == source and (source != "gpu" or sensor in self._cards)
        ]

    def _step(
        self,
        loads: tuple[Load, ...],
        recording: Recording,
        longest_s: float,
        *,
        starts: bool = False,
        checks: bool = False,
    ) -> MeasuredStep:
        """Until settled or out of time.

        starts: the load has only just started, and all fans have been at full speed for
        a while. checks: it only has to show whether each part stays below its limit."""
        speeds = SpeedRecord()
        self._moved = self._moved and not starts
        longest = longest_s / INTERVAL_S
        settled = False
        while not settled and recording.step_length < longest:
            speeds.add(self._read_into(recording))
            self._check_limits()
            if self._moved and speeds.arrived(self._percents):
                # Only from now on does everything belong to these speeds.
                self._moved = False
                recording.start_step()
                speeds.restart()
            if starts and recording.step_length == AFTER:
                self._check_that_it_warms(loads, recording)
            settled = (
                not self._moved
                and (self._tells(recording) if checks else self._is_steady(recording))
                and not self._may_be_hot()
            )
        fan, asked = self._slowed or (None, FULL)
        return MeasuredStep(
            loads,
            speeds.percents(self._percents, self._spun),
            recording.averages(),
            settled,
            recording.power(),
            recording.heat_is_steady(self._sources(loads)),
            fan,
            asked,
            part=self._part,
            shares=self._shares,
            rpm=speeds.rpm(),
            others=speeds.others(self._fans),
            pauses=True,
        )

    def _is_steady(self, recording: Recording) -> bool:
        many = [
            s for s, n in self._chips.items() if [*self._chips.values()].count(n) > 1
        ]
        return recording.settled() and not recording.changing(many, _CORES_WINDOWS)

    def _recovery_s(self, hot: Collection[str] | None = None) -> float:
        """How long a part gets to cool down at full speed: until its temperature has
        been read once more."""
        sensors = self._limits if hot is None else hot
        slowest = max((self._read_every_s.get(s, 0.0) for s in sensors), default=0.0)
        return min(max(FULL_SPEED_S, slowest + _NEW_READING_S), _LONGEST_READING_S)

    def _recover(self, sensor: str) -> None:
        self._now = replace(
            self._now,
            message=f"{self._called(sensor)} is heating up: all fans at 100% until it "
            "cools down",
            fan=None,
            percent=None,
        )
        self._report()
        hot = [s for s, c in self._limits.items() if self._latest[s] >= c + TOO_WARM_C]
        self._make_room(self._recovery_s(hot))

    def _make_room(self, seconds: float = 0.0) -> None:
        """All fans at full speed for so long, and until every part is cool enough to
        slow a fan down."""
        recording = self._new_recording()
        if not seconds and self._is_cool_enough(recording):
            return
        if not seconds:
            self._now = replace(
                self._now,
                message="All fans at 100% until every part has cooled down",
                fan=None,
                percent=None,
            )
            self._report()
        self._set_fans({})
        start = self._warmth()
        late_s = 0 if self._active else _SHOWN_LATE_S
        while recording.step_length < seconds or not self._is_cool_enough(recording):
            self._read_into(recording)
            if recording.step_length <= late_s:
                start = {s: max(c, self._latest[s]) for s, c in start.items()}
            else:
                self._check_that_it_cools(start)
        self._check_limits()

    def _warmth(self) -> dict[str, float]:
        """What each part may be at before it counts as too warm, or is at already."""
        return {
            s: max(self._latest[s], limit + TOO_WARM_C)
            for s, limit in self._limits.items()
        }

    def _check_that_it_cools(self, start: Mapping[str, float]) -> None:
        """With all fans at full speed. start: the temperatures it began with."""
        for hot, limit in self._real_limits().items():
            most, last = start[hot] + _STILL_RISING_C, limit + AT_ONCE_C
            average = min(most, last) if start[hot] < last else most
            if self._is_at(hot, average, at_once=max(most, last)):
                raise _HotError(
                    f"{self._names[hot]} got {OVER_LIMIT} and kept heating up with "
                    "every tested fan at full speed, so the test stopped.",
                    hot,
                )

    def _is_cool_enough(self, recording: Recording) -> bool:
        """Or as cool as full speed gets it, or as the shared speed did, or it has had
        its time."""
        if recording.step_length >= _LONGEST_COOLING_S:
            return True
        for sensor, limit in self._limits.items():
            usual = self._usual.get(sensor, -math.inf) + _NEARLY_C
            warm = self._level(sensor) >= max(limit - _COOL_ENOUGH_C, usual)
            if warm and recording.falls(sensor):
                return False
        return True

    # The check

    def _made(self, make_check: MakeCheck | None) -> SpeedCheck | None:
        if make_check is None or not self._plan.loads:
            return None
        self._tell("check", "Calculating the new speeds")
        try:
            return make_check(self._result())
        except Exception as error:  # the test itself is finished all the same
            _logger.warning("no check of the new speeds", exc_info=True)
            self._note(f"{_NOT_CHECKED}. {error}")
            return None
        finally:
            self._start_clock()

    def _try_together(self, check: SpeedCheck, make_check: MakeCheck | None) -> None:
        """Until the check has confirmed some speeds, or gives up."""
        self._new_check = False
        self._checks.clear()
        self._checked.clear()
        self._up_to_limits = True
        if self._few is not None:
            self._few = replace(self._few, check=None)
        which, nearest = 0, ""
        while not check.over:
            which += 1
            found = self._round(which, self._tried_speeds(check))
            if found is None:
                return
            if self._new_check:
                self._new_check = False
                self._checks.clear()
                nearest, again = "", self._made(make_check)
                if again is None:
                    return
                check = again
                continue
            try:
                if isinstance(found, str):
                    nearest = found
                    _logger.info("round %d: %s got too hot", which, self._names[found])
                    check.too_hot(found)
                else:
                    hottest = found[0]
                    nearest = max(hottest, key=lambda s: hottest[s] - self._limits[s])
                    check.measured(*found)
            except Exception as error:  # the test itself is finished all the same
                _logger.warning("the check cannot go on", exc_info=True)
                self._note(f"{_NOT_CHECKED}. {error}")
                return
            finally:
                self._start_clock()
            self._time.round_over(again=not check.over)
            if check.confirmed:
                self._checked = {fan: check.speeds[fan] for fan in self._fans}
                # These stay if the test ends during the load on a few cores.
                self._keep()
                self._try_on_few_cores(check, which)
                self._checked = {fan: check.speeds[fan] for fan in self._fans}
                if min(self._checked.values()) >= FULL:
                    self._note(self._why_at_full(check.too_warm, tried=which > 1))
            self._keep()
        if not self._checked and nearest:
            self._note(
                f"{_NOT_CONFIRMED}: with them, {self._names[nearest]} still got "
                f"{OVER_LIMIT} under load."
            )

    def _why_at_full(self, too_warm: Sequence[str], *, tried: bool) -> str:
        """too_warm: as the check says. tried: not only calculated."""
        result = self._result()
        parts = dict.fromkeys(part_of(result.temperature(s)).in_text for s in too_warm)
        if not parts:
            return f"{ALL_AT_FULL}."
        got = "got" if tried else "would get"
        over = OVER_LIMIT if len(parts) == 1 else "above their limits"
        named = joined([*parts][:_MOST_NAMED])
        return f"{ALL_AT_FULL}. With slower fans, {named} {got} {over}."

    def _try_on_few_cores(self, check: SpeedCheck, which: int) -> None:
        """The speeds that were just confirmed, with the CPU load on a few cores."""
        few = self._few
        if few is None or not few.steps or not check.tries_few_cores:
            return
        shares = shares_of(self._steps, few.loads) or full_load(few.loads)
        speeds = self._tried_speeds(check)
        self._set_fans(speeds)
        tried = self._check_on_few(few, shares, which)
        while not check.on_few_cores(_temperatures(tried)):
            speeds = self._tried_speeds(check)
            self._set_fans(speeds)
            tried = self._check_on_few(few, shares, which)
        self._stop_load()
        if isinstance(tried, CoolingStep) and speeds == self._tried_speeds(check):
            self._few = replace(few, check=tried)
        self._time.few_cores_finished(0)

    def _check_on_few(
        self, few: FewCores, shares: Shares, which: int
    ) -> CoolingStep | _TooHot:
        return self._on_few_cores(
            "check", _CHECKING, few.loads, shares, few.cores, which
        )

    def _tried_speeds(self, check: SpeedCheck) -> dict[str, float]:
        return {
            fan: max(self._no_slower(fan, percent), _SLOWEST_TRIED)
            for fan, percent in check.speeds.items()
        }

    def _round(
        self, which: int, speeds: Mapping[str, float]
    ) -> tuple[dict[str, float], dict[str, float], float] | str | None:
        """How warm each part gets under the load that warms it most, the highest speed
        of each fan, and what the overheat protection holds them at with these
        temperatures. Or what got above its limit; or None if this was no fair check."""
        hottest: dict[str, float] = {}
        ran = dict(speeds)
        held = 0.0
        for loads in self._plan.loads:
            message = f"{_CHECKING} (round {which})"
            if len(self._plan.loads) > 1:
                message += f": {load_name(loads)}"
            self._tell("check", message, loads, which=which)
            self._set_fans({})
            spare = self._new_recording()
            self._shares = shares_of(self._steps, loads) or full_load(loads)
            unsure = any(s not in self._warmed for s in self._sources(loads))
            if unsure:
                for _ in range(BEFORE_LOAD_S):
                    self._read_into(spare)
                    self._check_limits()
                spare.start_step()
            self._start(loads, self._shares, tries=3)
            try:
                seconds = AFTER if unsure else FULL_SPEED_S
                while spare.step_length < seconds or not self._is_cool_enough(spare):
                    self._read_into(spare)
                    self._check_limits()
                    if unsure and spare.step_length == AFTER:
                        self._check_that_it_warms(loads, spare)
                self._set_fans(speeds)
                checked = self._check_step(message, loads)
            except _TooWarmError as warm:
                self._recover(warm.sensor)
                return warm.sensor
            except _HotError as hot:
                if min(speeds.values()) < FULL:
                    raise
                return hot.sensor
            finally:
                self._stop_load()
            if checked is None:
                return None
            step, temperatures = checked
            held = max(held, self._protection_at(temperatures))
            self._checks.append(step)
            self._time.check_step_finished()
            for sensor in self._real_limits():
                degrees = temperatures[sensor]
                hottest[sensor] = max(hottest.get(sensor, degrees), degrees)
            for fan, percent in step.percents.items():
                ran[fan] = max(ran[fan], percent)
        return hottest, ran, held

    def _check_step(
        self, message: str, loads: tuple[Load, ...]
    ) -> tuple[CoolingStep, Mapping[str, float]] | None:
        """With the temperatures that count: where a part ends up that still got warmer
        when the time was up. None if the load was clearly less than in the test."""
        recording = self._new_recording()
        step = self._step(loads, recording, CHECK_LASTS_S, checks=True)
        if not step.steady or self._with_less_power(step) is not None:
            self._now = replace(self._now, message=f"{message} again: the load changed")
            self._report()
            recording = self._new_recording()
            step = self._step(loads, recording, CHECK_LASTS_S, checks=True)
        source = self._with_less_power(step)
        if source is not None:
            self._note(
                f"{_NOT_CHECKED}, because the {SOURCE_NAMES[source]} drew less power "
                "than in the test. Another program or a power-saving setting can cause "
                "that. Check the speeds again."
            )
            return None
        if not step.steady:
            self._note(f"{message}: the load kept changing, so it is less reliable.")
        ends_at = recording.ends_at()
        if step.settled:
            changing = recording.changing(self._names)
        else:
            changing = self._still_changing(recording, self._names)
            self._note_estimate(message, step, ends_at)
        self._note_stopped(message, step)
        return step, {**step.temperatures, **{s: ends_at[s] for s in changing}}

    def _tells(self, recording: Recording) -> bool:
        """Whether every part that may get close to its limit is steady."""
        if recording.step_length < _CHECKED_WINDOWS * WINDOW:
            return False
        now = recording.averages()
        rates = recording.per_minute(self._limits, _CHECKED_WINDOWS)
        close = [
            sensor
            for sensor, limit in self._limits.items()
            if now[sensor] + _SLOWEST_MIN * max(rates[sensor], 0) > limit - _FAR_BELOW_C
        ]
        return not self._still_changing(recording, close) and not self._may_pass(
            recording
        )

    def _may_pass(self, recording: Recording) -> bool:
        """Whether a part that looks steady can still get close to its limit: one that
        rose since the middle of the round, or whose sensor hides up to a degree."""
        now, risen = recording.averages(), recording.risen(self._limits)
        unseen = _SLOWEST_MIN / (recording.step_length * INTERVAL_S / 60)
        return any(
            (
                risen[sensor] >= _HAS_RISEN_C
                and now[sensor] + _GOES_ON * risen[sensor] > limit - _FAR_BELOW_C
            )
            or (now[sensor] + unseen > limit and recording.shows_whole_degrees(sensor))
            for sensor, limit in self._limits.items()
        )

    def _still_changing(
        self, recording: Recording, sensors: Collection[str]
    ) -> set[str]:
        return recording.changing(sensors, _CHECKED_WINDOWS, _CHECKED_PER_MINUTE)

    def _protection_at(self, temperatures: Mapping[str, float]) -> float:
        """The least that every fan runs at once these temperatures are reached. A step
        takes a few percent more than asked for a board's rounding, but at slow speeds
        they decide. And while a part still warms, the fans still get faster."""
        return max(
            (
                guard_percent(
                    temperatures[sensor],
                    self._guard_limits.get(sensor, limit + FULL_SPEED_C),
                    LONG_TEST_BAND_C,
                )
                for sensor, limit in self._limits.items()
                if sensor not in self._board
            ),
            default=0.0,
        )

    def _note_estimate(
        self, message: str, step: CoolingStep, ends_at: Mapping[str, float]
    ) -> None:
        more = {s: ends_at[s] - step.temperatures[s] for s in self._real_limits()}
        result = self._result()
        warming = dict.fromkeys(
            part_of(result.temperature(sensor)).in_text
            for sensor in sorted(more, key=lambda s: -more[s])
            if more[sensor] >= _STILL_WARMS_C
        )
        minutes = f"{CHECK_LASTS_S / 60:.0f} minutes"
        self._note(
            f"{message}: {joined([*warming][:_MOST_NAMED])} still got warmer after "
            f"{minutes}. The check used an estimate of the final temperature."
            if warming
            else f"{message}: the temperatures were still changing after {minutes}."
        )

    def _with_less_power(self, step: CoolingStep) -> HeatSource | None:
        """Than with all fans at full speed, without a reason. A processor that gets
        warmer uses less power by itself."""
        full = next(
            (
                one
                for one in reversed(self._steps)
                if one.loads == step.loads
                and one.fan is None
                and one.power_change != "disturbed"
            ),
            None,
        )
        if full is None:
            return None
        for source, change in power_changes(full, step).items():
            warmer = any(
                step.temperatures[s] - full.temperatures.get(s, math.inf) >= MATTERS_C
                for s, heat in self._heated_by.items()
                if heat == source and s in step.temperatures
            )
            if change < 0 and not warmer:
                return source
        return None

    def _look_into(self, names: Sequence[str]) -> None:
        """Fans that are not in the test stand still. With all tested ones at full speed
        the link finds out whether they run along, and then ends the test."""
        slower = dict(self._percents)
        self._set_fans({})
        spare = self._new_recording()
        while (now := self._read_into(spare)).standing:
            self._check_limits()
        self._set_fans(slower)
        for name in names:
            if name in now.went_along:
                self._note(
                    f"{name} is not in the test, but its speed changed together "
                    "with a tested fan. FanControl may be showing the same fan "
                    "twice, or the two fans are linked."
                )
                continue
            self._note(
                f"{name} stopped for a while, even when the tested fans ran "
                "at full speed. It is not in the test, so the test continued "
                "without monitoring it."
            )

    def _set_fans(self, slower: Mapping[str, float]) -> None:
        """These at their speed, all others at 100%."""
        # Speeding up first: no more fans at once are slower than was measured.
        wanted = {fan: slower.get(fan, FULL) for fan in self._fans}
        for fan in sorted(wanted, key=wanted.__getitem__, reverse=True):
            if self._percents[fan] != wanted[fan]:
                self._link.set_percent(fan, wanted[fan])
                self._percents[fan] = wanted[fan]
                self._moved = True
                self._something_changed()

    def _lately(self, sensor: str) -> float:
        """What both of the last two readings reached: a single one can be wrong."""
        return min(self._before[sensor], self._latest[sensor])

    def _reached(self, sensor: str) -> float:
        """With a slower fan: a sensor that is read once a minute does not get a second
        reading first, unless this one can hardly be right."""
        latest, before = self._latest[sensor], self._before[sensor]
        seldom = self._read_every_s[sensor] > _NEW_READING_S
        return latest if seldom and latest - before < _JUMP_C else min(before, latest)

    def _may_be_hot(self) -> bool:
        """The latest reading was, and only the next one tells whether it was right."""
        return any(
            self._latest[sensor] >= self._warm_to.get(sensor, limit + TOO_WARM_C)
            for sensor, limit in self._limits.items()
        )

    def _level(self, sensor: str) -> float:
        """The average of some seconds, or the latest reading if that is a new one only
        once a minute."""
        if self._read_every_s[sensor] > INTERVAL_S:
            return self._latest[sensor]
        latest = self._recent[sensor]
        return sum(latest) / len(latest)

    def _is_at(
        self, sensor: str, celsius: float, *, at_once: float, slowed: bool = False
    ) -> bool:
        """The peaks of a jumpy reading do not count, unless they get to at_once or the
        reading only ever rises. slowed: a fan runs slower than it can."""
        lately = self._reached(sensor) if slowed else self._lately(sensor)
        if lately < celsius or lately >= at_once:
            return lately >= at_once
        latest = [*self._recent[sensor]][-_RISES_FOR:]
        rises = len(latest) == _RISES_FOR and all(a < b for a, b in pairwise(latest))
        return rises or self._level(sensor) >= celsius

    def _check_limits(self) -> None:
        for sensor, limit in self._limits.items():
            slowed = min(self._percents.values()) < FULL
            most = self._warm_to.get(sensor, limit + TOO_WARM_C)
            if not self._is_at(sensor, most, at_once=limit + AT_ONCE_C, slowed=slowed):
                continue
            if self._warm_to:
                raise _LoadTooHotError(sensor)
            if slowed:
                raise _TooWarmError(sensor)
            raise _HotError(
                f"{self._names[sensor]} got {OVER_LIMIT} with every tested fan at full "
                "speed, so the test stopped.",
                sensor,
            )

    def _read_into(self, recording: Recording) -> Readings:
        """The next reading, a second after the one before.

        After a slow one it catches up, so that a recording keeps its length in time.
        """
        self._due += INTERVAL_S
        while True:
            self._check_cancelled()
            left = self._due - self._clock()
            if left <= 0:
                break
            self._sleep(min(left, _NAP_S))
        if -left > _LONGEST_PAUSE_S:
            raise _StoppedError(
                "The PC went to sleep or froze for a while, so the test stopped."
            )
        if self._active and not self._loads.running():
            raise _StoppedError(
                "The test stopped because the heat load ended unexpectedly."
            )
        readings = self._read()
        for sensor, name in self._names.items():
            value = _celsius(readings.temperatures.get(sensor))
            if value is not None:
                self._missed[sensor] = 0
                if not self._is_new(sensor, value):
                    continue
                if not self._can_be_right(sensor, value):
                    continue
                self._read_at[sensor] = self._clock()
                self._before[sensor] = self._latest[sensor]
                self._latest[sensor] = value
                self._recent[sensor].append(value)
                self._look_for_the_busy_card(sensor)
                continue
            self._missed[sensor] += 1
            if self._missed[sensor] <= _LONGEST_GAP_S or sensor in self._wrong:
                continue
            if sensor in self._board and sensor in self._limits:
                self._do_without(sensor, "stopped showing a value")
            elif self._can_sleep(sensor):
                # A card that sleeps is not hot. The link ends the test if this one
                # does not sleep.
                if self._active:
                    self._note(
                        f"{name} showed no value for a while, as the GPU was asleep. "
                        "Its last value was used for that time."
                    )
            elif sensor in self._gpus and "gpu" not in self._active:
                continue  # another sensor of the card that sleeps
            elif sensor not in self._limits:
                self._note(
                    f"{name} stopped showing a value, so do not rely on its "
                    "measurements."
                )
            else:
                lost = f"FanControl no longer shows a value for {name}"
                if self._heated_by.get(sensor) == "gpu":
                    raise _GpuError(
                        f"{lost} while the GPU load is running, so the test stopped.",
                        "lost",
                    )
                raise _StoppedError(f"{lost}, so the test stopped.")
        self._check_gpu_sensor()
        self._check_that_they_spin(readings)
        if readings.standing and min(self._percents.values(), default=FULL) < FULL:
            self._look_into(readings.standing)
        recording.add(self._latest, self._power(readings))
        self._time.tick(INTERVAL_S, loaded=bool(self._active))
        self._report()
        return readings

    def _can_be_right(self, sensor: str, value: float) -> bool:
        """Whether this reading counts. Only those of the board are doubted."""
        board = self._board.get(sensor)
        if board is None or sensor in self._wrong:
            return True
        counts = board.counts(value)
        # On the user's own curves, the load and the fans can change at any time.
        if board.is_wrong and (self._percents or self._now.stage == "checking"):
            self._do_without(sensor, "shows values that cannot be right")
        return counts

    def _something_changed(self) -> None:
        for board in self._board.values():
            board.start_again()

    def _do_without(self, sensor: str, why: str) -> None:
        """A sensor of the board. The other parts keep their limits, so the test can go
        on as if this one had never had any."""
        self._wrong.add(sensor)
        if sensor not in self._limits:
            return
        for limits in (self._limits, self._warm_to, self._room):
            if sensor in limits:
                limits[sensor] = math.inf
        self._new_check = True
        self._note(f"{self._names[sensor]} {why}, so the test ignored its limit.")

    def _check_gpu_sensor(self) -> None:
        said = self._gpu_sensor
        if said is None or said.identifier not in self._latest:
            return
        wrong = said.look(
            self._latest[said.identifier],
            self._meter.temperature_c() if self._metered else None,
            self._clock(),
            loaded="gpu" in self._active,
        )
        if wrong is not None:
            trouble, text = wrong
            raise _GpuError(f"{text} So the test stopped.", trouble)

    def _is_new(self, sensor: str, value: float) -> bool:
        """Not when FanControl shows a value again because it missed an answer, or
        because it reads this sensor only once a minute."""
        if self._silent_since is not None:
            return False
        every_s = self._read_every_s[sensor]
        if every_s <= INTERVAL_S or value != self._latest[sensor]:
            return True
        return self._clock() - self._read_at[sensor] >= every_s + _NEW_READING_S

    def _look_for_the_busy_card(self, sensor: str) -> None:
        if sensor not in self._cards:
            return
        started_at = self._started_at.get(sensor, math.inf)
        if "gpu" in self._active and self._lately(sensor) >= started_at + _WARMED_C:
            self._busy_cards.add(sensor)

    def _can_sleep(self, sensor: str) -> bool:
        """A GPU, but not under its own load. That warms one GPU, and another may
        have nothing to do meanwhile."""
        if self._heated_by.get(sensor) != "gpu":
            return False
        if "gpu" not in self._active:
            return True
        return bool(self._busy_cards) and sensor not in self._busy_cards

    def _read(self) -> Readings:
        """The last readings again if FanControl misses an answer or two. It goes on to
        protect the PC, and the link tells at once if it does not."""
        asked = self._clock()
        try:
            self._readings = self._link.read()
        except NoAnswerError:
            if self._silent_since is None:
                self._silent_since = asked
            silent_s = self._clock() - self._silent_since
            if self._readings is None or silent_s >= _LONGEST_GAP_S:
                raise
            return self._readings
        self._silent_since = None
        return self._readings

    def _check_that_they_spin(self, readings: Readings) -> None:
        for fan, asked in self._percents.items():
            rpm = number(readings.rpm.get(fan))
            if rpm:
                self._spun.add(fan)
            stopped = rpm == 0 and asked == FULL and fan in self._spun
            self._stopped_s[fan] = (
                self._stopped_s.get(fan, 0.0) + INTERVAL_S if stopped else 0.0
            )
            if self._stopped_s[fan] >= _STARTS_IN_S:
                raise _StoppedError(
                    f"{self._fans[fan]} is not spinning, although it is set to 100%, "
                    "so the test stopped. Check that nothing blocks it, then try again."
                )

    def _check_cancelled(self) -> None:
        if self._cancelled():
            raise _StoppedError(STOPPED)

    def _pause(self, seconds: float) -> None:
        until = self._clock() + seconds
        while (left := until - self._clock()) > 0:
            self._check_cancelled()
            self._sleep(min(left, _NAP_S))

    def _new_recording(self) -> Recording:
        return Recording(
            self._names, self._read_every_s, self._has_to_settle, self._chips
        )

    def _has_to_settle(self, sensor: str) -> bool:
        """The board's take long to warm up, and only matter close to a limit."""
        if sensor not in self._board:
            return True
        limit = self._limits.get(sensor, math.inf)
        return self._latest[sensor] >= limit - _MATTERS_BELOW_C

    def _note(self, text: str) -> None:
        if text not in self._notes:
            self._notes.append(text)

    def _power(self, readings: Readings) -> dict[HeatSource, float | None]:
        graphics = number(readings.power_w.get("gpu"))
        if graphics is None and self._metered:
            graphics = self._meter.watts()
        processor = number(readings.power_w.get("cpu"))
        if processor is None and self._processor_meter and self._processor_metered:
            processor = self._processor_meter.watts()
        return {"cpu": processor, "gpu": graphics}

    def _tell(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...] = (),
        fan: str | None = None,
        percent: float | None = None,
        *,
        which: int = 0,
        lost: bool = False,
        cores: int = 0,
    ) -> None:
        """which: of the round."""
        self._now = CoolingProgress(
            stage,
            message,
            0,
            0,
            loads=loads,
            fan=fan,
            percent=percent,
            round=which,
            lost=lost,
            others=self._shared,
            cores=cores,
        )
        self._report()

    def _report(self) -> None:
        """When the message or the minutes left are new."""
        left = 0 if self._now.stage == "restoring" else self._time.seconds
        minutes = None if left is None else math.ceil(left / 60)
        told = (self._now.message, minutes)
        if told == self._told:
            return
        if self._told is None or self._told[0] != told[0]:
            _logger.info("%s", self._now.message)
        self._told = told
        self._on_progress(
            replace(
                self._now,
                done=self._total - self._time.steps,
                total=self._total,
                seconds_left=left,
                everyday_left_s=self._time.everyday_s,
            )
        )


def _temperatures(tried: CoolingStep | _TooHot) -> Mapping[str, float] | None:
    return tried.temperatures if isinstance(tried, CoolingStep) else None


def _changed_nothing(
    full: CoolingStep, slower: CoolingStep, counts: Callable[[str], bool]
) -> bool:
    """An unsettled first step only makes a change look larger than it is. counts: not
    a sensor that nobody waited for, which can still warm up from the load."""
    return (
        full.steady
        and slower.steady
        and slower.power_change == "none"
        and slower.settled
        and all(
            abs(degrees - full.temperatures[sensor]) < MATTERS_C
            for sensor, degrees in slower.temperatures.items()
            if counts(sensor)
        )
    )


def _stays_warm(levels: Sequence[float], read_every_s: float) -> bool:
    """Whether a part under a lowered load gets no cooler. levels: one a second. A drive
    is read once a minute, so it takes some of its readings to tell."""
    rise_s = round(max(_RISES_IN_S, 2 * read_every_s))
    fall_s = round(max(_FALLS_IN_S, 3 * read_every_s))
    if len(levels) > rise_s and levels[-1] - levels[-1 - rise_s] >= _RISES_BY_C:
        return True
    return len(levels) > fall_s and levels[-1 - fall_s] - levels[-1] < _FALLS_BY_C


def _celsius(shown: float | None) -> float | None:
    """None also for a number that no part has, such as 127 for a failed reading."""
    return shown if is_believable(shown) else None


def _heats(load: Load) -> HeatSource:
    """The processor runs the memory's load."""
    return "gpu" if load == "gpu" else "cpu"


def _loads_gpu(loads: Iterable[tuple[Load, ...]]) -> bool:
    return any("gpu" in one for one in loads)


def _no_gpu_value() -> _GpuError:
    return _GpuError(
        "FanControl shows no temperature of your GPU, even while the GPU is under "
        "load. The cooling test needs it to protect the GPU and to calculate new "
        "curves. Restart FanControl, then try again.",
        "no-value",
    )


def _no_gpu_load() -> _GpuError:
    return _GpuError(
        "The GPU load does not run on this PC, so the cooling test could not measure "
        "how warm the GPU gets. Update your GPU driver, then try again.",
        "no-load",
    )


def _idle_gpu() -> _GpuError:
    return _GpuError(
        "The GPU load ran for two minutes, but your GPU hardly drew more power, so the "
        "cooling test could not measure how warm it gets. Close other programs and "
        "update your GPU driver, then try again.",
        "no-load",
    )


def _gpu_not_in_test() -> _GpuError:
    return _GpuError(
        "The earlier test did not measure your GPU under load, so its results are not "
        "enough for new curves. Start a new cooling test.",
        "not-in-test",
    )


def _ended_by(why: Exception | None) -> EndedBy | None:
    match why:
        case None:
            return None
        case _GpuError():
            return "gpu"
        case _HotError() | TooWarmError():
            return "heat"
        case _:
            return "stop" if str(why) == STOPPED else "fault"
