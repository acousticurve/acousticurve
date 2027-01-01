"""A cooling test while it runs: what happens now, what is known, and the time left."""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..fancontrol.model import Readings, Temperature
from ..fancontrol.warmth import by_part
from ..measure.cooling import CoolingProgress, CoolingStage
from ..measure.cooling_model import CoolingResult, load_name
from ..measure.cooling_resume import FULL, OpenSteps, open_steps
from ..measure.cooling_time import COOL_DOWN_S, count_steps, steps_with_all
from ..measure.heat_history import HeatHistory, HeatLog, PhaseKind
from ..units import format_temperature
from .cooling_results import busy_cores, finding, finding_text, spins_from
from .heat_chart import NO_READING, ChartWords, heat_chart, spoken_now
from .pages import CoolingFan, CoolingPage, HeatChart, Message, Next, PartOfTest
from .services import CoolingSetup
from .state import isolated, number_of

CHECK = "New speeds"
_ALL = "All fans"
_STEPS: tuple[CoolingStage, ...] = ("shared", "step", "repeat", "few-cores")
"""Those that do not begin a step of the bar anew."""
_USUAL_STEP_S = 560.0
"""Only for how wide the parts of the bar are."""
_CHECK_ROUNDS = 2
_NOBODY_KNOWS = (
    "This takes longer than expected, so nobody can tell how much time is left."
)
_ALMOST = 0.95
"""A step that takes longer than usual is not finished before it is."""
_SOON_S = 60.0
_WORDS = ChartWords(
    {
        "full speed": "All fans in the test at 100%",
        "off": "Normal use, on your own settings",
        "slow": "Normal use, on your own settings",
        "break": "Test resumed later",
    },
    always=("full speed", "fan"),
)

LOST = Message(
    "problem",
    "Your fans may still run at the speeds of the test.",
    "FanControl is not responding. If it is closed, start it now. AcoustiCurve keeps "
    "trying and will tell you when your fan settings are restored.",
)


@dataclass(frozen=True)
class _Segment:
    name: str
    steps: int
    fan: str | None = None


class CoolingHeat:
    """Takes down the temperatures and what the fans did. Belongs to the thread of the
    test, whose readings can come faster than the window looks."""

    def __init__(
        self,
        temperatures: Sequence[Temperature],
        names: Mapping[str, str],
        clock: Callable[[], float],
    ) -> None:
        self._log = HeatLog(temperatures, clock)
        self._names = names

    def read(self, readings: Readings) -> HeatHistory | None:
        """None if nothing is new."""
        return self._log.history() if self._log.add(readings) else None

    def told(self, now: CoolingProgress) -> None:
        kind: PhaseKind = "full speed"
        fan = ""
        if now.stage == "restoring":
            self._log.end_phase()
            return
        if now.stage == "everyday":
            kind = "off"
        elif now.fan is not None:
            kind, fan = "fan", self._names[now.fan]
        elif now.stage == "check":
            kind, fan = "fan", CHECK
        elif now.percent is not None:
            kind, fan = "fan", f"{_ALL} at {now.percent:.0f}%"
        self._log.phase(kind, fan)

    def history(self) -> HeatHistory:
        return self._log.history()


class RunningCooling:
    def __init__(
        self,
        setup: CoolingSetup,
        names: Mapping[str, str],
        temperatures: Sequence[Temperature],
        clock: Callable[[], float],
    ) -> None:
        """names: of the fans. temperatures: the ones that the window shows."""
        self._setup = setup
        self.sound_file = setup.sound_file
        self._spins = spins_from(setup.sound)
        self._names = names
        self._temperatures = [t for t in temperatures if t.identifier in setup.limits]
        self._clock = clock
        self._now: CoolingProgress | None = None
        self.result = setup.earlier
        self._missing = open_steps(setup.plan, setup.earlier)
        self._step = 0
        self._step_since = clock()
        self._history: HeatHistory | None = None
        self._readings: Readings | None = None
        self._chart: tuple[tuple[HeatHistory, bool, bool], HeatChart] | None = None
        """And what it was made from, as drawing asks 30 times a second."""
        self._spoken: tuple[tuple[int, bool], str] | None = None
        self.lost = False
        """FanControl does not take the fans back."""

    def add(self, progress: CoolingProgress) -> None:
        self._now = progress
        # Before normal use, FanControl may answer again and the test goes on.
        self.lost = progress.lost or (self.lost and progress.stage == "restoring")
        # Those from before a stop are done already, and do not count here.
        left = progress.total - progress.done
        steps = count_steps(self._setup.plan, self._missing)
        step = max(0, min(steps - left, steps))
        if progress.total == 0:
            step = 0
        if step != self._step or progress.stage not in _STEPS:
            self._step = step
            self._step_since = self._clock()

    def measured(self, result: CoolingResult) -> None:
        self.result = result
        # Without the loads that this PC cannot run.
        self._missing = open_steps(result.plan, self._setup.earlier)

    def show_heat(self, history: HeatHistory) -> None:
        self._history = history

    def show(self, readings: Readings) -> None:
        self._readings = readings

    @property
    def in_everyday(self) -> bool:
        """The fans are on the user's own settings."""
        return self._now is not None and self._now.stage == "everyday"

    @property
    def restoring(self) -> bool:
        return self._now is not None and self._now.stage == "restoring"

    @property
    def _checking(self) -> bool:
        return self._now is not None and self._now.stage == "check"

    def page(self, *, stopping: bool, fahrenheit: bool) -> CoolingPage:
        title, text = self._words()
        over = stopping or self.lost or self.restoring
        time_left, time_unit = "", ""
        if self.lost:
            title, text = LOST.fact.rstrip("."), LOST.text
        elif stopping:
            title, text = "Stopping", "Restoring your fan settings."
        elif not over:
            time_left, time_unit = self._time_left()
            if self._now is not None and self._now.seconds_left is None:
                text = f"{text} {_NOBODY_KNOWS}".strip()
        soon = self.in_everyday and not over and self._everyday_left_s <= _SOON_S
        messages: tuple[Message, ...] = ()
        if soon:
            messages = (
                Message(
                    "problem",
                    "The load starts in a minute.",
                    "Save your work, then leave the PC alone until the test is done.",
                ),
            )
        return CoolingPage(
            state="running",
            title=title,
            text=text,
            next=Next("", ""),
            messages=messages,
            fans=self._fans(fahrenheit=fahrenheit),
            time_left=time_left,
            time_unit=time_unit,
            parts=self._parts(),
            can_skip=self.in_everyday and not over,
            starts_soon=soon,
            stopping=over,
        )

    def temperatures(self, *, fahrenheit: bool, live: bool = True) -> HeatChart:
        history = self._history
        if history is None:
            return NO_READING
        going = live and not self.restoring
        made_from = history, fahrenheit, live
        if self._chart is None or self._chart[0] != made_from:
            phase = len(history.phases), fahrenheit
            if self._spoken is None or self._spoken[0] != phase:
                said = spoken_now(history, fahrenheit=fahrenheit, words=_WORDS)
                self._spoken = phase, said
            chart = heat_chart(
                history,
                fahrenheit=fahrenheit,
                live=live,
                going=going,
                spoken=self._spoken[1],
                words=_WORDS,
                limit=self._nearest_limit(fahrenheit=fahrenheit),
            )
            self._chart = made_from, chart
        return self._chart[1]

    def _nearest_limit(self, *, fahrenheit: bool) -> tuple[str, float] | None:
        """Of the part that is closest to its own."""
        if self._readings is None:
            return None
        nearest: tuple[float, str, float] | None = None
        for part, sensors in by_part(self._temperatures):
            for one in sensors:
                value = self._readings.temperatures.get(one.identifier)
                limit = self._setup.limits.get(one.identifier)
                if value is None or limit is None:
                    continue
                if nearest is None or limit - value < nearest[0]:
                    nearest = limit - value, part.short, limit
        if nearest is None:
            return None
        _, part_name, limit = nearest
        shown = format_temperature(limit, fahrenheit=fahrenheit)
        return f"Your {part_name} limit, {shown}", limit

    @property
    def _everyday_left_s(self) -> float:
        return 0.0 if self._now is None else self._now.everyday_left_s

    def _time_left(self) -> tuple[str, str]:
        now = self._now
        if now is None:
            return "", ""
        seconds = now.everyday_left_s if self.in_everyday else now.seconds_left
        if not seconds:
            return "", ""
        minutes = max(1, math.ceil(seconds / 60))
        if minutes < 60:
            return str(minutes), "minute left" if minutes == 1 else "minutes left"
        hours, rest = divmod(minutes, 60)
        return f"{hours} h {rest} min" if rest else f"{hours} h", "left"

    def _words(self) -> tuple[str, str]:
        now = self._now
        if now is None:
            return "Starting", ""
        message, _, rest = now.message.partition(". ")
        rest = f"{rest.rstrip('.')}." if rest else ""
        load = load_name(now.loads) if now.loads else ""
        load = load[:1].upper() + load[1:]
        again = ""
        if " again: " in now.message:
            why = now.message.partition(" again: ")[2]
            again = f" Measured once more, because {why}."
        if " is heating up: " in now.message:
            part, _, does = now.message.partition(": ")
            return part, f"{does[:1].upper()}{does[1:]}."
        if now.stage == "everyday":
            return (
                "Use your PC as usual",
                (
                    "Your fans are on your own settings. AcoustiCurve only records the "
                    "temperatures, so that your curves can ignore short spikes."
                ),
            )
        if now.cores:
            busy = busy_cores(now.cores)
            text = "A CPU can get hotter from that than with all cores busy."
            if self._checking:
                title = f"Checking the new speeds with only {busy}"
                return title, f"This is what many games do. {text}"
            return (
                f"Measuring with only {busy}",
                (
                    f"All fans at {now.percent or FULL:.0f}%. Many games keep only a "
                    f"few cores busy. {text}"
                ),
            )
        if now.stage == "cool-down":
            most = number_of(COOL_DOWN_S // 60, "minute")
            waits = f"The load starts once temperatures stop dropping, after {most} "
            return message, rest or f"{waits}at the latest."
        if now.stage in ("load-rise", "repeat"):
            text = "The slower speeds are compared with these temperatures."
            if now.stage == "repeat":
                text = (
                    "This was measured before. A difference shows what else has "
                    "changed, such as the room temperature."
                )
            elif self._setup.plan.slows_together:
                text = (
                    "This shows whether there is room to slow all fans down together."
                )
            percent = f"{now.percent or FULL:.0f}%"
            return f"Measuring all fans at {percent}", f"{load}. {text}{again}"
        if now.stage == "shared" and now.percent is not None:
            text = (
                "If there is room below every limit, each fan is slowed "
                "further from here and compared with these temperatures."
            )
            return (
                f"Measuring all fans at {now.percent:.0f}%",
                f"{load}. {text}{again}",
            )
        if now.fan is not None and now.percent is not None:
            name = isolated(self._names[now.fan])
            others = f" All other fans in the test run at {now.others:.0f}%"
            faster = any(
                self._spins.get(fan, 0.0) > now.others
                for fan in self._setup.plan.fans
                if fan != now.fan
            )
            others += ", or faster if they need that to spin." if faster else "."
            if len(self._setup.plan.fans) == 1:
                others = ""
            return f"Measuring {name} at {now.percent:g}%", f"{load}.{others}{again}"
        if self._checking and now.round:
            return (
                f"Checking the new speeds together (round {now.round})",
                (
                    f"{load}. All fans in the test run at the calculated speeds, until "
                    f"the temperatures settle.{again}"
                ),
            )
        return message, rest

    def _segments(self) -> list[_Segment]:
        """Everything that needs a load, in its order."""
        missing: OpenSteps = self._missing
        segments: list[_Segment] = []
        around = steps_with_all(self._setup.plan)
        if len(missing) == 1:
            ((_, fans),) = missing.items()
            segments.append(_Segment(_ALL, around - 1))
            segments += [
                _Segment(self._names.get(fan, fan), len(percents), fan)
                for fan, percents in fans.items()
            ]
        else:
            for loads, fans in missing.items():
                name = load_name(loads)
                name = name[0].upper() + name[1:]
                segments.append(_Segment(name, around + sum(map(len, fans.values()))))
        return segments

    @property
    def _round(self) -> int:
        return 0 if self._now is None else self._now.round

    @property
    def _check_steps(self) -> int:
        return _CHECK_ROUNDS * len(self._setup.plan.loads)

    def _parts(self) -> tuple[PartOfTest, ...]:
        segments = self._segments()
        last = 1 if len(self._missing) == 1 else 0
        """One load ends with all fans alike, which goes with the check in the bar."""
        everyday_s = self._setup.plan.everyday_s if self._setup.earlier is None else 0.0
        units = everyday_s / _USUAL_STEP_S
        total = units + sum(s.steps for s in segments) + last + self._check_steps
        now = self._now
        parts: list[PartOfTest] = []
        if units:
            left = everyday_s
            if now is not None and now.stage != "checking":
                left = now.everyday_left_s
            done = 1 - left / everyday_s
            parts.append(
                PartOfTest("Normal use", units / total, done, self.in_everyday)
            )
        begun = now is not None and now.stage not in ("checking", "everyday")
        place = float(self._step)
        if begun and not self._checking:
            passed = (self._clock() - self._step_since) / _USUAL_STEP_S
            if now is not None and now.stage != "cool-down":
                # In steps, so that the page is not drawn anew all the time.
                place += min(math.floor(passed * 20) / 20, _ALMOST)
        before = 0
        for segment in segments:
            done = min(max((place - before) / segment.steps, 0.0), 1.0)
            current = begun and 0 <= place - before < segment.steps
            parts.append(PartOfTest(segment.name, segment.steps / total, done, current))
            before += segment.steps
        tail = last + self._check_steps
        done = min(max((place - before) / tail, 0.0), 1.0)
        if self.result is not None and self.result.checked:
            done = 1.0
        elif self._checking:
            rounds = (self._round - 0.5) / _CHECK_ROUNDS
            done = min(max(rounds, 0.0), _ALMOST)
        current = begun and place >= before
        parts.append(PartOfTest("Check", tail / total, done, current))
        return tuple(parts)

    def _fans(self, *, fahrenheit: bool) -> tuple[CoolingFan, ...]:
        return tuple(
            CoolingFan(
                self._names[fan],
                Message("none", "", self._fan_text(fan, fahrenheit=fahrenheit)),
            )
            for fan in self._setup.plan.fans
        )

    def _fan_text(self, fan: str, *, fahrenheit: bool) -> str:
        now, readings = self._now, self._readings
        found = ""
        if self.result is not None:
            one = finding(self.result, fan, self._spins.get(fan, 0.0))
            found = finding_text(one, fahrenheit=fahrenheit)
        measuring = now is not None and now.fan == fan
        if readings is not None and (measuring or self._checking):
            percent, rpm = readings.percent.get(fan), readings.rpm.get(fan)
            speed = "" if percent is None else f"Now at {percent:.0f}%"
            if speed and rpm is not None:
                speed += f", {rpm:,.0f} RPM"
            if speed:
                return f"{speed}. {found}".strip()
        return found or "Not measured yet."
