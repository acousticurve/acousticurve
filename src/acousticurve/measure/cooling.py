"""The cooling test: how warm each part gets when one fan runs slower."""

import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from threading import Event
from typing import Literal

from ..fancontrol.model import FanControlError, FanLink, Readings
from .cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    Load,
    LoadRunner,
    TemperatureLog,
)
from .settling import INTERVAL_S, Recording

type CoolingStage = Literal[
    "everyday", "cool-down", "load-rise", "step", "repeat", "restoring"
]

_FULL = 100.0
_MARGIN_C = 2.0
_FULL_SPEED_S = 60
_BEFORE_LOAD_S = 30
_LONGEST_COOL_DOWN_S = 300
_DRIFT_C = 1.5
_HELD_PERCENT = 3.0
"""A fan this far from its setting was held there by something else."""
_LONGEST_GAP_S = 10
_LONGEST_PAUSE_S = 30.0
_NAP_S = 0.25
_LOAD_NAMES: Mapping[Load, str] = {"cpu": "CPU", "gpu": "graphics", "ram": "memory"}

_logger = logging.getLogger(__name__)


class CoolingTestError(Exception):
    """The test ended early: loads stopped, every fan back on the user's config.

    The text is for the user.
    """


@dataclass(frozen=True)
class CoolingProgress:
    stage: CoolingStage
    message: str
    """For the user, such as "CPU load, Exhaust at 50 %"."""
    done: int
    total: int
    """Steps. Everyday use and cooling down are not counted."""


class _TooWarmError(Exception):
    """A temperature came close to its limit while a fan ran slower."""


class CoolingTest:
    def __init__(
        self,
        link: FanLink,
        loads: LoadRunner,
        plan: CoolingTestPlan,
        limits: Mapping[str, float],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Temperatures without a limit here keep the one FanControl's guard has."""
        self._link = link
        self._loads = loads
        self._plan = plan
        self._limits = dict(limits)
        self._clock = clock
        self._sleep = sleep
        self._everyday_over = Event()

        self._on_progress: Callable[[CoolingProgress], None] = lambda progress: None
        self._cancelled: Callable[[], bool] = lambda: False
        self._message = ""
        self._done = self._total = 0

        self._fans: dict[str, str] = {}
        self._percents: dict[str, float] = {}
        self._names: dict[str, str] = {}
        self._latest: dict[str, float] = {}
        self._missed: dict[str, int] = {}
        self._due = 0.0
        self._loaded = False

    def skip_everyday(self) -> None:
        """Go on with what was recorded so far. Any thread may call this."""
        self._everyday_over.set()

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: Callable[[], bool],
    ) -> CoolingResult:
        """Takes hours. For one use."""
        self._on_progress = on_progress
        self._cancelled = cancelled
        try:
            with ExitStack() as afterwards:
                # Last in, first out: the heat stops before the fans are let go.
                afterwards.callback(self._link.end)
                afterwards.callback(self._loads.stop)
                afterwards.callback(self._tell, "restoring", "Restoring your fans")
                result = self._measure()
        except FanControlError as error:
            raise CoolingTestError(str(error)) from error
        return result

    def _measure(self) -> CoolingResult:
        load_sets = self._prepare()
        everyday = self._record_everyday()
        self._link.begin(self._plan.fans, _FULL)
        self._percents = dict.fromkeys(self._plan.fans, _FULL)
        self._due = self._clock()
        steps: list[CoolingStep] = []
        rises = [self._test_loads(loads, steps) for loads in load_sets]
        return CoolingResult(self._names, self._limits, steps, everyday, rises)

    def _prepare(self) -> list[tuple[Load, ...]]:
        fans = {fan.identifier: fan.name for fan in self._link.fans()}
        if not self._plan.fans:
            raise CoolingTestError("Choose at least one fan to test.")
        if any(fan not in fans for fan in self._plan.fans):
            raise CoolingTestError(
                "FanControl no longer shows one of the fans you chose."
            )
        self._fans = {fan: fans[fan] for fan in self._plan.fans}

        first = self._link.read().temperatures
        for temperature in self._link.temperatures():
            sensor = temperature.identifier
            value = _number(first.get(sensor))
            if value is not None:
                self._names[sensor] = temperature.name
                self._latest[sensor] = value
                self._limits.setdefault(sensor, temperature.limit_c)
        if not self._names:
            raise CoolingTestError("FanControl shows no temperatures.")
        if self._limits.keys() - self._names.keys():
            raise CoolingTestError(
                "FanControl shows no value for a temperature that has a limit."
            )
        self._missed = dict.fromkeys(self._names, 0)

        can = self._loads.available()
        possible = [
            tuple(load for load in loads if load in can) for loads in self._plan.loads
        ]
        load_sets = [loads for loads in dict.fromkeys(possible) if loads]
        if not load_sets:
            raise CoolingTestError("This PC can run none of the chosen loads.")
        self._total = len(load_sets) * self._steps_per_set()
        return load_sets

    def _steps_per_set(self) -> int:
        return len(self._plan.fans) * len(self._plan.percents) + 2

    def _record_everyday(self) -> TemperatureLog:
        recording = Recording(self._names)
        seconds = round(self._plan.everyday_s / INTERVAL_S)
        self._due = self._clock()
        while recording.step_length < seconds and not self._everyday_over.is_set():
            minutes = math.ceil((seconds - recording.step_length) * INTERVAL_S / 60)
            left = "1 minute" if minutes == 1 else f"{minutes} minutes"
            self._tell("everyday", f"Use your PC as usual for {left}")
            self._read_into(recording)
        return recording.log()

    def _test_loads(
        self, loads: tuple[Load, ...], steps: list[CoolingStep]
    ) -> TemperatureLog:
        name = f"{_in_words(loads)} load"
        self._cool_down()
        rise = Recording(self._names)
        self._tell("load-rise", f"{name}, all fans at 100 %")
        for _ in range(_BEFORE_LOAD_S):
            self._read_into(rise)
            self._check_limits()
        self._start(loads)
        rise.start_step()
        first = self._step(loads, rise)
        steps.append(first)

        for fan, fan_name in self._fans.items():
            for percent in self._plan.percents:
                self._tell("step", f"{name}, {fan_name} at {percent:.0f} %")
                self._set_fans({fan: percent})
                try:
                    steps.append(self._step(loads, Recording(self._names)))
                except _TooWarmError as warm:
                    _logger.warning(
                        "Left out %s at %.0f %%: %s came close to its limit",
                        fan_name,
                        percent,
                        warm,
                    )
                    self._done += 1
                    self._recover(str(warm))

        self._tell("repeat", f"{name}, all fans at 100 % again")
        self._set_fans({})
        last = self._step(loads, Recording(self._names))
        steps.append(last)
        self._note_drift(name, first, last)
        self._loaded = False
        self._loads.stop()
        return rise.log()

    def _cool_down(self) -> None:
        """So that a load's rise does not start with the heat of the one before."""
        self._tell("cool-down", "Letting the PC cool down")
        recording = Recording(self._names)
        while recording.step_length < _LONGEST_COOL_DOWN_S and not recording.settled():
            self._read_into(recording)
            self._check_limits()

    def _start(self, loads: Sequence[Load]) -> None:
        longest = self._plan.longest_step_s + _FULL_SPEED_S
        try:
            self._loads.start(loads, longest * (self._steps_per_set() + 1))
        except OSError as error:
            raise CoolingTestError(
                "The load that warms the PC could not start."
            ) from error
        self._loaded = True

    def _step(self, loads: tuple[Load, ...], recording: Recording) -> CoolingStep:
        """Until settled or out of time."""
        speeds = Recording(self._fans)
        longest = self._plan.longest_step_s / INTERVAL_S
        while not (settled := recording.settled()) and recording.step_length < longest:
            readings = self._read_into(recording)
            shown = {fan: _number(readings.percent.get(fan)) for fan in self._fans}
            speeds.add(
                {
                    fan: self._percents[fan] if percent is None else percent
                    for fan, percent in shown.items()
                }
            )
            self._check_limits()
        self._done += 1
        percents = {
            fan: held if abs(held - self._percents[fan]) > _HELD_PERCENT else asked
            for (fan, asked), held in zip(
                self._percents.items(), speeds.averages().values(), strict=True
            )
        }
        return CoolingStep(loads, percents, recording.averages(), settled)

    def _recover(self, sensor: str) -> None:
        self._tell("step", f"{sensor} is getting warm: all fans at 100 % for a minute")
        self._set_fans({})
        recording = Recording(self._names)
        while recording.step_length < _FULL_SPEED_S:
            self._read_into(recording)
        self._check_limits()

    def _note_drift(self, name: str, first: CoolingStep, last: CoolingStep) -> None:
        for sensor, before in first.temperatures.items():
            moved = last.temperatures[sensor] - before
            if abs(moved) > _DRIFT_C:
                _logger.warning(
                    "%s: %s moved by %+.1f degrees between the first step and its "
                    "repeat, so the room may have changed",
                    name,
                    self._names[sensor],
                    moved,
                )

    def _set_fans(self, slower: Mapping[str, float]) -> None:
        """These at their speed, all others at 100 %."""
        # Speeding up first: two slow fans at once were never measured.
        wanted = {fan: slower.get(fan, _FULL) for fan in self._fans}
        for fan in sorted(wanted, key=wanted.__getitem__, reverse=True):
            if self._percents[fan] != wanted[fan]:
                self._link.set_percent(fan, wanted[fan])
                self._percents[fan] = wanted[fan]

    def _check_limits(self) -> None:
        for sensor, value in self._latest.items():
            if value < self._limits[sensor] - _MARGIN_C:
                continue
            name = self._names[sensor]
            if min(self._percents.values()) < _FULL:
                raise _TooWarmError(name)
            raise CoolingTestError(
                f"{name} came close to its limit with every tested fan at full speed, "
                "so the test stopped. You can set a higher limit if the part allows it."
            )

    def _read_into(self, recording: Recording) -> Readings:
        """The next reading, a second after the one before.

        After a slow one it catches up, so that a recording keeps its length in time.
        """
        self._due += INTERVAL_S
        while True:
            if self._cancelled():
                raise CoolingTestError("The cooling test was cancelled.")
            left = self._due - self._clock()
            if left <= 0:
                break
            self._sleep(min(left, _NAP_S))
        if -left > _LONGEST_PAUSE_S:
            raise CoolingTestError(
                "The PC went to sleep or stood still for a while, so the test stopped."
            )
        if self._loaded and not self._loads.running():
            raise CoolingTestError(
                "The load that warms the PC ended by itself, so the test stopped."
            )
        readings = self._link.read()
        for sensor, name in self._names.items():
            value = _number(readings.temperatures.get(sensor))
            if value is not None:
                self._latest[sensor] = value
                self._missed[sensor] = 0
                continue
            self._missed[sensor] += 1
            if self._missed[sensor] > _LONGEST_GAP_S:
                raise CoolingTestError(
                    f"FanControl no longer shows a value for {name}, so the test "
                    "stopped."
                )
        recording.add(self._latest)
        return readings

    def _tell(self, stage: CoolingStage, message: str) -> None:
        if message != self._message:
            self._message = message
            self._on_progress(CoolingProgress(stage, message, self._done, self._total))


def _number(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _in_words(loads: Sequence[Load]) -> str:
    *others, last = (_LOAD_NAMES[load] for load in loads)
    words = f"{', '.join(others)} and {last}" if others else last
    return words[0].upper() + words[1:]
