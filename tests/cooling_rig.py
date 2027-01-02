"""The window's session with a cooling test and curves that the tests control."""

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import override

from cooling_results import CHECKED, CPU, GPU, HALF, WHOLE
from test_ui_session import EXHAUST, INTAKE, FakeLink, Rig, result_with

from acousticurve.analysis import FanResult
from acousticurve.curves.plan import CurveError
from acousticurve.fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    FansStandStillError,
    LongTestLink,
    Readings,
    Temperature,
)
from acousticurve.measure.cooling import CoolingProgress, CoolingTestError, GpuTrouble
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.profile.store import Profile
from acousticurve.ui.fit import Fit
from acousticurve.ui.services import (
    CoolingServices,
    CoolingSetup,
    ExpectedHeat,
    FanCurve,
    GpuFound,
    InUse,
    ProposedCurves,
    SavedCooling,
    SavedCurves,
    SavedResult,
)

__all__ = ["CHECKED", "CPU", "GPU", "HALF", "WHOLE"]

LOADS = ("cpu", "gpu", "ram")
STEP = CoolingProgress(
    "step",
    "CPU, GPU and RAM load, Exhaust at 40%",
    1,
    4,
    seconds_left=1800,
    loads=LOADS,
    fan="a",
    percent=40,
)
EVERYDAY = CoolingProgress(
    "everyday", "Use your PC as usual", 0, 4, seconds_left=5400, everyday_left_s=1800
)
PROPOSED = ProposedCurves(
    (
        FanCurve(
            "Exhaust",
            "Follows the CPU. Skips 45 to 55%.",
            ((20.0, 30.0), (62.0, 30.0), (70.0, 43.0), (70.1, 57.0), (85.0, 100.0)),
            "CPU",
            85.0,
            ((20.0, 40.0), (80.0, 100.0)),
            ((45.0, 55.0),),
        ),
        FanCurve(
            "Intake",
            "Hardly cooled anything in the test, so it stays at 25% until a part gets "
            "above its limit.",
            ((20.0, 25.0), (84.0, 25.0), (85.0, 100.0)),
            "GPU",
            80.0,
        ),
    ),
    -7.2,
    (
        ExpectedHeat("CPU", "CPU", 85, 79, heated=True),
        ExpectedHeat("GPU", "GPU", 80, 76, heated=True),
        ExpectedHeat("RAM", "RAM", 65, None, heated=False),
        ExpectedHeat("SSD", "SSD", 70, 44, heated=False),
    ),
    True,
    ("A note.",),
)


class _Run:
    """Goes on until the rig ends it, or people stop it."""

    def __init__(
        self, rig: CoolingRig, link: LongTestLink, setup: CoolingSetup
    ) -> None:
        self._rig = rig
        self._link = link
        self._setup = setup

    def skip_everyday(self) -> None:
        self._rig.skipped = True

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: threading.Event,
        save: Callable[[CoolingResult], None],
    ) -> CoolingResult:
        rig = self._rig
        rig.tell, rig.keep = on_progress, save
        self._link.begin(self._setup.plan.fans, 100, self._setup.limits)
        self._link.read()
        on_progress(rig.first)
        why = ""
        while not why and not rig.let_go.wait(0.005):
            if cancelled.is_set():
                why = "You stopped the test."
        rig.let_go.clear()
        if rig.crash is not None:
            raise rig.crash
        lost = still = ""
        try:
            self._link.end()
        except FansStandStillError as error:  # as only the cooling test gets to know
            still = str(error)
        except FanControlError as error:
            lost = str(error)
        why = why or rig.why
        if why or lost or still or rig.trouble:
            text = " ".join(t for t in (lost, still, rig.trouble, why) if t)
            raise CoolingTestError(
                text, rig.measured, ended=why, still=still, gpu=rig.gpu_trouble
            )
        assert rig.measured is not None
        return rig.measured


@dataclass
class Asked:
    """What the window asked the curves' side to do."""

    proposed: int = 0
    saved: int = 0
    used: int = 0


@dataclass
class Compared:
    result: CoolingResult
    readings: Readings
    sound: Profile | None


class PumpLink(FakeLink):
    """The second fan hangs on a header that is named after a pump."""

    @override
    def fans(self) -> list[Fan]:
        first, second, _ = super().fans()
        return [first, replace(second, name="Pump Fan", maybe_pump=True)]


class CoolingRig(Rig):
    def __init__(self, folder: Path) -> None:
        self.setups: list[CoolingSetup] = []
        self.first = STEP
        self.tell: Callable[[CoolingProgress], None] = lambda now: None
        self.keep: Callable[[CoolingResult], None] = lambda result: None
        self.let_go = threading.Event()
        self.measured: CoolingResult | None = None
        self.why = self.trouble = ""
        self.crash: Exception | None = None
        self.skipped = False
        self.battery = False
        self.kept: list[tuple[CoolingResult, Path | None]] = []
        self.keep_error: OSError | None = None
        self.latest_cooling: SavedCooling | None = None
        self.asked = Asked()
        self.gpu = GpuFound(separate=True, runs_load=True)
        self.looks_for_gpu = 0
        self.gpu_is_known = threading.Event()
        self.gpu_is_known.set()
        self.gpu_trouble: GpuTrouble | None = None
        self.proposed: Callable[[], ProposedCurves] = lambda: PROPOSED
        self.curve_error: Exception | None = None
        self.made_from = ("", "")
        """The files that the saved curves are from."""
        self.used = InUse(folder / "Mine.json", "Mine", ours=False)
        self.curves_for: tuple[str, ...] = ("a", "b")
        """The fans that the saved curves are for."""
        self.fit = Fit("fits")
        self.fits: list[tuple[CoolingResult, Fit]] = []
        """Of these results, if not the one above."""
        self.compared: list[Compared] = []
        super().__init__(
            folder,
            CoolingServices(
                prepare_test=self.prepare,
                save=self.save_cooling,
                load_latest=lambda: self.latest_cooling,
                propose_curves=self.propose,
                save_curves=self.save_curves,
                use_curves=self.use_curves,
                use_own_config=self.use_own_config,
                in_use=self.in_use,
                fit=self.compare,
                look_for_gpu=self.look_for_gpu,
                on_battery=lambda: self.battery,
            ),
        )

    def look_for_gpu(self) -> GpuFound:
        self.looks_for_gpu += 1
        self.gpu_is_known.wait(10)
        return self.gpu

    def prepare(self, link: LongTestLink, setup: CoolingSetup) -> _Run:
        self.setups.append(setup)
        return _Run(self, link, setup)

    def save_cooling(self, result: CoolingResult, path: Path | None) -> Path:
        if self.keep_error is not None:
            raise self.keep_error
        self.kept.append((result, path))
        return path or self.folder / "Cooling 28 December.json"

    def propose(
        self, link: FanLink, sound: Profile, cooling: CoolingResult
    ) -> ProposedCurves:
        self.asked.proposed += 1
        proposed = self.proposed()
        return replace(proposed, checked=proposed.checked and bool(cooling.checked))

    def save_curves(
        self, link: FanLink, proposed: ProposedCurves, sound: str, cooling: str
    ) -> SavedCurves:
        self.asked.saved += 1
        self.made_from = sound, cooling
        if self.curve_error is not None:
            raise self.curve_error
        name = "AcoustiCurve quiet (28 December)"
        return SavedCurves(name, self.folder / f"{name}.json", "Mine", ("Reset.",))

    def use_curves(self, link: FanLink, saved: SavedCurves) -> None:
        self.asked.used += 1
        if self.curve_error is not None:
            raise self.curve_error
        self.used = InUse(saved.path, saved.before, ours=True, fans=self.curves_for)

    def use_own_config(self, link: FanLink, name: str) -> None:
        if self.curve_error is not None:
            raise self.curve_error
        self.used = InUse(self.folder / f"{name}.json", name, ours=False)

    def in_use(self, link: FanLink) -> InUse:
        return self.used

    def compare(
        self,
        result: CoolingResult,
        fans: Sequence[Fan],
        temperatures: Sequence[Temperature],
        readings: Readings,
        sound: Profile | None = None,
        sound_is_newer: bool | None = None,
    ) -> Fit:
        self.compared.append(Compared(result, readings, sound))
        return next((fit for one, fit in self.fits if one is result), self.fit)

    def with_sound(self, *fans: FanResult) -> None:
        """Both fans have a finished sound test."""
        saved = result_with(*(fans or (EXHAUST, INTAKE)))
        self.latest = SavedResult(saved, self.folder / "Results 28 December.json")
        self.connected()
        self.until(lambda: self.session.results_page().rows != ())
        self.session.tick("a", True)
        self.session.tick("b", True)
        self.until(lambda: "Looking" not in self.session.cooling_page().next.note)

    def with_cooling(self, result: CoolingResult) -> None:
        path = self.folder / "Cooling 27 December.json"
        self.latest_cooling = SavedCooling(
            result, path, date(2026, 12, 27), datetime(2026, 12, 27, 12)
        )
        self.with_sound()
        self.until(lambda: self.session.cooling_page().fans != ())
        if self.gpu_is_known.is_set():
            # The page with a result does not say that the look goes on.
            self.until(lambda: "Looking" not in self.session.why_not_cool(None))

    def begin_cooling(self) -> None:
        self.session.show("cooling")
        self.session.show_next()
        self.until(lambda: self.session.cooling_page().title != "Starting")

    def end_cooling(self, result: CoolingResult | None, why: str = "") -> None:
        self.measured, self.why = result, why
        self.let_go.set()
        self.until(lambda: not self.session.testing)

    def later(self, seconds: float) -> None:
        self.ahead_s += seconds
        time.sleep(0.01)
        self.session.pump()


def no_curves() -> ProposedCurves:
    raise CurveError("No fan was measured well enough.")
