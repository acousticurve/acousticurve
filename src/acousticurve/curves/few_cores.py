"""How warm the CPU gets if only a few of its cores are busy, as in many games."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from ..measure.cooling_model import CoolingResult, CoolingStep, FewCores, Load
from ..measure.few_cores import ROOM_C, has_more_room, whole_load
from .effects import CoolingModel
from .speeds import FULL

MARGIN_C = 3.0
"""The needed speeds keep it this far below its limit. That is closer than under the
load on all cores: the curves get faster there, up to 100% at the limit, and find the
speed that is enough. But the check needs some room, as it ends 2 degrees below."""
CONFIRMED_C = 2.0
_USUAL_SHARE = 0.85
"""Of what fans do under the load on all cores, where nobody knows the power."""
_TRUST_C2 = 25.0
"""How much warmer the CPU has to get with slower fans, squared, for its temperatures to
count as much as its power. Each of them can be off by a degree."""


@dataclass(frozen=True)
class FewCoresHeat:
    loads: tuple[Load, ...]
    hotter_c: Mapping[str, float]
    """Than with all cores busy, for each temperature of the CPU, with all fans at
    100%."""
    share: float
    """How much of what slower fans do under that load they do under this one. A few
    cores draw less power, and only that heat reaches the fans."""

    def temperature(
        self, model: CoolingModel, sensor: str, percents: Mapping[str, float]
    ) -> float:
        fastest = model.under_load(self.loads, sensor, dict.fromkeys(percents, FULL))
        slower = model.under_load(self.loads, sensor, percents) - fastest
        return fastest + self.hotter_c[sensor] + self.share * slower


type Room = Literal["none", "little", "enough", "unknown"]


@dataclass(frozen=True)
class OnFewCores:
    """What the test found, for the user."""

    cores: int
    sensor: str
    reached_c: float
    """With all fans at 100%."""
    limit_c: float
    hotter_c: float | None
    """Than with all cores busy. None if it was stopped before that showed, as it came
    too close to its limit. It would have got hotter still."""
    checked: bool | None
    """The new speeds kept the CPU below its limit then as well. None if no speeds were
    confirmed yet."""
    room: Room
    """Between reached_c and the limit, for slower fans. Unknown if it was stopped near
    a limit that was lower than the one now."""


def on_few_cores(cooling: CoolingResult) -> OnFewCores | None:
    """None if the CPU did not get hotter then, or nobody tried."""
    few = cooling.few_cores
    if few is None:
        return None
    if few.too_hot:
        limit = cooling.limits.get(few.too_hot)
        if limit is None:
            return None
        room: Room = "unknown" if has_more_room(few, cooling.limits) else "none"
        kept = False if cooling.checked else None
        return OnFewCores(
            few.cores, few.too_hot, few.reached_c, limit, None, kept, room
        )
    heat = few_cores_heat(cooling)
    if heat is None:
        return None
    reached = few.steps[0].temperatures
    rooms = {s: cooling.limits[s] - reached[s] for s in heat.hotter_c}
    sensor = min(rooms, key=rooms.__getitem__)
    room = "enough"
    if rooms[sensor] < ROOM_C:
        room = "none" if rooms[sensor] <= CONFIRMED_C else "little"
    return OnFewCores(
        few.cores,
        sensor,
        reached[sensor],
        cooling.limits[sensor],
        heat.hotter_c[sensor],
        _is_checked(cooling, few) if cooling.checked else None,
        room,
    )


def _is_checked(cooling: CoolingResult, few: FewCores) -> bool:
    """Not if the test was stopped before that, or found no speeds that are enough."""
    if few.check is None:
        return False
    found = few.check.temperatures
    return all(
        found[sensor] <= cooling.limits[sensor] - CONFIRMED_C
        for sensor in few.sensors
        if sensor in found and sensor in cooling.limits
    )


def few_cores_heat(cooling: CoolingResult) -> FewCoresHeat | None:
    """None if that load does not make the CPU hotter, or nobody knows by how much."""
    few = cooling.few_cores
    if few is None:
        return None
    pairs = [
        (whole, step)
        for step in few.steps
        if (whole := whole_load(cooling.steps, step)) is not None
    ]
    if not pairs or pairs[0][1].asked < FULL:
        return None
    whole, step = pairs[0]
    hotter = {
        sensor: step.temperatures[sensor] - whole.temperatures[sensor]
        for sensor in few.sensors
        if sensor in step.temperatures
        and sensor in whole.temperatures
        and sensor in cooling.limits
    }
    if not hotter:
        return None
    share = _share(pairs, max(hotter, key=hotter.__getitem__))
    return FewCoresHeat(few.loads, hotter, share)


def _share(pairs: Sequence[tuple[CoolingStep, CoolingStep]], sensor: str) -> float:
    whole, few = pairs[0]
    before, now = whole.power_w.get("cpu", 0.0), few.power_w.get("cpu", 0.0)
    likely = min(now / before, 1.0) if before > 0 and now > 0 else _USUAL_SHARE
    if len(pairs) < 2:
        return likely
    slow_whole, slow_few = pairs[1]
    all_c = slow_whole.temperatures[sensor] - whole.temperatures[sensor]
    few_c = slow_few.temperatures[sensor] - few.temperatures[sensor]
    found = (few_c * all_c + _TRUST_C2 * likely) / (all_c**2 + _TRUST_C2)
    return min(max(found, 0.0), 1.0)
