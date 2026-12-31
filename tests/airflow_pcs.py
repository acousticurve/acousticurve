"""Typical PCs whose fans share airflow, for the tests of the cooling test.

A fan that hardly matters while the others run fast can matter a lot once they are slow.
How much so nobody knows of a PC, so there are four kinds, from none of it to a lot.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal, get_args, override

import numpy as np
from cooling_pc import FULL, Cores, Part, SimulatedPC
from typical_pcs import TYPICAL_PCS, TypicalPC

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.fancontrol.guards import is_memory
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling_model import HeatSource, Load, Shares
from acousticurve.profile.store import Profile

type Overlap = Literal["adds up", "multiplies", "parallel", "redundant"]
"""Each fan cools by itself; or what they do multiplies; or their air adds up, and the
heat is divided by it; or the same with a cooler that has far too much air at 100%."""
OVERLAPS: tuple[Overlap, ...] = get_args(Overlap.__value__)

_SLOWEST_BLOWS = 5.0
_TYPICAL = tuple(
    pc for pc in TYPICAL_PCS if len(pc.signals or pc.fans) > 1 and not pc.fahrenheit
)
_LIMITS_C = {"cpu": 85.0, "gpu": 80.0, "ram": 65.0, "drive": 70.0}
"""As the page sets them."""
type _Kind = Literal["cpu", "gpu", "ram", "drive"]


@dataclass(frozen=True)
class AirflowPart(Part):
    """fans: how much of the air at this part comes from each. They sum up to 1."""

    overlap: Overlap = "adds up"
    all_slow: float = 0.3
    """How much more the part warms with every fan at 40%, as a share."""
    bends: float = 0.9
    """The airflow is the speed to this power."""
    crowded: tuple[float, float] = (0.9, 1.5)
    """For the redundant kind: how much of the cooling is air, and how steep it is."""
    cooler_s: float = 60.0

    @override
    def aims(self, shares: Shares, percent: Mapping[str, float]) -> list[float]:
        chip, cooler = super().aims(shares, dict.fromkeys(percent, FULL))
        more = self.held_back(percent) - 1
        return [chip, cooler + (chip + cooler) * more]

    def held_back(self, percent: Mapping[str, float]) -> float:
        """How many times as warm it gets as with all fans at full speed. What heats up
        more with the same power also takes that much longer."""
        at_40 = self._extra(dict.fromkeys(percent, 40.0))
        return 1 + self.all_slow * self._extra(percent) / at_40

    def _extra(self, percent: Mapping[str, float]) -> float:
        air = {
            fan: (max(percent[fan], _SLOWEST_BLOWS) / FULL) ** self.bends
            for fan in self.fans
        }
        total = sum(share * air[fan] for fan, share in self.fans.items())
        match self.overlap:
            case "adds up":
                return sum(s * (1 / air[fan] - 1) for fan, s in self.fans.items())
            case "multiplies":
                return (
                    math.prod(
                        1 + 0.6 * s * (1 / air[fan] - 1) for fan, s in self.fans.items()
                    )
                    - 1
                )
            case "parallel":
                return 2 / (1 + total) - 1
            case "redundant":
                share, steep = self.crowded
                return math.pow(1 - share + share * total, -steep) - 1


@dataclass
class AirflowPC(SimulatedPC):
    """Also has the small ups and downs of a real one, and a room that gets warmer."""

    limits: Mapping[str, float] = field(default_factory=dict)
    typical: TypicalPC = TYPICAL_PCS[0]
    overlap: Overlap = "adds up"
    loud_db: Mapping[str, float] = field(default_factory=dict)
    hums_at: Mapping[str, float] = field(default_factory=dict)
    spins_from: Mapping[str, float] = field(default_factory=dict)
    warms_c: float = 0.0
    """The room, within two hours."""
    noise: np.random.Generator = field(default_factory=np.random.default_rng)
    over_c: float = -math.inf
    """The most that a part was above its limit while the test had the fans."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.stops_below = {f: at - 2 for f, at in self.spins_from.items()}
        self._began, self._done = self.now, self.now
        self._wanders = dict.fromkeys(self.parts, 0.0)
        self._cold = self.room
        for key, part in self.parts.items():
            self.heat[key][1] = part.always

    @override
    def sleep(self, seconds: float) -> None:
        """Once a second, which is as often as anybody looks."""
        self.now += seconds
        passed = self.now - self._done
        if passed < 0.99:
            return
        self._done = self.now
        hours = (self.now - self._began) / 3600
        self.room = self._cold + self.warms_c * min(hours / 2, 1)
        blows = self.actual()
        for fan, percent in blows.items():
            self._turns[fan] = percent >= self.stops_below.get(fan, 0)
        blows = {fan: p if self._turns[fan] else 0.0 for fan, p in blows.items()}
        kicks = self.noise.normal(0, 0.03, len(self.parts)).tolist()
        for (key, part), kick in zip(self.parts.items(), kicks, strict=True):
            slowness = self.cooler_s
            if isinstance(part, AirflowPart):
                slowness = part.cooler_s * part.held_back(blows)
            aims = part.aims(self.cores.heats(self.runs, self.busy), blows)
            aims[0] += part.spot_c * self.cores.more_w(self.runs, self.busy)
            for i, own in enumerate((self.chip_s, slowness)):
                share = min(passed / own, 1.0)
                self.heat[key][i] += (aims[i] - self.heat[key][i]) * share
            # About 0.4 degrees, and other ones after some minutes.
            self._wanders[key] += kick - self._wanders[key] * passed / 300
            if self._guards and key in self.limits:
                now = self._degrees(key)
                self.over_c = max(self.over_c, now - self.limits[key])

    def _degrees(self, key: str) -> float:
        part = self.parts[key]
        return self.room + part.always + sum(self.heat[key]) + self._wanders[key]

    @override
    def _temperature(self, key: str) -> float:
        part = self.parts[key]
        read_at, _ = self._shown.get(key, (-math.inf, 0))
        if self.now - read_at >= part.read_every_s:
            step = 1.0 if part.read_every_s > 1 else 0.25
            degrees = self._degrees(key)
            if self.jumps_c and self.active and part.spot_c:
                degrees += self.noise.normal(0, self.jumps_c)
            self._shown[key] = self.now, round(degrees / step) * step
        return self._shown[key][1]

    def settles_at(
        self, shares: Shares, percent: Mapping[str, float], cores: int = 0
    ) -> dict[str, float]:
        """Of each part with a limit, in the room of the start. cores: how many of them
        the load of the processor runs on, if not on all."""
        heats = self.cores.heats(shares, cores)
        more_w = self.cores.more_w(shares, cores)
        return {
            key: self._cold
            + part.always
            + sum(part.aims(heats, percent))
            + part.spot_c * more_w
            for key, part in self.parts.items()
            if key in self.limits
        }

    def level_db(self, percent: Mapping[str, float]) -> float:
        """Of all fans together, compared with full speed."""

        def power(at: Mapping[str, float]) -> float:
            return sum(
                math.pow(10, loud / 10) * (max(at[fan], 1) / FULL) ** 5
                for fan, loud in self.loud_db.items()
            )

        return 10 * math.log10(power(percent) / power(dict.fromkeys(self.names, FULL)))

    def sounds(self) -> Profile:
        fans: list[FanResult] = []
        for fan, name in self.names.items():
            steps = [
                StepResult(
                    float(percent),
                    percent * 15.0 if percent >= self.spins_from[fan] else 0.0,
                    self.loud_db[fan] + 50 * math.log10(percent / FULL),
                    1,
                    False,
                    True,
                    [],
                    [],
                )
                for percent in range(20, 101, 5)
            ]
            hum = self.hums_at.get(fan)
            bad: list[BadRange] = []
            if hum is not None:
                bad.append(BadRange(hum, hum + 5, None, None))
            fans.append(FanResult(name, fan, steps, [], bad, [], [], []))
        return Profile("Desk microphone", "desk", "exclusive", None, fans)


def random_pc(seed: int) -> AirflowPC:
    """Six of ten have a part with little room below its limit, as a real one had."""
    rng = np.random.default_rng(seed)
    typical = _TYPICAL[seed // len(OVERLAPS) % len(_TYPICAL)]
    overlap = OVERLAPS[seed % len(OVERLAPS)]
    names = _fans(typical, int(rng.choice([2, 3, 4, 5, 6, 8])))
    room = rng.uniform(18, 28)
    tight = rng.random() < 0.6
    parts = {
        key: _part(rng, kind, name, [*names], typical, overlap, room, tight=tight)
        for key, (kind, name) in _sensors(typical).items()
    }
    # Two sticks of memory differ by little.
    first = next((key for key in parts if is_memory(key)), None)
    if first is not None:
        parts |= {
            key: _like(parts[first], part.name)
            for key, part in parts.items()
            if is_memory(key)
        }
    return AirflowPC(
        parts=parts,
        names=names,
        room=room,
        can=["cpu", "gpu", "ram"] if typical.has_gpu else ["cpu", "ram"],
        has_gpu=typical.has_gpu,
        limits={key: _LIMITS_C[kind] for key, (kind, _) in _sensors(typical).items()},
        typical=typical,
        overlap=overlap,
        loud_db={fan: rng.uniform(-50, -38) for fan in names},
        hums_at={
            fan: 5.0 * int(rng.integers(6, 15)) for fan in names if rng.random() < 0.6
        },
        spins_from={
            fan: float(rng.choice([20, 25, 30, 35, 45], p=[0.4, 0.25, 0.15, 0.1, 0.1]))
            for fan in names
        },
        warms_c=rng.normal(0, 1),
        noise=rng,
    )


_CORES = (2, 4, 6, 8, 10, 12, 16, 24, 64)


def hot_core_pc(seed: int) -> AirflowPC:
    """The same PC, with a processor that a few busy cores can heat more than all of
    them. On three of ten they do not. On some, nobody knows the power."""
    pc = random_pc(seed)
    rng = np.random.default_rng([seed, 17])
    count = int(rng.choice(_CORES))
    all_w = 100.0
    faster = rng.uniform(1.2, 1.2 + 0.45 * math.log2(count))
    cores = Cores(count, all_w, all_w / count * faster)
    spot_c = 0.0 if rng.random() < 0.3 else rng.uniform(3, 18)
    pc.cores = cores
    pc.jumps_c = float(rng.choice([0.0, 0.5, 1.0, 1.5]))
    pc.parts = {
        key: replace(part, spot_c=spot_c / (cores.alone_w - all_w / count))
        if part.chip.get("cpu", 0) > sum(part.chip.values()) / 2
        else part
        for key, part in pc.parts.items()
    }
    if rng.random() < 0.3:
        pc.power = _unknown
    return pc


def _unknown(source: HeatSource) -> float | None:
    return None


def _fans(typical: TypicalPC, count: int) -> dict[str, str]:
    """Those of the typical PC, and more headers of its board if it has fewer."""
    shown = {s.identifier: s.name for s in typical.sensors if s.kind == "Control"}
    own = [f for f in typical.fans if f not in typical.pumps and "/gpu-" not in f]
    chip = own[0].rpartition("/")[0]
    more = [f"{chip}/{number}" for number in range(10, 10 + count)]
    fans = [*own, *more][: max(count, 2)]
    return {fan: shown.get(fan, f"Case Fan {fan.rpartition('/')[2]}") for fan in fans}


def _sensors(typical: TypicalPC) -> dict[str, tuple[_Kind, str]]:
    """The guarded ones that show something: the hottest of each device."""
    shown: dict[str, Sensor] = {s.identifier: s for s in typical.sensors}
    found: dict[str, tuple[_Kind, str]] = {}
    devices: set[str] = set()
    for key in typical.guards:
        device = key.partition("/temperature/")[0]
        if device in devices or (typical.has_gpu and _is_own_graphics(typical, key)):
            continue
        devices.add(device)
        kind: _Kind = (
            "ram"
            if is_memory(key)
            else "gpu"
            if key.startswith("/gpu-")
            else "cpu"
            if "cpu/" in key
            else "drive"
        )
        found[key] = kind, f"{shown[key].origin} {shown[key].name}"
    return found


def _is_own_graphics(typical: TypicalPC, key: str) -> bool:
    return key.startswith("/gpu-") and not key.startswith(typical.heats["gpu"])


_WARMED_BY: Mapping[_Kind, Mapping[Load, float]] = {
    "cpu": {"cpu": 0.92, "gpu": 0.08},
    "gpu": {"gpu": 1.0},
    "ram": {"cpu": 0.35, "gpu": 0.3, "ram": 0.35},
    "drive": {"cpu": 0.5, "gpu": 0.5},
}
_CHIP: Mapping[_Kind, float] = {"cpu": 0.4, "gpu": 0.25, "ram": 0.05, "drive": 0.0}
"""How much of the rise comes within seconds."""
_ROOM_C: Mapping[_Kind, tuple[float, float]] = {
    "cpu": (5, 22),
    "gpu": (2.5, 12),
    "ram": (3, 14),
    "drive": (8, 25),
}
"""Below the limit under full load with every fan at 100%, on a tight PC."""
_MORE_C = 12.0
_ALL_SLOW: Mapping[_Kind, tuple[float, float]] = {
    "cpu": (0.12, 0.5),
    "gpu": (0.03, 0.25),
    "ram": (0.12, 0.5),
    "drive": (0.05, 0.4),
}
_SLOWNESS_S: Mapping[_Kind, tuple[float, float]] = {
    "cpu": (60, 200),
    "gpu": (60, 120),
    "ram": (250, 450),
    "drive": (300, 500),
}


def _part(
    rng: np.random.Generator,
    kind: _Kind,
    name: str,
    fans: Sequence[str],
    typical: TypicalPC,
    overlap: Overlap,
    room: float,
    *,
    tight: bool,
) -> AirflowPart:
    left = rng.uniform(*_ROOM_C[kind]) + (0 if tight else _MORE_C)
    always = 4.0 if kind in ("cpu", "gpu") else 12.0
    rise = max(_LIMITS_C[kind] - left - room - always, 6.0)
    warmed: dict[Load, float] = {**_WARMED_BY[kind]}
    if not typical.has_gpu:
        if kind == "gpu":
            # The one in the processor gets its heat from there.
            warmed = {"cpu": 1.0}
        warmed.pop("gpu", None)
    total = sum(warmed.values())
    by: dict[Load, float] = {}
    for load, much in warmed.items():
        by[load] = rise * much / total
    blows = rng.uniform(0, 1, len(fans)) ** 2
    if len(fans) > 2:
        blows[rng.integers(len(fans))] = 0
    blows /= blows.sum()
    return AirflowPart(
        name,
        {load: much * _CHIP[kind] for load, much in by.items()},
        {load: much * (1 - _CHIP[kind]) for load, much in by.items()},
        dict(zip(fans, blows.tolist(), strict=True)),
        always,
        read_every_s=60.0 if kind == "drive" else 1.0,
        overlap=overlap,
        all_slow=rng.uniform(*_ALL_SLOW[kind]),
        bends=rng.uniform(0.7, 1.1),
        crowded=(rng.uniform(0.85, 1), rng.uniform(1, 2)),
        cooler_s=rng.uniform(*_SLOWNESS_S[kind]),
    )


def _like(part: AirflowPart, name: str) -> AirflowPart:
    return AirflowPart(
        name,
        part.chip,
        {load: much * 1.01 for load, much in part.cooler.items()},
        part.fans,
        part.always,
        overlap=part.overlap,
        all_slow=part.all_slow,
        bends=part.bends,
        crowded=part.crowded,
        cooler_s=part.cooler_s,
    )
