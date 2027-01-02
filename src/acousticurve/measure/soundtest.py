"""The sound test: every fan through its speeds, while the microphone listens."""

import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

import numpy as np

from ..analysis import (
    FanResult,
    Recording,
    Step,
    analyse_fan,
    in_a_row,
    is_unspoiled,
    measured_so_far,
    record,
)
from ..audio.capture import MicrophoneError
from ..dsp.airflow import hear_moments
from ..dsp.arrays import Floats
from ..dsp.loudness import above_background
from ..dsp.pulsing import Swelling, find_swelling
from ..dsp.spectrum import Spectrum
from ..dsp.thresholds import Thresholds
from ..fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    Readings,
    Temperature,
    TooWarmError,
)
from ..fancontrol.options import is_graphics
from ..fancontrol.warmth import ended_by_heat, starts_below_c, too_warm
from ..pairs import (
    AIM_HZ,
    FASTEST_HZ,
    LEAST_HEARD_DB,
    ListenedPair,
    Meeting,
    Pulses,
)
from ..profile.store import FanToTest, HeatAtEnd, Profile
from . import system
from .cooling_model import PowerMeter
from .disturbance import (
    Surroundings,
    disturbance,
    faster_fans,
    other_fans_changed,
    same_level,
    summarise,
)
from .heat_history import HeatHistory, HeatLog, PhaseKind, joined
from .miccheck import NO_SOUND, closer_text, hardly_heard_text, is_clipped
from .model import (
    STOPPED,
    Heard,
    HeardBefore,
    Microphone,
    Place,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
    Stage,
    Wish,
)
from .moving import SURE_S, is_moved, may_be_moved
from .placement import (
    HEARD_DB,
    MOVED_DB,
    USABLE_DB,
    PlaceGuide,
    Placement,
    as_hint,
    describe,
    is_turned_down,
    judge_place,
    louder_by_db,
    not_good_enough,
    too_loud_text,
)
from .so_far import SoFar

_LOOK_EVERY_S = 0.5
"""At fans and FanControl; the fans may be off, so never rarely."""
_NOTICE_IN_S = 0.1
"""That people have stopped the test."""
_STEADY_FOR_S = 2.0
"""After a small change."""
_FAR_STEADY_FOR_S = 4.0
"""After any other: on a slow board a slow fan gains only some 10 rpm a second."""
_STEADY_RPM = 15.0
_HELD_FOR_S = 5.0
"""A fan that keeps showing another percent than it was asked for keeps it."""
_DRIFTS, _DRIFTS_RPM = 0.05, 30.0
"""During a recording, as a share and at least."""
_SETTLE_LEAST_S = 2.5
_SETTLE_MOST_S = 15.0
"""For a small change of speed."""
_FAR_MOST_S = 60.0
"""For any other. Some boards change what a fan gets by only 2 to 6% a second, whatever
FanControl asks for."""
_NO_SIGNAL_WAIT_S = 8.0
"""How long a fan gets whose speed cannot be read, for a small change."""
_FAR_S = 20.0
"""The same for any other, such as one from full speed or from standstill."""
_NEAR = 10.0
"""Percent. A change up to this is small."""
_STOP_MOST_S = 60.0
_STOP_LEAST_S = 10.0
"""A fan that is not getting slower after this long goes on turning."""
_SLOWS_IN_S = 5.0
_PUSH_S = 3.0
"""At full speed, for the command to arrive and the fan to start."""
_START_MOST_S = 20.0
"""Real fans show 0 rpm for about 3 seconds after they are told to start, and longer on
a slow board. One that still does after this long does not start."""
_STARTS_BY_ITSELF = 60.0
"""Percent. Below that, a fan that stands still may need a push."""
_FLUSH_LEAST_S = 20.0
_FLUSH_MOST_S = 120.0
_FALLS_C = 0.5
"""Cooled is when no temperature falls by more than this within the time below."""
_FALLS_IN_S = 15.0
_FLUSH_AGAIN_S = 300.0
"""The fans never stand still for longer without a flush, so nothing is begun that could
last beyond it."""
_BETWEEN_S = 2.0
"""What a recording takes beside its own time, at most."""
_NEAR_GUARD_C = 5.0
"""A flush comes this far below where a guard on the heat starts to act."""
_COOL_C = 10.0
"""A PC this far below every guard needs no flush between two fans."""
_FEW_SPEEDS = 3
_TOO_SHORT = 2
"""After as many flushes that bought fewer speeds, the other fans keep turning. After as
many more in a row, the test ends."""
_SLOW = 2.0
_TOO_SLOW = 3.0
"""Times the estimate: when to say so, and when to end the test."""
_TAKES = 3
_OFF_BY = 3.0
"""Percent between what was asked and what the fan got."""
_SAME_SPEED = 1.0
"""Percent. A fan's own minimum holds it at one speed; a guard follows the heat."""
_MOST_REPEATS = 6
_MOST_CHANGES = 5
"""New backgrounds for one fan, while others in the PC keep changing their speed."""
_FASTER = 1.1
"""A fan that turns less than this much faster at 100% has ignored the command."""
CHANGED_DB = 3.0
"""More than the same fans differ between two recordings with nothing moved."""

_PHASES: dict[Stage, PhaseKind] = {
    "microphone": "full speed",
    "flush": "full speed",
    "position": "full speed",
    "place": "full speed",
    "room": "off",
    "background": "off",
    "step": "fan",
    "repeat": "fan",
    "pair": "fan",
}
"""What the ticked fans do in each stage. In the others they are not the test's."""

_FLUSHING = (
    "Cooling your PC",
    "The selected fans run at full speed for up to 2 minutes.",
)

_CHECKING: tuple[Stage, ...] = "microphone", "flush", "room"
"""The stages in which the position is checked, until it is accepted."""
_TOLD_OFTEN: tuple[Stage, ...] = "countdown", "position", "place"
_STAY = "Leave the microphone where it is now."
_POSITION = "Position the microphone"
_MOVE_IT_NOW = "Move it now if you like."
_WHY_FAST = "The selected fans run at full speed, which also cools your PC."
_CHANGED = (
    "The sound changed, as if the microphone was moved, so the fans are recorded again."
)
_IN_THE_AIR = "The microphone picked up moving air, so the fans are recorded again."
KEEPS_CHANGING = (
    "The sound kept changing, so the last recording counts. If you have moved the "
    "microphone since, check the position again."
)
_SPEEDING_UP = "The fans are speeding up. This takes a few seconds."
_LOUDER_ROOM = "The background noise is louder than when the position was checked."

_TOO_FAST = (
    "The test stopped because the PC heats up too quickly. Close "
    "demanding programs, let the PC cool down and select fewer "
    "fans, so the others keep cooling it."
)
_TOO_LONG = (
    "The test stopped because it took three times as long as "
    "planned. Heat, noise or other fans changing speed meant "
    "that too many recordings had to be repeated. Close "
    "demanding programs, then test the remaining fans."
)

_SLEPT_S = 30.0
"""Much longer than any single wait of a test."""
_SLEPT = (
    "The test stopped because the PC went to sleep or froze for "
    "a while. Turn off sleep in Windows' power settings, then "
    "start again."
)

_PAIRS_MOST_S = 180.0
"""At the end of a test of single fans."""
_ONLY_PAIRS_MOST_S = 300.0
_PAIR_S = 40.0
"""For one pair: to take up its speeds, and one to three recordings."""
_PAIR_RECORD_S = 11.0
_EASY_RATES_HZ = 1.8, 4.0
"""Swells a second that a short recording shows well. For any other, the speed of one
fan is set once more, by what the fans really do."""
_GOOD_RATES_HZ = 0.8, 6.0
"""Those that a recording must show, or the two do not pulse."""
_SLOWEST_SEEN_HZ = 0.4
"""Four swells in a recording."""
_MOST_MOVED = 8.0
"""Percent, for that."""
_RATE_OFF_HZ, _RATE_OFF = 0.6, 0.0025
"""How far the swells may be from what the RPM readings say: this much, and this share
of the pitch."""
_SILENT_TAKES = 2
"""Without a swell in either of them, two fans do not pulse."""
_PLAIN = 2.0
"""So many times what a swell needs at least, and it is not a chance, even while
something else is heard as well."""
_CONTROL_LEAST_S = 5.0
_CONTROL_SWELLS = 5
"""In a recording shorter than these take, a slow swell cannot be seen."""
_ALONE_FOR_S = 300.0
"""How long a recording of one fan without the other stands for the room."""
_APART_HZ = 14.0
"""So far apart, two tones no longer swell together. If a swell goes on then, it is
another sound in the room."""
_MOST_OF_IT = 0.7
"""Of that, and the recording can begin."""
_REGULAR = 6.0
"""In recordings on a real PC the swells of two fans stood 6.7 times above the noise."""

_logger = logging.getLogger(__name__)

type _Why = FanControlError | MicrophoneError | SoundTestError

_GUIDE_MOST_S = 600.0
_GUIDE_PART_S = 0.25
"""Of sound, between two looks at the place."""
_STILL_S = 3.0
"""The microphone has to be still for so long in a good place, and the fans are
recorded."""
_STILL_ELSEWHERE_S = 20.0
"""The same in any other place. People read what it hears, get up and go to the PC. A PC
typically cools for longer than that anyway."""
_RESTLESS_MOST_S = 45.0
"""If the sound never keeps still, the fans are recorded after this long."""
_MOST_MOVES = 3
"""After as many, the last recording counts."""

_TYPICAL_SETTLE_S = 7.5
_TYPICAL_STOP_S = 20.0
_TYPICAL_FLUSH_S = 45.0
TYPICAL_REPEATS = 3
"""Speeds of each fan that are recorded again."""

# On a PC that heats up quickly:
_LONG_FLUSH_S = 90.0
_MOST_FLUSHES = 3
"""For each fan."""
_RESTART_S = 10.0
"""What a fan needs from standstill after a flush, beside its usual time."""
_FAR_SETTLE_S = 14.0
"""Speeds that are recorded again are not next to each other."""

START_UNITS = 3
"""The progress before the first fan: the microphone, the flush and the room."""


@dataclass(frozen=True)
class FanShare:
    """What one fan takes of a test."""

    units: int
    """As the progress counts them."""
    seconds: float
    break_s: float
    """Of it, for a flush and the background after it."""
    longest_s: float
    """On a PC that heats up quickly and needs many flushes."""


def estimate_seconds(plan: SoundTestPlan) -> float:
    """How long the test takes on a PC that stays cool and has no fans that could
    pulse."""
    fans_s = sum(share.seconds for share in fan_shares(plan))
    return start_seconds(plan) + fans_s


def place_range(plan: SoundTestPlan) -> tuple[float, float]:
    """The same for check_place, if the first position is good."""
    start_s = start_seconds(plan)
    flush_s = _TYPICAL_FLUSH_S if plan.heard is None else 0.0
    return start_s, start_s - flush_s + _LONG_FLUSH_S


def estimate_range(plan: SoundTestPlan) -> tuple[float, float]:
    """The shortest and the longest time to expect. How often the PC has to cool down
    makes the difference, and nobody knows that before the test."""
    _, start_s = place_range(plan)
    longest_s = start_s + sum(share.longest_s for share in fan_shares(plan))
    return estimate_seconds(plan), longest_s + pairs_seconds(plan)


def pair_count(plan: SoundTestPlan) -> int:
    """How many pairs of fans to listen to at the end, at most."""
    known = 0 if plan.earlier is None else len(plan.earlier.profile.pairs)
    time_for = math.floor(_pairs_most_s(plan) / _PAIR_S)
    left = max(math.comb(len(plan.fans), 2) - known, 0)
    return min(plan.most_pairs, time_for, left)


def _pairs_most_s(plan: SoundTestPlan) -> float:
    return _PAIRS_MOST_S if plan.still_to_test else _ONLY_PAIRS_MOST_S


def pairs_seconds(plan: SoundTestPlan) -> float:
    return pair_count(plan) * _PAIR_S


def start_seconds(plan: SoundTestPlan) -> float:
    """Until the first fan's turn: the countdown, the first flush, unless it is not
    needed, and the room."""
    flush_s = _TYPICAL_FLUSH_S if plan.heard is None else 0.0
    return plan.countdown_s + flush_s + _TYPICAL_STOP_S + plan.room_s


def on_purpose_text(minutes: int) -> str:
    """Why the fans still run while people look for a better position. Without it, they
    think that the app hangs."""
    ending = "" if minutes == 1 else "s"
    return (
        "The selected fans run at full speed on purpose while you move the microphone, "
        f"for {minutes} more minute{ending} at most."
    )


def check_seconds(plan: SoundTestPlan) -> tuple[float, float, float]:
    """What a check of the position takes: the fans at full speed until they are
    recorded, the rest of the flush, and the room."""
    full_s = _TYPICAL_SETTLE_S + plan.record_s
    return full_s, _TYPICAL_FLUSH_S - full_s, _TYPICAL_STOP_S + plan.room_s


def fan_shares(plan: SoundTestPlan) -> list[FanShare]:
    """Of each fan still to test. All but the first begin with a background of their
    own; the first has the room for that. Each has about one flush."""
    speeds = len(plan.percents)
    speed_s = _TYPICAL_SETTLE_S + plan.record_s
    background_s = _TYPICAL_STOP_S + plan.record_s
    break_s = _TYPICAL_FLUSH_S + background_s
    seconds = (speeds + TYPICAL_REPEATS) * speed_s + break_s
    longest_s = (
        speeds * speed_s
        + _MOST_REPEATS * (_FAR_SETTLE_S + plan.record_s)
        + _MOST_FLUSHES * (_LONG_FLUSH_S + background_s + _RESTART_S)
    )
    first = FanShare(speeds, seconds, break_s, longest_s)
    count = len(plan.still_to_test)
    return [first, *[replace(first, units=speeds + 1)] * (count - 1)][:count]


class _TooWarmError(SoundTestError):
    """The guard on the heat speeds the fans up, so nothing can be recorded."""


class _WaitedError(SoundTestError):
    """For a better position of the microphone, for as long as the fans may run at full
    speed for that."""


class _OtherStandsError(Exception):
    """Fans that are not in the test stand still, and nobody knows yet why."""

    def __init__(self, names: Sequence[str]) -> None:
        super().__init__(*names)
        self.names = names


class _SkippedError(Exception):
    """People do not want to wait for the rest of the pairs."""


class _UndecidedError(Exception):
    """Nobody can tell whether these two pulse. With the reason, for the log."""


class _TimeUpError(Exception):
    """The fans have stood still for long enough. A flush comes before this speed."""


@dataclass(frozen=True)
class _LeftOut:
    percent: float
    got: float
    """The percent the fan ran at instead."""


@dataclass(frozen=True)
class _Taken:
    recording: Recording
    around: Surroundings


@dataclass(frozen=True)
class _Sweeping:
    """The fan whose turn it is."""

    fan: Fan
    steps: list[Step]
    silent: list[float]
    room: Recording
    reference: Recording


@dataclass
class _Watched:
    """A fan that takes up a new speed."""

    speeds: list[tuple[float, float]] = field(default_factory=list)
    """When, and rpm."""
    held: tuple[float, float] | None = None
    """Since when, and the percent that it was not asked for."""
    turned: bool = False

    def is_held(self, percent: float, now: float) -> bool:
        if self.held is None or abs(self.held[1] - percent) > _SAME_SPEED:
            self.held = now, percent
        return now - self.held[0] >= _HELD_FOR_S

    def keeps(self, rpm: float, now: float, for_s: float) -> bool:
        self.speeds.append((now, rpm))
        while len(self.speeds) > 1 and self.speeds[1][0] <= now - for_s:
            self.speeds.pop(0)
        values = [speed for _, speed in self.speeds]
        long_enough = now - self.speeds[0][0] >= for_s
        return long_enough and max(values) - min(values) < _STEADY_RPM


@dataclass(frozen=True, eq=False)
class _Alone:
    """A recording of a fan while no other tone was close to its own."""

    freq_hz: float
    samples: Floats
    rate: int
    seconds: float
    at: float


@dataclass(frozen=True)
class CheckedPlace:
    """What a check of the position alone found."""

    placement: Placement
    ended: str = ""
    """Why nobody looked for a better one any more. Empty for a good one."""
    kept_changing: bool = False
    """The microphone may have been moved after the recording that counts."""


@dataclass(frozen=True)
class _Room:
    taken: _Taken
    samples: Floats
    running: set[str]
    """The fans that ran on all the same."""


def _changed(heard: HeardBefore, room: Floats, fast: Floats | None) -> str:
    """What shows that the microphone was moved or its volume changed. Empty if nothing
    does. fast: the fans at full speed, where they were heard again."""
    what = ""
    if is_turned_down(heard.room, room, heard.rate):
        what = "The background noise is much quieter"
    elif fast is not None:
        before, now = (heard.room, heard.samples), (room, fast)
        louder = louder_by_db(before, now, heard.rate)
        if louder is not None and abs(louder) >= MOVED_DB:
            what = f"The fans are much {'louder' if louder > 0 else 'quieter'}"
    return what and (
        f"{what} than when the position was checked, so the app checks it again."
    )


class SoundTest:
    """One run of the test. clock and sleep are replaced in tests."""

    def __init__(
        self,
        link: FanLink,
        microphone: Microphone,
        plan: SoundTestPlan,
        th: Thresholds,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] | None = None,
        graphics_power: PowerMeter | None = None,
    ) -> None:
        """graphics_power: for when FanControl does not know it."""
        self._link = link
        self._microphone = microphone
        self._plan = plan
        self._th = th
        self._clock = clock
        self._sleep = sleep or self._sleep_until_cancelled
        self._on_progress: Callable[[Progress], None] = lambda progress: None
        self._cancelled = threading.Event()
        self._done = 0
        fan_units = sum(share.units for share in fan_shares(plan))
        self._total = START_UNITS + fan_units + pair_count(plan)
        self._asked: dict[str, float] = {}
        self._last_left_out: _LeftOut | None = None
        """Unless the speed before this one went well."""
        self._temperatures: list[Temperature] = []
        self._meter = graphics_power
        self._metered = False
        self._names: dict[str, str] = {}
        """Of all fans in FanControl, by identifier."""
        self._linked: set[str] = set()
        """Other speeds that follow the tested fans, so they are the same fans."""
        self._followers: dict[str, list[str]] = {}
        """By tested fan, the names of the unticked ones that FanControl runs along."""
        self._background: _Taken | None = None
        self._backgrounds = 0
        self._changes = 0
        """Of these backgrounds, those that something else in the PC made necessary."""
        self._why_again = ""
        self._of_fan: dict[str, _Taken] = {}
        """Kept with the result once the fan is finished."""
        self._samples: tuple[Floats, int] | None = None
        """Of the latest recording, and the rate."""
        self._latest: Readings | None = None
        self._sweeping: _Sweeping | None = None
        self._repeats_left = 0
        self._let_be: list[str] = []
        """Fans that are not in the test and stopped by themselves, once told."""

        self._flushed_at = 0.0
        self._flushed_to: Mapping[str, float | None] = {}
        """The temperatures at the end of the latest flush."""
        self._speeds = 0
        """Measured since the latest flush."""
        self._short_flushes = 0
        """That bought too few speeds, since the others last changed how they turn."""
        self._began_at: float | None = None
        self._looked_at: float | None = None
        """None while the fans are taken over or given back, which can take long."""
        self._planned_s = estimate_seconds(plan) + pairs_seconds(plan)
        self._in_vain = 0
        """How often in a row the guard acted before a speed was measured."""
        self._others_percent = 0.0
        self._ran_along = False
        """Some ticked fan, while the background of this one was recorded."""
        self._room_alone = True
        """What the other tested fans run at while one is swept."""
        self._restless_cards: set[str] = set()
        """Graphics cards that keep or start their fans at 0%, so that these get a
        speed they hold."""
        calibration = plan.calibration
        self._correction = None if calibration is None else calibration.correction_db

        self._started = datetime.now()
        self._fans: list[Fan] = []
        self._only_place = False
        self._checks_place = True
        """Until the test goes on from there."""
        """Nothing comes after the microphone's position."""
        self._place: Placement | None = None
        """What the latest check of it found."""
        self._so_far: SoFar | None = None
        self._told: Progress | None = None
        """The latest."""
        self._loud = plan.heard
        """The latest recording at full speed."""
        self._everyday: list[tuple[Floats, int]] = []
        """The sound of the countdown, before the fans are taken over."""
        self._positioned_s = 0.0
        """How long the fans have run only for people to position the microphone."""
        self._faded = False
        """Steady sound did, before the latest recording at full speed."""
        self._kept_changing = False
        self._recent: deque[tuple[float, Readings]] = deque()
        """Those of the last _FALLS_IN_S and the one before, each with its time."""
        self._accepted = plan.heard is not None and not plan.heard.usable
        """People went on with this place before, although it is not good enough."""
        self._full_speed_db: float | None = None
        self._room_db: float | None = None
        self._finished: list[FanResult] = []
        self._pairs: list[ListenedPair] = []
        self._undecided: list[tuple[str, str]] = []
        self._alone: dict[str | None, _Alone] = {}
        """The latest of each fan."""
        self._listened_s = 0.0
        """How long the pairs have taken."""
        self._can_skip = False
        self._spectra: dict[str, Spectrum] = {}
        self._surroundings: dict[str, Surroundings] = {}
        self._heat_log: HeatLog | None = None
        self._heat: HeatHistory | None = None

    def run(
        self, on_progress: Callable[[Progress], None], cancelled: threading.Event
    ) -> SoundTestResult:
        """Blocks until the test is over; the fans are given back in any case."""
        why, lost = self._protected(self._run, on_progress, cancelled)
        result = self._result(why)
        if (error := lost or why) is not None:
            raise self._failure(error, why, lost, result) from error
        assert result is not None
        return result

    def check_place(
        self, on_progress: Callable[[Progress], None], cancelled: threading.Event
    ) -> CheckedPlace:
        """Only the first part of the test, up to the microphone's position. There is no
        result of it, and nothing to go on with. It ends with the first position that is
        usable. Blocks and gives the fans back like run."""
        self._only_place = True
        self._total = START_UNITS
        why, lost = self._protected(
            lambda: self._start(self._prepare(), []), on_progress, cancelled
        )
        if (error := lost or why) is None:
            assert self._place is not None
            return CheckedPlace(self._place, kept_changing=self._kept_changing)
        ended = str(why) == STOPPED or isinstance(why, _WaitedError)
        if lost is None and ended and self._place is not None:
            return CheckedPlace(self._place, str(why), self._kept_changing)
        raise self._failure(error, why, lost) from error

    def _failure(
        self,
        error: Exception,
        why: Exception | None,
        lost: Exception | None,
        result: SoundTestResult | None = None,
    ) -> SoundTestError:
        return SoundTestError(
            str(error),
            result,
            fans_back=lost is None,
            by_microphone=_ended_by(why) == "microphone",
        )

    def _protected(
        self,
        work: Callable[[], object],
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> tuple[_Why | None, FanControlError | None]:
        """Do this with the PC awake, and give the fans back whatever happens. Returns
        what ended it early, and why the fans are not back."""
        self._on_progress = on_progress
        self._cancelled = cancelled
        why: _Why | None = None
        lost: FanControlError | None = None
        system.keep_awake()
        try:
            work()
        except (FanControlError, MicrophoneError, SoundTestError) as error:
            # After a sleep, everything else that has a limit is over as well.
            why = SoundTestError(_SLEPT) if self._slept() else error
        finally:
            self._looked_at = None
            try:
                lost = self._give_back()
            finally:
                system.let_sleep()
                if self._meter is not None and self._metered:
                    self._meter.stop()
        return why, lost

    def _give_back(self) -> FanControlError | None:
        """Why they are not back; None if they are."""
        lost: FanControlError | None = None
        try:
            self._tell(
                "restoring",
                "Restoring your fan settings",
                "The fans run at full speed briefly to make sure they all "
                "start. Then your own settings are loaded.",
            )
        finally:
            try:
                self._link.end(self._tell_lost)
            except FanControlError as error:
                lost = error
        return lost

    def _tell_lost(self) -> None:
        self._tell(
            "restoring",
            "Your fans may be stopped",
            "FanControl is not responding. If it is closed, start it "
            "now. AcoustiCurve keeps trying and will tell you when your "
            "fan settings are restored.",
            lost=True,
        )

    def _prepare(self) -> list[Fan]:
        """The countdown, while the fans still have the user's settings."""
        self._began_at = self._clock()
        fans = self._fans = self._chosen_fans()
        self._temperatures = [t for t in self._link.temperatures() if t.guarded]
        self._heat_log = HeatLog(self._temperatures, self._clock)
        if self._meter is not None and self._read().power_w.get("gpu") is None:
            self._metered = True
            self._meter.start()
        for left in range(self._plan.countdown_s, 0, -1):
            seconds = "second" if left == 1 else "seconds"
            self._tell(
                "countdown", f"Starting in {left} {seconds}", "Please stay quiet."
            )
            if self._plan.wishes is None:
                self._pause(1)
            else:
                sound = self._watched(lambda: self._microphone.record(1))
                self._everyday.append(sound)
        self._check_cancelled()
        return fans

    def _run(self) -> None:
        fans = self._prepare()
        notes: list[str] = []
        room = self._start(fans, notes)
        for fan in fans:
            if fan.identifier not in self._plan.still_to_test:
                continue
            result = self._sweep(fan, [f for f in fans if f is not fan], room)
            result = replace(result, notes=[*notes, *result.notes])
            self._finished.append(result)
            hums = [
                " to ".join(
                    dict.fromkeys(f"{p:g}" for p in (b.low_percent, b.high_percent))
                )
                for b in result.bad
            ]
            _logger.info(
                "%s is finished: %s",
                fan.name,
                ". ".join(
                    [f"hums at {in_a_row(hums)}%" if hums else "no hum", *result.notes]
                ),
            )
            self._tell(
                "step",
                f"{fan.name} is finished",
                fan=fan,
                finished=result,
                result=self._result(),
            )
        self._hear_pairs(fans)

    def _result(self, why: _Why | None = None) -> SoundTestResult | None:
        """Everything so far, with an earlier part of the test. None if nothing was
        recorded.

        why: what ended the test early.
        """
        earlier = self._plan.earlier
        if not self._spectra and earlier is None:
            return None
        done = {f.identifier for f in self._finished}
        calibration = self._plan.calibration
        profile = Profile(
            self._microphone.name,
            self._plan.microphone_kind,
            self._microphone.mode,
            None if calibration is None else calibration.name,
            list(self._finished),
            f"{self._started:%Y-%m-%dT%H:%M}",
            self._room_db,
            self._full_speed_db,
            None if calibration is None else calibration.dba_offset_db,
            [
                FanToTest(f.identifier, f.name)
                for f in self._fans
                if f.identifier in self._plan.still_to_test and f.identifier not in done
            ],
            surroundings=dict(self._surroundings),
            ended=None if why is None else str(why),
            ended_by=_ended_by(why),
            unfinished=None if why is None else self._unfinished(),
            heat=self._heat_at_end(why),
            temperatures=self._heat,
            pairs=list(self._pairs),
            undecided_pairs=list(self._undecided),
        )
        if earlier is None:
            return SoundTestResult(profile, dict(self._spectra))
        return SoundTestResult(
            _joined(earlier.profile, profile),
            _with_later(earlier.spectra, self._spectra),
        )

    def _unfinished(self) -> FanResult | None:
        now = self._sweeping
        if now is None or not now.steps:
            return None
        for name, taken in self._of_fan.items():
            self._keep(name, taken)
        return measured_so_far(
            now.fan.name,
            now.fan.identifier,
            now.steps,
            now.room,
            now.reference,
            now.silent,
        )

    def _heat_at_end(self, why: Exception | None) -> list[HeatAtEnd]:
        if _ended_by(why) != "heat":
            return []
        shown = {} if self._latest is None else dict(self._latest.temperatures)
        if isinstance(why, TooWarmError):
            shown[why.temperature.identifier] = why.celsius
        return [
            HeatAtEnd(t.identifier, t.name, celsius, t.limit_c)
            for t in self._temperatures
            if (celsius := shown.get(t.identifier)) is not None
        ]

    def _chosen_fans(self) -> list[Fan]:
        """With names that differ, since the names are what tells the results apart."""
        if not self._plan.fans:
            raise SoundTestError("Select at least one fan to test.")
        known = {f.identifier: f for f in self._link.fans()}
        names: dict[str | None, str] = {}
        if self._plan.earlier is not None:
            names = {f.identifier: f.name for f in self._plan.earlier.profile.fans}
        chosen: list[Fan] = []
        for identifier in self._plan.fans:
            if identifier not in known:
                raise SoundTestError(
                    "One of the fans you selected is no longer in FanControl. Go "
                    "back and select again."
                )
            fan = known[identifier]
            name, number = names.get(identifier, fan.name), 1
            while any(f.name == name for f in chosen):
                number += 1
                name = f"{fan.name} ({number})"
            chosen.append(replace(fan, name=name))
        self._names = {i: f.name for i, f in known.items()}
        self._names |= {f.identifier: f.name for f in chosen}
        self._followers = {
            one: [
                f.name
                for f in known.values()
                if one in f.follows and f.identifier not in self._plan.fans
            ]
            for one in self._plan.fans
        }
        return chosen

    def _start(self, fans: Sequence[Fan], notes: list[str]) -> _Room:
        """Take the fans, cool the PC, and hear the fans at full speed and the room."""
        everyday = self._around([self._read()], fans)
        chosen = [f.identifier for f in fans]
        self._looked_at = None
        try:
            self._link.begin(
                chosen,
                100,
                hold_others=True,
                air_cooled=self._plan.air_cooled,
                cancelled=self._cancelled,
            )
        except FanControlError:
            self._check_cancelled()
            raise
        self._asked = {f.identifier: 100.0 for f in fans}
        # The same recording at full speed was loud enough then.
        heard, reason = self._plan.heard, _LOUDER_ROOM
        room, changed = None, ""
        if heard is not None:
            room, changed = self._go_on_from(heard, fans, notes)
        if heard is None or room is None or changed:
            if changed:
                _logger.info("The position is checked again: %s", changed)
                self._accepted, self._done, self._so_far = False, 0, None
                notes.clear()
                self._set(fans, 100)
            heard, room = self._hear_both(fans, everyday, notes, changed)
            reason = ""
        self._linked = {*heard.linked}
        place = self._judge(room, heard)
        if self._wants_better(place):
            # The guide has a limit of its own, and people may take that long.
            began, self._began_at, since = self._began_at, None, self._clock()
            room, place = self._find_place(fans, room, place, heard, notes, reason)
            if began is not None:
                self._began_at = began + self._clock() - since
        told = describe(as_hint(place), self._plan.microphone_kind)
        notes[:0] = told[1:] if place.verdict == "good" else told
        self._tell_heard()
        self._checks_place = False
        return room

    def _tell_heard(self) -> None:
        if self._kept_changing:
            return  # nobody knows in which place that was
        if self._plan.on_heard is not None and self._loud is not None:
            self._plan.on_heard(self._loud)

    def _hear_both(
        self,
        fans: Sequence[Fan],
        everyday: Surroundings,
        notes: list[str],
        why: str = "",
    ) -> tuple[HeardBefore, _Room]:
        """The fans at full speed, and then the room without them. why: what made an
        earlier check worthless."""
        since = self._clock()
        if self._plan.wishes is None:
            what = "The selected fans run at full speed, which also cools your PC."
            self._tell(
                "microphone", "Checking your microphone", f"{why} {what}".strip()
            )
            self._settle(fans)
            fast = self._read()
            full, loud, rate = self._hear_full_speed(fans)
            self._done += 1
            self._tell("flush", *_FLUSHING)
            self._wait_until_cooled(since)
        else:
            fast, full, loud, rate = self._hear_in_place(fans, since, why)
        self._done += 1
        room = self._record_room(fans, notes)
        slow = self._read()
        linked = faster_fans(full.around, room.taken.around)
        # One that had slowed down before, at full speed, has a will of its own.
        linked -= faster_fans(everyday, full.around)
        linked.update(*self._followers.values())
        ignoring = tuple(f.name for f in fans if _ignores(f, slow, fast))
        heard = HeardBefore(
            full.recording,
            full.around,
            loud,
            room.samples,
            rate,
            frozenset(linked),
            ignoring,
            usable=False,
        )
        return heard, room

    def _hear_in_place(
        self, fans: Sequence[Fan], since: float, why: str
    ) -> tuple[Readings, _Taken, Floats, int]:
        """Let people position the microphone, record the fans, and go on listening
        while the PC cools. All of it again if the microphone is moved."""
        found = f"{why} {_MOVE_IT_NOW} {_WHY_FAST}".strip()
        heard = [bool(np.any(samples)) for samples, _ in self._everyday]
        said = _SPEEDING_UP if any(heard) or not heard else NO_SOUND
        early = Place(said, 0.0, False, False, "", 10, at_least=True)
        self._so_far = SoFar()
        self._forget_wishes()
        self._tell("position", _POSITION, found, place=early)
        self._settle(fans)
        fast = self._read()
        # The PC is cooled for no less time than where nobody can move a microphone.
        least_s = self._clock() - since + self._plan.record_s + _FALLS_IN_S
        guide = self._first_guide()
        moves, again, good, warned = 0, "", False, False

        def stays() -> bool:
            nonlocal again
            if self._listen_on(guide, full.around):
                if guide.stillness.moved:
                    again = _CHANGED
                elif good and guide.now.advice == "out of the air":
                    again = _IN_THE_AIR
            return not again

        while True:
            _logger.info("%s. %s", _POSITION, found)
            self._show(SoFar(positioning=True))
            self._position(guide, found, in_air=again == _IN_THE_AIR)
            # Weak air is often heard too late, and only once it is worth more time.
            good = guide.now.good and not warned
            self._tell("microphone", "Recording the fans")
            full, loud, rate, moved = self._record_in_place(fans, guide)
            again = _CHANGED if moved else ""
            if not moved:
                self._done += 1
                self._tell("flush", *_FLUSHING)
                seen = self._recent
                if self._wait_until_cooled(since, seen, least_s=least_s, goes_on=stays):
                    break
                self._done -= 1
            if again == _IN_THE_AIR:
                warned = True
                guide.stillness.forget()
            else:
                moves += 1
            if moves == _MOST_MOVES:
                self._kept_changing = True
                self._done += 1
                self._tell("flush", *_FLUSHING)
                self._wait_until_cooled(since, self._recent, least_s=least_s)
                break
            found = f"{again} {_MOVE_IT_NOW}"
            self._forget_wishes()
        return fast, full, loud, rate

    def _first_guide(self) -> PlaceGuide:
        """It compares with the countdown, when the fans ran as people are used to."""
        kind = self._plan.microphone_kind
        rates = {rate for _, rate in self._everyday}
        if len(rates) != 1:
            _, rate = self._watched(lambda: self._microphone.record(_GUIDE_PART_S))
            return PlaceGuide(None, rate, kind, at_least=True)
        sounds = [samples for samples, _ in self._everyday]
        # A microphone that cuts out says nothing about the room.
        cuts_out = not all(np.any(samples) for samples in sounds)
        room = None if cuts_out else np.concatenate(sounds)
        guide = PlaceGuide(room, rates.pop(), kind, at_least=True)
        if not any(np.any(samples) for samples in sounds):
            guide.add(sounds[-1])  # it says at once that there is no sound
        return guide

    def _position(self, guide: PlaceGuide, found: str, *, in_air: bool) -> None:
        """Until the microphone is still in a good place, or for long in any other, or
        somebody presses the button. in_air: it picked up air where it was, and a lull
        looks like a good place."""
        until = self._clock() + _RESTLESS_MOST_S

        def starts_in_s() -> float:
            good = guide.now.good and (guide.stillness.moved or not in_air)
            wait_s = _STILL_S if good else _STILL_ELSEWHERE_S
            still_s = guide.stillness.still_s
            return min(wait_s - still_s, until - self._clock())

        self._look_for_place(guide, "position", _POSITION, found, math.inf, starts_in_s)

    def _record_in_place(
        self, fans: Sequence[Fan], guide: PlaceGuide
    ) -> tuple[_Taken, Floats, int, bool]:
        """The fans at full speed, and whether the microphone was moved meanwhile."""
        before = guide.stillness.latest
        full, loud, rate = self._hear_full_speed(fans)
        self._watched(lambda: guide.add(loud))
        heard = self._watched(lambda: hear_moments(loud, rate))
        guide.stillness.keep(heard)
        self._faded = guide.faded
        # Another fan can sound like that too.
        if other_fans_changed(full.around, full.around):
            return full, loud, rate, False
        if not may_be_moved(heard, before):
            return full, loud, rate, False
        pieces: list[Floats] = []
        for _ in range(SURE_S):
            piece, _ = self._watched(lambda: self._microphone.record(1))
            self._watched(lambda piece=piece: guide.add(piece))
            pieces.append(piece)
        now = hear_moments(np.concatenate(pieces), rate)
        return full, loud, rate, is_moved(heard, before, now)

    def _go_on_from(
        self, heard: HeardBefore, fans: Sequence[Fan], notes: list[str]
    ) -> tuple[_Room, str]:
        """The room alone. The PC is cooled first by the rule for a break between two
        fans. Also returns what shows that the microphone hears otherwise than it did,
        if anything does."""
        self._full_speed_db = heard.recording.loudness.level_db
        self._keep("full speed", _Taken(heard.recording, heard.around))
        self._so_far = SoFar(full=heard.recording, is_earlier=True)
        self._done += 1
        fast: Floats | None = None
        if self._near_guard(_COOL_C):
            fast = self._flush_and_listen(heard, fans)
        else:
            self._flushed_at, self._speeds = self._clock(), 0
            self._flushed_to = self._read().temperatures
        self._done += 1
        room = self._record_room(fans, notes)
        return room, self._watched(lambda: _changed(heard, room.samples, fast))

    def _flush_and_listen(
        self, heard: HeardBefore, fans: Sequence[Fan]
    ) -> Floats | None:
        """Cool the PC, which takes no longer for it. Returns the fans at full speed, if
        nothing else sounds different from when they were heard."""
        seen: list[Readings] = []
        self._tell("flush", *_FLUSHING)
        since = self._clock()
        self._set(fans, 100)
        self._settle(fans)
        first = self._clock(), self._read()
        fast, rate = self._watched(
            lambda: self._microphone.record(self._plan.record_s), seen.append
        )
        self._wait_until_cooled(since, [first])
        around = self._around([first[1], *seen], fans)
        others = {n: r for n, r in around.fans.items() if n not in heard.linked}
        around = replace(around, fans=others)
        return fast if rate == heard.rate and same_level(around, heard.around) else None

    def _hear_full_speed(self, fans: Sequence[Fan]) -> tuple[_Taken, Floats, int]:
        self._show(SoFar(recording=True))
        full = self._record(fans, self._plan.record_s)
        assert self._samples is not None
        loud = self._samples[0]
        too_loud = self._watched(lambda: is_clipped(loud))
        self._show(SoFar(full=full.recording, too_loud=too_loud))
        self._full_speed_db = full.recording.loudness.level_db
        self._keep("full speed", full)
        return full, *self._samples

    def _judge(self, room: _Room, heard: HeardBefore) -> Placement:
        """Raises for what no other place would change."""
        place = self._watched(
            lambda: judge_place(
                room.samples,
                heard.samples,
                heard.rate,
                heard.ignoring,
                faded=self._faded,
            )
        )
        what = place.findings[0] if place.findings else None
        if what in ("no sound", "goes silent", "fans ignored"):
            text = describe(place, self._plan.microphone_kind)[0]
            raise SoundTestError(text, by_microphone=what != "fans ignored")
        self._place = as_hint(place)
        if self._so_far is not None:
            self._show(replace(self._so_far, place=self._place))
        self._loud = replace(heard, usable=place.stands_out_db >= USABLE_DB)
        return place

    def _wants_better(self, place: Placement) -> bool:
        if self._only_place:
            return place.verdict == "not usable"
        if self._accepted and place.can_go_on:
            return False
        return place.stands_out_db < USABLE_DB

    def _find_place(
        self,
        fans: Sequence[Fan],
        room: _Room,
        place: Placement,
        heard: HeardBefore,
        notes: list[str],
        reason: str,
    ) -> tuple[_Room, Placement]:
        """Let people move the microphone until the fans stand out, or they go on all
        the same. Air on it is only a hint, and never leads here by itself."""
        wishes = self._plan.wishes
        until = self._clock() + _GUIDE_MOST_S - self._positioned_s
        if wishes is None and not place.can_go_on:
            raise SoundTestError(self._no_place_text(place), by_microphone=True)
        go_on = wishes is None
        while self._wants_better(place) and not (go_on and place.can_go_on):
            assert self._samples is not None
            hint = as_hint(place).findings
            kind = self._plan.microphone_kind
            guide = PlaceGuide(room.samples, self._samples[1], kind, hint)
            self._kept_changing = False
            moves, pressed = 0, None
            while True:
                pressed = self._guide(fans, guide, place, until, reason, pressed)
                self._so_far = None
                self._tell(
                    "microphone",
                    "Checking this position",
                    "The fans and the background noise are recorded again.",
                )
                full, loud, rate, moved = self._record_in_place(fans, guide)
                moves += moved
                self._kept_changing = moves == _MOST_MOVES
                if not moved or self._kept_changing:
                    break
                _logger.info("%s", _CHANGED)
                reason = _CHANGED
            go_on, reason = pressed == "go on" and not self._only_place, ""
            self._accepted = False  # that was about the place before
            self._flushed_at, self._speeds = self._clock(), 0
            self._flushed_to = self._read().temperatures
            notes.clear()
            self._done = START_UNITS - 1
            # The room once more too, since it sounds different elsewhere.
            room = self._record_room(fans, notes)
            heard = replace(
                heard,
                recording=full.recording,
                around=full.around,
                samples=loud,
                room=room.samples,
                rate=rate,
            )
            place = self._judge(room, heard)
        return room, place

    def _guide(
        self,
        fans: Sequence[Fan],
        guide: PlaceGuide,
        place: Placement,
        until: float,
        reason: str,
        pressed: Wish | None,
    ) -> Wish | None:
        """The ticked fans run at full speed until the microphone is still in a good
        place, or people press something, which it returns. reason: why the place is no
        longer good enough, or why the fans have to be recorded again. pressed: before
        that, and then it only has to be still."""
        self._forget_wishes()
        kind = self._plan.microphone_kind
        hint = as_hint(place)
        title, found = not_good_enough(hint, kind, reason)
        self._set(fans, 100)
        # Slow fans are quiet anywhere, so there is no advice before they are fast.
        minutes = math.ceil((until - self._clock()) / 60)
        can_go_on = not self._only_place and place.can_go_on
        _logger.info("%s. %s %s", title, found, on_purpose_text(minutes))
        early = Place(_SPEEDING_UP, 0.0, False, can_go_on, "", minutes)
        self._tell("place", title, found, place=early)
        self._settle(fans)

        latest = self._clock() + _RESTLESS_MOST_S

        def starts_in_s() -> float:
            left_s = _STILL_S - guide.stillness.still_s
            if pressed is not None:
                return min(left_s, latest - self._clock())
            return left_s if guide.now.good else math.inf

        went_on = self._look_for_place(
            guide,
            "place",
            title,
            found,
            until,
            starts_in_s,
            can_go_on=can_go_on,
        )
        if went_on == "still" or (went_on is None and pressed is not None):
            return pressed
        if went_on is not None:
            return went_on
        if self._only_place:
            raise _WaitedError("The check ends by itself after 10 minutes.")
        raise _WaitedError(
            f"{self._no_place_text(place)} The test waited 10 minutes for "
            "a better microphone position.",
            by_microphone=True,
        )

    def _look_for_place(
        self,
        guide: PlaceGuide,
        stage: Stage,
        title: str,
        found: str,
        until: float,
        starts_in_s: Callable[[], float],
        *,
        can_go_on: bool = False,
    ) -> Wish | Literal["still"] | None:
        """Show what the microphone hears until people press something, or it is still
        for long enough. None if it takes too long."""
        wishes = self._plan.wishes
        assert wishes is not None
        began, self._began_at, since = self._began_at, None, self._clock()
        said = ""
        went_on: Wish | Literal["still"] | None = None
        while went_on is None and (now_s := self._clock()) < until:
            now = guide.now
            if now.sentence != said:
                said = now.sentence
                _logger.info("%s (%.0f dB)", said, now.stands_out_db)
            left_s = starts_in_s()
            may_go_on = can_go_on or now.stands_out_db >= HEARD_DB
            knows = now.advice != "listening"  # else the time is a guess
            shown = Place(
                said,
                now.share,
                now.good,
                stage == "place" and not self._only_place and may_go_on,
                now.hint,
                0 if until == math.inf else math.ceil((until - now_s) / 60),
                now.at_least,
                math.ceil(left_s) if knows and 0 < left_s < math.inf else None,
            )
            self._tell(stage, title, found, place=shown)
            if left_s <= 0:
                went_on = "still"
                break
            samples, _ = self._watched(lambda: self._microphone.record(_GUIDE_PART_S))
            guide.add(samples, is_clipped(samples))
            if not wishes.empty():
                went_on = wishes.get()
        took_s = self._clock() - since
        if began is not None:
            self._began_at = began + took_s
        if stage == "position":
            self._positioned_s += took_s
        return went_on

    def _no_place_text(self, place: Placement) -> str:
        kind = self._plan.microphone_kind
        if "too loud" in place.findings:
            return too_loud_text(place.findings)
        if not place.can_go_on:
            return hardly_heard_text(kind)
        return (
            "The fans are barely louder than the background noise. "
            f"{closer_text(kind)} Turn off anything else that makes a "
            "steady noise."
        )

    def _record_room(self, fans: Sequence[Fan], notes: list[str]) -> _Room:
        title = "Selected fans stopped"

        def listen() -> _Room:
            self._record_no_more()
            self._tell("room", title, "Recording the background noise.")
            self._set(fans, 0)
            self._wait_until_stopped(fans)
            running = self._running(fans)
            seconds = self._plan.room_s
            self._note(recording=True)
            taken = self._record_unspoiled("room", title, fans, seconds=seconds)
            assert self._samples is not None
            self._note(recording=False, again="", room=taken.recording)
            return _Room(taken, self._samples[0], running | self._running(fans))

        room = self._unless_guarded(fans, listen)
        self._notice_cards(room.running)
        self._ran_along = False
        self._notice_running(room.running)
        self._room_alone = not self._ran_along
        self._room_db = room.taken.recording.loudness.level_db
        self._keep("room", room.taken)
        if names := [f.name for f in fans if f.identifier in room.running]:
            whose = "its" if len(names) == 1 else "their"
            notes.append(
                f"{in_a_row(names)} did not stop, so the background noise "
                f"recording includes {whose} sound"
            )
        if not is_unspoiled(room.taken.recording, self._th):
            notes.append("The background noise was unsteady")
        if (what := disturbance(room.taken.around, None)) is not None:
            notes.append(f"{what} during the background noise recording")
        self._done += 1
        return room

    def _unless_guarded[T](self, fans: Sequence[Fan], work: Callable[[], T]) -> T:
        """Do this again if the guard acts meanwhile, which makes the fans louder."""
        for _ in range(_TAKES - 1):
            try:
                return self._undisturbed(fans, work)
            except _TooWarmError:
                self._flush(fans)
        return self._undisturbed(fans, work)

    def _undisturbed[T](self, fans: Sequence[Fan], work: Callable[[], T]) -> T:
        """Each fan that is not in the test can stand still only once."""
        while True:
            try:
                return work()
            except _OtherStandsError as error:
                self._look_into(error.names, fans)

    def _look_into(
        self, names: Sequence[str], fans: Sequence[Fan], fan: Fan | None = None
    ) -> None:
        one = len(names) == 1
        has, they = ("has", "It is") if one else ("have", "They are")
        linked = "it is" if one else "they are"
        why = (
            f"{they} not selected. All selected fans run at full speed to check "
            f"whether {linked} linked to them."
        )
        self._flush(fans, fan, (f"{in_a_row(names)} {has} stopped", why))

    def _flush(
        self,
        fans: Sequence[Fan],
        fan: Fan | None = None,
        told: tuple[str, str] = _FLUSHING,
    ) -> None:
        """Blow the heat out of the PC. fan: whose turn it is."""
        self._record_no_more()
        self._tell("flush", *told, fan=fan)
        since = self._clock()
        self._set(fans, 100)
        self._settle(fans)
        self._wait_until_cooled(since)

    def _wait_until_cooled(
        self,
        since: float,
        seen: Sequence[tuple[float, Readings]] = (),
        *,
        least_s: float = _FLUSH_LEAST_S,
        goes_on: Callable[[], bool] | None = None,
    ) -> bool:
        """since: when the fans were asked for full speed. seen: what was read before
        now, and when. goes_on: called instead of a pause. False if that said so, and
        then the PC may still be warm."""
        seen = [*seen] or [(self._clock(), self._read())]
        first = seen[0][1]
        while (now := self._clock()) - since < _FLUSH_MOST_S:
            readings = self._read()
            seen.append((now, readings))
            while seen[1][0] <= now - _FALLS_IN_S:
                seen.pop(0)
            before_s, before = seen[0]
            if (
                now - since >= least_s
                and now - before_s >= _FALLS_IN_S
                and not self._falls(before, readings)
                and not readings.standing
            ):
                break
            if goes_on is None:
                self._pause(_LOOK_EVERY_S)
            elif not goes_on():
                return False
        self._flushed_at = self._clock()
        self._speeds = 0
        last = self._read()
        self._flushed_to = last.temperatures
        _logger.info(
            "Cooldown of %.0f s, from %s to %s",
            self._flushed_at - since,
            self._heat_text(first),
            self._heat_text(last),
        )
        return True

    def _listen_on(self, guide: PlaceGuide, around: Surroundings) -> bool:
        """After the recording of the fans. around: what other fans did in it. False
        while they do something else, which can sound like a move or like air."""
        seen: list[Readings] = []
        samples, _ = self._watched(
            lambda: self._microphone.record(_LOOK_EVERY_S), seen.append
        )
        guide.add(samples, is_clipped(samples))
        if not other_fans_changed(self._around(seen, self._fans), around):
            return True
        guide.stillness.forget()
        return False

    def _falls(self, before: Readings, now: Readings) -> bool:
        for temperature in self._temperatures:
            was = before.temperatures.get(temperature.identifier)
            celsius = now.temperatures.get(temperature.identifier)
            if was is not None and celsius is not None and was - celsius > _FALLS_C:
                return True
        return False

    def _heat_text(self, readings: Readings) -> str:
        """For the log: nobody knows yet how fast a PC warms up without its fans."""
        shown = (
            (t.name, readings.temperatures.get(t.identifier))
            for t in self._temperatures
        )
        return ", ".join(f"{name} {c:.1f} °C" for name, c in shown if c is not None)

    def _sweep(self, fan: Fan, others: Sequence[Fan], room: _Room) -> FanResult:
        notes: list[str] = []
        self._backgrounds = self._changes = 0
        self._ran_along = not self._room_alone
        self._why_again = ""
        self._of_fan = {}
        if self._background is None:
            reference = self._use_background(fan, room.taken)
            if fan.identifier in room.running:
                notes.append(_runs_on(fan))
        else:
            if self._needs_flush():
                reference = self._cool_down(fan, others, notes)
            else:
                reference = self._renew_background(fan, others, notes)
            self._done += 1
        self._last_left_out = None
        if followers := self._followers[fan.identifier]:
            notes.append(_ran_along(fan, followers))
        steps: list[Step] = []
        left_out: list[_LeftOut] = []
        silent = [p for p in self._plan.percents if p < fan.stands_still_below]
        if silent:
            notes.append(
                f"According to FanControl's calibration, {fan.name} stops "
                f"below {fan.stands_still_below:g}%, so slower speeds are "
                "silent and were not recorded"
            )
        self._sweeping = _Sweeping(fan, steps, silent, room.taken.recording, reference)
        for percent in silent:
            self._done += 1
            message = f"{fan.name} is stopped at {percent:g}%"
            heard = Heard(percent, 0.0, at_background=True)
            self._tell("step", message, fan=fan, percent=percent, heard=heard)
        for percent in self._plan.percents:
            if percent in silent:
                continue
            message = f"Measuring {fan.name} at {percent:g}%"
            step = self._measure(fan, others, percent, "step", message, notes)
            self._done += 1
            if isinstance(step, Step):
                steps.append(step)
                self._tell_loudness(fan, step, message, reference, room.taken.recording)
            else:
                left_out.append(step)
        notes += _left_out_notes(fan, left_out)

        def analyse() -> FanResult:
            return analyse_fan(
                fan.name,
                fan.identifier,
                steps,
                room.taken.recording,
                reference,
                self._th,
            )

        result = self._watched(analyse)
        doubtful = _to_repeat(result, self._th)
        for done, i in enumerate(doubtful):
            self._repeats_left = len(doubtful) - done
            percent = steps[i].percent
            message = f"Rechecking {fan.name} at {percent:g}%"
            again = self._measure(fan, others, percent, "repeat", message, notes)
            if isinstance(again, Step):
                steps[i] = replace(steps[i], repeat=again.recording)
        self._repeats_left = 0
        if doubtful:
            result = self._watched(analyse)
        self._sweeping = None
        for name, taken in self._of_fan.items():
            self._keep(name, taken)
        notes += self._new_let_be()
        if self._others_percent:
            notes.append(
                "The PC heated up too quickly with its fans stopped, so the "
                f"other selected fans ran at {self._others_percent:g}% for "
                "the rest of the test"
            )
        return replace(
            result,
            notes=list(dict.fromkeys([*notes, *result.notes])),
            silent=silent,
            alone=not (self._ran_along or self._others_percent),
        )

    # Two fans at a time

    def _hear_pairs(self, fans: Sequence[Fan]) -> None:
        """Every fan is finished by now, and nothing that goes wrong here may cost that:
        a stop, heat or a microphone that fails only ends this part."""
        result = self._result()
        if result is None or not pair_count(self._plan):
            return
        last = self._done + pair_count(self._plan)
        since = self._clock()
        try:
            chosen = [f.identifier for f in fans]
            meetings = self._watched(lambda: Pulses(result.profile).meetings(chosen))
            most = pair_count(self._plan)
            names = {f.identifier: f.name for f in fans}
            for number, meeting in enumerate(meetings):
                _logger.info(
                    "%s and %s may pulse at %g%% and %g%%%s",
                    *(names[fan] for fan in meeting.fans),
                    *meeting.percents,
                    "" if number < most else ", but there is no time to listen",
                )
            meetings = meetings[:most]
            self._total = self._done + len(meetings)
            self._forget_wishes()
            self._can_skip = True
            for number, meeting in enumerate(meetings, 1):
                most_s = _pairs_most_s(self._plan)
                # Without RPM readings a pair takes longer than _PAIR_S. Cooling the PC
                # in between does not count, unless it takes too long as well.
                late = self._clock() - since > 2 * most_s
                if late or self._listened_s > most_s - _PAIR_S / 2:
                    left = len(meetings) - number + 1
                    _logger.info("No time for the last %d of them", left)
                    break
                which = f"Pair {number} of {len(meetings)}."
                heard = self._hear_pair(meeting, fans, which)
                if heard is not None:
                    self._pairs.append(heard)
                else:
                    self._undecided.append(meeting.fans)
                self._done += 1
        except _SkippedError:
            _logger.info("The rest of the pairs was skipped")
        except (FanControlError, MicrophoneError, SoundTestError) as error:
            # If FanControl itself is gone, giving the fans back will tell.
            _logger.info("The rest of the pairs is left out: %s", error)
        except Exception:  # the fans' own results must not be lost
            _logger.exception("the rest of the pairs is left out")
        self._can_skip = False
        self._done = self._total = max(last, self._done)

    def _forget_wishes(self) -> None:
        wishes = self._plan.wishes
        while wishes is not None and not wishes.empty():
            wishes.get()

    def _check_skipped(self) -> None:
        wishes = self._plan.wishes
        while wishes is not None and not wishes.empty():
            if wishes.get() == "skip":
                raise _SkippedError

    def _hear_pair(
        self, meeting: Meeting, fans: Sequence[Fan], which: str
    ) -> ListenedPair | None:
        """None if nobody can tell."""
        one, other = (next(f for f in fans if f.identifier == i) for i in meeting.fans)
        message = f"Listening to {one.name} and {other.name} together"
        others = [f for f in fans if f not in (one, other)]

        def listen() -> ListenedPair | None:
            if self._speeds and (self._near_guard() or self._is_late(_FAR_MOST_S)):
                self._flush(fans)
            self._tell(
                "pair",
                message,
                f"{which} Two fans at almost the same speed can pulse.",
                turning=f"{one.name} and {other.name}",
            )
            began = self._clock()
            self._rest(others)
            try:
                return self._hear_two(one, other, meeting)
            except _UndecidedError as why:
                _logger.info("%s: %s", message, why)
                return None
            finally:
                took_s = self._clock() - began
                self._listened_s += took_s
                _logger.info("%s took %.0f s", message, took_s)

        return self._unless_guarded(fans, listen)

    def _hear_two(self, one: Fan, other: Fan, meeting: Meeting) -> ListenedPair:
        percents = [*meeting.percents]
        pair = one, other
        mover = self._bring_together(pair, percents)
        freqs = self._tones_now(meeting, pair)
        apart = freqs[mover] - freqs[1 - mover]
        if None not in meeting.rpms and not _is_within(apart, _EASY_RATES_HZ):
            wanted = freqs[1 - mover] + math.copysign(AIM_HZ, apart)
            moved = percents[mover] * (wanted / freqs[mover] - 1)
            moved = min(max(moved, -_MOST_MOVED), _MOST_MOVED)
            percents[mover] = self._within(percents[mover] + moved)
            self._set([pair[mover]], percents[mover])
            self._settle([pair[mover]], near=True)
        silent = 0
        for _ in range(_TAKES):
            before = self._read()
            freqs = self._tones_now(meeting, pair)
            taken = self._record(pair, _PAIR_RECORD_S)
            self._speeds += 1
            after = self._read()
            later = self._tones_now(meeting, pair)
            moved_on = any(_drifts(_rpm(f, before), _rpm(f, after)) for f in pair)
            if moved_on or disturbance(taken.around, None) is not None:
                self._settle(pair, near=True)
                continue
            freqs = (freqs[0] + later[0]) / 2, (freqs[1] + later[1]) / 2
            found = self._swelling(pair, percents, freqs, meeting)
            if _is_clear(found) and found.audible:
                most_db = self._th.max_spread_db + found.depth_db
                plain = found.regular >= _PLAIN * _REGULAR
                if plain or taken.recording.loudness.spread_db <= most_db:
                    self._check_that_it_ends(
                        pair, percents, freqs, meeting, found, mover
                    )
                    return _listened(pair, percents, freqs[meeting.louder], found)
                continue
            if not is_unspoiled(taken.recording, self._th):
                continue
            middle, apart = sum(freqs) / 2, abs(freqs[0] - freqs[1])
            # The two could swell too slowly to see, for all that the readings tell.
            slow = apart - _rate_off_hz(middle) < _SLOWEST_SEEN_HZ
            if None in meeting.rpms or slow or not _is_within(apart, _GOOD_RATES_HZ):
                # One of them may run at another speed than in the sweep.
                raise _UndecidedError("no swell, but the speeds may be wrong for one")
            other_rate = self._swell_at(middle, 0.0, FASTEST_HZ)
            if other_rate is not None and _is_clear(other_rate):
                # They may still be on the way to their speeds.
                self._settle(pair)
                continue
            silent += 1
            if silent == _SILENT_TAKES:
                return _listened(pair, percents, freqs[meeting.louder], None)
        raise _UndecidedError("something else was heard as well")

    def _bring_together(self, pair: tuple[Fan, Fan], percents: Sequence[float]) -> int:
        """While the other fans stop. The one to move if their tones are not as far
        apart as they should be: the first only if the second had this speed before."""
        since, moving, near = self._clock(), list[Fan](), True
        for fan, percent in zip(pair, percents, strict=True):
            asked = self._asked.get(fan.identifier, 0.0)
            if asked == percent:
                continue
            near &= asked > 0 and abs(asked - percent) <= _NEAR
            if percent < _STARTS_BY_ITSELF and self._may_stand(fan):
                self._push(fan)
            self._set([fan], percent)
            moving.append(fan)
        self._settle(moving, near=near)
        others = [f for f in self._fans if f not in pair and self._asked_to_stop(f)]
        self._wait_until_stopped(others, since)
        return 0 if moving == [pair[0]] else 1

    def _within(self, percent: float) -> float:
        """Not slower than in the sweeps, as a fan may stand still there."""
        return min(max(round(percent, 1), min(self._plan.percents)), 100.0)

    def _tones_now(
        self, meeting: Meeting, pair: tuple[Fan, Fan]
    ) -> tuple[float, float]:
        """By the speeds that the fans really run at."""
        readings = self._read()
        if any(self._is_off(fan, readings) for fan in pair):
            if (warm := self._warm(readings)) is not None:
                raise self._guard_acted(warm)
            raise _UndecidedError("not at the speeds that were asked for")
        freqs: list[float] = []
        for fan, freq, known in zip(pair, meeting.freqs_hz, meeting.rpms, strict=True):
            rpm = _rpm(fan, readings)
            if known and not rpm:
                raise _UndecidedError(f"{fan.name} does not turn")
            freqs.append(freq * rpm / known if known and rpm else freq)
        return freqs[0], freqs[1]

    def _swelling(
        self,
        pair: tuple[Fan, Fan],
        percents: Sequence[float],
        freqs: tuple[float, float],
        meeting: Meeting,
    ) -> Swelling:
        """freqs: of the two tones by now. With an RPM reading of both fans it is known
        how often they swell."""
        middle, apart = sum(freqs) / 2, abs(freqs[0] - freqs[1])
        known = None not in meeting.rpms
        if known and apart > FASTEST_HZ:
            raise _UndecidedError(f"their tones are {apart:.0f} Hz apart")
        off = _rate_off_hz(middle)
        slowest, fastest = (apart - off, apart + off) if known else (0.0, FASTEST_HZ)
        found = self._swell_at(middle, slowest, fastest)
        if found is None:
            raise _UndecidedError("the two swell too slowly to tell")
        _logger.info(
            "%s and %s at %g%% and %g%%: %.1f Hz and %.1f Hz, %.1f swells a second, "
            "%.1f dB deep, %.1f times the noise",
            *(fan.name for fan in pair),
            *percents,
            *freqs,
            found.rate_hz,
            found.depth_db,
            found.regular,
        )
        return found

    def _swell_at(
        self, freq_hz: float, slowest_hz: float, fastest_hz: float
    ) -> Swelling | None:
        """In the latest recording."""
        assert self._samples is not None
        return find_swelling(*self._samples, freq_hz, slowest_hz, fastest_hz)

    def _check_that_it_ends(
        self,
        pair: tuple[Fan, Fan],
        percents: Sequence[float],
        freqs: tuple[float, float],
        meeting: Meeting,
        heard: Swelling,
        mover: int,
    ) -> None:
        """When either of the two runs at another speed. Otherwise the swell is another
        sound in the room, such as music, or one fan with a machine or a third fan.

        mover: the one of the two to change first."""
        middle = sum(freqs) / 2
        off = _rate_off_hz(middle)
        rates = heard.rate_hz - off, heard.rate_hz + off
        # As long as it takes for this swell to show plainly. Shorter for a strong one.
        strong_s = _PAIR_RECORD_S * _PLAIN * _REGULAR / heard.regular
        slow_s = _CONTROL_SWELLS / max(rates[0], 0.1)
        seconds = min(max(strong_s, slow_s, _CONTROL_LEAST_S), _PAIR_RECORD_S)
        stays = [1 - mover, mover]
        known = [
            n for n in stays if self._was_silent(pair[n], freqs[n], rates, seconds)
        ]
        # One at least is recorded right after the swell, as the room can change.
        for number in [n for n in stays if n not in known] or stays[:1]:
            moved = pair[1 - number]
            percent, apart = self._further_apart(percents, freqs, 1 - number)
            back = self._asked[pair[number].identifier] != percents[number]
            self._set([pair[number]], percents[number])
            self._set([moved], percent)
            if back or None in meeting.rpms:
                self._settle(pair if back else [moved], near=True)
            else:
                self._wait_until_apart(pair, meeting, apart)
            now = freqs
            if None not in meeting.rpms:
                now = self._tones_now(meeting, pair)
                apart = abs(now[0] - now[1])
            if abs(apart - heard.rate_hz) <= 2 * off:
                raise _UndecidedError("one of them cannot run at another speed")
            self._check_silence(pair, middle, rates, seconds)
            assert self._samples is not None
            self._alone[pair[number].identifier] = _Alone(
                now[number], *self._samples, seconds, self._clock()
            )

    def _was_silent(
        self, fan: Fan, freq_hz: float, rates: tuple[float, float], seconds: float
    ) -> bool:
        """Whether a recording for another pair tells that this fan at this speed does
        not swell like that without the other one."""
        alone = self._alone.get(fan.identifier)
        if alone is None or alone.seconds < seconds:
            return False
        shifted = abs(alone.freq_hz - freq_hz)
        if shifted > _RATE_OFF_HZ or self._clock() - alone.at > _ALONE_FOR_S:
            return False
        slowest, fastest = rates[0] - shifted, rates[1] + shifted
        found = find_swelling(alone.samples, alone.rate, freq_hz, slowest, fastest)
        return found is not None and not _is_clear(found)

    def _further_apart(
        self, percents: Sequence[float], freqs: tuple[float, float], number: int
    ) -> tuple[float, float]:
        """The percent for this one of the two, and how many Hz apart they are then."""
        ways: list[tuple[float, float]] = []
        for sign in (1, -1):
            wanted = freqs[1 - number] + sign * _APART_HZ
            percent = self._within(percents[number] * wanted / freqs[number])
            there = freqs[number] * percent / percents[number]
            ways.append((percent, abs(there - freqs[1 - number])))
        return max(ways, key=lambda way: round(way[1]))

    def _wait_until_apart(
        self, pair: tuple[Fan, Fan], meeting: Meeting, apart_hz: float
    ) -> None:
        """Sooner than until it is steady, as its exact speed does not matter."""
        start, before = self._clock(), [math.inf, math.inf]
        while self._clock() - start < _SETTLE_MOST_S:
            self._pause(_LOOK_EVERY_S)
            readings = self._read()
            rpms = [_rpm(fan, readings) or 0.0 for fan in pair]
            one, other = (
                freq * rpm / (known or 1)
                for freq, rpm, known in zip(
                    meeting.freqs_hz, rpms, meeting.rpms, strict=True
                )
            )
            slow = all(
                abs(a - b) < _STEADY_RPM for a, b in zip(rpms, before, strict=True)
            )
            if slow and abs(one - other) >= _MOST_OF_IT * apart_hz:
                return
            before = rpms

    def _check_silence(
        self,
        pair: tuple[Fan, Fan],
        freq_hz: float,
        rates: tuple[float, float],
        seconds: float,
    ) -> None:
        for _ in range(_TAKES - 1):
            taken = self._record(pair, seconds)
            self._speeds += 1
            found = self._swell_at(freq_hz, *rates)
            if found is None:
                raise _UndecidedError("the two swell too slowly to tell")
            if _is_clear(found):
                raise _UndecidedError("the swell goes on without one of them")
            if disturbance(taken.around, None) is None and is_unspoiled(
                taken.recording, self._th
            ):
                return
        raise _UndecidedError("something else was heard as well")

    def _measure(
        self,
        fan: Fan,
        others: Sequence[Fan],
        percent: float,
        stage: Stage,
        message: str,
        notes: list[str],
    ) -> Step | _LeftOut:
        """One speed, after a flush where that is due."""
        if self._rest(others):
            self._background_in_time(fan, others, notes)
        while True:
            near = self._near_guard()
            # At least one speed after each flush, or a warm PC would never get on.
            wait_s = _START_MOST_S + _FAR_MOST_S
            if self._is_near(fan, percent) and not self._may_stand(fan):
                wait_s = _SETTLE_MOST_S
            if (self._speeds and near) or self._is_late(wait_s):
                self._flush_midway(fan, others, notes, warm=near)
            try:
                step = self._step(fan, percent, stage, message)
            except _TimeUpError:
                self._flush_midway(fan, others, notes, warm=False)
                continue
            except _OtherStandsError as error:
                self._look_into(error.names, [fan, *others], fan)
                self._renew_background(fan, others, notes)
                continue
            except _TooWarmError:
                self._in_vain += 1
                if self._in_vain == _TAKES:
                    raise
                self._flush_midway(fan, others, notes, warm=True)
                continue
            if step is not None:
                self._speeds += 1
                self._in_vain = 0
                self._log_speed(fan, step)
                return step
            self._changes += 1
            self._background_in_time(fan, others, notes)

    def _background_in_time(
        self, fan: Fan, others: Sequence[Fan], notes: list[str]
    ) -> None:
        if self._is_late(_STOP_MOST_S):
            self._flush_midway(fan, others, notes, warm=False)
        else:
            self._renew_background(fan, others, notes)

    def _is_late(self, first_s: float) -> bool:
        """Whether there is no time left before the next flush for a recording, and for
        the wait before it."""
        needed_s = first_s + self._plan.record_s + _BETWEEN_S
        return self._clock() - self._flushed_at + needed_s > _FLUSH_AGAIN_S

    def _needs_flush(self) -> bool:
        """Before the next fan. Not where it would cool nothing, unless the fans have
        stood still for so long that one is due after a few speeds."""
        speeds_s = _FEW_SPEEDS * (_TYPICAL_SETTLE_S + self._plan.record_s)
        late = self._is_late(_FAR_S + self._plan.record_s + speeds_s)
        return late or self._others_percent > 0 or self._near_guard(_COOL_C)

    def _near_guard(self, by_c: float = _NEAR_GUARD_C) -> bool:
        """And warmer than after the latest flush: one that a flush does not cool, such
        as an idle drive near its limit, needs no other."""
        shown = self._read().temperatures
        for t in self._temperatures:
            celsius = shown.get(t.identifier)
            if celsius is None or celsius < starts_below_c(t) - by_c:
                continue
            coolest = self._flushed_to.get(t.identifier)
            if coolest is None or celsius - coolest > _FALLS_C:
                return True
        return False

    def _flush_midway(
        self, fan: Fan, others: Sequence[Fan], notes: list[str], *, warm: bool
    ) -> None:
        if warm and others and self._speeds < _FEW_SPEEDS:
            self._short_flushes += 1
            if self._short_flushes == _TOO_SHORT:
                if self._others_percent:
                    raise _TooWarmError(_TOO_FAST)
                self._others_percent = self._plan.hold_percent
                self._short_flushes = 0
        elif warm and self._others_percent:
            self._short_flushes = 0
        self._cool_down(fan, others, notes)

    def _cool_down(
        self, fan: Fan, others: Sequence[Fan], notes: list[str]
    ) -> Recording:
        self._why_again = ""
        self._flush([fan, *others], fan)
        return self._renew_background(fan, others, notes)

    def _rest(self, others: Sequence[Fan]) -> bool:
        """Bring them to their speed for while one is swept. Whether one had to move."""
        moved = False
        for other in others:
            restless = other.identifier in self._restless_cards
            percent = self._plan.hold_percent if restless else self._others_percent
            if self._asked[other.identifier] != percent:
                self._set([other], percent)
                moved = True
        return moved

    def _notice_cards(self, running: set[str]) -> None:
        self._restless_cards |= {fan for fan in running if is_graphics(fan)}

    def _notice_running(self, running: set[str]) -> None:
        self._ran_along |= bool(running)
        if running:
            self._note_heat(HeatLog.some_turn)

    def _log_speed(self, fan: Fan, step: Step | _LeftOut) -> None:
        if isinstance(step, _LeftOut):
            what = f"left out, it ran at {step.got:.0f}%"
        else:
            what = "no RPM" if step.rpm is None else f"{step.rpm:.0f} RPM"
        heat = self._heat_text(self._read())
        _logger.info("%s at %g%%: %s; %s", fan.name, step.percent, what, heat)

    def _keep(self, name: str, taken: _Taken) -> None:
        """For the result."""
        self._spectra[name] = taken.recording.spectrum
        self._surroundings[name] = taken.around

    def _tell_loudness(
        self,
        fan: Fan,
        step: Step,
        message: str,
        reference: Recording,
        room: Recording,
    ) -> None:
        background = step.background or reference
        own_db, hidden = above_background(
            step.recording.loudness.level_db, background.loudness.level_db, self._th
        )
        above_room = own_db - room.loudness.level_db
        heard = Heard(step.percent, above_room, hidden)
        self._tell("step", message, fan=fan, percent=step.percent, heard=heard)

    def _renew_background(
        self, fan: Fan, others: Sequence[Fan], notes: list[str]
    ) -> Recording:
        """The first of a fan is what its speeds are compared with; a later one is for
        the speeds after a flush, or after another fan in the PC has changed."""
        taken = self._unless_guarded(
            [fan, *others], lambda: self._record_background(fan, others, notes)
        )
        return self._use_background(fan, taken)

    def _use_background(self, fan: Fan, taken: _Taken) -> Recording:
        self._background = taken
        self._backgrounds += 1
        number = "" if self._backgrounds == 1 else f" {self._backgrounds}"
        self._of_fan[f"{fan.name}/reference{number}"] = taken
        return taken.recording

    def _record_background(
        self, fan: Fan, others: Sequence[Fan], notes: list[str]
    ) -> _Taken:
        message = f"Recording background noise for {fan.name}"
        detail = (
            "This fan is stopped so its sound can be separated from everything else."
        )
        self._tell("background", message, self._why_again or detail, fan=fan)
        self._set([fan], 0)
        self._rest(others)
        self._wait_until_stopped([f for f in (fan, *others) if self._asked_to_stop(f)])
        self._settle([f for f in others if not self._asked_to_stop(f)])
        running = self._running([fan, *others])
        background = self._record_unspoiled("background", message, [fan], fan=fan)
        running |= self._running([fan, *others])
        self._notice_cards(running - {fan.identifier})
        self._notice_running(running)
        if fan.identifier in running:
            notes.append(_runs_on(fan))
        if not is_unspoiled(background.recording, self._th):
            notes.append("The background noise was unsteady")
        if (what := disturbance(background.around, None)) is not None:
            notes.append(f"{what} during the background noise recording")
        return background

    def _asked_to_stop(self, fan: Fan) -> bool:
        return self._asked[fan.identifier] == 0

    def _step(
        self, fan: Fan, percent: float, stage: Stage, message: str
    ) -> Step | _LeftOut | None:
        """None when the background no longer fits, and is to be recorded again.

        Raises _TooWarmError when a guard moves a fan.
        """
        self._tell(stage, message, fan=fan, percent=percent)
        if percent < _STARTS_BY_ITSELF and self._may_stand(fan):
            # Fans turn on at speeds at which they do not start. The user's own curve
            # reaches those from above, so they are heard like that too.
            self._push(fan)
        near = self._is_near(fan, percent)
        self._set([fan], percent)
        # A repeat only tells whether a tone is heard again.
        background = self._background if stage == "step" else None
        level = None if background is None else background.around
        takes = 0
        while True:
            takes += 1
            self._settle([fan], near=near)
            before = self._read()
            if self._is_off(fan, before):
                return self._leave_out(fan, percent, before)
            taken = self._record_unspoiled(
                stage, message, [fan], fan=fan, percent=percent, before=level
            )
            after = self._read()
            if self._is_off(fan, after):
                return self._leave_out(fan, percent, after)
            if takes == _TAKES or not _drifts(_rpm(fan, before), _rpm(fan, after)):
                break
            if self._is_late(_FAR_MOST_S):
                raise _TimeUpError
            near = False
        self._last_left_out = None
        what = disturbance(taken.around, level)
        if stage == "step":
            stays = disturbance(taken.around, None) is None
            if what and stays and self._changes < _MOST_CHANGES:
                self._why_again = f"{what}."
                return None
            self._of_fan[f"{fan.name}/{percent:g}"] = taken
        rpms = [r for r in (_rpm(fan, before), _rpm(fan, after)) if r is not None]
        return Step(
            percent,
            sum(rpms) / len(rpms) if rpms else None,
            taken.recording,
            background=None if background is None else background.recording,
            disturbance=what,
        )

    def _new_let_be(self) -> list[str]:
        """What to say of fans that are not in the test, each once."""
        now = self._read()
        told = {
            name: f"{name} stopped for a while, even when the selected fans ran "
            "at full speed. You did not select it, so the test continued "
            "without monitoring it"
            for name in now.stopped_by_themselves
        }
        told |= {
            name: f"{name} was not selected, but its speed changed together "
            "with a selected fan. FanControl may be showing the same fan "
            "twice, or the two fans are linked"
            for name in now.went_along
        }
        new = [name for name in told if name not in self._let_be]
        self._let_be += new
        return [told[name] for name in new]

    def _may_stand(self, fan: Fan) -> bool:
        """Without a speed signal, a fan can have stopped at any slow speed."""
        return self._asked_to_stop(fan) or not _rpm(fan, self._read())

    def _leave_out(self, fan: Fan, percent: float, readings: Readings) -> _LeftOut:
        """Raises for the second speed in a row, unless the fan just runs no slower."""
        if (warm := self._warm(readings)) is not None:
            raise self._guard_acted(warm)
        last = self._last_left_out
        got = readings.percent.get(fan.identifier) or 0.0
        left_out = self._last_left_out = _LeftOut(percent, got)
        if last is None:
            return left_out
        if got > percent and abs(got - last.got) <= _SAME_SPEED:
            return left_out
        raise SoundTestError(
            f"FanControl ran {fan.name} at the wrong speed twice in a "
            f"row, most recently at {got:.0f}% instead of {percent:g}%. "
            "Check in FanControl what else controls this fan, then try "
            "again."
        )

    def _record_unspoiled(
        self,
        stage: Stage,
        message: str,
        moved: Sequence[Fan],
        *,
        fan: Fan | None = None,
        percent: float | None = None,
        before: Surroundings | None = None,
        seconds: float | None = None,
    ) -> _Taken:
        """Ends early when something else has changed and stays that way.

        Raises _TimeUpError when a speed would have to be recorded again too late.
        """
        seconds = seconds or self._plan.record_s
        taken = self._record(moved, seconds)
        for _ in range(_TAKES - 1):
            why = self._why_spoiled(taken, before)
            if why is None:
                break
            if fan is not None and self._is_late(0):
                if percent is None:
                    break
                raise _TimeUpError
            what = "This" if percent is None else "This speed"
            detail = f"{why}. {what} is being recorded again."
            self._note(again=detail)
            self._tell(stage, f"{message} (repeat)", detail, fan=fan, percent=percent)
            last, taken = taken, self._record(moved, seconds)
            changed = disturbance(taken.around, before) is not None
            if changed and same_level(taken.around, last.around):
                break
        return taken

    def _why_spoiled(self, taken: _Taken, before: Surroundings | None) -> str | None:
        if (what := disturbance(taken.around, before)) is not None:
            return what
        if not is_unspoiled(taken.recording, self._th):
            return "There was a noise"
        return None

    def _record(self, moved: Sequence[Fan], seconds: float) -> _Taken:
        samples, rate, around = self._listen(seconds, moved)
        self._samples = samples, rate
        fans = {n: rpm for n, rpm in around.fans.items() if n not in self._linked}
        around = replace(around, fans=fans)
        recording = self._watched(lambda: record(samples, rate, self._correction))
        return _Taken(recording, around)

    def _listen(
        self, seconds: float, moved: Sequence[Fan]
    ) -> tuple[Floats, int, Surroundings]:
        """moved: the fans that the test itself has just set.

        Raises _TooWarmError when a guard speeds up one of the fans meanwhile.
        """
        seen: list[Readings] = []

        def look(readings: Readings) -> None:
            self._check_guard(readings)
            if self._meter is not None and self._metered:
                power = {**readings.power_w, "gpu": self._meter.watts()}
                readings = replace(readings, power_w=power)
            seen.append(readings)

        samples, rate = self._watched(lambda: self._microphone.record(seconds), look)
        look(self._read())
        return samples, rate, self._around(seen, moved)

    def _around(self, seen: Sequence[Readings], moved: Sequence[Fan]) -> Surroundings:
        others = self._names.keys() - {f.identifier for f in moved}
        return summarise(seen, {i: self._names[i] for i in others})

    def _watched[T](
        self,
        work: Callable[[], T],
        check: Callable[[Readings], None] = lambda readings: None,
    ) -> T:
        """Do this on another thread, which is left behind when the test has to end."""
        self._look(check)
        thread = ThreadPoolExecutor(1)
        result = thread.submit(work)
        thread.shutdown(wait=False)
        looked = time.monotonic()
        while not wait([result], _NOTICE_IN_S).done:
            self._check_cancelled()
            if time.monotonic() - looked >= _LOOK_EVERY_S:
                self._look(check)
                looked = time.monotonic()
        return result.result()

    def _look(self, check: Callable[[Readings], None] = lambda readings: None) -> None:
        """Reading fails when FanControl hangs, and with it the guard on the heat."""
        self._check_cancelled()
        if self._can_skip:
            self._check_skipped()
        if self._slept():
            raise SoundTestError(_SLEPT)
        self._looked_at = self._clock()
        if self._took() > _TOO_SLOW:
            raise SoundTestError(_TOO_LONG)
        if self._asked:
            check(self._read())

    def _slept(self) -> bool:
        """The clock goes on while Windows sleeps."""
        last = self._looked_at
        return last is not None and self._clock() - last > _SLEPT_S

    def _took(self) -> float:
        """Until now, in times of the estimate."""
        if self._began_at is None:
            return 0.0
        return (self._clock() - self._began_at) / self._planned_s

    def _read(self) -> Readings:
        readings = self._latest = self._link.read()
        now = self._clock()
        self._recent.append((now, readings))
        while len(self._recent) > 1 and self._recent[1][0] <= now - _FALLS_IN_S:
            self._recent.popleft()
        self._note_heat(lambda log: log.add(readings))
        return readings

    def _note_heat(self, note: Callable[[HeatLog], bool]) -> None:
        """Only a chart comes of it, so nothing that fails here may end the test."""
        if self._heat_log is None:
            return
        try:
            if note(self._heat_log):
                self._heat = self._heat_log.history()
                if self._plan.on_heat is not None:
                    self._plan.on_heat(self._heat)
        except Exception:
            _logger.exception("Temperatures are no longer recorded for the chart")
            self._heat_log = self._heat = None

    def _guard_acted(self, warm: Temperature) -> _TooWarmError:
        self._note_heat(HeatLog.guard_acted)
        return _TooWarmError(ended_by_heat(warm))

    def _check_others(self, readings: Readings) -> None:
        """Only while the tested fans are slow: full speed is what finds out."""
        if readings.standing and min(self._asked.values()) < 100:
            raise _OtherStandsError(readings.standing)

    def _check_guard(self, readings: Readings) -> None:
        self._check_others(readings)
        warm = self._warm(readings)
        if warm is not None and any(
            (readings.percent.get(fan) or 0.0) - asked > _OFF_BY
            for fan, asked in self._asked.items()
        ):
            raise self._guard_acted(warm)

    def _warm(self, readings: Readings) -> Temperature | None:
        """One that is warm enough for the guard to act."""
        for temperature in self._temperatures:
            if too_warm(temperature, readings.temperatures.get(temperature.identifier)):
                return temperature
        return None

    def _set(self, fans: Sequence[Fan], percent: float) -> None:
        for fan in fans:
            self._asked[fan.identifier] = percent
            self._link.set_percent(fan.identifier, percent)

    def _push(self, fan: Fan) -> None:
        """At full speed until it turns."""
        start = self._clock()
        self._set([fan], 100)
        self._pause(_PUSH_S)
        while _rpm(fan, self._read()) == 0 and self._clock() - start < _START_MOST_S:
            self._pause(_LOOK_EVERY_S)

    def _is_near(self, fan: Fan, percent: float) -> bool:
        return abs(percent - self._asked[fan.identifier]) <= _NEAR

    def _settle(self, fans: Sequence[Fan], *, near: bool = False) -> None:
        """Wait until the fans have taken up their new speed and keep it. near: it is a
        small change."""
        start = self._clock()
        watched = [(fan, _Watched()) for fan in fans]
        most_s = _SETTLE_MOST_S if near else _FAR_MOST_S
        while fans and (elapsed := self._clock() - start) < most_s:
            readings = self._read()
            steady = [
                self._is_steady(fan, readings, seen, elapsed, near=near)
                for fan, seen in watched
            ]
            if elapsed >= _SETTLE_LEAST_S and all(steady):
                return
            self._pause(_LOOK_EVERY_S)

    def _is_steady(
        self, fan: Fan, readings: Readings, seen: _Watched, now: float, *, near: bool
    ) -> bool:
        if self._is_off(fan, readings):
            # Until the command has arrived, the old speed looks steady.
            seen.speeds.clear()
            return seen.is_held(readings.percent.get(fan.identifier) or 0.0, now)
        seen.held = None
        rpm = _rpm(fan, readings)
        if rpm is None:
            return now >= (_NO_SIGNAL_WAIT_S if near else _FAR_S)
        seen.turned |= rpm > 0
        if not seen.turned and self._asked[fan.identifier] > 0 and now < _START_MOST_S:
            return False  # it may only be about to start
        return seen.keeps(rpm, now, _STEADY_FOR_S if near else _FAR_STEADY_FOR_S)

    def _wait_until_stopped(
        self, fans: Sequence[Fan], since: float | None = None
    ) -> None:
        """since: when they were set to stop, if not just now."""
        start = self._clock() if since is None else since
        seen: list[tuple[float, float]] = []
        while (elapsed := self._clock() - start) < _STOP_MOST_S:
            readings = self._read()
            speeds = [_rpm(f, readings) for f in fans]
            if elapsed >= _FAR_S or None not in speeds:
                if not self._running(fans, readings):
                    return
                seen.append((elapsed, sum(rpm or 0 for rpm in speeds)))
                before = [rpm for at, rpm in seen if at <= elapsed - _SLOWS_IN_S]
                slower = before[-1] - seen[-1][1] if before else math.inf
                if elapsed >= _STOP_LEAST_S and slower < _STEADY_RPM:
                    return
            self._pause(_LOOK_EVERY_S)

    def _running(
        self, fans: Sequence[Fan], readings: Readings | None = None
    ) -> set[str]:
        """Those known to turn. Without a speed signal, only a fan that shows a higher
        percent than it was asked for is: a graphics card's, held at its minimum."""
        now = readings or self._read()
        running = {f.identifier for f in fans if _rpm(f, now)}
        for fan in fans:
            percent = now.percent.get(fan.identifier) or 0.0
            if (
                _rpm(fan, now) is None
                and percent > self._asked[fan.identifier] + _OFF_BY
            ):
                running.add(fan.identifier)
        return running

    def _is_off(self, fan: Fan, readings: Readings) -> bool:
        """Whether the fan got another percent than it was asked for."""
        percent = readings.percent.get(fan.identifier)
        asked = self._asked[fan.identifier]
        return percent is not None and abs(percent - asked) > _OFF_BY

    def _pause(self, seconds: float) -> None:
        end = self._clock() + seconds
        while (left := end - self._clock()) > 0:
            self._look(self._check_others)
            self._sleep(min(left, _LOOK_EVERY_S))
        self._check_cancelled()

    def _sleep_until_cancelled(self, seconds: float) -> None:
        self._cancelled.wait(seconds)

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise SoundTestError(STOPPED)

    def _tell(
        self,
        stage: Stage,
        message: str,
        detail: str = "",
        *,
        fan: Fan | None = None,
        percent: float | None = None,
        heard: Heard | None = None,
        place: Place | None = None,
        finished: FanResult | None = None,
        result: SoundTestResult | None = None,
        lost: bool = False,
        turning: str = "",
    ) -> None:
        """turning: the name of who is heard, if it is more than one fan."""
        self._tell_phase(stage, turning or ("" if fan is None else fan.name))
        if self._checks_place and stage in _CHECKING:
            still = f"{KEEPS_CHANGING} {_STAY}" if self._kept_changing else _STAY
            detail = f"{still} {detail}".strip()
        # Each speed has a line of its own once it is recorded, and so has each advice.
        if stage not in _TOLD_OFTEN and (stage != "step" or detail):
            _logger.info("%s", f"{message}. {detail}".strip())
        self._told = Progress(
            stage,
            message,
            self._done,
            self._total,
            detail,
            None if fan is None else fan.identifier,
            percent,
            heard,
            place,
            finished,
            result,
            slow=self._took() > _SLOW,
            lost=lost,
            to_repeat=self._repeats_left,
            so_far=self._so_far,
        )
        self._on_progress(self._told)

    def _note(
        self,
        *,
        recording: bool | None = None,
        again: str | None = None,
        room: Recording | None = None,
    ) -> None:
        """What is new in the check of the position, while that runs."""
        now = self._so_far
        if now is None or now.place is not None:
            return
        self._show(
            replace(
                now,
                recording=now.recording if recording is None else recording,
                again=now.again if again is None else again,
                room=now.room if room is None else room,
            )
        )

    def _record_no_more(self) -> None:
        """For the next message, where something ended a recording of the check."""
        if self._so_far is not None and self._so_far.place is None:
            self._so_far = replace(self._so_far, recording=False, again="")

    def _show(self, so_far: SoFar) -> None:
        """Without a new message, which would be in the log twice."""
        self._so_far = so_far
        if self._told is not None:
            self._told = replace(self._told, so_far=so_far)
            self._on_progress(self._told)

    def _tell_phase(self, stage: Stage, turning: str) -> None:
        kind = _PHASES.get(stage)
        if kind is None:
            self._note_heat(HeatLog.end_phase)
            return
        if kind == "off" and (self._others_percent or self._restless_cards):
            kind = "slow"
        name = turning if kind == "fan" else ""
        self._note_heat(lambda log: log.phase(kind, name))


def _ended_by(why: Exception | None) -> str | None:
    """As the profile keeps it."""
    match why:
        case None:
            return None
        case _TooWarmError() | TooWarmError():
            return "heat"
        case MicrophoneError() | SoundTestError(by_microphone=True):
            return "microphone"
        case _:
            return "stop" if str(why) == STOPPED else "fault"


def _is_within(apart_hz: float, rates_hz: tuple[float, float]) -> bool:
    slowest, fastest = rates_hz
    return slowest <= abs(apart_hz) <= fastest


def _rate_off_hz(freq_hz: float) -> float:
    return _RATE_OFF_HZ + _RATE_OFF * freq_hz


def _is_clear(found: Swelling) -> bool:
    return found.regular >= _REGULAR and found.depth_db >= LEAST_HEARD_DB


def _listened(
    pair: tuple[Fan, Fan],
    percents: Sequence[float],
    freq_hz: float,
    found: Swelling | None,
) -> ListenedPair:
    return ListenedPair(
        (pair[0].identifier, pair[1].identifier),
        (percents[0], percents[1]),
        freq_hz,
        None if found is None else found.rate_hz,
        None if found is None else found.depth_db,
    )


def _drifts(before: float | None, after: float | None) -> bool:
    """Whether a fan changed its speed too much during a recording."""
    if before is None or after is None:
        return False
    return abs(after - before) > max(_DRIFTS_RPM, _DRIFTS * max(before, after))


def _runs_on(fan: Fan) -> str:
    return (
        f"{fan.name} did not stop, so its background noise recording "
        "includes its own sound and a hum may be missed"
    )


def _ran_along(fan: Fan, followers: Sequence[str]) -> str:
    one = len(followers) == 1
    return (
        f"In FanControl, {in_a_row(followers)} follow{'s' if one else ''} {fan.name}. "
        f"{'It' if one else 'They'} ran at the same time, so this result includes "
        f"{'its' if one else 'their'} sound, and a hum may come from "
        f"{'that fan' if one else 'those fans'}"
    )


def _left_out_notes(fan: Fan, left_out: Sequence[_LeftOut]) -> list[str]:
    slowest = left_out[-1].got if left_out else 0.0
    if len(left_out) > 1 and all(
        s.percent < slowest and abs(s.got - slowest) <= _SAME_SPEED for s in left_out
    ):
        speeds = in_a_row([f"{s.percent:g}%" for s in left_out])
        return [
            (
                f"{fan.name} does not run slower than {slowest:.0f}%, so "
                f"{speeds} were skipped"
            )
        ]
    return [
        (
            f"{s.percent:g}% was skipped because FanControl ran the fan "
            f"at {s.got:.0f}% instead"
        )
        for s in left_out
    ]


def _joined(earlier: Profile, later: Profile) -> Profile:
    """The room and the microphone check of the first part stand for the whole."""
    # Then the later part was only for the pairs, and measured no loudness of a fan.
    only_pairs = not (later.fans or later.remaining or later.unfinished)
    unfinished = later.unfinished
    if unfinished is None and earlier.unfinished is not None:
        to_test = {fan.identifier for fan in later.remaining}
        if only_pairs or earlier.unfinished.identifier in to_test:
            unfinished = earlier.unfinished
    seen = {fan.identifier for fan in [*later.fans, *later.remaining]}
    not_now = [fan for fan in earlier.remaining if fan.identifier not in seen]
    compares = (
        only_pairs
        or later.room_db is None
        or (
            earlier.microphone == later.microphone
            and earlier.mode == later.mode
            and earlier.calibration == later.calibration
            and _near(earlier.full_speed_db, later.full_speed_db)
            and _near(earlier.room_db, later.room_db)
        )
    )
    return replace(
        earlier,
        fans=[*earlier.fans, *later.fans],
        remaining=[*later.remaining, *not_now],
        surroundings=_with_later(earlier.surroundings, later.surroundings),
        loudness_compares=earlier.loudness_compares and compares,
        ended=earlier.ended if only_pairs else later.ended,
        ended_by=earlier.ended_by if only_pairs else later.ended_by,
        unfinished=unfinished,
        heat=earlier.heat if only_pairs else later.heat,
        temperatures=joined(earlier.temperatures, later.temperatures),
        pairs=[*earlier.pairs, *later.pairs],
        undecided_pairs=_undecided(earlier, later),
    )


def _undecided(earlier: Profile, later: Profile) -> list[tuple[str, str]]:
    """Those that were tried last at the end."""
    settled = {frozenset(pair.fans) for pair in later.pairs}
    settled |= {frozenset(pair) for pair in later.undecided_pairs}
    before = [p for p in earlier.undecided_pairs if frozenset(p) not in settled]
    return [*before, *later.undecided_pairs]


def _with_later[T](earlier: Mapping[str, T], later: Mapping[str, T]) -> dict[str, T]:
    """By recording, such as "room" or "Exhaust/45". A fan that was begun in the earlier
    part and tested again counts as it was tested last."""
    again = {name.rpartition("/")[0] for name in later} - {""}
    kept = {k: v for k, v in earlier.items() if k.rpartition("/")[0] not in again}
    return {**later, **kept}


def _near(one: float | None, other: float | None) -> bool:
    return one is not None and other is not None and abs(one - other) <= CHANGED_DB


def _rpm(fan: Fan, readings: Readings) -> float | None:
    return readings.rpm.get(fan.identifier) if fan.has_speed_signal else None


def _ignores(fan: Fan, slow: Readings, fast: Readings) -> bool:
    before, after = _rpm(fan, slow), _rpm(fan, fast)
    return before is not None and after is not None and after < _FASTER * before + 1


def _to_repeat(result: FanResult, th: Thresholds) -> list[int]:
    """The steps whose second recording can settle an unconfirmed tone.

    A tone counts only if it is heard again at every one of its speeds, so a tone is
    taken with all of them or not at all.
    """
    doubtful: list[tuple[float, tuple[int, ...]]] = []
    for tone in result.fixed:
        if not tone.confirmed:
            strength = max(
                (
                    t.excess_db
                    for i in tone.steps
                    for t in result.steps[i].tones
                    if abs(t.freq_hz - tone.freq_hz) <= th.same_frequency_hz
                ),
                default=0.0,
            )
            doubtful.append((strength, tone.steps))
    chosen: set[int] = set()
    for _, steps in sorted(doubtful, reverse=True):
        if len(chosen | set(steps)) <= _MOST_REPEATS:
            chosen |= set(steps)
    return sorted(chosen)
