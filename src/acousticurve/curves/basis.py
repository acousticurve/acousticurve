"""What the sound test and the cooling test say together: the ground for new curves."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from ..analysis import FanResult
from ..fancontrol.options import NVIDIA_SLOWEST, is_nvidia
from ..measure.cooling_model import CoolingResult, load_name
from ..profile.store import Profile
from .effects import MATTERS_C, CoolingModel, Effect
from .plan import CurveError
from .search import quietest_speeds
from .speeds import FULL, Speeds, at_least, usable_speeds

MARGIN_C = 3.0
"""The needed speed keeps temperatures this far under their limits."""


@dataclass(frozen=True, eq=False)
class Basis:
    model: CoolingModel
    fans: Mapping[str, FanResult]
    """Those that both tests know well enough."""
    sensors: Sequence[str]
    """With a limit, and measured."""
    speeds: Mapping[str, Speeds]
    effects: Mapping[str, tuple[Effect, ...]]
    others: Mapping[str, float]
    """Fans that stay on the user's curve. Assume that they are slow."""
    targets: Mapping[str, float]
    idle: Mapping[str, float]
    """Fans that cool nothing, at their quiet speed."""
    notes: Sequence[str]

    def quietest(self) -> dict[str, float]:
        """Of the known fans: the least noise that keeps every target, as calculated."""
        choices = {
            fan: at_least(one, self.model.slowest_safe(fan))
            for fan, one in self.speeds.items()
            if fan not in self.idle
        }
        held = {**self.others, **self.idle}
        found = quietest_speeds(self.model, choices, held, self.targets)
        return {**self.idle, **found}


def find_basis(profile: Profile, cooling: CoolingResult) -> Basis:
    """Raises CurveError where the two do not allow any curve."""
    model = CoolingModel(cooling.steps, cooling.left_out)
    notes: list[str] = []
    measured = _measured_fans(profile, model, notes)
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
            "continue it. If it is finished, the slower speeds exceeded "
            "your temperature limits."
        )
    sensors = _limited_sensors(cooling, model, notes)
    if not sensors:
        raise CurveError(
            "None of the measured temperatures has a limit. Set at least "
            "one, then try again."
        )

    speeds = {
        fan: usable_speeds(result, model.slowest(fan)) for fan, result in fans.items()
    }
    notes += [f"{fan.name}: {note}." for fan in fans.values() for note in fan.notes]
    notes += [
        (f"{fans[fan].name} hums at every speed tested, so it uses its quietest one.")
        for fan, one in speeds.items()
        if one.hums_everywhere
    ]
    effects = {
        fan: tuple(model.effect(fan, sensor, one.quiet) for sensor in sensors)
        for fan, one in speeds.items()
    }
    others = {f: model.slowest(f) for f in model.fans if f not in fans}
    targets = _targets(cooling, model, sensors, effects, others, notes)
    idle = {f: speeds[f].quiet for f in fans if not any(e.matters for e in effects[f])}
    return Basis(
        model, fans, sensors, speeds, effects, others, targets, idle, tuple(notes)
    )


def _that_it_can_run(fan: FanResult) -> FanResult:
    """An older result can have speeds that the fan did not really run at."""
    if fan.identifier is None or not is_nvidia(fan.identifier):
        return fan
    return replace(fan, steps=[s for s in fan.steps if s.percent >= NVIDIA_SLOWEST])


def _measured_fans(
    profile: Profile, model: CoolingModel, notes: list[str]
) -> dict[str, FanResult]:
    fans: dict[str, FanResult] = {}
    for fan in map(_that_it_can_run, profile.fans):
        if fan.identifier is not None and fan.identifier in model.fans and fan.steps:
            fans[fan.identifier] = fan
        else:
            notes.append(
                f"{fan.name} has not finished both tests, so it keeps its "
                "current curve."
            )
    return fans


def _known_fans(
    fans: Mapping[str, FanResult],
    model: CoolingModel,
    cooling: CoolingResult,
    notes: list[str],
) -> dict[str, FanResult]:
    """Those whose cooling was measured well enough under every load."""
    known: dict[str, FanResult] = {}
    for fan, result in fans.items():
        unknown = [loads for loads in cooling.plan.loads if not model.knows(fan, loads)]
        if not unknown:
            known[fan] = result
            continue
        under = " and the ".join(load_name(loads) for loads in unknown)
        why = (
            (f"{result.name}: a part got too hot at slower speeds under the {under}")
            if all(model.got_too_warm(fan, loads) for loads in unknown)
            else f"{result.name} was not measured at enough speeds under the {under}"
        )
        notes.append(
            f"{why}, so it keeps its current curve. The temperature "
            "estimates do not include this curve."
        )
    return known


def _limited_sensors(
    cooling: CoolingResult, model: CoolingModel, notes: list[str]
) -> list[str]:
    known = [s for s in cooling.limits if s in cooling.names]
    notes += [
        f"{cooling.names[sensor]} was not measured in the cooling "
        "test, so no curve takes it into account."
        for sensor in known
        if sensor not in model.sensors
    ]
    return [sensor for sensor in known if sensor in model.sensors]


def _targets(
    cooling: CoolingResult,
    model: CoolingModel,
    sensors: Sequence[str],
    effects: Mapping[str, tuple[Effect, ...]],
    others: Mapping[str, float],
    notes: list[str],
) -> dict[str, float]:
    """What each temperature that fans can change should stay under."""
    at_full = {**dict.fromkeys(effects, FULL), **others}
    coolest = {sensor: model.temperature(sensor, at_full) for sensor in sensors}
    too_warm = [cooling.names[s] for s in sensors if coolest[s] >= cooling.limits[s]]
    if too_warm:
        raise CurveError(
            "Even with every fan at full speed, these exceed the limit "
            f"you set: {', '.join(too_warm)}. Set a higher limit or "
            "improve the cooling, then try again."
        )
    targets: dict[str, float] = {}
    for sensor in sensors:
        name, limit = cooling.names[sensor], cooling.limits[sensor]
        close = coolest[sensor] > limit - MARGIN_C
        if not any(
            e.matters for es in effects.values() for e in es if e.sensor == sensor
        ):
            if close:
                notes.append(
                    f"{name} gets close to its limit, and your fans make little "
                    "difference to it."
                )
            continue
        if close:
            notes.append(
                f"{name} gets close to its limit even with the fans at full speed."
            )
        # The last degree would cost a lot of noise and is within measuring error.
        nearly = min(coolest[sensor] + MATTERS_C, (coolest[sensor] + limit) / 2)
        targets[sensor] = max(limit - MARGIN_C, nearly)
    return targets
