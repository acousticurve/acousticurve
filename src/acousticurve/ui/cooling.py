"""The cooling test: what people choose, what runs, and what came of it."""

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from queue import SimpleQueue
from typing import Literal

from ..fancontrol.guards import LIMIT_BELOW_C
from ..fancontrol.maximum import without_entry
from ..fancontrol.model import Fan, Readings, Temperature
from ..measure.cooling import (
    CoolingProgress,
    CoolingTestError,
    GpuTrouble,
    is_about_heat,
)
from ..measure.cooling_model import CoolingResult, CoolingTestPlan
from ..measure.cooling_resume import open_steps
from ..measure.cooling_time import (
    BEFORE_LOAD_S,
    CHECK_LASTS_S,
    CHECK_ROUNDS,
    COOL_DOWN_S,
    FULL_SPEED_S,
    count_steps,
    estimate_range,
    estimate_seconds,
)
from ..measure.cooling_together import speeds_of_one
from ..measure.heat_history import HeatHistory
from ..profile.store import Profile
from .comparison import (
    fit_message,
    fit_notes,
    only_to_look,
    question,
    said_line,
    waits_for_fans,
)
from .cooling_advice import (
    can_rise,
    heat_advice,
    limits_help,
    too_close,
    unconfirmed_advice,
)
from .cooling_limits import LEVELS, PartLimits, lead_of, too_high
from .cooling_results import (
    answer,
    checked_message,
    difference_text,
    ended_early,
    fan_rows,
    few_cores_message,
    is_unconfirmed,
    is_whole,
    may_be_quieter,
    notes,
    spins_from,
    under_load,
    why_not_checked,
    without_new_speeds,
)
from .cooling_running import CoolingHeat, RunningCooling
from .fans import Fans, Found
from .fit import FanFit, Fit
from .gpu import Gpu
from .gpu_help import NOT_SEEN, GpuHelp
from .maximums import ask_for_maximums
from .pages import (
    CoolingPage,
    HeatChart,
    Level,
    LimitRow,
    MaximumQuestion,
    Message,
    Next,
    Option,
    Page,
    StepOfTest,
)
from .results import ended_title, how_it_ended
from .services import CoolingRun, CoolingServices, CoolingSetup, SavedCooling
from .shared_link import SharedLink
from .state import day_text, hours_range_text, isolated, listed, number_of
from .worker import Action, Worker

_LOOK_AT_BATTERY_S = 1.0
_CHARGER = Message(
    "problem",
    "The PC is running on battery.",
    "Connect the charger first. The test takes too long for a battery, and on battery "
    "the PC would not run under full load.",
)
_UNPLUGGED = Message(
    "problem",
    "The PC is running on battery.",
    "Connect the charger, or the results will not be right.",
)
_SAVE_FIRST = Message(
    "problem",
    "Have you changed anything in FanControl?",
    "Save it in FanControl first. Unsaved changes are lost when the test starts.",
)
_SOURCES = {"memory": ("RAM", "Memory"), "drives": ("drives", "Storage")}
"""What a source shows, and its name in FanControl, by what a finding is about."""
_NO_CURVES = Message(
    "problem",
    "This test gives no curves.",
    "It did not measure a separate GPU under load, or it is from before AcoustiCurve "
    "asked for one.",
)
_CURVES_STAY = "Your curves are still there."
_NO_SOUND = "Run the sound test first."
_WHAT_HAPPENS = (
    "Your PC runs under heavy load while AcoustiCurve slows down your fans, together "
    "and one at a time. Then it tries the new speeds together. Your PC gets hot and "
    "loud. Save your work and leave the PC alone."
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Way:
    """The main button, and what it does."""

    next: Next
    leads_to: Page | Literal["begin", "choose", "limits", "look"]
    """Another page, a test, what can be chosen before one, only the limits, or another
    look for the GPU."""


@dataclass(frozen=True)
class CoolingEnded:
    result: CoolingResult | None
    why: str = ""
    """Why it ended early. Empty for a test that ran to its end."""
    trouble: str = ""
    """What went wrong besides, such as that the load did not stop. Not what became of
    the fans."""
    lost: str = ""
    """Why the fans are not back; empty if they are."""
    still: str = ""
    """That a fan does not turn, although the user's settings are back."""
    gpu: GpuTrouble | None = None
    """What was missing of a separate GPU, if that ended the test."""


class Cooling:
    """Belongs to the window's thread, except for work()."""

    def __init__(
        self,
        services: CoolingServices,
        fans: Fans,
        gpu: Gpu,
        inbox: SimpleQueue[Action],
        clock: Callable[[], float],
        today: Callable[[], date],
        sound: Callable[[], Profile | None],
        sound_file: Callable[[], str],
        compared: Callable[[SavedCooling], Fit | None],
        asked: Callable[[SavedCooling], Sequence[FanFit]],
    ) -> None:
        """sound: the sound test that is open, and the name of its file.
        compared: whether the fans of now are those of a result, and asked: those of
        which only people can say so."""
        self._sound_file = sound_file
        self._compared = compared
        self._asked = asked
        self._from_file: SavedCooling | None = None
        """The result as it was loaded. One of this window is not the same any more."""
        self._services = services
        self._fans = fans
        self._gpu = gpu
        self._inbox = inbox
        self._clock = clock
        self._today = today
        self._sound = sound
        self._limits = PartLimits()
        self._lent: PartLimits | None = None
        """Those to go on with, where people chose higher ones: of a test that somebody
        outside asked for, or of a saved one."""
        self._lent_before: PartLimits | None = None
        """The same before the latest test began."""
        self._requested: PartLimits | None = None
        """For the test that begins next."""
        self._full = False
        self._everyday = False
        self._on_battery = False
        self._look_at_battery = 0.0

        self.running: RunningCooling | None = None
        self._run: CoolingRun | None = None
        self._link: SharedLink | None = None
        self._heat: CoolingHeat | None = None
        """Only for the thread of the test."""
        self.result: CoolingResult | None = None
        self._path: Path | None = None
        """Where the result is. While a test runs, only its thread looks here."""
        self._path_before: Path | None = None
        """The same before the latest test began."""
        self._why = ""
        """How the latest test in this window ended, if that was early."""
        self._nothing = False
        """The latest test ended before it measured anything."""
        self._only_check = False
        """The latest test only tries new speeds, so the result that it began with stays
        as it is, in its file as well."""
        self._has_news = False
        """It has measured something that is not in that result. While a test runs, only
        its thread looks here."""
        self._choosing = False
        """People want to begin afresh, although there is a result."""
        self._limits_only = False
        """They change the limits, to check the new speeds again."""
        self._trouble = ""
        self._measured = ""
        self._save_error = ""
        self._chart: RunningCooling | None = None
        """The latest test in this window, which has the temperatures."""

    def load(self, worker: Worker) -> None:
        def loaded(latest: SavedCooling | None) -> None:
            if latest is None or self.result is not None or self.running is not None:
                return
            # Only older versions, which did not save the maximums, kept what people
            # chose nowhere else.
            if not self._limits.is_chosen and latest.result.maximums is None:
                self._limits.remember(latest.result.limits)
            self.open(latest)

        worker.submit(self._services.load_latest, loaded, _logger.warning)

    def open(self, saved: SavedCooling | None) -> None:
        """Work with this one from now on. None without any. Not during a test."""
        self._why = self._trouble = self._save_error = self._measured = ""
        self._choosing = self._limits_only = False
        self._nothing = self._only_check = self._has_news = False
        self._chart = self._lent = None
        self._from_file = saved
        self.result = None if saved is None else saved.result
        self._path = None if saved is None else saved.path
        if saved is None:
            return
        self._lent = self._limits.no_higher_than(saved.result.limits)
        if saved.measured is not None:
            self._measured = f"Measured {day_text(saved.measured, self._today())}"

    # Before a test

    def choose_test(self, key: str) -> None:
        self._full = key == "full"

    def restore_limits(self, level: Level, parts: Mapping[str, int]) -> None:
        """What people chose in an earlier run."""
        self._limits = PartLimits(level, parts)

    @property
    def chosen_limits(self) -> tuple[Level, Mapping[str, int]]:
        """To restore them later."""
        return self._limits.level, self._limits.kept

    def choose_level(self, key: str) -> None:
        level = next((level for level in LEVELS if level == key), None)
        if level is not None:
            self._limits.choose_level(level, self._shown)
            self._lent = None

    def set_limit(self, part: str, degrees: int) -> None:
        self._limits.choose(part, degrees)
        self._limits.settle(self._shown)
        if self._lent is not None:
            self._lent.choose(part, degrees)

    def enter_maximum(self, part: str, degrees: int) -> bool:
        """0 to forget it. False if there is nothing to change."""
        asked = next((q for q in self._questions() if q.part == part), None)
        lead = lead_of(self._shown, part)
        if asked is None or lead is None:
            return False
        maximums = without_entry(self._fans.maximums, lead.entered_for)
        if degrees:
            if not asked.lowest <= degrees <= asked.highest:
                return False
            maximums[lead.entered_for] = degrees
        if maximums == self._fans.maximums:
            return False
        self._fans.maximums = maximums
        self._fans.connect()
        return True

    def _questions(self) -> tuple[MaximumQuestion, ...]:
        return ask_for_maximums(self._shown, fahrenheit=self._fans.fahrenheit)

    def record_everyday(self, wanted: bool) -> None:
        self._everyday = wanted

    def begin_afresh(self) -> None:
        self._choosing = True
        self._nothing = self._limits_only = False

    def change_limits(self) -> None:
        self._choosing = self._limits_only = True
        self._nothing = False

    def left(self) -> None:
        """People went to another page."""
        self._choosing = self._nothing = self._limits_only = False
        self._gpu.left()

    @property
    def file_name(self) -> str:
        """Of the result. Empty if it is not saved, or if there is none."""
        return "" if self._path is None or self.result is None else self._path.name

    @property
    def _loaded(self) -> SavedCooling | None:
        """The result, if it is as it was in its file, and not from this window."""
        saved = self._from_file
        return saved if saved is not None and saved.result is self.result else None

    @property
    def fit(self) -> Fit | None:
        """Whether the result is of the fans of now. None while that is not known."""
        if self.result is None:
            return Fit("fits")
        if (saved := self._loaded) is not None:
            return self._compared(saved)
        # Nobody has to wait or to answer, as the fans were there a moment ago. But they
        # can be others after a sleep, and the sound test can be of other ones.
        of_now = self._compared(SavedCooling(self.result, self._path or Path()))
        if of_now is not None and only_to_look(of_now):
            return of_now
        return Fit("fits", notes=() if of_now is None else of_now.notes)

    def compare(self) -> None:
        """From the start, so that nobody has to wait for it on a page."""
        if (saved := self._loaded) is not None:
            self._compared(saved)

    @property
    def asked(self) -> Sequence[FanFit]:
        """The fans of which only people can say whether they are still the same."""
        saved = self._loaded
        return () if saved is None else self._asked(saved)

    def say_of_fans(
        self, answer: Callable[[SavedCooling, bool], None], *, same: bool
    ) -> None:
        """answer: gets the result that it is about."""
        if (saved := self._loaded) is not None:
            answer(saved, same)

    @property
    def _ends_here(self) -> bool:
        """No test goes on with the result: it would mix two sets of fans."""
        fit = self.fit
        if fit is None or self.result is None:
            return False
        different = fit.answer == "check" and not is_whole(self.result)
        return fit.answer == "test" or different

    @property
    def is_done(self) -> bool:
        result = self.result
        if self.running is not None or result is None:
            return False
        if only_to_look(self.fit):
            return False
        return bool(result.checked) and self._has_curves(result)

    def _has_curves(self, result: CoolingResult) -> bool:
        """The page of the curves shows some for it, confirmed or not."""
        if not is_whole(result) or self.too_high(result):
            return False
        return self._gpu.gives_curves(result)

    @property
    def is_choosing(self) -> bool:
        """Before a test, although there is a result to go back to."""
        return self._choosing and self.result is not None

    def tested_fans(self) -> list[Fan]:
        """Those that FanControl has, and whose sound is known."""
        found, sound = self._fans.found, self._sound()
        if found is None or sound is None:
            return []
        # FanControl can give an identifier to another fan after an update.
        known = {(f.identifier, f.name) for f in sound.fans}
        return [f for f in found.fans if (f.identifier, f.name) in known]

    def _chosen(self) -> list[Fan]:
        return [f for f in self.tested_fans() if self._fans.may_go_on(f.identifier)]

    def _limits_now(self) -> dict[str, float]:
        found = self._fans.found
        return {} if found is None else self._limits_here.by_sensor(found.with_board)

    @property
    def _limits_here(self) -> PartLimits:
        """Those of the test that runs or that the page would go on with."""
        lent = self._lent if self.running is not None or self._goes_on else None
        return lent or self._limits

    def _plan(self, *, full: bool) -> CoolingTestPlan:
        fans = tuple(f.identifier for f in self._chosen())
        everyday_s = CoolingTestPlan.everyday_s if self._everyday else 0.0
        if full:
            return CoolingTestPlan.full(fans, everyday_s)
        return CoolingTestPlan.quick(fans, everyday_s)

    def _why_not_run(self, limits: Mapping[str, float] | None = None) -> str | None:
        """What to do before any cooling test can run. limits: if not the page's."""
        if (waits := self._fans.why_not_ready()) is not None:
            return waits
        if self._battery():
            return "Connect the charger first."
        obstacle = self._fans.obstacle(self._limits_now() if limits is None else limits)
        return None if obstacle is None else obstacle.note

    def _battery(self) -> bool:
        now = self._clock()
        if now >= self._look_at_battery:
            self._look_at_battery = now + _LOOK_AT_BATTERY_S
            self._on_battery = self._services.on_battery()
        return self._on_battery

    def _limits_page(self, result: CoolingResult) -> CoolingPage:
        then = "The test goes on from there."
        if is_whole(result):
            then = "Only the new speeds are calculated and tried again."
            if result.checked:
                then += " You can create curves again after that."
        space = difference_text(LIMIT_BELOW_C, fahrenheit=self._fans.fahrenheit)
        warning = _CHARGER
        if not self._battery():
            warning = self._fans.warning(self._limits_now())
        question, gpu = self._gpu.question()
        return CoolingPage(
            state="before",
            title="Change your temperature limits",
            text=f"What was measured of each fan stays. {then} If the maximum of the "
            f"CPU or GPU is known, the highest limit is {space} below the maximum.",
            next=self._way_with_limits(result).next,
            messages=(_SAVE_FIRST,) if warning is None else (warning, _SAVE_FIRST),
            levels=self._levels(),
            maximums=self._questions(),
            limits=self._limit_rows(),
            question=question,
            gpu=gpu,
        )

    def _levels(self) -> tuple[Option, ...]:
        limits = self._limits_here
        return limits.options(self._shown, fahrenheit=self._fans.fahrenheit)

    def _limit_rows(self, limits: PartLimits | None = None) -> tuple[LimitRow, ...]:
        """limits: if not the page's."""
        found = self._fans.found
        if found is None:
            return ()
        return (limits or self._limits_here).rows(
            found.with_board, self._fans.readings, fahrenheit=self._fans.fahrenheit
        )

    def _before(self) -> CoolingPage:
        fans = self._chosen()
        limits_only = self._limits_only and self.result is not None
        # Kept while FanControl restarts, when it shows no fans.
        if (fans or limits_only or self._fans.found is None) and (
            help := self._gpu.help()
        ) is not None:
            return self._gpu_page(help)
        if self._limits_only and self.result is not None:
            return self._limits_page(self.result)
        warning = self._fans.warning(self._limits_now())
        if self._battery():
            warning = _CHARGER
        off = self._sources_off() if fans else None
        messages = [m for m in (warning, off, _SAVE_FIRST if fans else None) if m]
        question, gpu = self._gpu.question() if fans else (None, "")
        plan = self._plan(full=self._full)
        spins = self._spins()
        held = any(spins.get(f, 0.0) > _slowest(plan) for f in plan.fans)
        return CoolingPage(
            state="before",
            title="Measure how well each fan cools",
            text=_WHAT_HAPPENS,
            next=self._way_before(fans).next,
            messages=tuple(messages),
            tests=self._tests() if fans else (),
            levels=self._levels() if fans else (),
            maximums=self._questions() if fans else (),
            limits=self._limit_rows() if fans else (),
            everyday=self._everyday,
            steps=_steps(plan, [f.name for f in fans], held=held) if fans else (),
            fans_text=self._about_fans(fans),
            question=question,
            gpu=gpu,
            sensors=self._gpu.sensors() if fans else (),
        )

    def _sources_off(self) -> Message | None:
        """Many PCs have no sensor there. If only the source is off, that is easy to
        change."""
        found = self._fans.found
        if found is None:
            return None
        off = [
            _SOURCES[finding.about]
            for finding in found.findings
            if finding.about in _SOURCES and finding.cannot == "protect"
        ]
        if not off:
            return None
        parts, sources = (listed([one[i] for one in off]) for i in (0, 1))
        return Message(
            "unknown",
            f"FanControl is not set to read your {parts}.",
            f"To have the new curves take your {parts} into account, turn on {sources} "
            "in FanControl's settings and restart FanControl. You can also start "
            "without that.",
        )

    def _spins(self) -> dict[str, float]:
        """The slowest speed at which each fan surely spins."""
        sound = self._sound()
        return {} if sound is None else spins_from(sound)

    def _gpu_page(self, help: GpuHelp) -> CoolingPage:
        still = self._gpu.still_missing()
        question, answer = self._gpu.question()
        return CoolingPage(
            state="before",
            title=help.title,
            text=help.text,
            next=self._gpu_way().next,
            messages=help.messages if still is None else (still, *help.messages),
            steps=help.steps,
            steps_title="What to do",
            question=question,
            gpu=answer,
            sensors=self._gpu.sensors(),
            explained_in=help.explained_in,
        )

    def _gpu_way(self) -> Way:
        """While something about a separate GPU keeps every test from starting."""
        label = "Start the cooling test"
        match self._gpu.missing():
            case "looking":
                note = self._fans.why_not_ready() or "Looking for your GPU..."
                return Way(Next(label, note, enabled=False), "begin")
            case "answer":
                note = "Answer the question about your GPU first."
                return Way(Next(label, note, enabled=False), "begin")
            case _:
                checks = self._gpu.is_checking
                note = "Checking..." if checks else self._fans.why_not_ready() or ""
                return Way(Next("Check again", note, enabled=not checks), "look")

    def _way_before(self, fans: Sequence[Fan]) -> Way:
        sound = self._sound()
        if sound is None or not sound.fans:
            return Way(Next("Go to the sound test", _NO_SOUND), "test")
        if self._fans.found is not None and not fans:
            tested = [f.identifier for f in self.tested_fans()]
            if not tested:
                why = "FanControl no longer shows the fans of your sound test."
                return Way(Next("Go to the sound test", why), "test")
            why = self._fans.why_not_go_on(tested, elsewhere=True)
            return Way(Next("Go to the Fans page", why), "fans")
        if self._gpu.missing():
            return self._gpu_way()
        waits = self._why_not_run()
        time_text = hours_range_text(estimate_range(self._plan(full=self._full)))
        note = waits or _capital(time_text)
        return Way(Next("Start the cooling test", note, waits is None), "begin")

    def _tests(self) -> tuple[Option, ...]:
        """Without normal use, which has its own line."""
        return tuple(
            Option(
                key,
                name,
                text,
                (_capital(hours_range_text(estimate_range(self._plan(full=full)))),),
                self._full == full,
                tag,
            )
            for key, name, tag, full, text in (
                (
                    "quick",
                    "Quick",
                    "Recommended",
                    False,
                    "CPU, GPU and RAM under load together.",
                ),
                (
                    "full",
                    "Full",
                    "",
                    True,
                    (
                        "Separate loads and more fan speeds. More exact about which "
                        "part needs which fan."
                    ),
                ),
            )
        )

    def _about_fans(self, fans: Sequence[Fan]) -> str:
        found = self._fans.found
        if found is None or not fans:
            return ""
        chosen = {f.identifier for f in fans}
        others = [isolated(f.name) for f in found.fans if f.identifier not in chosen]
        text = f"In the test: {listed([isolated(f.name) for f in fans])}."
        if others:
            text += (
                f" Not in the test: {listed(others)}. Only selected fans with a "
                "finished sound test are."
            )
        return text

    # A test

    def setup(self) -> CoolingSetup | None:
        """For the test that the main button of the page starts; None if it cannot."""
        sound = self._sound()
        if sound is None or self._gpu.missing() or self._why_not_run() is not None:
            return None
        limits, air = self._limits_now(), self._fans.air_cooled
        gpu = self._gpu.separate
        if self._goes_on and self.result is not None:
            if self._waiting() or self._ends_here:
                return None
            if waits_for_fans(self.fit, self.asked):
                return None
            plan = self.result.plan
            earlier = self.result
            if is_whole(earlier):
                # Else there would be nothing left to do.
                earlier = replace(earlier, checks=(), checked={})
            return CoolingSetup(
                plan, limits, sound, earlier, air, gpu, self._sound_file()
            )
        if not (plan := self._plan(full=self._full)).fans:
            return None
        return CoolingSetup(
            plan,
            limits,
            sound,
            air_cooled=air,
            has_gpu=gpu,
            sound_file=self._sound_file(),
        )

    def setup_for(
        self, fans: Sequence[str], limits_c: Mapping[str, int], *, full: bool
    ) -> CoolingSetup | None:
        """For a new test that somebody asks for from outside of the page. None if there
        is nothing to test.

        limits_c: by part, for those that are to stay cooler than on the page.
        """
        sound, found = self._sound(), self._fans.found
        chosen = tuple(f.identifier for f in self._chosen() if f.identifier in fans)
        if sound is None or found is None or not chosen:
            return None
        limits = self._limits.lowered(limits_c, found.with_board)
        return CoolingSetup(
            replace(self._plan(full=full), fans=chosen),
            limits.by_sensor(found.with_board),
            sound,
            air_cooled=self._fans.air_cooled,
            has_gpu=self._gpu.separate,
            sound_file=self._sound_file(),
        )

    def why_not_start(self, setup: CoolingSetup | None) -> str:
        """What to do before this new test can start. Empty if it can."""
        sound = self._sound()
        if sound is None or not sound.fans:
            return _NO_SOUND
        if missing := self._gpu.missing():
            return NOT_SEEN.get(missing) or self._gpu_way().next.note
        if setup is None:
            return self._way_before(()).next.note
        return self._why_not_run(setup.limits) or ""

    def before(self, setup: CoolingSetup, limits_c: Mapping[str, int]) -> CoolingPage:
        """What this new test does. limits_c: as for setup_for."""
        found = self._fans.found
        spins = self._spins()
        limits: tuple[LimitRow, ...] = ()
        if found is not None:
            limits = self._limits.lowered(limits_c, found.with_board).rows(
                found.with_board,
                self._fans.readings,
                fahrenheit=self._fans.fahrenheit,
            )
        names = [f.name for f in self._chosen() if f.identifier in setup.plan.fans]
        held = any(spins.get(f, 0.0) > _slowest(setup.plan) for f in setup.plan.fans)
        return CoolingPage(
            state="before",
            title="Start the cooling test",
            text=_WHAT_HAPPENS,
            next=Next(
                "Start the cooling test",
                _capital(hours_range_text(estimate_range(setup.plan))),
            ),
            messages=tuple(m for m in (self._sources_off(), _SAVE_FIRST) if m),
            limits=limits,
            steps=_steps(setup.plan, names, held=held),
        )

    def fans_for_test(self) -> tuple[str, ...]:
        return tuple(f.identifier for f in self._chosen())

    def limit_rows(self) -> tuple[LimitRow, ...]:
        """For a new test, or those of the one that runs."""
        return self._limit_rows(None if self.running is not None else self._limits)

    def take_over(self, limits_c: Mapping[str, int], *, full: bool) -> None:
        """People have accepted a test like this. Its limits count until it is done,
        and are not what people chose."""
        if self._fans.found is not None:
            now = self._fans.found.with_board
            self._requested = self._limits.lowered(limits_c, now)
        self._full = full

    @property
    def _goes_on(self) -> bool:
        """The page shows a result, and a test would go on with it."""
        begins = self._choosing and not self._limits_only
        nothing = self._nothing and not self._only_check
        return self.result is not None and not begins and not nothing

    def _waiting(self) -> list[str]:
        """Fans of the earlier test that could be a pump for all that is known."""
        if self.result is None:
            return []
        return [f for f in self.result.plan.fans if not self._fans.may_go_on(f)]

    def begin(self, setup: CoolingSetup, found: Found, link: SharedLink) -> None:
        names = {f.identifier: f.name for f in found.fans}
        self._path_before, self._lent_before = self._path, self._lent
        self._only_check = setup.earlier is not None and is_whole(setup.earlier)
        self._has_news = not self._only_check
        if setup.earlier is not None:
            names = {**setup.earlier.fans, **names}
            confirmed = self.result is not None and bool(self.result.checked)
            if self._only_check and (confirmed or not ended_early(setup.earlier)):
                # Else the test goes on where it was stopped.
                self._path = None
        else:
            self._path = None
            own = setup.limits == self._limits.by_sensor(found.with_board)
            self._lent = None if own else self._requested
        self._requested = None
        self._why = self._save_error = ""
        if not self._only_check:
            self._measured = ""
        self._nothing = self._choosing = self._limits_only = False
        self._trouble = ""
        self.running = self._chart = RunningCooling(
            setup, names, found.with_board, self._clock
        )
        self._run = self._services.prepare_test(link, setup)
        tested = listed([names.get(fan, fan) for fan in setup.plan.fans])
        _logger.info("Cooling test of %s, limits %s", tested, dict(setup.limits))
        self._link = link
        self._heat = CoolingHeat(found.with_board, names, self._clock)

    def progressed(self, now: CoolingProgress) -> None:
        if self.running is not None:
            self.running.add(now)

    def work(
        self,
        progressed: Callable[[CoolingProgress], None],
        cancelled: threading.Event,
    ) -> CoolingEnded:
        """The whole test, on the worker's thread."""
        run, running, link, heat = self._run, self.running, self._link, self._heat
        assert run is not None and running is not None
        assert link is not None and heat is not None

        def told(now: CoolingProgress) -> None:
            heat.told(now)
            self._show_heat(heat.history())
            progressed(now)

        def keep(result: CoolingResult) -> None:
            self._has_news = True
            self._keep(running, result)

        try:
            ended = CoolingEnded(run.run(told, cancelled, keep))
        except CoolingTestError as error:
            # What became of the fans has its own place on the page.
            rest = str(error)
            for known in (link.lost, error.still, error.ended):
                rest = rest.replace(known, "", 1) if known else rest
            ended = CoolingEnded(
                error.result, error.ended, " ".join(rest.split()), gpu=error.gpu
            )
        except Exception as error:
            _logger.exception("the cooling test failed")
            ended = CoolingEnded(
                None, f"The test stopped because of an error: {error}."
            )
        link.make_sure()
        if (result := ended.result) is not None:
            result = replace(result, sound_file=running.sound_file)
            # Of a check, only what it tried together is new.
            self._has_news = self._has_news or bool(result.checks)
            if self._has_news:
                try:
                    self._keep(running, result)
                except OSError as error:
                    _logger.warning("The cooling test could not be saved: %s", error)
        return replace(ended, result=result, lost=link.lost, still=link.still)

    def _keep(self, running: RunningCooling, result: CoolingResult) -> None:
        """On the thread of the test: a crash of the window then loses nothing."""
        result = replace(result, sound_file=running.sound_file)
        error = ""
        try:
            self._path = self._services.save(result, self._path)
        except OSError as failed:
            error = str(failed)
            raise
        finally:
            path = self._path

            def show() -> None:
                running.measured(result)
                self.result = result
                self._save_error = error
                self._measured = "" if path is None else "Measured today"

            self._inbox.put(show)

    def take_down(self, readings: Readings) -> None:
        """On the thread of the test."""
        if self._heat is not None and (new := self._heat.read(readings)) is not None:
            self._show_heat(new)

    def _show_heat(self, history: HeatHistory) -> None:
        def show() -> None:
            if self.running is not None:
                self.running.show_heat(history)

        self._inbox.put(show)

    def read(self, readings: Readings) -> None:
        if self.running is not None:
            self.running.show(readings)

    def skip_everyday(self) -> None:
        if self._run is not None and self.running is not None:
            self._run.skip_everyday()

    def ended(self, ended: CoolingEnded) -> None:
        running, self.running, self._run = self.running, None, None
        _logger.info(
            "The cooling test ended: %s%s",
            " ".join(t for t in (ended.why, ended.trouble) if t)
            or "finished normally.",
            "" if not ended.lost else " The fan settings are not restored.",
        )
        self._why, self._trouble = ended.why, ended.trouble
        self._gpu.refused(ended.gpu)
        if not self._has_news:
            self._path = self._path_before
            has_curves = self.result is not None and self._has_curves(self.result)
            if ended.result is not None:
                self._why = ended.why or why_not_checked(ended.result)
                has_curves = has_curves and not without_new_speeds(ended.result)
            # Else there is no more to say than what the page says of the result.
            self._nothing = has_curves or (
                self.result is not None and bool(self.result.checked)
            )
        elif ended.result is not None:
            self.result = ended.result
        elif running is not None and running.result is not None:
            # From before a stop, or saved after a step before something broke.
            self.result = running.result
        else:
            self._nothing = True
            self._path, self._lent = self._path_before, self._lent_before

    # The page

    def page(
        self, *, stopping: bool, about_fans: Message | None, back: str, still: str
    ) -> CoolingPage:
        """about_fans: that they are not back, or came back late. back: what to say if
        there is nothing of that kind. still: that one stands still in normal use."""
        if self.running is not None:
            page = self.running.page(
                stopping=stopping, fahrenheit=self._fans.fahrenheit
            )
            messages = page.messages
            if still and page.can_skip:
                messages = (Message("problem", "", still), *messages)
            if self._battery() and not page.stopping:
                messages = (_UNPLUGGED, *messages)
            return replace(page, messages=messages)
        if self._nothing:
            page = self._nothing_page(about_fans, back)
        elif self.result is None or self._choosing:
            page = self._before()
        else:
            page = self._after(self.result, about_fans, back)
        begins = self._goes_on and self.way().leads_to == "begin"
        return replace(
            page,
            same_fans=question(self.asked, page.next),
            said_same=said_line(self.fit, self._today()) if begins else "",
        )

    def _nothing_page(self, about_fans: Message | None, back: str) -> CoolingPage:
        messages: list[Message] = [] if about_fans is None else [about_fans]
        result = self.result if self._only_check else None
        messages += how_it_ended(self._with_advice(self._why, result), back=back)
        text = "Nothing was measured."
        if result is not None:
            text = "No new speeds were measured, so your earlier result stays."
            if about_fans_now := self._about_fans_now(result):
                messages.append(about_fans_now)
            if self._has_curves(result) and not only_to_look(self.fit):
                messages.append(_curves_stay(result))
            messages += self.too_high(result)
        if self._trouble:
            messages.append(Message("problem", "", self._trouble))
        return CoolingPage(
            state="after",
            title=ended_title(self._why),
            text=text,
            next=self._way_from_nothing().next,
            messages=tuple(messages),
            can_change_limits=result is not None and self.can_change_limits(result),
        )

    def _after(
        self, result: CoolingResult, about_fans: Message | None, back: str
    ) -> CoolingPage:
        fahrenheit = self._fans.fahrenheit
        messages: list[Message] = [] if about_fans is None else [about_fans]
        why = self._why or ended_early(result)
        whole = is_whole(result)
        if why and not (whole and result.checked):
            title, text = ended_title(why), ""
            said = self._with_advice(why, result)
            messages += how_it_ended(said, back=back if self._why else "")
        elif not whole:
            title, text = "The test is not finished", ""
        else:
            title, text = answer(result, fahrenheit=fahrenheit)
        if self._trouble:
            messages.append(Message("problem", "", self._trouble))
        if whole:
            advice = unconfirmed_advice(result, self._shown, fahrenheit=fahrenheit)
            messages.append(
                checked_message(result, fahrenheit=fahrenheit, advice=advice)
            )
        if self._save_error:
            messages.append(
                Message("problem", "This result could not be saved.", self._save_error)
            )
        if about_few := few_cores_message(result, fahrenheit=fahrenheit):
            messages.append(about_few)
        again = "Test again" if whole and result.checked else "Start again"
        if not self._gpu.gives_curves(result):
            messages.insert(0, _NO_CURVES)
            again = ""  # that is what the main button does
        if self._ends_here:
            again = ""
        messages[:0] = self.too_high(result)
        if about_fans_now := self._about_fans_now(result):
            messages.insert(0, about_fans_now)
        messages += fit_notes(self.fit)
        heat_title, heat = under_load(result, fahrenheit=fahrenheit)
        way = self._way_after(result)
        if way.leads_to == "begin":
            messages += self.own_limits(result)
        return CoolingPage(
            state="after",
            title=title,
            text=text,
            next=way.next,
            messages=tuple(messages),
            fans=fan_rows(result, fahrenheit=fahrenheit, spins=self._spins()),
            again=again,
            can_change_limits=self._can_change_limits(result, way),
            notes=notes(result, fahrenheit=fahrenheit),
            heat=heat,
            heat_title=heat_title,
            measured=self._measured,
        )

    def _about_fans_now(self, result: CoolingResult) -> Message | None:
        return fit_message(self.fit, finished=is_whole(result))

    def _can_change_limits(self, result: CoolingResult, way: Way) -> bool:
        """Beside the main button."""
        return way.leads_to != "limits" and self.can_change_limits(result)

    def can_change_limits(self, result: CoolingResult) -> bool:
        if self._fans.found is None or self._sound() is None or self._ends_here:
            return False
        return self._gpu.gives_curves(result)

    def too_high(self, result: CoolingResult) -> tuple[Message, ...]:
        """No curves come from a limit that is too close to the maximum. It can be known
        only since that test, or people have corrected or removed it."""
        found = too_high(result.limits, self._shown, result.maximums)
        messages: list[Message] = []
        if parts := found.maximum_is_lower:
            named = listed(["drive" if p == "Drive" else p for p in parts])
            messages.append(
                Message(
                    "problem",
                    f"The limit of your {named} was too high in this test.",
                    "The maximum temperature is lower than AcoustiCurve knew then. The "
                    "new speeds have to be checked again with a lower limit.",
                )
            )
        if parts := found.maximum_is_unknown:
            messages.append(
                Message(
                    "problem",
                    f"The limit of your {listed(parts)} is too high as long as its "
                    "maximum is not known.",
                    "The maximum was known in this test, but it is not now. If you "
                    "can, enter it under Change the limits. Otherwise the new speeds "
                    "have to be checked again with a lower limit.",
                )
            )
        return tuple(messages)

    def own_limits(self, result: CoolingResult) -> tuple[Message, ...]:
        """With which this test would go on, if they are not those that people chose."""
        own, now = self._limit_rows(self._limits), self._limit_rows(self._lent)
        if [row.degrees for row in own] == [row.degrees for row in now]:
            return ()
        does = "The new speeds are checked" if is_whole(result) else "The test goes on"
        limits = ", ".join(f"{row.part} {row.text}" for row in now if row.degrees)
        return (
            Message(
                "unknown",
                f"{does} with these limits: {limits}.",
                "This test began with lower limits than your own. If you want higher "
                "ones, press Change the limits on the Cooling test page.",
            ),
        )

    @property
    def _shown(self) -> Sequence[Temperature]:
        return () if self._fans.found is None else self._fans.found.with_board

    def _rises(self, why: str, result: CoolingResult | None) -> bool | None:
        """Whether a higher limit can help after a test that ended for this reason."""
        names = {t.identifier: t.name for t in self._shown}
        limits = self._limits_now()
        if result is not None:
            names, limits = dict(result.names), dict(result.limits)
        return can_rise(too_close(why, names), limits, self._shown)

    def _with_advice(self, why: str, result: CoolingResult | None) -> str:
        if not is_about_heat(why):
            return why
        return f"{why} {heat_advice(self._rises(why, result))}"

    def way(self) -> Way:
        """What the main button does now, while no test runs."""
        if self._nothing:
            return self._way_from_nothing()
        if self._limits_only and self.result is not None:
            return self._way_with_limits(self.result)
        if self.result is None or self._choosing:
            return self._way_before(self._chosen())
        return self._way_after(self.result)

    def _way_from_nothing(self) -> Way:
        if self._only_check and self.result is not None:
            if self._has_curves(self.result) and not only_to_look(self.fit):
                return Way(Next("Back to your curves"), "curves")
            return self._way_after(self.result)
        if (why := self._fans.why_not_ready()) is not None:
            return Way(Next("Go to the Start page", why), "start")
        if self._gpu.help() is not None:
            return Way(Next("Show what to do"), "choose")
        return Way(Next("Start again"), "choose")

    def _way_with_limits(self, result: CoolingResult) -> Way:
        """From the page with only the limits."""
        if self._gpu.missing():
            return self._gpu_way()
        return self._way_to_go_on(result)

    def _way_after(self, result: CoolingResult) -> Way:
        if not self._gpu.gives_curves(result):
            return Way(Next("Start a new test"), "choose")
        whole = is_whole(result)
        if self._ends_here:
            return Way(Next("Start a new test"), "choose")
        if self._sound() is None:
            why = "The sound test of this cooling test is not known."
            return Way(Next("Go to the sound test", why), "test")
        if only_to_look(self.fit):
            return self.way_to_check(result)
        if self.too_high(result):
            return self._way_to_go_on(result)
        if whole and result.checked:
            if may_be_quieter(result) and self._fans.why_not_ready() is None:
                return self._way_to_go_on(result)
            return Way(Next("Create curves"), "curves")
        if (why := self._fans.why_not_ready()) is not None:
            return Way(Next("Go to the Start page", why), "start")
        why = self._why or ended_early(result)
        if self._rises(why, result) or limits_help(result, self._shown):
            return Way(Next("Change the limits"), "limits")
        return self._way_to_go_on(result)

    def _way_to_go_on(self, result: CoolingResult) -> Way:
        if waiting := self._waiting():
            why = self._fans.why_not_go_on(waiting, elsewhere=True)
            return Way(Next("Go to the Fans page", why), "fans")
        missing = self._gpu.missing()
        if missing in NOT_SEEN:
            return Way(Next("Show what to do", NOT_SEEN[missing]), "limits")
        if missing == "answer":
            why = "Answer the question about your GPU first."
            return Way(Next("Show the question", why), "limits")
        label = "Continue the test"
        if is_whole(result):
            again = is_unconfirmed(result) and not self._limits_only
            label = "Check again" if again else "Check the new speeds"
        time_text = hours_range_text(estimate_range(result.plan, result))
        waits = self._why_not_run()
        if missing == "looking":
            waits = waits or "Looking for your GPU..."
        waits = waits or waits_for_fans(self.fit, self.asked) or None
        note = waits or _capital(time_text)
        return Way(Next(label, note, waits is None), "begin")

    def way_to_check(self, result: CoolingResult) -> Way:
        """The same from the page of the curves: trying their speeds together."""
        unchecked = replace(result, checks=(), checked={})
        return self._way_to_go_on(unchecked)

    def temperatures(self) -> HeatChart | None:
        """Of the test in this window."""
        if self._chart is None or self._choosing:
            return None
        live = self.running is not None
        chart = self._chart.temperatures(fahrenheit=self._fans.fahrenheit, live=live)
        return chart if live or chart.lines else None


def _curves_stay(result: CoolingResult) -> Message:
    if result.checked:
        return Message("good", _CURVES_STAY, "The check has not changed them.")
    missing = "have not been tried together under load yet"
    if result.checks or is_unconfirmed(result):
        missing = "are not confirmed yet"
    return Message(
        "good",
        _CURVES_STAY,
        f"Their speeds {missing}. You can save the curves once a check has confirmed "
        "them.",
    )


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _slowest(plan: CoolingTestPlan) -> float:
    return min(slowest for slowest, _ in speeds_of_one(plan))


def _steps(
    plan: CoolingTestPlan, fans: Sequence[str], *, held: bool
) -> tuple[StepOfTest, ...]:
    """held: one of the fans may not spin at all of the speeds."""
    missing = open_steps(plan, None)
    warm_ups_s = len(missing) * (COOL_DOWN_S + BEFORE_LOAD_S)
    alone_s = estimate_seconds(plan, check=False)
    check_s = estimate_seconds(plan) - alone_s
    longest_check_s = CHECK_ROUNDS * len(plan.loads) * (CHECK_LASTS_S + FULL_SPEED_S)
    step_s = (alone_s - warm_ups_s) / max(1, count_steps(plan, missing))
    speeds = [
        f"{fastest:g}%" if slowest == fastest else f"{slowest:g} to {fastest:g}%"
        for slowest, fastest in speeds_of_one(plan)
    ]
    each = f"{number_of(round(step_s / 60), 'minute')} each"
    loads = "CPU, GPU and RAM together"
    if len(plan.loads) > 1:
        loads = "first the CPU, then the GPU, then both with the RAM"
    names = listed([isolated(name) for name in fans])
    others = " The other fans in the test stay at 100%." if len(fans) > 1 else ""
    if plan.slows_together:
        others = " The less room there is below your limits, the faster the others run."
    if held:
        others += " No fan runs slower than the sound test found it spinning."
    steps = [
        StepOfTest(
            "All fans in the test run at 100%",
            f"Once the PC has cooled down, it gets its load: {loads}.",
            number_of(round((COOL_DOWN_S + BEFORE_LOAD_S + step_s) / 60), "minute"),
        ),
        StepOfTest(
            "One fan at a time runs slower",
            f"{names}, at {listed(speeds)}.{others}",
            each,
        ),
        StepOfTest(
            "The new speeds are tried together",
            "AcoustiCurve calculates the quietest speeds with which no part gets "
            "warmer than its limit, and checks them under the same load.",
            hours_range_text((check_s, longest_check_s)).removeprefix("about "),
        ),
        StepOfTest(
            "Your fan settings are restored",
            "The same happens if you stop the test or AcoustiCurve closes.",
            "15 seconds",
        ),
    ]
    if plan.slows_together:
        shared = listed([f"{p:g}%" for p in sorted(plan.shared, reverse=True)])
        steps.insert(
            1,
            StepOfTest(
                "All fans in the test run slower",
                f"First at {shared.replace(' and ', ', then at ')}, as long as every "
                "part has room up to its limit. Fans can make up for each "
                "other at 100%.",
                each,
            ),
        )
    if plan.everyday_s:
        steps.insert(
            0,
            StepOfTest(
                "You use your PC as usual",
                "Your fans stay on your own settings while AcoustiCurve records the "
                "temperatures.",
                number_of(round(plan.everyday_s / 60), "minute"),
            ),
        )
    return tuple(steps)
