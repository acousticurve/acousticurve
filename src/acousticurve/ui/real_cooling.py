"""The cooling test and the curves with the real FanControl and real loads."""

import logging
import threading
from collections.abc import Callable, Collection, Mapping
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from queue import Empty, SimpleQueue

from ..curves.builder import build_plan
from ..curves.check import CurveCheck
from ..curves.config import identifier, objects, section_of, without_hiding
from ..curves.current import current_curve
from ..curves.export import about_cards, export_config
from ..curves.plan import CurveError, CurvePlan
from ..curves.save import save_beside
from ..fancontrol.config import read_config
from ..fancontrol.dotnet import connect_rpc
from ..fancontrol.link import remind
from ..fancontrol.model import FanControlError, FanLink, LongTestLink
from ..fancontrol.restore import switched_to
from ..fancontrol.startup import RunKey
from ..fancontrol.warmth import by_part
from ..measure.cooling import CoolingProgress, CoolingTest
from ..measure.cooling_model import CoolingResult
from ..measure.cooling_store import save_cooling
from ..measure.graphics_load import has_graphics_card, has_separate_gpu
from ..measure.loads import ProcessLoads
from ..measure.power import NvidiaPower
from ..measure.processor_power import ProcessorPower
from ..profile.store import Profile
from .cooling_results import spins_from
from .desktop import on_battery
from .free_name import free_path
from .library import read_cooling
from .own_config import OWN_CONFIGS, OwnConfigs, Used
from .services import (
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
from .state import day_name

_CHANGED = (
    "Your FanControl config has changed since these curves were calculated, so they "
    "are calculated again. Look at them once more, then save."
)
_LONGEST_TRY_S = 20.0

_logger = logging.getLogger(__name__)


def real_cooling(
    folder: Path, work: Path, own_config: Callable[[], Path]
) -> CoolingServices:
    """folder: for the results. work: the one that the fans were connected with.
    own_config: the one that FanControl uses, as FanControlLink.user_config tells it. It
    can be one that the app has saved."""
    configs = OwnConfigs(folder / OWN_CONFIGS)

    def used() -> Used:
        return configs.look(own_config())

    def propose_curves(
        link: FanLink, sound: Profile, cooling: CoolingResult
    ) -> ProposedCurves:
        found = used()
        config = read_config(found.base)
        plan = build_plan(sound, cooling, config)
        proposed = propose(plan, config, link, read_config(own_config()))
        return replace(
            proposed,
            ours=found.ours,
            own=found.own,
            list_is_damaged=configs.is_damaged,
        )

    def save_curves(
        link: FanLink, proposed: ProposedCurves, sound: str, cooling: str
    ) -> SavedCurves:
        found = used()
        of_app = configs.sensors_of(found.base)
        saved, sensors = _save_curves(link, proposed, found, of_app)
        own = found.base if found.own else None
        configs.remember(saved.path, own, sound, cooling, sensors)
        return saved

    def in_use() -> InUse:
        found, now = used(), own_config()
        if not found.ours:
            return InUse(now, found.own, ours=False)
        _, cooling = configs.made_from(now)
        base = found.base if found.own else None
        fans = _fans_with_curves(now, base, folder / cooling if cooling else None)
        return InUse(now, found.own, ours=True, fans=fans)

    def use_own_config(name: str) -> None:
        found = used()
        # People may have loaded another one since the name was shown.
        if not found.ours or found.own != name:
            raise FanControlError(
                f'FanControl is not using new curves that were made for "{name}". '
                "Load the config that you want in FanControl."
            )
        _use(SavedCurves(name, found.base, name), work)

    return CoolingServices(
        prepare_test=lambda link, setup: _Run(link, setup, work, lambda: used().base),
        save=lambda result, path: _save(_with_time(result), path, folder),
        load_latest=lambda: _load_latest(folder),
        propose_curves=propose_curves,
        save_curves=save_curves,
        in_use=lambda link: in_use(),
        use_curves=lambda link, saved: _use(saved, work),
        use_own_config=lambda link, name: use_own_config(name),
        look_for_gpu=_look_for_gpu,
        on_battery=on_battery,
    )


def _look_for_gpu() -> GpuFound:
    separate = has_separate_gpu()
    # This one asks the driver from within the app, and a broken driver can crash it. So
    # only where the other one, in a process of its own, got an answer.
    return GpuFound(separate, runs_load=bool(separate) and _runs_load())


def _runs_load() -> bool:
    """Whether wgpu can use a card. A driver that hangs or fails counts as no, as the
    window waits for the answer."""
    answers: SimpleQueue[bool] = SimpleQueue()

    def ask() -> None:
        try:
            answers.put(has_graphics_card())
        except Exception:
            _logger.exception("the graphics card could not be tried")
            answers.put(False)

    threading.Thread(target=ask, name="graphics card", daemon=True).start()
    try:
        return answers.get(timeout=_LONGEST_TRY_S)
    except Empty:
        _logger.warning("the graphics driver did not answer")
        return False


class _Run:
    """Satisfies CoolingRun."""

    def __init__(
        self,
        link: LongTestLink,
        setup: CoolingSetup,
        work: Path,
        own_config: Callable[[], Path],
    ) -> None:
        self._sound = setup.sound
        self._own_config = own_config
        self._test = CoolingTest(
            link,
            ProcessLoads(work),
            setup.plan,
            setup.limits,
            graphics_power=NvidiaPower(),
            processor_power=ProcessorPower(),
            earlier=setup.earlier,
            air_cooled=setup.air_cooled,
            has_gpu=setup.has_gpu,
            spins_from=spins_from(setup.sound),
        )

    def skip_everyday(self) -> None:
        self._test.skip_everyday()

    def run(
        self,
        on_progress: Callable[[CoolingProgress], None],
        cancelled: threading.Event,
        save: Callable[[CoolingResult], None],
    ) -> CoolingResult:
        # Now, as FanControl uses the test's config later.
        config = read_config(self._own_config())

        def make_check(result: CoolingResult) -> CurveCheck:
            return CurveCheck(self._sound, result, config)

        return self._test.run(
            on_progress, cancelled.is_set, save, make_check=make_check
        )


def _fans_with_curves(
    saved: Path, own: Path | None, cooling: Path | None
) -> tuple[str, ...]:
    """Those that have a new curve in a config of the app: the fans of its cooling test.
    Without that, those with another curve than in the user's own config."""
    if cooling is not None:
        try:
            return tuple(read_cooling(cooling).result.plan.fans)
        except (OSError, ValueError) as error:
            _logger.warning("the cooling test of a config is not there: %s", error)
    if own is None:
        return ()
    before, now = _chosen_curves(own), _chosen_curves(saved)
    return tuple(fan for fan, curve in now.items() if curve != before.get(fan))


def _chosen_curves(config: Path) -> dict[str, object]:
    controls = objects(section_of(read_config(config)), "Controls")
    return {identifier(one): one.get("SelectedFanCurve") for one in controls}


def _with_time(result: CoolingResult) -> CoolingResult:
    return replace(result, measured=datetime.now().isoformat())


def _save(result: CoolingResult, path: Path | None, folder: Path) -> Path:
    if path is None:
        path = free_path(folder, f"Cooling {day_name(date.today())}")
    save_cooling(result, path)
    return path


def _load_latest(folder: Path) -> SavedCooling | None:
    found: list[tuple[datetime, SavedCooling]] = []
    for path in folder.glob("Cooling *.json"):
        try:
            cooling = read_cooling(path)
            found.append((cooling.saved or datetime.min, cooling))
        except (OSError, ValueError) as error:
            _logger.warning("skipped a cooling result: %s", error)
    return max(found, key=lambda one: one[0])[1] if found else None


def propose(
    plan: CurvePlan,
    config: dict[str, object],
    link: FanLink,
    now: dict[str, object],
) -> ProposedCurves:
    """The plan, as the page shows it.

    config: the user's own. now: the one that FanControl uses, with the current curves.
    """
    parts = {
        sensor.identifier: part.name
        for part, sensors in by_part(link.temperatures())
        for sensor in sensors
    }
    limits = {s: one.limit_c for one in plan.temperatures for s in one.sensors}
    fans = tuple(
        FanCurve(
            fan.name,
            fan.why,
            fan.points,
            parts.get(fan.over[0], plan.names[fan.over[0]]),
            limits[fan.over[0]],
            current_curve(now, fan.identifier) or (),
            fan.skips,
        )
        for fan in plan.fans
    )
    return ProposedCurves(
        fans,
        plan.change_db,
        _expected(plan, parts),
        plan.checked,
        plan.notes,
        plan,
        config,
    )


def _expected(plan: CurvePlan, parts: Mapping[str, str]) -> tuple[ExpectedHeat, ...]:
    of_part = [parts.get(one.sensors[0], one.name) for one in plan.temperatures]
    return tuple(
        ExpectedHeat(
            # Two drives with a curve each would otherwise have one name.
            part if of_part.count(part) == 1 else one.name,
            part,
            one.limit_c,
            one.predicted_c,
            one.heated,
        )
        for part, one in zip(of_part, plan.temperatures, strict=True)
    )


def _save_curves(
    link: FanLink, proposed: ProposedCurves, used: Used, of_app: Collection[str]
) -> tuple[SavedCurves, Collection[str]]:
    """of_app: the sensors that it has added to this config before. Also gives those in
    the new one."""
    config = read_config(used.base)
    if proposed.plan is None or (
        without_hiding(config) != without_hiding(proposed.config)
    ):
        # Its Start % and the speeds to skip have a part in the plan.
        raise CurveError(_CHANGED)
    names = {one.identifier: one.name for one in (*link.temperatures(), *link.fans())}
    made = export_config(proposed.plan, config, names, of_app)
    path = save_beside(used.base, made.config, date.today())
    left = len(made.left_out), len(made.left_out_sensors)
    cards = about_cards(*left, used.base.stem, hides=made.hides)
    saved = SavedCurves(path.stem, path, used.own, (*made.notes, *cards))
    return saved, made.sensors


def _use(saved: SavedCurves, work: Path) -> None:
    rpc = connect_rpc()
    rpc.load_config(saved.path)
    if not switched_to(rpc, saved.path):
        raise FanControlError(
            f'FanControl did not load "{saved.name}". Load it in FanControl yourself.'
        )
    remind(rpc, work, RunKey(), loaded=True)
