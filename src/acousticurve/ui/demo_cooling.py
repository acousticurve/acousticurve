"""The cooling test and the curves of the demo: a small PC that gets warm on paper."""

import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import numpy as np

from ..curves.export import about_cards
from ..curves.plan import CurveError, Point
from ..fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    LongTestLink,
    Readings,
    Temperature,
)
from ..limits import ALL_FANS_C, ALL_FANS_FROM_C, FULL_SPEED_C, TOO_WARM_C
from ..measure.cooling import (
    OVER_LIMIT,
    CoolingProgress,
    CoolingStage,
    CoolingTestError,
)
from ..measure.cooling_model import (
    ENDED_EARLY,
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    FewCores,
    HeatSource,
    Load,
    TemperatureLog,
    load_name,
)
from ..measure.cooling_resume import FULL, open_steps
from ..measure.cooling_store import save_cooling
from ..measure.cooling_time import COOL_DOWN_S, TimeLeft, steps_with_all
from ..measure.cooling_together import own_speed
from ..measure.few_cores import REST_S, TRY_S, in_which
from ..measure.model import STOPPED
from ..profile.store import Profile
from .demo_library import DemoLibrary
from .fit import FanFit, Fit
from .services import (
    CoolingRun,
    CoolingServices,
    CoolingSetup,
    ExpectedHeat,
    FanCurve,
    GpuFound,
    InUse,
    ProposedCurves,
    SavedCooling,
    SavedCurves,
)
from .state import listed

_READ_S = 10.0
_STEP_S = 470.0
_WARMS_S = 70.0
_CONFIG = "Quiet.json"
_POWER_W: Mapping[HeatSource, float] = {"cpu": 142.0, "gpu": 250.0}
_NOT_TESTED = (
    "System Fan 5 / Pump has not finished both tests, so it keeps its current curve."
)
_GPU_FOUND = GpuFound(separate=True, runs_load=True)
_FEW_CORES = 4
_HOT_CORE = ("demo/cpu-temp", 5.0)
"""What gets how much hotter with so few busy cores."""
_FEW = f"CPU load on {_FEW_CORES} cores"
_CHECKING = "Checking the new speeds together"

type Heats = Mapping[str, tuple[float, Mapping[str, float]]]
"""By temperature: how much warmer a load makes it with all fans at full speed, and what
each fan adds to that when it stops."""

HEATS: Heats = {
    "demo/cpu-temp": (25.0, {"demo/cpu": 17.0, "demo/rear": 5.0, "demo/top": 1.0}),
    "demo/gpu-temp": (30.0, {"demo/front": 8.0, "demo/rear": 2.5}),
    "demo/memory/1": (8.0, {"demo/front": 3.0, "demo/rear": 4.0}),
    "demo/memory/2": (9.0, {"demo/front": 3.0, "demo/rear": 4.0}),
    "/lpc/demo/temperature/0": (6.0, {"demo/front": 5.0, "demo/top": 8.0}),
    "/lpc/demo/temperature/1": (9.0, {"demo/front": 6.0}),
    "/lpc/demo/temperature/2": (18.0, {"demo/cpu": 12.0}),
    "/lpc/demo/temperature/4": (15.0, {"demo/cpu": 9.0, "demo/top": 6.0}),
    "/lpc/demo/temperature/5": (0.0, {}),
}


@dataclass
class DemoHeat:
    """How much warmer the PC is than usual, for its load and its fans."""

    clock: Callable[[], float]
    heats: Heats = field(default_factory=lambda: HEATS)
    under_load: bool = False
    few_cores: bool = False
    faster: float = 1.0
    """More heat than the usual load gives, for a test that ends by itself."""
    _warmer: dict[str, float] = field(default_factory=dict)
    _at: float | None = None

    def warmer(self, percents: Mapping[str, float]) -> Mapping[str, float]:
        now, before = self.clock(), self._at
        self._at = now
        share = 1.0 if before is None else 1 - math.exp((before - now) / _WARMS_S)
        for sensor, (load, fans) in self.heats.items():
            goal = 0.0
            if self.under_load:
                goal = load * self.faster + sum(
                    degrees * (1 - percents.get(fan, FULL) / FULL)
                    for fan, degrees in fans.items()
                )
                if self.few_cores and sensor == _HOT_CORE[0]:
                    goal += _HOT_CORE[1]
            now_c = self._warmer.get(sensor, 0.0)
            self._warmer[sensor] = now_c + (goal - now_c) * share
        return self._warmer


@dataclass
class DemoCooling:
    """What goes wrong with the cooling test and the curves."""

    heat: DemoHeat
    sleep: Callable[[float], None]
    battery: bool = False
    fails_check: bool = False
    impossible: bool = False
    """No curves can be made."""
    until: Callable[[CoolingProgress], bool] = lambda now: False
    """The test tells this once it has got there."""
    then: Callable[[], None] = lambda: None
    """Called at that moment, on the thread of the test."""
    waits: threading.Event | None = None
    """Saving and switching take until this is set."""
    latest: SavedCooling | None = None
    current: str = _CONFIG
    """The config that FanControl uses."""
    gpu: GpuFound = _GPU_FOUND
    library: DemoLibrary = field(default_factory=DemoLibrary)
    fits: list[tuple[CoolingResult, Fit]] = field(default_factory=list)
    """What is said of these results. For others, only the fans' names count."""
    unseen: str = ""
    """A fan that shows no RPM. Only people know whether it is still the same."""

    def fit(
        self,
        result: CoolingResult,
        fans: Sequence[Fan],
        temperatures: Sequence[Temperature],
        readings: Readings,
        sound: Profile | None = None,
        sound_is_newer: bool | None = None,
    ) -> Fit:
        for known, said in self.fits:
            if known is result:
                return said
        there = {fan.identifier: fan.name for fan in fans}
        gone = [n for fan, n in result.fans.items() if there.get(fan) != n]
        if gone:
            return Fit("test", (f"FanControl no longer shows {listed(gone)}.",))
        for fan, name in result.fans.items():
            if name == self.unseen:
                why = f"{name} shows no RPM."
                unseen = FanFit(fan, name, "cannot-tell", why, waits=False)
                return Fit("cannot-tell", (why,), (unseen,))
        return Fit("fits")


class _StoppedError(Exception):
    """The text is for the user."""


class _DemoRun:
    """Satisfies CoolingRun, with a tenth of the readings of a real test."""

    def __init__(
        self, link: LongTestLink, setup: CoolingSetup, pc: DemoCooling
    ) -> None:
        self._link = link
        self._setup = setup
        self._pc = pc
        self._skip = threading.Event()
        self._plan = setup.plan
        self._names = {f.identifier: f.name for f in link.fans()}
        missing = open_steps(self._plan, setup.earlier)
        self._missing = missing
        everyday_s = self._plan.everyday_s if setup.earlier is None else 0.0
        earlier = setup.earlier
        self._few = None if earlier is None else earlier.few_cores
        self._time = TimeLeft(
            self._plan, missing, everyday_s, check=True, earlier=earlier
        )
        slower = len(self._plan.fans) * len(self._plan.percents)
        self._total = len(self._plan.loads) * (slower + steps_with_all(self._plan))
        self._shared = _shared(self._plan)
        self._steps = [] if earlier is None else [*earlier.steps]
        self._checks: list[CoolingStep] = []
        self._checked: Mapping[str, float] = {}
        self._notes: tuple[str, ...] = ()
        self._part = max((step.part + 1 for step in self._steps), default=0)
        self._now = CoolingProgress("checking", "", 0, 0)
        self._told: tuple[str, int | None] | None = None
        self._percents: dict[str, float] = {}

    def skip_everyday(self) -> None:
        self._skip.set()

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: threading.Event,
        save: Callable[[CoolingResult], None],
    ) -> CoolingResult:
        self._tell_people, self._cancelled, self._save = on_progress, cancelled, save
        why = ""
        try:
            self._measure()
        except _StoppedError as stopped:
            why = str(stopped)
        self._pc.heat.under_load = False
        self._pc.heat.faster = 1.0
        self._tell("restoring", "Restoring your fan settings")
        lost = ""
        try:
            self._link.end()
        except FanControlError as error:
            lost = str(error)
        if not why and not lost:
            return self._result()
        ended = (f"{ENDED_EARLY} {why}",) if why else ()
        measured = self._result(*ended) if self._steps else None
        raise CoolingTestError(
            f"{lost} {why}".strip(),
            measured,
            fans_back=not lost,
            ended=why,
        )

    def _measure(self) -> None:
        plan = self._plan
        if self._time.everyday_s:
            while self._time.everyday_s > 0 and not self._skip.is_set():
                self._tell("everyday", "Use your PC as usual")
                self._read()
            self._time.everyday_over()
        self._link.begin(plan.fans, FULL, self._setup.limits)
        self._percents = dict.fromkeys(plan.fans, FULL)
        for loads, fans in self._missing.items():
            self._cool_down(loads)
            name = load_name(loads)
            self._step("load-rise", f"{name}, all fans at 100%", loads)
            if self._few is None and loads == in_which(self._plan.loads):
                hot = self._on_few_cores("few-cores", f"{name}, {_FEW}", loads)
                self._few = FewCores(loads, _FEW_CORES, _HOT_CORE[:1], (hot,))
                self._time.few_cores_finished(2)
            shared = f"{name}, all fans at {self._shared:.0f}%"
            if self._plan.slows_together:
                self._step("shared", shared, loads, percent=self._shared)
            for fan, percents in fans.items():
                for percent in percents:
                    speed = own_speed(percent, self._shared)
                    message = f"{name}, {self._names[fan]} at {speed:.0f}%"
                    self._step("step", message, loads, fan, speed, percent)
            self._step("repeat", f"{shared} again", loads, percent=self._shared)
            few = self._few
            if few is not None and few.loads == loads and len(few.steps) == 1:
                hot = self._on_few_cores(
                    "few-cores", f"{name}, {_FEW}", loads, self._shared
                )
                self._few = replace(few, steps=(*few.steps, hot))
                self._time.few_cores_finished(1)
            self._pc.heat.under_load = False
        self._check()

    def _cool_down(self, loads: tuple[Load, ...]) -> None:
        self._pc.heat.under_load = False
        for _ in range(round(COOL_DOWN_S / _READ_S / 2)):
            self._tell("cool-down", "Letting the PC cool down", loads)
            self._read()

    def _check(self) -> None:
        """The first round is a bit too hot, as fans do more together than alone."""
        loads = self._plan.loads[-1]
        if not self._missing:
            self._cool_down(loads)
        self._pc.heat.under_load = True
        for number, share in enumerate((0.35, 0.45), 1):
            speeds = {fan: _needed(fan, share) for fan in self._plan.fans}
            message = f"{_CHECKING} (round {number})"
            self._set(speeds)
            self._checks.append(self._settle("check", message, loads, which=number))
            self._time.check_step_finished()
        if self._few is not None and not self._pc.fails_check:
            hot = self._on_few_cores("check", f"{_CHECKING}, {_FEW}", loads, which=2)
            self._few = replace(self._few, check=hot)
        self._time.few_cores_finished(0)
        if self._pc.fails_check:
            self._notes = (
                (
                    "The new speeds are not confirmed: with them, GPU core still got "
                    f"{OVER_LIMIT} under load."
                ),
            )
        else:
            self._checked = {f: round(p, 1) for f, p in self._percents.items()}
        self._save(self._result())

    def _step(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...],
        fan: str | None = None,
        percent: float = FULL,
        asked: float | None = None,
    ) -> None:
        """asked: its speed in the plan, if it runs at another one."""
        self._pc.heat.under_load = True
        others = self._shared if fan is not None else percent
        speeds = dict.fromkeys(self._plan.fans, others)
        self._set(speeds if fan is None else speeds | {fan: percent})
        step = self._settle(stage, message, loads, fan, percent)
        self._steps.append(step if asked is None else replace(step, asked=asked))
        self._time.step_finished()
        self._save(self._result())

    def _on_few_cores(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...],
        percent: float = FULL,
        *,
        which: int = 0,
    ) -> CoolingStep:
        self._time.few_cores_started()
        self._pc.heat.few_cores = True
        try:
            return self._settle(
                stage, message, loads, percent=percent, which=which, cores=_FEW_CORES
            )
        finally:
            self._pc.heat.few_cores = False

    def _settle(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...],
        fan: str | None = None,
        percent: float = FULL,
        *,
        which: int = 0,
        cores: int = 0,
    ) -> CoolingStep:
        readings = self._read()
        seconds = REST_S + TRY_S if cores else _STEP_S
        for _ in range(round(seconds / _READ_S)):
            self._tell(stage, message, loads, fan, percent, which=which, cores=cores)
            readings = self._read()
        shown = {s: c for s, c in readings.temperatures.items() if c is not None}
        return CoolingStep(
            loads,
            dict(self._percents),
            shown,
            True,
            _POWER_W,
            fan=fan,
            asked=percent,
            part=self._part,
        )

    def _set(self, slower: Mapping[str, float]) -> None:
        for fan in self._plan.fans:
            self._percents[fan] = slower.get(fan, FULL)
            self._link.set_percent(fan, self._percents[fan])

    def _read(self) -> Readings:
        if self._cancelled.is_set():
            raise _StoppedError(STOPPED)
        self._pc.sleep(_READ_S)
        readings = self._link.read()
        loaded = self._pc.heat.under_load
        self._time.tick(_READ_S, loaded=loaded)
        names = {t.identifier: t.name for t in self._link.temperatures()}
        for sensor, limit in self._setup.limits.items():
            value = readings.temperatures.get(sensor)
            if loaded and value is not None and value >= limit + TOO_WARM_C:
                raise _StoppedError(
                    f"{names[sensor]} got {OVER_LIMIT} with every tested fan at full "
                    "speed, so the test stopped."
                )
        return readings

    def _tell(
        self,
        stage: CoolingStage,
        message: str,
        loads: tuple[Load, ...] = (),
        fan: str | None = None,
        percent: float | None = None,
        *,
        which: int = 0,
        cores: int = 0,
    ) -> None:
        left = self._time.seconds
        minutes = None if left is None else math.ceil(left / 60)
        if (told := (message, minutes)) == self._told:
            return
        self._told = told
        now = CoolingProgress(
            stage,
            message,
            self._total - self._time.steps,
            self._total,
            left,
            self._time.everyday_s,
            loads,
            fan,
            percent if fan is not None or percent != FULL else None,
            which,
            others=self._shared,
            cores=cores,
        )
        if self._pc.until(now):
            self._pc.then()
        self._tell_people(now)

    def _result(self, *notes: str) -> CoolingResult:
        temperatures = self._link.temperatures()
        return CoolingResult(
            self._plan,
            {fan: self._names[fan] for fan in self._plan.fans},
            {t.identifier: t.name for t in temperatures},
            self._setup.limits,
            tuple(self._steps),
            _nothing(),
            _rises(self._steps),
            notes=(*self._notes, *notes),
            checks=tuple(self._checks),
            checked=self._checked,
            has_gpu=self._setup.has_gpu,
            few_cores=self._few,
            up_to_limits=True,
        )


def _shared(plan: CoolingTestPlan) -> float:
    """The processor gets too warm here with all fans at the slowest."""
    return max(plan.shared) if plan.slows_together else FULL


def _nothing() -> TemperatureLog:
    return TemperatureLog(1.0, {})


def _rises(steps: Sequence[CoolingStep]) -> tuple[TemperatureLog, ...]:
    """From a cool PC to the first step under load."""
    if not steps:
        return ()
    values = {s: np.linspace(35.0, c, 30) for s, c in steps[0].temperatures.items()}
    return (TemperatureLog(10.0, values),)


def _needed(fan: str, share: float) -> float:
    """share: 0 as slow as can be, 1 full speed."""
    slowest = {"demo/cpu": 40.0, "demo/rear": 25.0, "demo/front": 35.0}.get(fan, 20.0)
    return round((slowest + (FULL - slowest) * share) / 5) * 5.0


def example_cooling(
    fans: Mapping[str, str],
    sensors: Mapping[str, tuple[str, float]],
    heats: Heats = HEATS,
    *,
    checked: bool = True,
) -> CoolingResult:
    """Made up: a whole quick test. sensors: name and usual temperature of each."""
    plan = CoolingTestPlan.quick(tuple(fans))
    if not any("gpu" in sensor for sensor in sensors):
        plan = replace(plan, loads=(("cpu", "ram"),))
    loads = plan.loads[0]

    shared = dict.fromkeys(fans, _shared(plan))

    def step(
        percents: Mapping[str, float], fan: str | None = None, asked: float = FULL
    ) -> CoolingStep:
        shown = {
            sensor: usual
            + heats[sensor][0]
            + sum(
                degrees * (1 - percents.get(f, FULL) / FULL)
                for f, degrees in heats[sensor][1].items()
            )
            for sensor, (_, usual) in sensors.items()
            if sensor in heats
        }
        everything = dict.fromkeys(fans, FULL) | dict(percents)
        return CoolingStep(
            loads, everything, shown, True, _POWER_W, fan=fan, asked=asked
        )

    limits = {"cpu": 85.0, "gpu": 80.0, "memory": 65.0, "/lpc/demo/temperature/4": 90.0}
    slowed = step(shared, asked=_shared(plan)) if plan.slows_together else step({})
    slower = own_speed(plan.percents[0], _shared(plan))
    alone = (step(shared | {fan: slower}, fan, plan.percents[0]) for fan in fans)
    steps = (step({}), *((slowed,) if plan.slows_together else ()), *alone, slowed)
    together = {fan: _needed(fan, 0.45) for fan in fans}
    checks = (step(together),) if checked else ()
    few = FewCores(
        loads,
        _FEW_CORES,
        _HOT_CORE[:1],
        tuple(
            map(
                _with_few_cores,
                (steps[0], slowed) if plan.slows_together else steps[:1],
            )
        ),
        check=_with_few_cores(checks[0]) if checks else None,
    )
    return CoolingResult(
        plan,
        dict(fans),
        {sensor: name for sensor, (name, _) in sensors.items()},
        {s: limit for s in sensors for key, limit in limits.items() if key in s},
        steps,
        _nothing(),
        _rises(steps),
        checks=checks,
        checked=together if checked else {},
        has_gpu=any("gpu" in sensor for sensor in sensors),
        few_cores=few,
        up_to_limits=True,
    )


def _with_few_cores(step: CoolingStep) -> CoolingStep:
    sensor, hotter = _HOT_CORE
    shown = {
        s: c + (hotter if s == sensor else 0) for s, c in step.temperatures.items()
    }
    return replace(step, temperatures=shown)


def stopped(result: CoolingResult, why: str, fans: int = 2) -> CoolingResult:
    """The same after so many fans."""
    return replace(
        result,
        steps=result.steps[: fans + steps_with_all(result.plan) - 1],
        notes=(f"{ENDED_EARLY} {why}",),
        checks=(),
        checked={},
    )


def _curve_now(percent: float) -> tuple[Point, ...]:
    return ((20.0, percent - 10), (50.0, percent), (75.0, 85.0), (85.0, 100.0))


def _propose(
    profile: Profile, cooling: CoolingResult, pc: DemoCooling
) -> ProposedCurves:
    if pc.impossible:
        raise CurveError(
            "No fan was measured at enough speeds, so no new curves were created. Run "
            "the cooling test again."
        )
    sounds = {fan.identifier: fan for fan in profile.fans}
    fans: list[FanCurve] = []
    limits = {"CPU": 85.0, "GPU": 80.0, "RAM": 65.0}
    known = "GPU" if any("gpu" in sensor for sensor in cooling.limits) else "CPU"
    for i, (fan, name) in enumerate(cooling.fans.items()):
        part = known if fan == "demo/front" else "CPU"
        limit = limits[part]
        needed = cooling.checked.get(fan, _needed(fan, 0.45))
        quiet = min(30.0, needed)
        points: list[Point] = [(20.0, quiet), (limit - 20, quiet)]
        skips: tuple[tuple[float, float], ...] = ()
        sound = sounds.get(fan)
        if sound is not None and sound.bad:
            low, high = sound.bad[0].low_percent - 5, sound.bad[0].high_percent + 5
            needed = max(needed, high)
            jump = limit - 20 + 20 * (low - quiet) / max(needed - quiet, 1.0)
            points += [(jump, low), (jump + 0.001, high)]
            skips = ((sound.bad[0].low_percent, sound.bad[0].high_percent),)
        points += [(limit, needed), (limit + FULL_SPEED_C, FULL)]
        text = f"Follows the {part}."
        if part == "CPU" and i == 1:
            text = "Follows the CPU and the RAM."
        text += (
            f" Uses the average temperature of the {part} over 45 seconds, to "
            "smooth out short spikes."
        )
        if fan == "demo/top":
            text = (
                f"Hardly cooled anything in the test, so it stays at {quiet:g}% until "
                "a part gets above its limit."
            )
            from_c, full_c = limit + ALL_FANS_FROM_C, limit + ALL_FANS_C
            points = [(20.0, quiet), (from_c, quiet), (full_c, FULL)]
        if skips:
            text += f" Skips {skips[0][0]:g} to {skips[0][1]:g}%."
        now = () if fan == "demo/top" else _curve_now(40.0 + 5 * (i % 3))
        fans.append(FanCurve(name, text, tuple(points), part, limit, now, skips))
    expected = (
        ExpectedHeat("CPU", "CPU", 85, 85.0, heated=True),
        ExpectedHeat("GPU", "GPU", 80, 78.0, heated=True),
        ExpectedHeat("RAM", "RAM", 65, 55.0, heated=True),
        ExpectedHeat("SSD", "SSD", 70, 44.0, heated=False),
    )
    return ProposedCurves(
        tuple(fans),
        -7.0,
        tuple(one for one in expected if one.part in (known, "CPU", "RAM", "SSD")),
        bool(cooling.checked),
        (_NOT_TESTED,),
        ours="" if pc.current == _CONFIG else pc.current.removesuffix(".json"),
        own=_CONFIG.removesuffix(".json"),
    )


def cooling_services(pc: DemoCooling, folder: Path) -> CoolingServices:
    result_of: dict[str, str] = {}

    def prepare(link: LongTestLink, setup: CoolingSetup) -> CoolingRun:
        result_of["sound"] = setup.sound_file
        return _DemoRun(link, setup, pc)

    def save(result: CoolingResult, path: Path | None) -> Path:
        path = path or pc.library.free(folder, "Cooling 29 December")
        save_cooling(result, path)
        saved = SavedCooling(result, path, datetime.now().date())
        pc.library.add_cooling(saved, datetime.now(), result_of.get("sound", ""))
        return path

    def wait() -> None:
        if pc.waits is not None:
            pc.waits.wait(10)

    def save_curves(
        link: FanLink, proposed: ProposedCurves, sound: str, cooling: str
    ) -> SavedCurves:
        wait()
        place = pc.library.free(folder, "AcoustiCurve quiet (29 December)")
        pc.library.add_curves(place, datetime.now(), cooling)
        return SavedCurves(
            place.stem,
            place,
            _CONFIG.removesuffix(".json"),
            (
                (
                    "Rear exhaust: the new config leaves out its offset of 5%, because "
                    "the new curve was calculated without it."
                ),
                *about_cards(2, 0, _CONFIG.removesuffix(".json"), hides=True),
            ),
        )

    def use_curves(link: FanLink, saved: SavedCurves) -> None:
        wait()
        pc.current = saved.path.name

    def use_own_config(link: FanLink, name: str) -> None:
        wait()
        pc.current = f"{name}.json"

    def in_use(link: FanLink) -> InUse:
        ours = pc.current != _CONFIG
        return InUse(folder / pc.current, _CONFIG.removesuffix(".json"), ours)

    return CoolingServices(
        prepare_test=prepare,
        save=save,
        load_latest=lambda: pc.latest,
        propose_curves=lambda link, profile, cooling: _propose(profile, cooling, pc),
        save_curves=save_curves,
        use_curves=use_curves,
        use_own_config=use_own_config,
        in_use=in_use,
        look_for_gpu=lambda: pc.gpu,
        on_battery=lambda: pc.battery,
        fit=pc.fit,
    )
