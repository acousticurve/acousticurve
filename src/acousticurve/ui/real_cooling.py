"""The cooling test and the curves with the real FanControl and real loads."""

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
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
from .own_config import OwnConfigs, Used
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
    own_config: the one that FanControl uses, as FanControlLink.user_config tells it. It
    can be one that the app has saved."""
    configs = OwnConfigs(folder / "own-configs.json")

    def used() -> Used:
        return configs.look(own_config())

    def propose_curves(
        link: FanLink, sound: Profile, cooling: CoolingResult, cooler_c: float
    ) -> ProposedCurves:
        found = used()
        config = read_config(found.base)
        plan = build_plan(sound, cooling, config, cooler_c)
        proposed = propose(plan, config, link, read_config(own_config()))
        return replace(proposed, ours=found.ours, own=found.own)

    def save_curves(link: FanLink, proposed: ProposedCurves) -> SavedCurves:
        found = used()
        saved = _save_curves(link, proposed, found)
        configs.remember(saved.path, found.base if found.own else None)
        return saved

    return CoolingServices(
        prepare_test=lambda link, setup: _Run(link, setup, work, lambda: used().base),
        save=lambda result, path: _save(result, path, folder),
        load_latest=lambda: _load_latest(folder),
        propose_curves=propose_curves,
        save_curves=save_curves,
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


def spins_from(sound: Profile) -> dict[str, float]:
    """The slowest speed at which each fan surely spins, by identifier. Without those of
    which nothing is known.

    It had an RPM, or it was heard. A fan is louder the faster it runs, so if the
    background noise masks one speed, what was heard at a slower one was not the fan.
    """
    found: dict[str, float] = {}
    for fan in sound.fans:
        steps = [s for s in fan.steps if s.steady] or fan.steps
        masked = max((s.percent for s in steps if s.at_background), default=-1.0)
        spins = [s.percent for s in steps if s.percent > masked]
        if any(s.rpm is not None for s in steps):
            spins = [s.percent for s in steps if s.rpm]
        if fan.identifier is not None and spins:
            found[fan.identifier] = min(spins)
    return found


def _save_curves(link: FanLink, proposed: ProposedCurves, used: Used) -> SavedCurves:
    config = read_config(used.base)
    if proposed.plan is None or config != proposed.config:
        # Its Start % and the speeds to skip have a part in the plan.
        raise CurveError(_CHANGED)
    names = {one.identifier: one.name for one in (*link.temperatures(), *link.fans())}
    made = export_config(proposed.plan, config, names)
    path = save_beside(used.base, made.config, date.today())
    return SavedCurves(path.stem, path, used.own, made.notes)


def _use(saved: SavedCurves) -> None:
    rpc = connect_rpc()
    rpc.load_config(saved.path)
    if not switched_to(rpc, saved.path):
        raise FanControlError(
            f'FanControl did not load "{saved.name}". Load it in FanControl yourself.'
        )
