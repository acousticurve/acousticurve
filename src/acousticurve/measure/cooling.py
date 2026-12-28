"""The cooling test: how warm each part gets when one fan runs slower."""

import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, replace
from threading import Event
from typing import Literal

from ..fancontrol.guards import is_memory
from ..fancontrol.model import FanControlError, LongTestLink, Readings
from ..fancontrol.warmth import part_of
from .cooling_heat import (
    SOURCE_NAMES,
    busy_sources,
    compare_with_last,
    heat_sources,
    judge,
    power_changes,
    power_notes,
)
from .cooling_model import (
    ENDED_EARLY,
    ENDED_EARLY_0_0_1,
    MATTERS_C,
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    HeatSource,
    LeftOutStep,
    Load,
    LoadRunner,
    PowerMeter,
    TemperatureLog,
    WhyLeftOut,
    load_name,
)
from .cooling_resume import FULL, open_steps, slower_percents, what_changed
from .cooling_time import BEFORE_LOAD_S, COOL_DOWN_S, TimeLeft
from .load_check import AFTER, warmed
from .power import NvidiaPower
from .settling import INTERVAL_S, Recording

type CoolingStage = Literal[
    "checking", "everyday", "cool-down", "load-rise", "step", "repeat", "restoring"
]

_MARGIN_C = 2.0
_STILL_RISING_C = 1.0
"""Warmer than this in the minute at full speed, and the fans do not help."""
_FULL_SPEED_S = 60
_BUSY_AFTER_S = 30
"""What a program does for a moment does not count."""
_DRIFT_C = 1.5
_HELD_PERCENT = 3.0
"""A fan this far from its setting was held there by something else."""
_LONGEST_GAP_S = 10
_LONGEST_PAUSE_S = 30.0
_NAP_S = 0.25

_logger = logging.getLogger(__name__)


class CoolingTestError(Exception):
    """The test ended early: loads stopped, every fan back on the user's config.

    The text is for the user.
    """

    def __init__(self, text: str, result: CoolingResult | None = None) -> None:
        super().__init__(text)
        self.result = result
        """What was measured by then; None if no part of the test was finished."""


@dataclass(frozen=True)
class CoolingProgress:
    stage: CoolingStage
    message: str
    """For the user, such as "CPU load, Exhaust at 50%"."""
    done: int
    total: int
    """Steps, also those from before a stop and those left out. Everyday use and cooling
    down are not counted."""
    seconds_left: float = 0.0
    """Until the whole test is over, everyday use included. Never rises, and is told
    again whenever its minutes change."""
    everyday_left_s: float = 0.0
    """Until the PC must be left alone."""
    loads: tuple[Load, ...] = ()
    """That run now, or next while the PC cools down."""
    fan: str | None = None
    """The identifier of the one that runs slower."""
    percent: float | None = None


class _StoppedError(Exception):
    """The test cannot go on. The text is for the user."""


class _TooWarmError(Exception):
    """A temperature came close to its limit while a fan ran slower."""

    def __init__(self, sensor: str) -> None:
        super().__init__(sensor)
        self.sensor = sensor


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
    ) -> None:
        """Guarded temperatures without a limit here keep the one of FanControl's guard,
        and the memory gets its usual one, as the test heats it.

        All others are only measured.

        earlier: of a test that was stopped, to go on with it. The plan is then the
        earlier result's own.
        """
        self._link = link
        self._loads = loads
        self._plan = plan
        self._given_limits = limits
        self._limits = dict(limits)
        self._clock = clock
        self._sleep = sleep
        self._meter = graphics_power or NvidiaPower()
        self._earlier = earlier
        self._everyday_over = Event()

        self._on_progress: Callable[[CoolingProgress], None] = lambda progress: None
        self._cancelled: Callable[[], bool] = lambda: False
        self._save: Callable[[CoolingResult], None] = lambda result: None
        self._now = CoolingProgress("checking", "", 0, 0)
        self._told: tuple[str, int] | None = None
        self._total = 0
        self._time = TimeLeft(plan, {}, 0)

        self._fans: dict[str, str] = {}
        self._percents: dict[str, float] = {}
        self._names: dict[str, str] = {}
        self._heated_by: dict[str, HeatSource] = {}
        """The guarded temperatures of the processor and graphics cards."""
        self._read_every_s: dict[str, float] = {}
        self._latest: dict[str, float] = {}
        self._missed: dict[str, int] = {}
        self._due = 0.0
        self._loaded = False
        self._metered = False

        self._part = 0
        self._everyday = TemperatureLog(INTERVAL_S, {})
        self._steps: list[CoolingStep] = []
        self._rises: list[TemperatureLog] = []
        self._left_out: list[LeftOutStep] = []
        self._notes: list[str] = []

    def skip_everyday(self) -> None:
        """Go on with what was recorded so far. Any thread may call this."""
        self._everyday_over.set()

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: Callable[[], bool],
        save: Callable[[CoolingResult], None] | None = None,
    ) -> CoolingResult:
        """Takes hours. For one use.

        save gets the result so far after every step, on the thread of the test. It may
        raise OSError; the test then goes on.
        """
        self._on_progress = on_progress
        self._cancelled = cancelled
        if save is not None:
            self._save = save
        try:
            with ExitStack() as afterwards:
                # Last in, first out: the heat stops before the fans are let go.
                afterwards.callback(self._meter.stop)
                afterwards.callback(self._link.end)
                afterwards.callback(self._loads.stop)
                afterwards.callback(
                    self._tell, "restoring", "Restoring your fan settings"
                )
                self._measure()
        except (_StoppedError, FanControlError) as error:
            raise self._ended_early(str(error)) from error
        except Exception as error:  # hours of measurements must not be lost
            _logger.exception("unexpected failure")
            raise self._ended_early(f"Something went wrong: {error}") from error
        return self._result()

    def _measure(self) -> None:
        self._prepare()
        missing = open_steps(self._plan, self._earlier)
        everyday_s = 0 if self._has_everyday() else self._plan.everyday_s
        self._time = TimeLeft(self._plan, missing, everyday_s)
        if not self._has_everyday():
            # Nobody should learn after half an hour that the test cannot start.
            self._tell("checking", "Checking that your fans are safe during the test")
            self._take_over()
            self._link.end()
            self._everyday = self._record_everyday()
            self._time.everyday_over()
            self._keep()
        self._take_over()
        self._percents = dict.fromkeys(self._plan.fans, FULL)
        self._due = self._clock()
        for loads, fans in missing.items():
            self._test_loads(loads, fans)

    def _take_over(self) -> None:
        self._link.begin(self._plan.fans, FULL, {**self._given_limits, **self._limits})
        if not self._link.restart_covered:
            raise _StoppedError(
                "If the PC restarted during this long test, your fans might "
                "stay slow, so the test did not start. This can happen when "
                "the path of the AcoustiCurve folder is too long. Move it to "
                "a shorter one, such as C:\\AcoustiCurve, and try again."
            )

    def _result(self) -> CoolingResult:
        result = CoolingResult(
            self._plan,
            self._fans,
            self._names,
            self._limits,
            tuple(self._steps),
            self._everyday,
            tuple(self._rises),
            tuple(self._left_out),
        )
        return replace(result, notes=(*self._notes, *power_notes(result)))

    def _keep(self) -> None:
        try:
            self._save(self._result())
        except OSError as error:
            self._note(f"Not every step could be saved during the test: {error}")

    def _has_everyday(self) -> bool:
        return any(map(len, self._everyday.values.values()))

    def _ended_early(self, text: str) -> CoolingTestError:
        if not self._steps and not self._has_everyday():
            return CoolingTestError(text)
        self._notes.append(f"{ENDED_EARLY} {text}")
        return CoolingTestError(text, self._result())

    def _prepare(self) -> None:
        fans = {fan.identifier: fan.name for fan in self._link.fans()}
        if not self._plan.fans:
            raise _StoppedError("Select at least one fan to test.")
        if any(fan not in fans for fan in self._plan.fans):
            raise _StoppedError(
                "FanControl no longer shows one of the fans you selected."
            )
        self._fans = {fan: fans[fan] for fan in self._plan.fans}

        readings = self._link.read()
        first = readings.temperatures
        if _number(readings.power_w.get("gpu")) is None:
            self._metered = True
            self._meter.start()
        for temperature in self._link.temperatures():
            sensor = temperature.identifier
            value = _number(first.get(sensor))
            source = part_of(temperature).source
            if value is not None:
                self._names[sensor] = temperature.name
                self._latest[sensor] = value
                self._read_every_s[sensor] = temperature.read_every_s
                if temperature.guarded or is_memory(sensor):
                    self._limits.setdefault(sensor, temperature.limit_c)
                    if source is not None:
                        self._heated_by[sensor] = source
            elif source == "gpu":
                # Asleep. FanControl's side ends the test if it wakes up too warm.
                self._limits.pop(sensor, None)
        if not self._names:
            raise _StoppedError("FanControl shows no temperatures.")
        if self._limits.keys() - self._names.keys():
            raise _StoppedError(
                "FanControl shows no value for a temperature that has a limit."
            )
        self._missed = dict.fromkeys(self._names, 0)

        self._plan = replace(self._plan, loads=self._possible_loads())
        slower = len(self._fans) * len(slower_percents(self._plan))
        self._total = len(self._plan.loads) * (slower + 2)
        if self._earlier is not None:
            self._go_on_from(self._earlier)

    def _possible_loads(self) -> tuple[tuple[Load, ...], ...]:
        """Without those that heat a part whose temperature nobody knows."""
        can = self._loads.available()
        chosen = [load for load in can if any(load in s for s in self._plan.loads)]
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
        # These are made anew from the steps.
        old = power_notes(earlier)
        self._notes = [
            note
            for note in earlier.notes
            if note not in old and not note.startswith((ENDED_EARLY, ENDED_EARLY_0_0_1))
        ]

    def _record_everyday(self) -> TemperatureLog:
        recording = self._new_recording()
        seconds = round(self._plan.everyday_s / INTERVAL_S)
        self._due = self._clock()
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
        self._cool_down(name, loads)
        rise = self._new_recording()
        self._tell("load-rise", full, loads)
        for _ in range(BEFORE_LOAD_S):
            self._read_into(rise)
            self._check_limits()
        self._start(loads, sum(map(len, missing.values())) + 2)
        rise.start_step()
        first = self._measured("load-rise", full, loads, rise)
        self._keep()

        for fan, percents in missing.items():
            to_do = [*percents]
            while to_do:
                step = self._slower_step(name, loads, fan, to_do.pop(0), first)
                if step is not None and _changed_nothing(first, step):
                    # The guard may have held the fan at a higher speed than asked.
                    held = step.percents[fan]
                    for percent in to_do:
                        if percent >= held:
                            self._leave_out(loads, fan, percent, "no-change")
                    to_do = [percent for percent in to_do if percent < held]
                self._keep()

        self._tell("repeat", f"{full} again", loads)
        self._set_fans({})
        last = self._measured("repeat", full, loads, self._new_recording(), first)
        if last.power_change == "own":
            self._compare_with_last(first, last)
            self._note(
                f"{name}: the power draw was different at the start and the "
                "end, so its steps were compared with the end."
            )
        elif last.power_change == "none":
            self._note_drift(name, first, last)
        self._keep()
        self._loaded = False
        self._loads.stop()

    def _slower_step(
        self,
        name: str,
        loads: tuple[Load, ...],
        fan: str,
        percent: float,
        full: CoolingStep,
    ) -> CoolingStep | None:
        """None if it was left out for heat."""
        message = f"{name}, {self._fans[fan]} at {percent:.0f}%"
        self._tell("step", message, loads, fan, percent)
        self._set_fans({fan: percent})
        try:
            return self._measured("step", message, loads, self._new_recording(), full)
        except _TooWarmError as warm:
            part = self._names[warm.sensor]
            self._notes.append(
                f"{message}: left out, because {part} came close to its limit."
            )
            self._leave_out(loads, fan, percent, "too-warm", warm.sensor)
            self._recover(part)
            return None

    def _leave_out(
        self,
        loads: tuple[Load, ...],
        fan: str,
        percent: float,
        why: WhyLeftOut,
        sensor: str | None = None,
    ) -> None:
        self._left_out.append(LeftOutStep(loads, fan, percent, why, sensor))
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
        self._time.step_started()
        step = self._step(loads, recording, starts=stage == "load-rise")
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
        self._time.step_finished()
        return step

    def _try_again(self, message: str, loads: tuple[Load, ...]) -> CoolingStep:
        """In place of the last step."""
        self._now = replace(self._now, message=message)
        self._report()
        try:
            self._steps[-1] = self._step(loads, self._new_recording())
        except _TooWarmError:
            self._steps.pop()
            raise
        return self._steps[-1]

    def _compare_with_last(self, first: CoolingStep, last: CoolingStep) -> None:
        """The steps so far were compared with a 100% step that was disturbed."""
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
            self._tell("cool-down", cooling + (said if busy else ""), loads)
            self._read_into(recording)
            self._check_limits()
            if recording.step_length >= _BUSY_AFTER_S:
                sources = busy_sources(recording.power(), self._everyday)
                busy = " and ".join(SOURCE_NAMES[source] for source in sources)
        if busy:
            self._notes.append(
                f"{name}: other programs kept the {busy} under load before it "
                "started, so the results are less reliable."
            )

    def _start(self, loads: Sequence[Load], steps: int) -> None:
        # Every step may need two more tries.
        longest = 3 * self._plan.longest_step_s + _FULL_SPEED_S
        try:
            self._loads.start(loads, longest * (steps + 1))
        except OSError as error:
            raise _StoppedError("The heat load could not start.") from error
        self._loaded = True
        self._time.load_started()

    def _check_that_it_warms(
        self, loads: tuple[Load, ...], recording: Recording
    ) -> None:
        for source in heat_sources(loads):
            sensors = [s for s, heat in self._heated_by.items() if heat == source]
            if warmed(recording, source, sensors):
                continue
            names = " and ".join(self._names[sensor] for sensor in sensors)
            raise _StoppedError(
                f"The {load_name(loads)} ran for two minutes, but {names} did "
                "not heat up. The reading may be wrong or outdated and "
                "cannot protect your PC, so the test stopped. Compare it "
                "with another program, or restart FanControl, then try again."
            )

    def _step(
        self, loads: tuple[Load, ...], recording: Recording, *, starts: bool = False
    ) -> CoolingStep:
        """Until settled or out of time. starts: the load has only just started."""
        speeds = Recording(self._fans)
        longest = self._plan.longest_step_s / INTERVAL_S
        while not (settled := recording.settled()) and recording.step_length < longest:
            readings = self._read_into(recording)
            shown = {fan: _number(readings.percent.get(fan)) for fan in self._fans}
            speeds.add(
                {
                    fan: self._percents[fan] if percent is None else percent
                    for fan, percent in shown.items()
                },
                {},
            )
            self._check_limits()
            if starts and recording.step_length == AFTER:
                self._check_that_it_warms(loads, recording)
        percents = {
            fan: held if abs(held - self._percents[fan]) > _HELD_PERCENT else asked
            for (fan, asked), held in zip(
                self._percents.items(), speeds.averages().values(), strict=True
            )
        }
        slower = next((f for f, asked in self._percents.items() if asked < FULL), None)
        return CoolingStep(
            loads,
            percents,
            recording.averages(),
            settled,
            recording.power(),
            recording.heat_is_steady(heat_sources(loads)),
            slower,
            FULL if slower is None else self._percents[slower],
            part=self._part,
        )

    def _recover(self, sensor: str) -> None:
        self._tell(
            "step",
            f"{sensor} is heating up: all fans at 100% for a minute",
            self._now.loads,
        )
        self._set_fans({})
        most: dict[str, float] = {}
        for hot, limit in self._limits.items():
            start = max(self._latest[hot], limit - _MARGIN_C)
            most[hot] = min(start + _STILL_RISING_C, limit)
        recording = self._new_recording()
        while recording.step_length < _FULL_SPEED_S:
            self._read_into(recording)
            for hot, highest in most.items():
                if self._latest[hot] >= highest:
                    raise _StoppedError(
                        f"{self._names[hot]} kept heating up with every tested fan at "
                        "full speed, so the test stopped."
                    )
        self._check_limits()

    def _look_into(self, names: Sequence[str]) -> None:
        """Fans that are not in the test stand still. With all tested ones at full speed
        the link finds out whether they run along, and then ends the test."""
        slower = dict(self._percents)
        self._set_fans({})
        while (now := self._link.read()).standing:
            self._sleep(INTERVAL_S)
        self._set_fans(slower)
        self._due = self._clock()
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

    def _note_drift(self, name: str, first: CoolingStep, last: CoolingStep) -> None:
        for sensor, before in first.temperatures.items():
            moved = last.temperatures[sensor] - before
            if abs(moved) > _DRIFT_C:
                change = "warmer" if moved > 0 else "cooler"
                self._notes.append(
                    f"{name}: {self._names[sensor]} was {change} at the end than at "
                    "the start with the same fan speeds. The room may have changed."
                )

    def _set_fans(self, slower: Mapping[str, float]) -> None:
        """These at their speed, all others at 100%."""
        # Speeding up first: two slow fans at once were never measured.
        wanted = {fan: slower.get(fan, FULL) for fan in self._fans}
        for fan in sorted(wanted, key=wanted.__getitem__, reverse=True):
            if self._percents[fan] != wanted[fan]:
                self._link.set_percent(fan, wanted[fan])
                self._percents[fan] = wanted[fan]

    def _check_limits(self) -> None:
        for sensor, limit in self._limits.items():
            if self._latest[sensor] < limit - _MARGIN_C:
                continue
            if min(self._percents.values()) < FULL:
                raise _TooWarmError(sensor)
            raise _StoppedError(
                f"{self._names[sensor]} got close to its limit with every "
                "tested fan at full speed, so the test stopped. You can set "
                "a higher limit if the part allows it."
            )

    def _read_into(self, recording: Recording) -> Readings:
        """The next reading, a second after the one before.

        After a slow one it catches up, so that a recording keeps its length in time.
        """
        self._due += INTERVAL_S
        while True:
            if self._cancelled():
                raise _StoppedError("The cooling test was cancelled.")
            left = self._due - self._clock()
            if left <= 0:
                break
            self._sleep(min(left, _NAP_S))
        if -left > _LONGEST_PAUSE_S:
            raise _StoppedError(
                "The PC went to sleep or froze for a while, so the test stopped."
            )
        if self._loaded and not self._loads.running():
            raise _StoppedError(
                "The test stopped because the heat load ended unexpectedly."
            )
        readings = self._link.read()
        for sensor, name in self._names.items():
            value = _number(readings.temperatures.get(sensor))
            if value is not None:
                self._latest[sensor] = value
                self._missed[sensor] = 0
                continue
            self._missed[sensor] += 1
            if self._missed[sensor] <= _LONGEST_GAP_S:
                continue
            if sensor not in self._limits:
                self._note(
                    f"{name} stopped showing a value, so do not rely on its "
                    "measurements."
                )
            else:
                raise _StoppedError(
                    f"FanControl no longer shows a value for {name}, so the test "
                    "stopped."
                )
        if readings.standing and min(self._percents.values(), default=FULL) < FULL:
            self._look_into(readings.standing)
        recording.add(self._latest, self._power(readings))
        self._time.tick(INTERVAL_S, loaded=self._loaded)
        self._report()
        return readings

    def _new_recording(self) -> Recording:
        return Recording(self._names, self._read_every_s)

    def _note(self, text: str) -> None:
        if text not in self._notes:
            self._notes.append(text)

    def _power(self, readings: Readings) -> dict[HeatSource, float | None]:
        graphics = _number(readings.power_w.get("gpu"))
        if graphics is None and self._metered:
            graphics = self._meter.watts()
        return {"cpu": _number(readings.power_w.get("cpu")), "gpu": graphics}

    def _tell(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...] = (),
        fan: str | None = None,
        percent: float | None = None,
    ) -> None:
        self._now = CoolingProgress(
            stage, message, 0, 0, loads=loads, fan=fan, percent=percent
        )
        self._report()

    def _report(self) -> None:
        """When the message or the minutes left are new."""
        left = 0 if self._now.stage == "restoring" else self._time.seconds
        told = (self._now.message, math.ceil(left / 60))
        if told == self._told:
            return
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


def _changed_nothing(full: CoolingStep, slower: CoolingStep) -> bool:
    """An unsettled first step only makes a change look larger than it is."""
    return (
        full.steady
        and slower.steady
        and slower.power_change == "none"
        and slower.settled
        and all(
            abs(degrees - full.temperatures[sensor]) < MATTERS_C
            for sensor, degrees in slower.temperatures.items()
        )
    )


def _heats(load: Load) -> HeatSource:
    """The processor runs the memory's load."""
    return "gpu" if load == "gpu" else "cpu"


def _number(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None
