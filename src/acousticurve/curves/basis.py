"""What the sound test and the cooling test say together: the ground for new curves."""

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from ..analysis import FanResult
from ..fancontrol.options import NVIDIA_SLOWEST, is_nvidia
from ..limits import FITS_C
from ..measure.board_sensors import wrong_sensors
from ..measure.cooling_model import CoolingResult, CoolingStep, load_name
from ..measure.few_cores import ROOM_C
from ..profile.store import Profile
from .config import identifier, number, objects, section_of
from .effects import CoolingModel, Effect
from .few_cores import FewCoresHeat, few_cores_heat
from .needs import Need, Part, find_needs
from .plan import CurveError
from .search import quietest_speeds
from .sensors import gpu_was_seen
from .speeds import FULL, Range, Speeds, at_least, next_from, usable_speeds

CLOSE_C = 2.0
"""A part that is this far below its limit at full speed leaves little for its fans."""
SLOWEST_UNDER_LOAD = 25.0
"""Percent. Fans may only be slower while the PC is cool."""
_LONGEST_INTERVAL_S = 60.0
_HIGHEST_LIMIT_C = 100.0
"""No test has a higher one, as the curves of FanControl end there."""
_ROUNDED_BY = 1.0
"""A board may show a little more than 100%."""


@dataclass(frozen=True, eq=False)
class Basis:
    model: CoolingModel
    fans: Mapping[str, FanResult]
    """Those that both tests know well enough."""
    sensors: Sequence[str]
    """With a limit, and measured."""
    unmeasured: Sequence[str]
    """With a limit, but the test has no temperature of them."""
    speeds: Mapping[str, Speeds]
    effects: Mapping[str, tuple[Effect, ...]]
    others: Mapping[str, float]
    """Fans that stay on the user's curve. Assume that they are slow."""
    limits: Mapping[str, float]
    coolest: Mapping[str, float]
    """Of each of those sensors, with all the known fans at full speed."""
    targets: Mapping[str, float]
    idle: Mapping[str, float]
    """Fans that cool nothing, at their slowest speed under load."""
    notes: Sequence[str]
    few_cores: FewCoresHeat | None = None
    """If fans can keep the CPU cool enough with only a few busy cores. Only for the
    temperatures of which that is so."""

    def searched(
        self, few: FewCoresHeat | None, model: CoolingModel | None = None
    ) -> CoolingModel:
        """For the needed speeds, which have to do for a few busy cores as well."""
        model = model or self.model.no_cooler_than(())
        if few is None:
            return model
        return model.with_few_cores(few.loads, few.hotter_c, few.share)

    def needs(
        self,
        checks: Sequence[CoolingStep] | None,
        speeds: Mapping[str, Speeds],
        needed: Mapping[str, float],
        parts: Sequence[Part],
    ) -> dict[Part, Need]:
        """Of each part by itself. checks: what the rounds of the check led to, None if
        the needed speeds are only calculated. speeds: from the quiet one of each fan
        up."""
        if checks is not None and not checks:
            # Nobody knows which part the confirmed speeds are for.
            every = Need(needed, frozenset(needed))
            return {
                part: every
                for part in parts
                if not self.targets.keys().isdisjoint(part)
            }
        choices = {
            fan: at_least(one, max(SLOWEST_UNDER_LOAD, self.model.slowest_safe(fan)))
            for fan, one in speeds.items()
            if fan not in self.idle
        }
        return find_needs(
            self.searched(self.few_cores, self.model.no_cooler_than(checks or ())),
            choices,
            {fan: one.quiet for fan, one in speeds.items()},
            self.others,
            self.targets,
            needed,
            parts,
        )

    def quietest(self) -> dict[str, float]:
        """Of the known fans: the least noise that keeps every target, as calculated."""
        choices = {
            fan: at_least(one, max(SLOWEST_UNDER_LOAD, self.model.slowest_safe(fan)))
            for fan, one in self.speeds.items()
            if fan not in self.idle
        }
        held = {**self.others, **self.idle}
        found = quietest_speeds(
            self.searched(self.few_cores), choices, held, self.targets
        )
        if self.few_cores is not None and min(found.values(), default=FULL) >= FULL:
            # Only the load on all cores may cost that much noise.
            found = quietest_speeds(self.searched(None), choices, held, self.targets)
        return {**self.idle, **found}

    def confirmed(self, checked: Mapping[str, float]) -> dict[str, float] | None:
        """What the known fans ran at when all were tried together. None if not all of
        them were, or if another fan ran faster then than it may run now."""
        if not checked.keys() >= {*self.model.fans}:
            return None
        if any(checked[fan] > percent + 0.5 for fan, percent in self.others.items()):
            return None
        return {fan: next_from(one, checked[fan]) for fan, one in self.speeds.items()}

    def confirms_below(self) -> dict[str, float]:
        """How warm each part may get at the new speeds. Its curve gets faster above the
        limit, so a part that settles there is as warm as people allow it."""
        return {sensor: self.limits[sensor] + FITS_C for sensor in self.sensors}


def find_basis(
    profile: Profile, cooling: CoolingResult, config: Mapping[str, object] | None = None
) -> Basis:
    """Raises CurveError where the two do not allow any curve.

    config: the user's own, with each fan's Start % and the speeds to skip.
    """
    if _is_damaged(cooling):
        raise CurveError(
            "The saved result of the cooling test is damaged, so no curves can be "
            "created from it. Run the cooling test again."
        )
    if not gpu_was_seen(cooling):
        raise CurveError(_unseen_gpu(cooling))
    wrong = wrong_sensors(cooling)
    left_out = [left for left in cooling.left_out if left.sensor not in wrong]
    model = CoolingModel(cooling.steps, left_out, cooling.load_rises)
    notes: list[str] = []
    measured = _measured_fans(profile, model, cooling, notes)
    if not measured:
        raise CurveError(
            "No fan has finished both a sound test and a cooling test "
            "yet. Run both tests first."
        )
    fans = _known_fans(measured, model, cooling, notes)
    if not fans:
        raise CurveError(
            "No fan was measured at enough speeds, so no new curves were "
            "created. If the cooling test was stopped or disturbed, "
            "continue it. If it is finished, run the test again."
        )
    limited = [s for s in cooling.limits if s in cooling.names and s not in wrong]
    sensors = [s for s in limited if s in model.sensors]
    if not sensors:
        raise CurveError(
            "None of the measured temperatures has a limit. Set at least "
            "one, then try again."
        )

    notes += [f"{fan.name}: {note}." for fan in fans.values() for note in fan.notes]
    controls = {identifier(c): c for c in objects(section_of(config or {}), "Controls")}
    speeds = {
        fan: _speeds(result, model.slowest(fan), controls.get(fan, {}), notes)
        for fan, result in fans.items()
    }
    effects = {
        fan: tuple(model.effect(fan, sensor, one.quiet) for sensor in sensors)
        for fan, one in speeds.items()
    }
    others = {
        # One that had stalled has 0 there, and nobody may ask a fan for that.
        f: max(model.slowest_measured(f), model.slowest_safe(f), SLOWEST_UNDER_LOAD)
        for f in model.fans
        if f not in fans
    }
    at_full = {**dict.fromkeys(fans, FULL), **others}
    coolest = {sensor: model.temperature(sensor, at_full) for sensor in sensors}
    matters = {e.sensor for several in effects.values() for e in several if e.matters}
    matters |= {
        sensor
        for sensor in sensors
        if model.matter_together(sensor, {fan: s.quiet for fan, s in speeds.items()})
    }
    reached = {
        # Full speed was enough in the test, though maybe not in its warmest room.
        sensor: degrees if (shown := model.shown(sensor, at_full)) is None else shown
        for sensor, degrees in coolest.items()
    }
    targets = _targets(cooling, coolest, reached, matters, notes)
    idle = {
        fan: next_from(speeds[fan], SLOWEST_UNDER_LOAD)
        for fan in fans
        if not any(e.matters for e in effects[fan])
    }
    without = {**at_full, **idle}
    if any(model.temperature(s, without) > most for s, most in targets.items()):
        # The others are not enough, so what these do has to count.
        idle.clear()
    return Basis(
        model,
        fans,
        sensors,
        [sensor for sensor in limited if sensor not in sensors],
        speeds,
        effects,
        others,
        cooling.limits,
        coolest,
        targets,
        idle,
        tuple(notes),
        _kept_on_few_cores(few_cores_heat(cooling), model, cooling, targets, at_full),
    )


def _kept_on_few_cores(
    heat: FewCoresHeat | None,
    model: CoolingModel,
    cooling: CoolingResult,
    targets: Mapping[str, float],
    at_full: Mapping[str, float],
) -> FewCoresHeat | None:
    """Without the temperatures that even full speed gets close to their limit. Curves
    for them would run every fan at nearly 100% for a few degrees."""
    if heat is None:
        return None
    kept = {
        sensor: hotter
        for sensor, hotter in heat.hotter_c.items()
        if sensor in targets
        and heat.temperature(model, sensor, at_full) <= cooling.limits[sensor] - ROOM_C
    }
    return replace(heat, hotter_c=kept) if kept else None


def _unseen_gpu(cooling: CoolingResult) -> str:
    ran = {load for step in cooling.steps for load in step.loads}
    if "gpu" not in ran and any("gpu" in loads for loads in cooling.plan.loads):
        return (
            "The cooling test was stopped before it measured your GPU under load. "
            "Without that, new curves could let it get too hot. Continue the test, "
            "then create them."
        )
    unseen = "no separate GPU was measured under load"
    if cooling.has_gpu:
        why = f"Your PC has a separate GPU, but in this cooling test {unseen}"
    else:
        why = (
            f"In this cooling test {unseen}, and AcoustiCurve cannot tell from the "
            "result whether your PC has one"
        )
    return (
        f"{why}. New curves could let it get too hot, so none were created. Run a new "
        "cooling test."
    )


def _is_damaged(cooling: CoolingResult) -> bool:
    """A file can be whole JSON and still hold what no test measures."""
    steps = [*cooling.steps, *cooling.checks]
    left_out = cooling.left_out
    percents = [percent for step in steps for percent in step.percents.values()]
    percents += [*cooling.checked.values(), *(one.percent for one in left_out)]
    degrees = [celsius for step in steps for celsius in step.temperatures.values()]
    sets = [step.loads for step in steps] + [one.loads for one in left_out]
    logs = (cooling.everyday, *cooling.load_rises)
    return not (
        all(0 <= percent <= FULL + _ROUNDED_BY for percent in percents)
        and all(map(math.isfinite, degrees))
        and all(0 < limit <= _HIGHEST_LIMIT_C for limit in cooling.limits.values())
        and all((*sets, *cooling.plan.loads))
        and all(0 < log.interval_s <= _LONGEST_INTERVAL_S for log in logs)
    )


def _speeds(
    fan: FanResult,
    slowest_cooled: float,
    control: Mapping[str, object],
    notes: list[str],
) -> Speeds:
    starts_at = number(control, "SelectedStart")
    unwanted = skipped_speeds(control)
    speeds = usable_speeds(fan, slowest_cooled, starts_at, unwanted)
    if usable_speeds(fan, slowest_cooled, 0, unwanted).quiet < min(
        speeds.quiet, starts_at
    ):
        notes.append(
            f"{fan.name} never runs slower than {speeds.quiet:g}%, because its Start % "
            f"in FanControl is {starts_at:g}%. Below that it may not start."
        )
    if speeds.hums_everywhere:
        notes.append(
            f"{fan.name} hums at every speed that it can use, so it uses its quietest "
            "one."
        )
    if speeds.quiet == FULL and not any(step.rpm for step in fan.steps):
        notes.append(
            f"{fan.name} has no RPM reading, and background noise masked it. It may be "
            "stopped at slower speeds without anybody noticing, so it runs at 100%."
        )
    return speeds


def skipped_speeds(control: Mapping[str, object]) -> list[Range]:
    """Those that the user has FanControl skip: the third value of a calibration
    point marks one."""
    points = control.get("Calibration")
    ranges: list[Range] = []
    before = False
    for point in points if isinstance(points, list) else []:
        if not isinstance(point, list) or len(point) != 3:
            continue
        percent, _, skip = point
        if not isinstance(percent, int | float):
            continue
        if skip is True:
            low = ranges.pop()[0] if before else float(percent)
            ranges.append((low, float(percent)))
        before = skip is True
    return ranges


def _that_it_can_run(fan: FanResult) -> FanResult:
    """An older result can have speeds that the fan did not really run at."""
    if fan.identifier is None or not is_nvidia(fan.identifier):
        return fan
    return replace(fan, steps=[s for s in fan.steps if s.percent >= NVIDIA_SLOWEST])


def _measured_fans(
    profile: Profile, model: CoolingModel, cooling: CoolingResult, notes: list[str]
) -> dict[str, FanResult]:
    fans: dict[str, FanResult] = {}
    for fan in map(_that_it_can_run, profile.fans):
        if fan.identifier is None or fan.identifier not in model.fans or not fan.steps:
            notes.append(
                f"{fan.name} has not finished both tests, so it keeps its "
                "current curve."
            )
        elif (name := cooling.fans.get(fan.identifier, fan.name)) != fan.name:
            notes.append(
                f'{fan.name} was called "{name}" in the cooling test, so they may be '
                "two different fans. It keeps its current curve. Run both tests again "
                "to get a new one."
            )
        else:
            fans[fan.identifier] = fan
    return fans


def _known_fans(
    fans: Mapping[str, FanResult],
    model: CoolingModel,
    cooling: CoolingResult,
    notes: list[str],
) -> dict[str, FanResult]:
    """Those whose cooling was measured well enough under every load.

    Also if every slower speed got a part too hot under one: that says enough, as the
    fan then runs at the slowest speed that did not.
    """
    known: dict[str, FanResult] = {}
    for fan, result in fans.items():
        unknown = [
            loads
            for loads in cooling.plan.loads
            if not model.knows(fan, loads) and not model.got_too_warm(fan, loads)
        ]
        if not unknown:
            known[fan] = result
            continue
        under = " and the ".join(load_name(loads) for loads in unknown)
        notes.append(
            f"{result.name} was not measured at enough speeds under the {under}, so it "
            "keeps its current curve. The temperature estimates do not include this "
            "curve."
        )
        if (safe := model.slowest_safe(fan)) > model.slowest(fan):
            notes.append(
                f"{result.name}: a part got too hot at slower speeds. Make sure that "
                f"its current curve reaches {safe:g}% when the PC is hot."
            )
    return known


def _targets(
    cooling: CoolingResult,
    coolest: Mapping[str, float],
    reached: Mapping[str, float],
    matters: Collection[str],
    notes: list[str],
) -> dict[str, float]:
    """What each temperature should stay under that fans can change, as in matters."""
    too_warm = [
        cooling.names[s] for s in reached if reached[s] > cooling.limits[s] + FITS_C
    ]
    if too_warm:
        raise CurveError(
            "Even with every fan at full speed, these exceed the limit "
            f"you set: {', '.join(too_warm)}. Set a higher limit or "
            "improve the cooling, then try again."
        )
    targets: dict[str, float] = {}
    for sensor, degrees in coolest.items():
        name, limit = cooling.names[sensor], cooling.limits[sensor]
        close = degrees > limit - CLOSE_C
        if sensor not in matters:
            if close:
                notes.append(
                    f"{name} gets close to its limit, and your fans make little "
                    "difference to it. They still speed up when it does."
                )
            continue
        if close:
            notes.append(
                f"{name} gets close to its limit even with the fans at full speed."
            )
        # Full speed may be only just enough, and no measurement is exact.
        targets[sensor] = max(limit, degrees)
    return targets
