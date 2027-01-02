"""All that the window does, without drawing any of it.

Every method and attribute here belongs to the window's own thread. Slow work goes to a
worker, and what follows from it waits for the next pump().
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from queue import SimpleQueue

from ..assistant.desk import Desk
from ..fancontrol.model import Fan, FanControlError, FanLink, Readings
from ..fancontrol.options import is_drive
from ..measure.cooling import CoolingProgress
from ..measure.cooling_model import CoolingResult
from ..measure.heat_history import HeatHistory
from ..measure.model import (
    HeardBefore,
    MicrophoneKind,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
    Wish,
)
from ..measure.soundtest import CheckedPlace, estimate_range, fan_shares
from ..profile.store import Profile
from ..sensors.export import Period
from ..settings import Settings, UpdateState, load_settings, save_settings
from ..units import TemperatureUnit
from .card import cards
from .checking import LiveCheck
from .comparison import Comparison, fit_message
from .cooling import Cooling, CoolingEnded
from .cooling_running import LOST
from .curves import Curves
from .fans import Fans, Found
from .fit import Fit
from .gpu import Gpu
from .heat_chart import heat_chart, spoken_whole
from .microphones import Microphones
from .pages import (
    CheckChart,
    CheckNow,
    Colours,
    CoolingPage,
    CurvesPage,
    FanPage,
    FansPage,
    FansStatus,
    GpuAnswer,
    HeatChart,
    LimitRow,
    LivePage,
    Message,
    MicrophonePage,
    Next,
    OpenedLine,
    Page,
    PositionCheck,
    RailStep,
    RecordingPage,
    ReportPanel,
    ResultsPage,
    SavedPage,
    SharePanel,
    SoundCurves,
    SoundTestPage,
    StartPage,
    StepOfTest,
    UpdatePanel,
    Water,
)
from .position import Heard, Position
from .recording import Recording
from .report import Report
from .results import (
    back_text,
    ended_title,
    fan_page,
    how_it_ended,
    not_together,
    results_page,
    sound_curves,
    split_reason,
)
from .running import RunningTest
from .saved import Opened, Saved
from .services import (
    CoolingSetup,
    ProposedCurves,
    SavedCooling,
    SavedCurves,
    SavedResult,
    Services,
)
from .shared_link import SharedLink
from .state import listed, number_of, range_text
from .updates import Updates
from .worker import Action, Worker

_PATIENCE_S = 5.0
"""For a microphone or FanControl that hangs while the window closes."""
_CHECK_TOGETHER = "Check fans together"
_PAIRS_NAMED = 3
_AT_ONCE_S = 1.0
"""How long the window stands still for the fans to come back."""
_SAVING_S = 30.0
_NOT_URGENT_S = 10.0

_SLEPT_S = 30.0
"""Without a look at the clock, which goes on while Windows sleeps."""
_SAME_PLACE = Message(
    "unknown",
    "Are the microphone's position and input volume still the same?",
    "If so, the test does not check the position again.",
)

_FIND, _QUIET = "Find the hum", "Make it quiet"
_STEPS: tuple[tuple[Page, str, str], ...] = (
    ("start", "Start", _FIND),
    ("fans", "Fans", _FIND),
    ("microphone", "Microphone", _FIND),
    ("test", "Sound test", _FIND),
    ("results", "Results", _FIND),
    ("cooling", "Cooling test", _QUIET),
    ("curves", "Curves", _QUIET),
)
_PATH = [page for page, _, _ in _STEPS]
_NAMES = {page: name for page, name, _ in _STEPS}
_ASIDE: tuple[Page, ...] = ("live", "recording", "saved", "settings")
"""Not on the path. They lead back to where people came from."""
_HELPER = (
    "AcoustiCurve keeps trying while this window is open. A "
    "background helper also keeps trying for about 10 minutes, "
    "even after you close the window."
)
_AFTER_A_RESTART = (
    "If the PC restarts during a test, open AcoustiCurve again "
    "to restore your fan settings."
)

_logger = logging.getLogger(__name__)


class _File:
    """Where a result is saved, once it is. Only the worker that saves looks here."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path


@dataclass(frozen=True)
class _Ended:
    """How a sound test ended. No text means that finished normally."""

    result: SoundTestResult | None
    text: str = ""
    fans_back: bool = True
    by_microphone: bool = False
    still: str = ""
    """That a fan does not turn, although the user's settings are back."""
    place: CheckedPlace | None = None
    """Of a check of the microphone's position, which has no result."""


@dataclass(frozen=True)
class _HeardWith:
    """What the latest start of a test or check learnt, and all that must not change
    before another one goes on from it."""

    heard: HeardBefore
    found: Found
    """Another one with each connection to FanControl."""
    fans: tuple[str, ...]
    microphone: tuple[object, ...]


class Session:
    """Satisfies Pages."""

    def __init__(
        self,
        services: Services,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = date.today,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._services = services
        self._clock = clock
        self._today = today
        self._inbox: SimpleQueue[Action] = SimpleQueue()
        self._fan_worker = Worker("fancontrol", self._inbox)
        self._file_worker = Worker("files", self._inbox)
        self._microphones = Microphones(services, self._inbox)
        self._fans = Fans(services.connect, self._fan_worker, clock)
        self._report = Report(services, self._file_worker, today)
        self._recording = Recording(
            services.recorder, self._inbox, today, services.style_of_this_pc
        )
        self._gpu = Gpu(services.cooling.look_for_gpu, self._fans, self._inbox)
        self._comparison = Comparison(services.cooling.fit, self._fans, clock)
        self._cooling = Cooling(
            services.cooling,
            self._fans,
            self._gpu,
            self._inbox,
            clock,
            today,
            self._sound_profile,
            self._sound_file,
            self._compared,
            self._comparison.asked,
        )
        self._curves = Curves(
            services.cooling,
            self._fans,
            self._fan_worker,
            self._sound_profile,
            lambda: self._cooling.result,
            self._cooling.way_to_check,
            self._gpu,
            self._cooling.too_high,
            self._cooling.own_limits,
            self._cooling.can_change_limits,
            self._files,
            lambda: self._cooling.fit,
            lambda: self._cooling.asked,
            today,
        )
        self._kept = Saved(
            services.library,
            self._file_worker,
            self._fans,
            self._comparison,
            self._curves,
            today,
            self._files,
            lambda: self._cooling.fit,
            lambda: self._cooling.asked,
            self._open,
            self._why_busy,
        )
        """Everything that is saved."""
        self._settings = Settings()
        self._updates = Updates(
            services.look_for_update, self._inbox, clock, now, self._keep_updates
        )

        self.page: Page = "start"
        self._came_from: Page = "start"
        self._fan_shown = 0
        self._resuming = False
        self._checking = False
        """Going on means only to listen to the pairs that are left."""
        self._apart: tuple[SoundTestResult, list[str]] | None = None
        """The pairs that were not listened to, and the result that they are of."""
        self._not_checked = ""
        """Why a check of the pairs alone ended early."""
        self.problem: str | None = None
        self.closing = False

        self._test: RunningTest | None = None
        self._position = Position()
        """The check of the microphone's position alone."""
        self._heard: _HeardWith | None = None
        self._asks_place = False
        """Whether the microphone is still where it was then."""
        self._pumped_at = clock()
        self._stopping = False
        self._wishes: SimpleQueue[Wish] = SimpleQueue()
        self._cancelled = threading.Event()
        self._given_back = threading.Event()
        self._link: SharedLink | None = None
        """Of the test that runs, or of the latest one."""
        self._just_ended = False
        """The result is from a test in this window."""
        self._nothing: _Ended | None = None
        """The latest test ended before it recorded anything, and people have not begun
        afresh since."""
        self._fans_lost = False
        self._about_fans: Message | None = None
        """They are not back after the test, or came back late, or do not turn."""
        self._untold = False
        """That a fan does not turn, to somebody who is closing the window."""
        self._unseen: list[str] = []
        """The fans of the latest test whose speed nobody can see, by name."""
        self._asked_again = False
        self._restart_covered = True

        self._result: SoundTestResult | None = None
        self._loaded_sound: SavedResult | None = None
        """The latest one from a file. A test in this window has another result."""
        self._file = _File()
        self._last_saved: SoundTestResult | None = None
        self._can_save = False
        self._saved = ""
        self._saved_file: Path | None = None
        self._saved_in: _File | None = None
        """What `_saved_file` is of. Another one once a new test has a result."""
        self._sound_curves: tuple[SoundTestResult, SoundCurves | None] | None = None
        """Of this result, as drawing asks 30 times a second."""
        self._heat: tuple[HeatHistory, bool, HeatChart] | None = None
        """The same for its temperatures, in Fahrenheit or not."""
        self._sharing = False
        self._cards: tuple[SoundTestResult, SharePanel] | None = None
        """The same for its pictures."""
        self.desk = Desk(self, clock)
        """Where AI assistants ask."""

    def start(self) -> None:
        self._settings = load_settings(self._services.settings_path)
        self._fans.unit = self._settings.temperature_unit
        self._fans.remember_water(
            self._settings.water_cooled,
            self._settings.water_fans,
            self._settings.not_pumps,
        )
        self._gpu.answer = self._settings.has_gpu
        self._fans.gpu_sensor = self._settings.gpu_sensor
        self._fans.maximums = self._settings.maximums
        if self._settings.level:
            self._cooling.restore_limits(
                self._settings.level, self._settings.part_limits
            )
        if self._settings.calibration_file is not None:
            self._use_calibration(Path(self._settings.calibration_file))
        self._kept.open_last(self._load_newest)
        if self._settings.recording:
            self._recording.switch(True)
        self._updates.state = self._settings.updates
        self._microphones.start()
        self._fans.connect()

    def pump(self) -> None:
        """Take in what the workers finished. Call it about 30 times a second."""
        while not self._inbox.empty():
            self._inbox.get()()
        if self._fans_lost and self._fans.found is not None:
            # Connecting again gives them back first.
            self._fans_lost = False
            self._came_back(self._fans.found.still)
        if (self._fans_lost or self._fans.needs_config) and not self.testing:
            self._fans.keep_trying()
        self._microphones.watch(testing=self.testing)
        now, before = self._clock(), self._pumped_at
        self._pumped_at = now
        if self._microphones.has_failed or now - before > _SLEPT_S:
            self._heard = None  # unplugged, or the PC slept
        check = self._check
        self._microphones.check = check
        self._microphones.watched = self.page == "live" or check is not None
        # During a test the connection is the test's alone.
        if not self.testing and not self.closing:
            recording = self._recording.recorder.on
            self._fans.ask_for_readings(steadily=recording)
            self._fans.look_at_pumps()
            self._remember_pumps()
            self._curves.look_for_pumps(now)
            if recording:
                # It may start after the app, or be gone for a while.
                self._fans.keep_trying(_NOT_URGENT_S)
            if (sound := self._sound_profile()) is not None and sound.fans:
                self._gpu.look_once()  # the cooling test comes next
            self._comparison.look()
            self._cooling.compare()
            self._kept.look()
            if self.page == "curves":
                self._curves.look()
            if not self._fans_lost:
                at_the_list = self.page == "microphone"
                self._microphones.look_if_changed(at_the_list=at_the_list)
            if not self._may_test_next():
                self._updates.look_if_due()
        self.desk.look()

    def _remember_pumps(self) -> None:
        """What people have selected after a yes."""
        if self._fans.not_pumps != self._settings.not_pumps:
            known = self._fans.not_pumps
            self._remember(replace(self._settings, not_pumps=known))

    @property
    def testing(self) -> bool:
        return self._listening is not None or self._cooling.running is not None

    @property
    def _listening(self) -> RunningTest | None:
        """The sound test, or only the first part of it."""
        return self._test or self._position.running

    @property
    def _tested_page(self) -> Page:
        """Where the test runs."""
        if self._position.running is not None:
            return "microphone"
        return "test" if self._cooling.running is None else "cooling"

    def _files(self) -> tuple[str, str]:
        """The names of those that the sound test and the cooling test are in. Empty
        for one that is not there or not saved."""
        return self._sound_file(), self._cooling.file_name

    def _sound_file(self) -> str:
        return "" if self._saved_file is None else self._saved_file.name

    def _compared(self, cooling: SavedCooling) -> Fit | None:
        """With the sound test that the curves are made with."""
        sound = self._loaded_sound
        if self._result is None or (sound and sound.result is self._result):
            return self._comparison.of(cooling, sound if self._result else None)
        heard = SavedResult(self._result, self._saved_file or Path())
        return self._comparison.of(cooling, heard, just_heard=True)

    def _sound_profile(self) -> Profile | None:
        return None if self._result is None else self._result.profile

    # Moving around

    def rail(self) -> tuple[RailStep, ...]:
        here = "results" if self.page == "fan" else self.page
        past_fans = not {"microphone", "test"}.isdisjoint((here, self._came_from))
        done = {
            "start": self._fans.found is not None,
            "fans": bool(self._fans.chosen) and past_fans,
            "microphone": self._microphones.hears or self._microphones.rested,
            "test": self._result is not None and self._test is None,
            "results": False,
            "cooling": self._cooling.is_done,
            "curves": self._curves.is_done,
        }
        sound = self._sound_profile()
        # Without a fan whose sound is known, there is nothing to do in these two yet.
        known = sound is not None and bool(sound.fans)
        known = known or self._cooling.result is not None
        early = () if known else ("cooling", "curves")
        return tuple(
            RailStep(
                page,
                label,
                "current" if page == here else "done" if done[page] else "later",
                page == self._tested_page if self.testing else page not in early,
                running=self.testing and page == self._tested_page,
                group=group,
            )
            for page, label, group in _STEPS
        )

    def show(self, page: Page) -> None:
        if self.testing and page not in (self._tested_page, "live", "recording"):
            return
        if page == "fan" and self._result is None:
            return
        if page not in ("start", "microphone", "fans"):
            self._resuming = self._checking = False
        self._go(page)

    def show_next(self) -> None:
        match self.page:
            case "start" if self.start_page().next.enabled:
                # What is left of a test has its fans already.
                self._go("microphone" if self._goes_on else "fans")
            case "fans" if self.fans_page().next.enabled:
                if self._goes_on:
                    self.resume_test()
                else:
                    self._go("microphone")
            case "microphone" if self.microphone_page().next.enabled:
                if (missing := self._missing_before_microphone()) is not None:
                    self._go(missing[0])
                elif self._goes_on:
                    self.resume_test()
                else:
                    self._go("test")
            case "test":
                self._press_test()
            case "results":
                self._go_on()
            case "cooling":
                self._press_cooling()
            case "curves":
                self._press_curves()
            case _:
                pass

    @property
    def _goes_on(self) -> bool:
        """The main button of the steps before a test starts what is left of one."""
        if not self._resuming:
            return False
        if self._checking:
            return self._pairs_plan() is not None
        return bool(self._remaining_label())

    def _missing_before_microphone(self) -> tuple[Page, str] | None:
        """The step that has to come first, and why. It is there only if people came by
        the side of the window, or if something changed since."""
        if self._fans.is_missing:
            return "start", self._fans.why_not_ready() or ""
        if self._fans.found is None or self._goes_on:
            return None
        if self._resuming and (waiting := self._waiting()):
            return "fans", self._fans.why_not_go_on(waiting, elsewhere=True)
        if not self._fans.chosen:
            return "fans", self._fans.why_none_chosen(elsewhere=True)
        return None

    def show_fan(self, index: int) -> None:
        if self._result is None:
            return
        if 0 <= index < len(self._result.profile.fans):
            self._fan_shown = index
            self.show("fan")

    def back(self) -> None:
        if self.page == "fan":
            self.show("results")
        elif self.page in _ASIDE:
            self.show(self._came_from)
        elif self.page == "cooling" and self._cooling.is_choosing:
            self._cooling.left()
        elif self.page != "start":
            self.show(_PATH[_PATH.index(self.page) - 1])

    def _go(self, page: Page) -> None:
        if self.page not in _ASIDE:
            self._came_from = self.page
        self._sharing = False
        if self.page == "microphone" != page:
            self._position.fresh = False
        if page != "test":
            self._asks_place = False
        if page not in ("cooling", *_ASIDE):
            # Also by way of those, which lead back to it.
            self._cooling.left()
        if page == "curves" and self.page != page:
            self._curves.again()
        if page == "recording" and self.page != page:
            self._recording.opened()
        if page == "saved" and self.page != page:
            self._kept.opened()
        elif page != "saved":
            self._kept.left()
        self.page = page
        if page in ("start", "microphone", "fans") and not self._fans_lost:
            self._nothing = None

    # Start, and who has the fans

    def start_page(self) -> StartPage:
        fancontrol, cool = self._fans.needs()
        waits = self._fans.why_not_ready()
        note = "About 7 to 13 minutes per fan, mostly waiting"
        if (found := self._fans.obstacle()) is not None:
            note = "You can set everything up while the PC cools down."
            if found.can_retry:
                note = found.note
        label = "Set up the microphone" if self._goes_on else "Select the fans"
        return StartPage(
            (fancontrol, self._microphones.need(), cool),
            Next(label, waits or note, waits is None),
        )

    def status(self) -> FansStatus:
        if self._listening is not None and self._listening.lost:
            return FansStatus("lost", "Fans may be stopped", "Start FanControl now")
        cooling = self._cooling.running
        if cooling is not None and cooling.lost:
            return FansStatus("lost", "Fans may be slow", "Start FanControl now")
        if cooling is not None and cooling.in_everyday and not self._stopping:
            return self._fans.status()
        if self._stopping:
            return FansStatus("test", "Restoring", "Your fan settings")
        if self.testing:
            return FansStatus("test", "Under test", self._fans.heat_text())
        return self._fans.status()

    def connect(self) -> None:
        if not self.testing:
            self._fans.connect()

    # The microphone

    def microphone_page(self) -> MicrophonePage:
        page = self._microphones.page()
        check = self._position.page(
            self._plan(),
            self._why_not_check(),
            self._heard_with,
            stopping=self._stopping,
        )
        if check.running:
            return replace(page, check=self._with_fans(check), next=check.next)
        if (missing := self._missing_before_check()) is not None:
            check = replace(check, next=_go_there(*missing))
        page = replace(page, check=self._with_fans(check))
        if (missing := self._missing_before_microphone()) is not None:
            return replace(page, next=_go_there(*missing))
        if self._goes_on:
            label = _CHECK_TOGETHER if self._checking else self._remaining_label()
            return replace(page, next=replace(page.next, label=label))
        return page

    def _why_not_check(self) -> str | None:
        """As _why_not_start, for beside the button on the Microphone page. That page
        shows the temperature nowhere else."""
        why = self._why_not_start()
        if why is None:
            return None
        found = self._fans.obstacle()
        if found is not None and why == found.note:
            return f"{found.fact} {found.note}"
        if why == self._microphones.why_not_ready():
            return self._microphones.why_not_ready(elsewhere=False)
        return why

    def _missing_before_check(self) -> tuple[Page, str] | None:
        """Where the button goes instead, as waiting does not help."""
        if self._fans.is_missing:
            return "start", self._fans.why_not_ready() or ""
        if self._fans.found is None:
            return None
        if not self._fans.chosen:
            return "fans", self._fans.why_none_chosen(elsewhere=True)
        found = self._fans.obstacle()
        if found is not None and found.can_retry:
            return "start", found.note
        return None

    @property
    def _heard_with(self) -> Heard:
        return self._microphones.device_name, self._microphones.kind

    def _with_fans(self, check: PositionCheck) -> PositionCheck:
        """What became of them after it, for as long as its finding is shown."""
        if check.running or not self._position.was_latest:
            return check
        about = self._about_fans
        if not self._position.is_shown and (about is None or about.mark != "problem"):
            return check
        fans = [about or Message("good", "", back_text(self._unseen))]
        if not self._restart_covered:
            fans.append(Message("unknown", "", _AFTER_A_RESTART))
        return replace(check, messages=(*check.messages, *fans))

    def check_position(self) -> None:
        if self.testing or self.closing:
            return
        if (missing := self._missing_before_check()) is not None:
            self._go(missing[0])
            return
        microphone, found = self._microphones.running, self._fans.found
        if microphone is None or found is None or self._why_not_start() is not None:
            return
        plan = self._told_of_heard(self._plan(), found)
        names = {f.identifier: f.name for f in found.fans}
        tested = listed([names[fan] for fan in plan.fans])
        _logger.info("Position check with %s, %s", tested, plan.microphone_kind)
        test = RunningTest(plan, names, self._clock)
        test.check = self._microphones.check_with(plan, self._clock, alone=True)
        link = self._take(found, plan.fans, self._fans.show)
        self._position.begin(test)
        self._go("microphone")

        def progressed(progress: Progress) -> None:
            self._inbox.put(lambda: show(progress))

        def show(progress: Progress) -> None:
            test.add(progress)
            if progress.lost:
                self._go("microphone")

        def check() -> _Ended:
            return _Ended(
                None,
                place=self._services.check_position(
                    link, microphone, plan, progressed, self._cancelled
                ),
            )

        self._on_fan_worker(link, check, self._position_ended, "check")

    def _position_ended(self, ended: _Ended) -> None:
        test = self._position.running
        self._stopping = False
        _logger.info("The position check ended: %s", ended.text or "finished.")
        self._after_test(
            "" if ended.fans_back else ended.text,
            ended.still,
            late=test is not None and test.lost,
        )
        why = ended.text if ended.fans_back else ""
        self._position.ended(ended.place, why, self._heard_with)
        self._go("microphone")

    @property
    def _check(self) -> LiveCheck | None:
        """Of the microphone's position, while the open page shows it."""
        test = self._listening
        if test is None or self._stopping or self.page != self._tested_page:
            return None
        check = test.check
        return check if check is not None and check.is_shown else None

    def check_now(self) -> CheckNow | None:
        check = self._check
        return None if check is None else check.page(self._fans.heat_text())

    def check_chart(self) -> CheckChart | None:
        check = self._check
        return None if check is None else self._microphones.check_chart(check)

    def live_page(self) -> LivePage:
        return self._microphones.live_page()

    def choose_device(self, index: int) -> None:
        if not self.testing:
            self._microphones.choose_device(index)

    def choose_kind(self, kind: MicrophoneKind) -> None:
        if not self.testing:
            self._microphones.choose_kind(kind)

    def refresh_microphones(self) -> None:
        if not self.testing:
            self._microphones.refresh()

    def start_microphone(self) -> None:
        if not self.testing:
            self._microphones.switch_on()

    def stop_microphone(self) -> None:
        if not self.testing:
            self._microphones.switch_off()

    def reset_peaks(self) -> None:
        self._microphones.reset_peaks()

    def load_calibration(self, path: Path) -> None:
        if not self.testing and self._use_calibration(path):
            self._remember(replace(self._settings, calibration_file=str(path)))

    def confirm_volume(self, confirmed: bool) -> None:
        self._microphones.volume_confirmed = confirmed

    def _use_calibration(self, path: Path) -> bool:
        used = self._microphones.use_calibration(path)
        self.problem = (
            None if used else f"{path.name} could not be read as a calibration file."
        )
        return used

    # The fans

    def fans_page(self) -> FansPage:
        page = self._fans.page()
        if (pump := self._curves.pump_in_use()) is not None:
            page = replace(page, warning=pump)
        if not self._resuming:
            return page
        if self._checking:
            pairs = self._pairs_plan()
            if pairs is None:
                return page
            note = range_text(estimate_range(pairs)).capitalize()
            return replace(page, next=Next(_CHECK_TOGETHER, note))
        if waiting := self._waiting():
            count = len(waiting)
            why = self._fans.why_not_go_on(waiting, elsewhere=False)
            return replace(page, next=Next(_remaining_button(count), why, False))
        plan = self._remaining_plan()
        if plan is None:
            return page
        note = range_text(estimate_range(plan)).capitalize()
        return replace(page, next=Next(self._remaining_label(), note, True))

    def tick(self, identifier: str, ticked: bool) -> None:
        if not self.testing:
            self._fans.tick(identifier, ticked)

    def answer_water(self, water: Water) -> None:
        if self.testing:
            return
        cooled = {"yes": True, "no": False}.get(water)
        self._fans.answer_water(cooled)
        self._remember(
            replace(
                self._settings,
                water_cooled=cooled,
                water_fans=self._fans.water_fans,
                not_pumps=self._fans.not_pumps,
            )
        )
        _logger.info("Water cooling in the PC: %s", water)

    # The sound test

    def test_page(self) -> SoundTestPage:
        test = self._test
        if test is None:
            return self._before_test()
        title, text = test.title, test.text
        stopping = self._stopping or test.lost
        if self._stopping and not test.lost:
            title, text = "Stopping", "Restoring your fan settings."
        return SoundTestPage(
            running=True,
            title=title,
            text=text,
            steps=(),
            warning=None,
            minutes_left=None if stopping else test.minutes_left(),
            parts=test.parts(),
            fans=test.fans(self._fans.readings),
            stopping=stopping,
            next=Next("", ""),
            place=None if self._stopping else test.place,
            can_skip=test.hears_pairs and not stopping,
        )

    def _before_test(self, asked: Sequence[str] | None = None) -> SoundTestPage:
        """asked: the fans, if not the selected ones."""
        plan = self._plan(asked)
        fans = self._to_test(asked)
        heard = self._heard_there() if asked is None else None
        text = self._fans.why_none_chosen(elsewhere=True)
        if fans:
            shortest, _ = estimate_range(replace(plan, heard=heard))
            time_text = range_text((shortest, estimate_range(plan)[1]))
            text = (
                f"The test takes {time_text} for "
                f"{number_of(len(fans), 'fan')} and runs automatically. The time "
                "depends on how often the PC needs to cool down."
            )
        found = self._fans.found
        if found and not any(is_drive(t.identifier) for t in found.temperatures):
            text += " Pause any large file copies or downloads."
        waits = self._why_not_start(asked)
        return SoundTestPage(
            running=False,
            title="What happens in the sound test",
            text=text,
            steps=_steps(plan, fans, checked=heard is not None),
            warning=self._fans.warning() or self._fans.busy(),
            minutes_left=None,
            parts=(),
            fans=(),
            stopping=False,
            next=Next("Start the sound test", waits or "", waits is None),
            same_place=_SAME_PLACE
            if self._asks_place and heard is not None and waits is None
            else None,
        )

    def start_test(self) -> None:
        self._start_test(None)

    def _start_test(
        self, asked: Sequence[str] | None, heard: HeardBefore | None = None
    ) -> None:
        if not self.testing and self._why_not_start(asked) is None:
            self._file = _File()
            self._begin(replace(self._plan(asked), heard=heard))

    def _press_test(self) -> None:
        if self._heard_there() is None:
            self.start_test()
        elif not self.testing and self._why_not_start() is None:
            self._asks_place = True

    def answer_same_place(self, same: bool) -> None:
        if not self._asks_place or self._why_not_start() is not None:
            return
        self._asks_place = False
        _logger.info("The microphone is in the same place: %s", same)
        self._start_test(None, self._heard_there() if same else None)

    def _heard_there(self) -> HeardBefore | None:
        """What a test of the selected fans can go on from, if the microphone is still
        in the same place."""
        before = self._heard
        if before is None or before.found is not self._fans.found:
            return None
        if self._clock() - self._pumped_at > _SLEPT_S:
            return None  # the PC has only just woken up
        fans = tuple(f.identifier for f in self._fans.chosen)
        now = fans, self._microphones.sounds_like
        return before.heard if now == (before.fans, before.microphone) else None

    def _told_of_heard(self, plan: SoundTestPlan, found: Found) -> SoundTestPlan:
        """For a test or a check that begins now."""
        self._heard = None
        microphone = self._microphones.sounds_like
        if microphone is None:
            return plan

        def keep(heard: HeardBefore) -> None:
            self._heard = _HeardWith(heard, found, plan.fans, microphone)

        return replace(
            plan, on_heard=lambda heard: self._inbox.put(lambda: keep(heard))
        )

    def check_together(self) -> None:
        plan = self._pairs_plan()
        if self.testing or plan is None:
            return
        if self._why_not_run() is None:
            self._begin(plan)
            return
        self._go("start" if self._fans.why_not_ready() else "microphone")
        self._resuming = self._checking = True

    def _pairs_plan(self) -> SoundTestPlan | None:
        """All fans of a whole result again, but only two at a time."""
        found = self._fans.found
        if not self._all_tested() or self._result is None or found is None:
            return None
        there = {f.identifier for f in found.fans}
        fans = tuple(
            i
            for f in self._result.profile.fans
            if (i := f.identifier) in there
            and i is not None
            and self._fans.may_go_on(i)
        )
        plan = replace(self._plan(), fans=fans, earlier=self._result)
        return plan if len(fans) > 1 else None

    def _together(self) -> Next | None:
        """What is offered on Results. Without a button while the fans or FanControl are
        not there."""
        result, plan = self._result, self._pairs_plan()
        if result is None or result.profile.remaining or self.testing:
            return None
        if self._apart is None or self._apart[0] is not result:
            self._apart = result, not_together(result.profile)
        pairs = self._apart[1]
        if not pairs:
            return None
        pairs, more = pairs[:_PAIRS_NAMED], len(pairs) - _PAIRS_NAMED
        named = "; ".join([*pairs, *([f"{more} more"] if more > 0 else [])])
        text = f"Not checked for pulsing together, or without a clear result: {named}."
        if plan is None:
            return Next("", text)
        minutes = range_text(estimate_range(plan))
        text += (
            f" The check takes {minutes}. The selected fans stop, then run two at a "
            "time. Your results for each fan stay the same."
        )
        return Next(_CHECK_TOGETHER, text)

    def resume_test(self) -> None:
        if self._checking:
            self.check_together()
            return
        if self._waiting():
            if not self.testing:
                self._go("fans")
                self._resuming = True
            return
        plan = self._remaining_plan()
        if plan is None:
            self.start_test()
            return
        if self.testing:
            return
        if self._why_not_run() is None:
            self._begin(plan)
            return
        if self._fans.why_not_ready() is not None:
            self._go("start")
        elif self._microphones.why_not_ready() is not None:
            self._go("microphone")
        self._resuming = True

    def stop_test(self) -> None:
        if self.testing:
            self._stopping = True
            self._cancelled.set()

    def check_place(self) -> None:
        self._wishes.put("check")

    def go_on_anyway(self) -> None:
        self._wishes.put("go on")

    def skip_pairs(self) -> None:
        self._wishes.put("skip")

    def _to_test(self, asked: Sequence[str] | None) -> list[Fan]:
        found = self._fans.found
        if asked is None or found is None:
            return self._fans.chosen
        return [f for f in found.fans if f.identifier in asked]

    def _plan(self, asked: Sequence[str] | None = None) -> SoundTestPlan:
        return SoundTestPlan(
            tuple(f.identifier for f in self._to_test(asked)),
            self._microphones.kind or "unknown",
            calibration=self._microphones.for_test(),
            wishes=self._wishes,
            air_cooled=self._fans.air_cooled,
        )

    def _remaining(self) -> tuple[str, ...]:
        """The fans that a finished one left to test, of those that are there."""
        if self._result is None or self._fans.found is None:
            return ()
        there = {f.identifier for f in self._fans.found.fans}
        profile = self._result.profile
        left = profile.remaining if profile.fans else []
        return tuple(f.identifier for f in left if f.identifier in there)

    def _waiting(self) -> tuple[str, ...]:
        """The remaining fans, if one of them could be a pump for all that is known, and
        none was ticked again."""
        remaining = self._remaining()
        if any(self._fans.may_go_on(fan) for fan in remaining):
            return ()
        return remaining

    def _remaining_plan(
        self, asked: Sequence[str] | None = None
    ) -> SoundTestPlan | None:
        """The whole test again, less the fans that are finished. None without any.
        asked: only these of the remaining ones."""
        remaining = [
            f
            for f in self._remaining()
            if self._fans.may_go_on(f) and (asked is None or f in asked)
        ]
        found = self._fans.found
        if self._result is None or found is None or not remaining:
            return None
        there = {f.identifier for f in found.fans}
        # The finished ones stand still too, so the same goes for them.
        tested = [
            i
            for f in self._result.profile.fans
            if (i := f.identifier) in there
            and i is not None
            and self._fans.may_go_on(i)
        ]
        return replace(self._plan(), fans=(*tested, *remaining), earlier=self._result)

    def _remaining_label(self) -> str:
        """Also before FanControl has said which fans are there."""
        if self._result is None or not self._result.profile.fans:
            return ""
        count = len(self._result.profile.remaining)
        if self._fans.found is not None:
            plan = self._remaining_plan()
            count = 0 if plan is None else len(plan.still_to_test)
        return _remaining_button(count) if count else ""

    def _why_not_run(self) -> str | None:
        """What to do before any test can start; None when it can."""
        in_the_way = self._fans.obstacle()
        return (
            self._fans.why_not_ready()
            or self._microphones.why_not_ready()
            or (None if in_the_way is None else in_the_way.note)
        )

    def _why_not_start(self, asked: Sequence[str] | None = None) -> str | None:
        if self._fans.why_not_ready() is None and not self._to_test(asked):
            return self._fans.why_none_chosen(elsewhere=True)
        return self._why_not_run()

    def _begin(self, plan: SoundTestPlan) -> None:
        microphone, found = self._microphones.running, self._fans.found
        if self.testing or self.closing or microphone is None or found is None:
            return
        names = {f.identifier: f.name for f in found.fans}
        tested = listed([names[fan] for fan in plan.still_to_test])
        what = tested or f"pairs of {listed([names[fan] for fan in plan.fans])}"
        _logger.info("Sound test of %s, %s", what, plan.microphone_kind)
        self._test = test = RunningTest(plan, names, self._clock)
        self._resuming = self._checking = False
        self._not_checked = ""
        self._nothing = None
        self._go("test")
        self._asks_place = False
        plan = self._told_of_heard(plan, found)
        test.check = self._microphones.check_with(plan, self._clock, alone=False)
        link = self._take(found, plan.fans, self._fans.show)

        def progressed(progress: Progress) -> None:
            self._inbox.put(lambda: self._progressed(test, progress))

        def warmed(history: HeatHistory) -> None:
            self._inbox.put(lambda: test.show_heat(history))

        plan = replace(plan, on_heat=warmed)

        def test_them() -> _Ended:
            return _Ended(
                self._services.run_sound_test(
                    link, microphone, plan, progressed, self._cancelled
                )
            )

        self._on_fan_worker(link, test_them, self._ended)

    def _on_fan_worker(
        self,
        link: SharedLink,
        work: Callable[[], _Ended],
        ended: Callable[[_Ended], None],
        what: str = "test",
    ) -> None:
        def run() -> _Ended:
            how = self._run(link, work, what)
            self._inbox.put(lambda: self._covered(link.restart_covered))
            return replace(how, still=link.still)

        self._fan_worker.submit(
            run, ended, lambda text: ended(_Ended(None, text, False))
        )

    def _take(
        self,
        found: Found,
        fans: Sequence[str],
        show: Callable[[Readings], None],
        take_down: Callable[[Readings], None] = lambda now: None,
        *,
        tells_still: bool = False,
    ) -> SharedLink:
        """The connection for a test of these fans. show gets each reading, and before
        that take_down, on the thread of the test."""

        def read(now: Readings) -> None:
            take_down(now)
            self._inbox.put(lambda: show(now))

        self._position.was_latest = False
        self._recording.stop_export()  # it keeps the CPU and the disk at work
        self._updates.stop()
        self._stopping = False
        self._about_fans = None
        self._unseen = [
            f.name
            for f in found.fans
            if f.identifier in fans and not f.has_speed_signal
        ]
        self._cancelled.clear()
        self._given_back.clear()
        self._link = SharedLink(
            found.link,
            read,
            self._given_back,
            lambda: self._inbox.put(self._lost_during_cooling),
            tells_still=tells_still,
        )
        return self._link

    def _run(self, link: FanLink, work: Callable[[], _Ended], what: str) -> _Ended:
        """On the worker's thread. what: of the two that people started."""
        try:
            return work()
        except SoundTestError as error:
            return _Ended(
                error.result, str(error), error.fans_back, error.by_microphone
            )
        except Exception as error:
            _logger.exception("the %s failed", what)
            try:
                link.end()
            except FanControlError as failure:
                return _Ended(None, str(failure), False)
            return _Ended(None, f"The {what} stopped because of an error: {error}.")

    def _covered(self, covered: bool) -> None:
        self._restart_covered = covered

    def _progressed(self, test: RunningTest, progress: Progress) -> None:
        test.add(progress)
        if progress.lost:
            self._go("test")
        if progress.result is not None:
            self._result = progress.result
            self._save(progress.result)

    def _ended(self, ended: _Ended) -> None:
        test, self._test = self._test, None
        self._stopping = False
        _logger.info(
            "The sound test ended: %s%s",
            ended.text or "finished normally.",
            "" if ended.fans_back else " The fan settings are not restored.",
        )
        result = ended.result
        if result is None and test is not None and test.finished and self._result:
            profile = replace(self._result.profile, ended=ended.text, ended_by="fault")
            result = replace(self._result, profile=profile)
        self._nothing = ended if result is None else None
        if test is not None and not test.has_fans and result is not None:
            self._not_checked = ended.text or ""
        self._just_ended = True
        before = None if self._result is None else self._result.profile
        if result is not None:
            changed = result.profile != before
            self._result = result
            if changed:
                self._save(result)
        self._after_test(
            "" if ended.fans_back else ended.text,
            ended.still,
            late=test is not None and test.lost,
        )
        if self._all_tested() and not self.closing:
            self._microphones.rest()
        self._go("results")

    def _all_tested(self) -> bool:
        """Whether the test left no fan, so that nothing needs the microphone."""
        if self._nothing is not None or self._result is None:
            return False
        profile = self._result.profile
        # A fan that is gone cannot be tested, but without FanControl nobody knows.
        left = profile.remaining if self._fans.found is None else self._remaining()
        return bool(profile.fans) and not left

    def _after_test(self, lost: str, still: str, *, late: bool) -> None:
        """lost: why the fans are not back, still: that one does not turn. late: people
        were told that they are not back, but now they are."""
        self._fans_lost = bool(lost)
        if lost:
            self._fans.lose(lost)
            fact, rest = split_reason(lost)
            self._about_fans = Message("problem", fact, f"{rest} {_HELPER}".strip())
        elif still or late:
            self._came_back(still)

    def _came_back(self, still: str) -> None:
        if still:
            self._about_fans = Message("problem", *split_reason(still))
            self._untold = self.closing
        else:
            self._about_fans = Message("good", "", back_text(self._unseen))

    # Results

    def results_page(self) -> ResultsPage:
        about_fans = () if self._about_fans is None else (self._about_fans,)
        says_back = self._just_ended and self._about_fans is None
        back = back_text(self._unseen) if says_back else ""
        following, again = self._following()
        if self._nothing is not None:
            why = self._nothing.text
            told = how_it_ended(why, back=back) if self._nothing.fans_back else []
            return replace(
                _NO_RESULTS,
                title=ended_title(why),
                text="Nothing was measured.",
                messages=(*about_fans, *told),
                next=following,
                again=again,
            )
        if self._result is None:
            unread = self._kept.about_unreadable("sound", "cooling")
            return replace(_NO_RESULTS, text=f"{_NO_RESULTS.text} {unread}".strip())
        page = results_page(
            self._result.profile,
            self._today(),
            fahrenheit=self._fans.fahrenheit,
            back=back,
        )
        messages = (*about_fans, *page.messages)
        if self._not_checked:
            early = "The check for fans that pulse together ended early."
            messages = (*messages, Message("unknown", early, self._not_checked))
        if not self._restart_covered:
            messages = (*messages, Message("unknown", "", _AFTER_A_RESTART))
        if self._sound_curves is None or self._sound_curves[0] is not self._result:
            self._sound_curves = self._result, sound_curves(self._result)
        return replace(
            page,
            messages=messages,
            can_save=self._can_save,
            saved=self._saved,
            saved_file=None if self._saved_file is None else str(self._saved_file),
            next=following,
            again=again,
            sound=self._sound_curves[1],
            together=self._together() if self._nothing is None else None,
            onward="Continue to the cooling test"
            if following is None and self._result.profile.fans
            else "",
        )

    def temperatures(self) -> HeatChart | None:
        if self._cooling.running is not None or self.page == "cooling":
            return self._cooling.temperatures()
        fahrenheit = self._fans.fahrenheit
        if self._test is not None:
            return self._test.temperatures(fahrenheit=fahrenheit)
        if self._result is None or self._nothing is not None:
            return None
        history = self._result.profile.temperatures
        if history is None:
            return None
        if self._heat is None or self._heat[:2] != (history, fahrenheit):
            spoken = spoken_whole(history, fahrenheit=fahrenheit)
            chart = heat_chart(history, fahrenheit=fahrenheit, spoken=spoken)
            self._heat = history, fahrenheit, chart
        chart = self._heat[2]
        return chart if chart.lines else None

    def _following(self) -> tuple[Next | None, str]:
        """The main button after a test that did not finish, and a second one."""
        label = "" if self._nothing is not None else self._remaining_label()
        profile = None if self._result is None else self._result.profile
        ended = profile is not None and profile.ended is not None
        waiting = () if self._nothing is not None else self._waiting()
        if self._nothing is None and not label and not ended and not waiting:
            return None, ""
        waits = self._why_not_run() if label or waiting else self._why_not_start()
        first = self._first_page(label)
        if waiting:
            if first == "fans":
                waits = self._fans.why_not_go_on(waiting, elsewhere=True)
            return Next(f"Go to the {_NAMES[first or 'fans']} page", waits or ""), ""
        if first is not None:
            again = (label or "Start again") if waits is None else ""
            return Next(f"Go to the {_NAMES[first]} page", waits or ""), again
        if not label:
            return Next("Start again", waits or "", waits is None), ""
        plan = self._remaining_plan()
        if waits is None and plan is not None:
            waits = range_text(estimate_range(plan)).capitalize()
        return Next(label, waits or "", not self._has_to_wait()), ""

    def _has_to_wait(self) -> bool:
        """For FanControl or a cool PC. For a microphone, the button for the remaining
        fans leads to its page."""
        if self._fans.why_not_ready() is not None:
            return True
        no_microphone = self._microphones.why_not_ready() is not None
        return self._fans.obstacle() is not None and not no_microphone

    def _first_page(self, remaining: str) -> Page | None:
        """Where to go before the test can go on, or before that is of any use.

        remaining: the button for the remaining fans, which finds the way itself.
        """
        if self._nothing is not None:
            by_microphone = self._nothing.by_microphone
        else:
            by_microphone = (
                self._result is not None
                and self._result.profile.ended_by == "microphone"
            )
        if remaining and not by_microphone:
            return None
        if self._fans.why_not_ready() is not None:
            return "start"
        if by_microphone:
            return "microphone"
        if self._nothing is None and self._waiting():
            return "fans"
        if not self._fans.chosen:
            return "fans"
        if self._microphones.why_not_ready() is not None:
            return "microphone"
        return None

    def _go_on(self) -> None:
        following, _ = self._following()
        if following is None:
            if self.results_page().onward:
                self.show("cooling")
            return
        label = "" if self._nothing is not None else self._remaining_label()
        if (first := self._first_page(label)) is not None:
            goes_on = bool(label) or (self._nothing is None and bool(self._waiting()))
            self._go(first)
            self._resuming = goes_on
        else:
            self.resume_test() if label else self.start_test()

    # The cooling test

    def cooling_page(self) -> CoolingPage:
        says_back = self._just_ended and self._about_fans is None
        page = self._cooling.page(
            stopping=self._stopping,
            about_fans=self._about_fans,
            back=back_text(self._unseen) if says_back else "",
            still="" if self._link is None else self._link.still,
        )
        if page.state == "after" and self._just_ended and not self._restart_covered:
            restart = Message("unknown", "", _AFTER_A_RESTART)
            return replace(page, messages=(*page.messages, restart))
        unread = self._kept.about_unreadable("cooling")
        if page.state == "before" and self._cooling.result is None and unread:
            told = Message("unknown", "", unread)
            return replace(page, messages=(*page.messages, told))
        return page

    def choose_cooling_test(self, key: str) -> None:
        if not self.testing:
            self._cooling.choose_test(key)

    def set_limit(self, part: str, degrees: int) -> None:
        if not self.testing:
            self._cooling.set_limit(part, degrees)
            self._remember_limits()

    def choose_level(self, key: str) -> None:
        if not self.testing:
            self._cooling.choose_level(key)
            self._remember_limits()

    def _remember_limits(self) -> None:
        level, parts = self._cooling.chosen_limits
        self._remember(replace(self._settings, level=level, part_limits=parts))

    def enter_maximum(self, part: str, degrees: int) -> None:
        if self.testing or not self._cooling.enter_maximum(part, degrees):
            return
        self._remember(replace(self._settings, maximums=self._fans.maximums))
        _logger.info("Maximum of the %s: %s", part, degrees or "not known")

    def change_cooling_limits(self) -> None:
        if self.testing:
            return
        if self.page == "curves":
            if not self.curves_page().can_change_limits:
                return
            self.show("cooling")
        elif not self.cooling_page().can_change_limits:
            return
        self._cooling.change_limits()

    def record_everyday(self, wanted: bool) -> None:
        if not self.testing:
            self._cooling.record_everyday(wanted)

    def answer_gpu(self, answer: GpuAnswer) -> None:
        if self.testing:
            return
        self._gpu.answer = {"yes": True, "no": False}.get(answer)
        self._remember(replace(self._settings, has_gpu=self._gpu.answer))
        _logger.info("Separate GPU: %s", answer)

    def choose_gpu_sensor(self, key: str) -> None:
        if self.testing or not self._gpu.choose_sensor(key):
            return
        self._remember(replace(self._settings, gpu_sensor=key))
        _logger.info("GPU temperature: %s", key or "FanControl's own")

    def begin_cooling_afresh(self) -> None:
        if not self.testing:
            self._cooling.begin_afresh()

    def skip_everyday(self) -> None:
        self._cooling.skip_everyday()

    def _press_cooling(self) -> None:
        if self.testing:
            return
        way = self._cooling.way()
        if not way.next.enabled:
            return
        if way.leads_to == "begin":
            self._begin_cooling()
        elif way.leads_to == "choose":
            self._cooling.begin_afresh()
        elif way.leads_to == "limits":
            self._cooling.change_limits()
        elif way.leads_to == "look":
            self._gpu.look_again()
            self._fans.connect()
        else:
            self.show(way.leads_to)

    def _begin_cooling(self, setup: CoolingSetup | None = None) -> None:
        """setup: another one than that of the page."""
        setup, found = setup or self._cooling.setup(), self._fans.found
        if self.testing or self.closing or setup is None or found is None:
            return

        def show(now: Readings) -> None:
            self._fans.show(now)
            self._cooling.read(now)

        link = self._take(
            found, setup.plan.fans, show, self._cooling.take_down, tells_still=True
        )
        self._cooling.begin(setup, found, link)
        self._go("cooling")

        def progressed(progress: CoolingProgress) -> None:
            self._inbox.put(lambda: self._cooling.progressed(progress))

        def run() -> CoolingEnded:
            ended = self._cooling.work(progressed, self._cancelled)
            covered = link.restart_covered
            self._inbox.put(lambda: self._covered(covered))
            return ended

        self._fan_worker.submit(
            run,
            self._cooling_ended,
            lambda text: self._cooling_ended(CoolingEnded(None, text, text)),
        )

    def _lost_during_cooling(self) -> None:
        """The sound test tells of this itself."""
        if (running := self._cooling.running) is not None:
            running.lost = True
            self._go("cooling")

    def _cooling_ended(self, ended: CoolingEnded) -> None:
        running = self._cooling.running
        self._stopping = False
        self._just_ended = True
        self._cooling.ended(ended)
        self._after_test(
            ended.lost, ended.still, late=running is not None and running.lost
        )
        self._go("cooling")

    # The curves

    def curves_page(self) -> CurvesPage:
        return self._curves.page()

    def _press_curves(self) -> None:
        if self.testing:
            return
        match self._curves.press():
            case "cooling":
                self.show("cooling")
            case "start":
                self.show("start")
            case "fans":
                self.show("fans")
            case "limits":
                self.show("cooling")
                self._cooling.change_limits()
            case "check":
                self._begin_cooling()
            case _:
                pass

    def fan_page(self) -> FanPage:
        result = self._result
        if result is None or self._fan_shown >= len(result.profile.fans):
            return FanPage("No results yet", "", (), (), (), "", 24.0, (), (), ())
        found = self._fans.found
        unused = () if found is None else found.unused
        return fan_page(result.profile, self._fan_shown, unused)

    def share_panel(self) -> SharePanel:
        result = self._result
        if result is None or self._nothing is not None:
            return SharePanel()
        if self._cards is None or self._cards[0] is not result:
            self._cards = result, SharePanel(cards=cards(result))
        return replace(self._cards[1], is_open=self._sharing)

    def open_share(self) -> None:
        self._sharing = self.page == "results" and bool(self.share_panel().cards)

    def close_share(self) -> None:
        self._sharing = False

    def save_result(self) -> None:
        if self._result is not None and self._can_save:
            self._save(self._result)

    def report_panel(self) -> ReportPanel:
        return self._report.panel

    def open_report(self) -> None:
        if not self.testing:
            self._report.open(
                self.results_page(),
                seen=self.page == "results",
                earlier=self._kept.line("results") is not None,
                warmth=self.temperatures() is not None,
                cooling=self._cooling.result is not None,
            )

    def close_report(self) -> None:
        self._report.close()

    def save_report(self, place: Path) -> None:
        self._report.save(place, self.results_page())

    def _save(self, result: SoundTestResult) -> None:
        file = self._file
        self._can_save = False
        self._saved = ""
        if file is not self._saved_in:
            self._saved_file = None

        def save() -> Path:
            file.path = self._services.save_profile(result, file.path)
            return file.path

        def saved(path: Path) -> None:
            if file is self._file:
                self._saved = f"Saved as {path.stem}."
                self._saved_file, self._saved_in = path, file

        def failed(message: str) -> None:
            if file is self._file:
                self._can_save = True
                self._saved = f"Could not save: {message}"

        self._file_worker.submit(save, saved, failed)

    def _load_newest(self) -> None:
        self._file_worker.submit(
            self._services.load_latest, self._loaded, _logger.warning
        )
        self._cooling.load(self._file_worker)

    def _loaded(self, latest: SavedResult | None) -> None:
        if latest is None:
            self._kept.refresh()  # there may be some that cannot be read
        if latest is None or self._result is not None:
            return
        self._open_sound(latest)
        if self.page == "start":
            self._go("results")

    def _open_sound(self, saved: SavedResult | None) -> None:
        self._loaded_sound = saved
        self._result = None if saved is None else saved.result
        self._file = _File(None if saved is None else saved.path)
        self._saved_file = None if saved is None else saved.path
        self._saved_in = self._file

    # The saved results

    def _why_busy(self) -> str:
        """Why nothing else can be opened now. Empty if it can."""
        if self.testing or self.closing:
            return "Wait until the test has ended."
        if self._curves.is_busy:
            return "FanControl is busy. Try again in a few seconds."
        return ""

    def _open(self, opened: Opened, page: Page | None) -> None:
        """Work with these tests from now on. page: to show them, if people asked."""
        self._open_sound(opened.sound)
        self._cooling.open(opened.cooling)
        self._curves.forget()
        self._nothing, self._not_checked = None, ""
        self._resuming = self._checking = self._just_ended = False
        if self._about_fans is not None and self._about_fans.mark != "problem":
            self._about_fans = None  # good news of the test that was shown before
        self._can_save, self._saved, self._fan_shown = False, "", 0
        if page is not None:
            self._go(page)
        elif self.page == "start":
            self._go("cooling" if opened.sound is None else "results")

    def saved_page(self) -> SavedPage:
        return self._kept.page()

    def opened_line(self) -> OpenedLine | None:
        return None if self.testing else self._kept.line(self.page)

    def choose_entry(self, key: str) -> None:
        self._kept.choose(key)

    def open_entry(self, key: str) -> None:
        self._kept.open(key)

    def open_newest(self) -> None:
        self._kept.open_newest(self.page)

    def rename_entry(self, key: str, name: str) -> None:
        if not self.testing:
            self._kept.rename(key, name)

    def ask_to_use(self, asks: bool) -> None:
        self._kept.ask_to_use(asks)

    def use_entry(self, key: str) -> None:
        self._kept.use(key)

    def answer_same_fans(self, same: bool) -> None:
        if self.testing:
            return
        if self.page == "saved" and not self._kept.chose_the_open_one:
            self._kept.answer_same_fans(same)
        else:
            self._cooling.say_of_fans(self._kept.say_of_fans, same=same)

    def ask_to_go_back(self, asks: bool) -> None:
        self._kept.ask_to_go_back(asks)

    def go_back_to_own(self) -> None:
        self._kept.go_back()

    # What an assistant can see and ask for. Each of these that starts something is only
    # called once a person has accepted it, and it is the same as with the buttons.

    @property
    def found(self) -> Found | None:
        """What FanControl has. None while there is no connection."""
        return self._fans.found

    @property
    def readings(self) -> Readings | None:
        return self._fans.readings

    @property
    def sound(self) -> Profile | None:
        """Of the latest sound test."""
        return self._sound_profile()

    @property
    def cooling_result(self) -> CoolingResult | None:
        return self._cooling.result

    def open_results(self) -> tuple[str, str]:
        """The names of the sound test and the cooling test that the window shows, as
        in the list of saved results. Empty for one that is not there, and during a
        test."""
        if self.testing:
            return "", ""
        sound, cooling = self._files()
        return sound.removesuffix(".json"), cooling.removesuffix(".json")

    def about_other_fans(self) -> Message | None:
        """What the pages of the cooling test and the curves say of the fans of now."""
        return fit_message(self._cooling.fit)

    @property
    def limits(self) -> tuple[LimitRow, ...]:
        found = self._fans.found
        return () if found is None else self._cooling.limit_rows()

    def fancontrol_waits_for(self) -> str:
        """What to do before FanControl can be used. Empty if it can."""
        return self._fans.why_not_ready() or ""

    def may_be_tested(self, fan: str) -> bool:
        return self._fans.may_be_asked_for(fan)

    def why_not_select(self) -> str:
        """What people have to do on the Fans page before a fan can be tested."""
        return self._fans.why_none_chosen(elsewhere=True)

    def sound_test_of(self, fans: Sequence[str]) -> SoundTestPage:
        """What a test of these does, and in `next` whether it can start."""
        return self._before_test(fans)

    def left_to_test(self) -> tuple[str, ...]:
        """By a sound test that ended early, by identifier."""
        return self._remaining()

    def can_be_added(self) -> tuple[str, ...]:
        """Those of them that a test may go on with, as people have not deselected
        them."""
        plan = self._remaining_plan()
        return () if plan is None else tuple(plan.still_to_test)

    def continues(self, fans: Sequence[str]) -> tuple[str, ...] | None:
        """The finished fans that a test of these adds to and stops as well, or None if
        it is a new test. Else its result would lack them, and new curves too."""
        plan = self._remaining_plan(fans)
        if plan is None or {*fans} != {*plan.still_to_test}:
            return None
        return tuple(fan for fan in plan.fans if fan not in fans)

    def start_test_of(self, fans: Sequence[str]) -> None:
        if self.continues(fans) is None:
            self._start_test(fans)
            return
        plan = self._remaining_plan(fans)
        if plan is not None and self._why_not_start(fans) is None:
            self._begin(plan)

    def cooling_fans(self) -> tuple[str, ...]:
        """Those that a cooling test can have, by identifier."""
        return self._cooling.fans_for_test()

    def cooling_test_of(
        self, fans: Sequence[str], limits_c: Mapping[str, int], *, full: bool
    ) -> CoolingSetup | None:
        return self._cooling.setup_for(fans, limits_c, full=full)

    def why_not_cool(self, setup: CoolingSetup | None) -> str:
        return self._cooling.why_not_start(setup)

    def before_cooling(
        self, setup: CoolingSetup, limits_c: Mapping[str, int]
    ) -> CoolingPage:
        return self._cooling.before(setup, limits_c)

    def start_cooling_of(
        self, fans: Sequence[str], limits_c: Mapping[str, int], *, full: bool
    ) -> None:
        setup = self._cooling.setup_for(fans, limits_c, full=full)
        if self.testing or setup is None or self._cooling.why_not_start(setup):
            return
        self._cooling.take_over(limits_c, full=full)
        self._begin_cooling(setup)

    def calculate_curves(self) -> None:
        """As the page of the curves does while it is open."""
        if not self.testing and not self.closing:
            self._curves.look()

    def proposed_curves(self) -> ProposedCurves | str | None:
        return self._curves.proposed()

    def saved_curves(self) -> SavedCurves | None:
        return self._curves.saved()

    @property
    def own_config(self) -> str:
        return self._curves.own_config

    def why_not_save(self) -> str:
        return self._curves.why_not_save()

    def why_not_switch(self) -> str:
        return self._curves.why_not_switch()

    def why_not_go_back(self) -> str:
        return self._curves.why_not_go_back()

    def save_curves(self) -> None:
        if not self.testing:
            self._curves.save()
            self._go("curves")

    def use_new_curves(self) -> None:
        if not self.testing and not self._curves.why_not_switch():
            self._curves.press()
            self._go("curves")

    def use_own_config(self, done: Callable[[str], None]) -> None:
        """done: gets what went wrong, or nothing."""
        if not self.testing:
            self._curves.go_back(done)

    # The recorded sensors

    def recording_page(self) -> RecordingPage:
        return self._recording.page(testing=self.testing)

    def record_sensors(self, on: bool) -> None:
        self._recording.switch(on)
        self._remember(replace(self._settings, recording=on))

    @property
    def recording_alert(self) -> str:
        return self._recording.alert

    def choose_point(self, point: bool) -> None:
        self._recording.choose_point(point)

    def choose_period(self, period: Period) -> None:
        self._recording.choose_period(period)

    def export_sensors(self, place: Path) -> None:
        if not self.testing:
            self._recording.export(place)

    def stop_export(self) -> None:
        self._recording.stop_export()

    def ask_to_delete(self, asks: bool) -> None:
        if not self.testing:
            self._recording.ask_to_delete(asks)

    def delete_sensors(self) -> None:
        if not self.testing:
            self._recording.delete()

    # Settings

    @property
    def temperature_unit(self) -> TemperatureUnit:
        return self._settings.temperature_unit

    @property
    def colours(self) -> Colours:
        return self._settings.colours

    @property
    def assistants(self) -> bool:
        return self._settings.assistants

    def choose_assistants(self, allowed: bool) -> None:
        self._remember(replace(self._settings, assistants=allowed))
        _logger.info("AI assistants may connect: %s", allowed)

    def choose_unit(self, unit: TemperatureUnit) -> None:
        self._fans.unit = unit
        self._remember(replace(self._settings, temperature_unit=unit))

    def choose_colours(self, colours: Colours) -> None:
        self._remember(replace(self._settings, colours=colours))

    # Newer versions

    def update_panel(self) -> UpdatePanel:
        return self._updates.panel(testing=self.testing)

    def allow_updates(self, allowed: bool) -> None:
        self._updates.allow(allowed)
        self._remember(replace(self._settings, updates=self._updates.state))

    def check_for_update(self) -> None:
        if not self.testing and not self.closing:
            self._updates.look()

    def _may_test_next(self) -> bool:
        """The button of the page begins a test."""
        if self.page == "cooling":
            return self._cooling.way().leads_to == "begin"
        return self.page == "test"

    def _keep_updates(self, state: UpdateState) -> None:
        """Nobody has changed a setting, so nobody is told if this fails."""
        self._settings = replace(self._settings, updates=state)
        try:
            save_settings(self._settings, self._services.settings_path)
        except OSError as error:
            _logger.warning("the look for a newer version was not kept: %s", error)

    def _remember(self, settings: Settings) -> None:
        self._settings = settings
        try:
            save_settings(settings, self._services.settings_path)
        except OSError as error:
            self.problem = f"Could not save your settings: {error}"

    # The end

    @property
    def fans_left(self) -> Message | None:
        """What happened and what to do, while the fans are not back after a test."""
        if (test := self._listening) is not None and test.lost:
            return Message("problem", f"{test.title}.", test.text)
        if self._cooling.running is not None and self._cooling.running.lost:
            return LOST
        return self._about_fans if self._fans_lost or self._untold else None

    def ask_to_close(self) -> None:
        """Go on drawing until can_close, so that people see what is waited for. If the
        fans do not come back, they see that, and have to ask a second time."""
        self._asked_again = self.closing and self.fans_left is not None
        self.closing = True
        self.give_back()
        _logger.info("Window closed by the user")

    def give_back(self) -> None:
        """Before anything else is done or drawn: whoever closes the app may end it
        within seconds."""
        self.stop_test()
        if self.testing:
            self._given_back.wait(_AT_ONCE_S)

    @property
    def can_close(self) -> bool:
        waits = self.testing or self._fans_lost or self._untold
        return self.closing and (self._asked_again or not waits)

    def close(self) -> None:
        """Stop everything. Waits for a test to give the fans back, unless people were
        told that they are not back and closed the window all the same. Then the helper
        goes on trying."""
        self.closing = True
        self._cancelled.set()
        waits = self.testing and not self._asked_again
        self._fan_worker.finish(None if waits else _PATIENCE_S)
        self._drain()  # a test that just ended may have something to save
        self._file_worker.finish(_SAVING_S)
        self._recording.close(_PATIENCE_S)
        self._gpu.close()
        self._microphones.close(_PATIENCE_S)
        self._drain()
        self._microphones.let_go()

    def _drain(self) -> None:
        while not self._inbox.empty():
            self._inbox.get()()


def _remaining_button(count: int) -> str:
    if count == 1:
        return "Test the remaining fan"
    return f"Test the {count} remaining fans"


def _go_there(page: Page, why: str) -> Next:
    return Next(f"Go to the {_NAMES[page]} page", why)


def _steps(
    plan: SoundTestPlan, fans: Sequence[Fan], *, checked: bool
) -> tuple[StepOfTest, ...]:
    """checked: the position of the microphone, if it is still in the same place."""
    names = listed([f.name for f in fans])
    # Also before a fan is selected, as it is the same for every fan.
    share = (fan_shares(plan) or fan_shares(SoundTestPlan(("any",))))[0]
    each = f"{share.seconds / 60:.0f} to {share.longest_s / 60:.0f} minutes"
    first = StepOfTest(
        "Selected fans run at full speed",
        "This cools the PC and checks your microphone.",
        "1 minute",
    )
    if checked:
        first = StepOfTest(
            "Selected fans run at full speed, if needed",
            "Only if the microphone's position or volume changed, or the PC is warm.",
            "1 minute",
        )
    pump = "" if plan.air_cooled else "Do not include a water-cooling pump. "
    return (
        first,
        StepOfTest(
            "Then they stop for minutes at a time",
            f"{pump}Fans you did not select keep running.",
            "Most of the test",
        ),
        StepOfTest(
            "Each fan runs from slow to fast, one at a time",
            f"{names or 'No fans selected yet'}. When the PC needs "
            "cooling, all selected fans run at full speed again.",
            f"{each} each" if len(plan.still_to_test) > 1 else each,
        ),
        StepOfTest(
            "Your fan settings are restored",
            "The selected fans run at full speed briefly to make sure "
            "they all start. The same happens if you stop the test or "
            "AcoustiCurve closes.",
            "15 seconds",
        ),
    )


_NO_RESULTS = ResultsPage(
    "No results yet",
    "Results appear here after you run the sound test.",
    (),
    (),
    "",
    can_save=False,
    saved="",
    saved_file=None,
)
