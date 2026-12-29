"""The cooling test and the curves with the real FanControl and real loads."""

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import date, datetime
from pathlib import Path

from ..curves.builder import build_plan
from ..curves.check import CurveCheck
from ..curves.current import current_curve
from ..curves.export import export_config
from ..curves.plan import CurveError, CurvePlan
from ..curves.save import save_beside
from ..fancontrol.config import read_config
from ..fancontrol.dotnet import connect_rpc
from ..fancontrol.model import FanControlError, FanLink, LongTestLink
from ..fancontrol.restore import switched_to
from ..fancontrol.warmth import by_part
from ..measure.cooling import CoolingProgress, CoolingTest
from ..measure.cooling_model import CoolingResult
from ..measure.cooling_store import load_cooling, save_cooling
from ..measure.loads import ProcessLoads
from ..measure.power import NvidiaPower
from ..profile.store import Profile
from .desktop import on_battery
from .services import (
    CoolingServices,
    CoolingSetup,
    ExpectedHeat,
    FanCurve,
    ProposedCurves,
    SavedCooling,
    SavedCurves,
)
from .state import day_name

_CHANGED = (
    "Your FanControl config has changed since these curves were calculated, so they "
    "are calculated again. Look at them once more, then save."
)

_logger = logging.getLogger(__name__)


def real_cooling(
    folder: Path, work: Path, own_config: Callable[[], Path]
) -> CoolingServices:
    """folder: for the results. work: the one that the fans were connected with.
    own_config: the user's, as FanControlLink.user_config tells it."""

    def propose_curves(
        link: FanLink, sound: Profile, cooling: CoolingResult, cooler_c: float
    ) -> ProposedCurves:
        config = read_config(own_config())
        return propose(build_plan(sound, cooling, config, cooler_c), config, link)

    return CoolingServices(
        prepare_test=lambda link, setup: _Run(link, setup, work, own_config),
        save=lambda result, path: _save(result, path, folder),
        load_latest=lambda: _load_latest(folder),
        propose_curves=propose_curves,
        save_curves=lambda link, proposed: _save_curves(link, proposed, own_config()),
        use_curves=lambda link, saved: _use(saved),
        on_battery=on_battery,
    )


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
            earlier=setup.earlier,
            air_cooled=setup.air_cooled,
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


def _save(result: CoolingResult, path: Path | None, folder: Path) -> Path:
    if path is None:
        name = f"Cooling {day_name(date.today())}"
        path, number = folder / f"{name}.json", 1
        while path.exists():
            number += 1
            path = folder / f"{name} ({number}).json"
    save_cooling(result, path)
    return path


def _load_latest(folder: Path) -> SavedCooling | None:
    found: list[tuple[float, Path, CoolingResult]] = []
    for path in folder.glob("Cooling *.json"):
        try:
            found.append((path.stat().st_mtime, path, load_cooling(path)))
        except (OSError, ValueError) as error:
            _logger.warning("skipped a cooling result: %s", error)
    if not found:
        return None
    saved, path, result = max(found, key=lambda one: one[0])
    return SavedCooling(result, path, datetime.fromtimestamp(saved).date())


def propose(
    plan: CurvePlan, config: dict[str, object], link: FanLink
) -> ProposedCurves:
    """The plan, as the page shows it."""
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
            current_curve(config, fan.identifier) or (),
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


def _save_curves(link: FanLink, proposed: ProposedCurves, own: Path) -> SavedCurves:
    config = read_config(own)
    if proposed.plan is None or config != proposed.config:
        # Its Start % and the speeds to skip have a part in the plan.
        raise CurveError(_CHANGED)
    names = {one.identifier: one.name for one in (*link.temperatures(), *link.fans())}
    made = export_config(proposed.plan, config, names)
    path = save_beside(own, made.config, date.today())
    return SavedCurves(path.stem, path, own.stem, made.notes)


def _use(saved: SavedCurves) -> None:
    rpc = connect_rpc()
    rpc.load_config(saved.path)
    if not switched_to(rpc, saved.path):
        raise FanControlError(
            f'FanControl did not load "{saved.name}". Load it in FanControl yourself.'
        )
