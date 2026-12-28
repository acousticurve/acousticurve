"""The exported config at work: a made-up PC, and FanControl as others saw it behave.

FanControl was watched on version 288: once the response time has passed it applies the
reading from that long ago, also when a spike is over by then. It ignores changes within
the hysteresis band, and limits how fast each fan changes. It updates once a second.
"""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pytest
from test_curves_samples import (
    CPU,
    FAN_NAMES,
    FRONT,
    GPU,
    NAMES,
    RAM,
    REAR,
    profile,
    sound,
    warmer,
)

from acousticurve.curves.averaging import count_turns
from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import as_object, identifier, objects, section_of
from acousticurve.curves.export import export_config
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    TemperatureLog,
)

LIMITS = {CPU: 85.0, GPU: 80.0, RAM: 56.0}
FANS = (FRONT, REAR)
HUMMING = ((35.0, 45.0), (65.0, 70.0))
"""Of both fans. The nearest good speeds are 5 % further out."""
FULL_LOAD = (140.0, 260.0)
"""Watts of the processor and of the graphics card."""
EVERYDAY_USER = {FRONT: 45.0, REAR: 45.0}


def number(value: object) -> float:
    assert isinstance(value, int | float)
    return value


@dataclass
class Pc:
    """Chips that follow their load at once, on coolers that take minutes."""

    room_c: float = 24.0
    chips: dict[str, float] = field(default_factory=lambda: {CPU: 0.0, GPU: 0.0})
    slow: dict[str, float] = field(default_factory=dict)

    def settled(
        self, watts: tuple[float, float], percents: Mapping[str, float]
    ) -> dict[str, float]:
        """Of the slow parts."""
        cpu, gpu = watts
        front = warmer(max(percents[FRONT], 5), 1)
        rear = warmer(max(percents[REAR], 5), 1)
        case = self.room_c + 4 + gpu * (0.010 + 0.012 * front) + cpu * 0.02 * rear
        return {
            CPU: case + cpu * (0.13 + 0.07 * rear),
            GPU: case + gpu * (0.10 + 0.03 * front),
            RAM: case + 11 + cpu * (0.01 + 0.03 * rear),
        }

    def readings(self) -> dict[str, float]:
        return {s: t + self.chips.get(s, 0.0) for s, t in self.slow.items()}

    def tick(self, watts: tuple[float, float], percents: Mapping[str, float]) -> None:
        for chip, load, per_watt in zip((CPU, GPU), watts, (0.2, 0.05), strict=True):
            self.chips[chip] += (load * per_watt - self.chips[chip]) * 0.5
        target = self.settled(watts, percents)
        if not self.slow:
            self.slow = target
        for part, seconds in ((CPU, 120), (GPU, 90), (RAM, 400)):
            self.slow[part] += (target[part] - self.slow[part]) / seconds


class Graph:
    def __init__(self, curve: Mapping[str, object]) -> None:
        self.sensor = identifier(curve["SelectedTempSource"])
        points = curve["Points"]
        assert isinstance(points, list)
        pairs = [str(point).split(",") for point in points]
        self.degrees = [float(x) for x, _ in pairs]
        self.percents = [float(y) for _, y in pairs]
        timing = as_object(curve["HysteresisConfig"])
        self.up = round(number(timing["ResponseTimeUp"]))
        self.down = round(number(timing["ResponseTimeDown"]))
        self.band_up = number(timing["HysteresisValueUp"])
        self.band_down = number(timing["HysteresisValueDown"])
        self.past: deque[float] = deque(maxlen=max(self.up, self.down) + 1)
        self.applied: float | None = None

    def tick(self, reading: float) -> float:
        self.past.append(reading)
        if self.applied is None:
            self.applied = reading
        before = self.past[max(0, len(self.past) - 1 - self.up)]
        long_before = self.past[max(0, len(self.past) - 1 - self.down)]
        lowest, highest = self.degrees[0], self.degrees[-1]
        if before > self.applied + self.band_up or before >= highest > self.applied:
            self.applied = before
        elif reading < self.applied and (
            long_before < self.applied - self.band_down
            or long_before <= lowest < self.applied
        ):
            self.applied = long_before
        return float(np.interp(self.applied, self.degrees, self.percents))


class FanControl:
    """Runs the exported JSON itself, so that its format is tested too."""

    def __init__(self, config: Mapping[str, object]) -> None:
        section = section_of(config)
        self.custom = objects(section, "CustomSensors")
        self.windows = {
            identifier(s): deque[float](maxlen=round(number(s["SelectedTime"])))
            for s in self.custom
            if "SelectedTime" in s
        }
        curves = {str(c["Name"]): c for c in objects(section, "FanCurves")}
        self.graphs = {n: Graph(c) for n, c in curves.items() if "Points" in c}
        self.curves = curves
        self.controls = objects(section, "Controls")
        self.percents: dict[str, float] = {}

    def _custom(self, readings: Mapping[str, float]) -> dict[str, float]:
        values = dict(readings)
        for sensor in self.custom:
            own = identifier(sensor)
            if own in self.windows:
                window = self.windows[own]
                window.append(values[identifier(sensor["SelectedTempSource"])])
                values[own] = sum(window) / len(window)
            else:
                assert sensor["SelectedMixFunction"] == 1
                sources = objects(sensor, "SelectedSensors")
                values[own] = max(values[identifier(s)] for s in sources)
        return values

    def tick(self, readings: Mapping[str, float]) -> dict[str, float]:
        values = self._custom(readings)
        wanted = {n: g.tick(values[g.sensor]) for n, g in self.graphs.items()}

        def output(name: str) -> float:
            curve = self.curves[name]
            if name in wanted:
                return wanted[name]
            if "Percent" in curve:
                return number(curve["Percent"])
            assert curve["SelectedMixFunction"] == 0
            return max(
                output(str(c["Name"])) for c in objects(curve, "SelectedFanCurves")
            )

        for control in self.controls:
            own = identifier(control)
            target = output(str(as_object(control["SelectedFanCurve"])["Name"]))
            now = self.percents.get(own, target)
            up = number(control["SelectedCommandStepUp"])
            down = number(control["SelectedCommandStepDown"])
            self.percents[own] = min(max(target, now - down), now + up)
        return dict(self.percents)


type Watts = list[tuple[float, float]]


def everyday(seconds: int = 3600) -> Watts:
    """Mostly idle, with busy moments of a few seconds."""
    rng = np.random.default_rng(3)
    watts: Watts = [(25.0, 20.0)] * seconds
    at = 20
    while at < seconds - 10:
        long = int(rng.integers(2, 7))
        watts[at : at + long] = [(float(rng.uniform(100, 150)), 20.0)] * long
        at += int(rng.integers(15, 60))
    return watts


def full_load(seconds: int = 5400) -> Watts:
    return [(25.0, 20.0)] * 60 + [FULL_LOAD] * seconds


@dataclass(frozen=True, eq=False)
class Run:
    temperatures: Mapping[str, Floats]
    percents: Mapping[str, Floats]


def run(watts: Watts, config: Mapping[str, object] | None, room_c: float = 24) -> Run:
    """Without a config the fans keep the speed the user had."""
    pc = Pc(room_c)
    control = FanControl(config) if config is not None else None
    percents: Mapping[str, float] = EVERYDAY_USER
    seen: list[dict[str, float]] = []
    speeds: list[Mapping[str, float]] = []
    for load in watts:
        pc.tick(load, percents)
        seen.append(pc.readings())
        if control is not None:
            percents = control.tick(seen[-1])
        speeds.append(percents)
    return Run(
        {s: np.array([r[s] for r in seen], dtype=np.float64) for s in LIMITS},
        {f: np.array([p[f] for p in speeds], dtype=np.float64) for f in FANS},
    )


def measured() -> CoolingResult:
    pc = Pc()
    chips = {CPU: FULL_LOAD[0] * 0.2, GPU: FULL_LOAD[1] * 0.05, RAM: 0.0}
    held = {FRONT: 50.0, REAR: 50.0}
    settings = [held] + [{**held, f: p} for f in FANS for p in (25.0, 100.0)]
    steps = [
        CoolingStep(
            ("cpu", "gpu", "ram"),
            percents,
            {s: t + chips[s] for s, t in pc.settled(FULL_LOAD, percents).items()},
            settled=True,
        )
        for percents in settings
    ]
    return CoolingResult(
        CoolingTestPlan(FANS, (("cpu", "gpu", "ram"),)),
        FAN_NAMES,
        NAMES,
        LIMITS,
        steps,
        TemperatureLog(1, run(everyday(), None).temperatures),
        [TemperatureLog(1, run(full_load(1200), None).temperatures)],
    )


def make_config(
    humming: tuple[tuple[float, float], ...] = HUMMING,
) -> dict[str, object]:
    fans = profile(sound(FRONT, bad=humming), sound(REAR, loud=-44, bad=humming))
    plan = build_plan(fans, measured(), {})
    empty: dict[str, object] = {
        "FanControl": {
            "Controls": [{"Identifier": fan} for fan in FANS],
            "CustomSensors": [],
            "FanCurves": [],
        }
    }
    return export_config(plan, empty, NAMES).config


def without_averaging(config: Mapping[str, object]) -> dict[str, object]:
    """The same curves on the plain sensors, with the usual response time instead."""
    section = section_of(config)
    sources = {
        identifier(s): identifier(s["SelectedTempSource"])
        for s in objects(section, "CustomSensors")
        if "SelectedTime" in s
    }
    curves: list[dict[str, object]] = []
    for curve in objects(section, "FanCurves"):
        source = identifier(curve.get("SelectedTempSource"))
        if source in sources:
            curve["SelectedTempSource"] = {"Identifier": sources[source]}
            timing = as_object(curve["HysteresisConfig"])
            curve["HysteresisConfig"] = {**timing, "ResponseTimeUp": 2}
        curves.append(curve)
    return {"FanControl": {**section, "FanCurves": curves}}


def longest_rest_while_humming(percents: Floats) -> int:
    """Seconds at one speed inside a range, or between it and the next good speed."""
    longest = resting = 0
    before = -1.0
    for percent in percents.tolist():
        hums = any(low - 5 < percent < high + 5 for low, high in HUMMING)
        resting = resting + 1 if hums and percent == before else 0
        longest, before = max(longest, resting), percent
    return longest


@pytest.fixture(scope="module")
def config() -> dict[str, object]:
    return make_config()


@pytest.fixture(scope="module")
def loaded(config: dict[str, object]) -> Run:
    return run(full_load(), config)


@pytest.fixture(scope="module")
def usual(config: dict[str, object]) -> Run:
    return run(everyday(), config)


def test_the_example_needs_averaging_and_more_than_quiet_fans(
    config: dict[str, object], loaded: Run
) -> None:
    assert any(
        "SelectedTime" in s for s in objects(section_of(config), "CustomSensors")
    )
    assert any(np.max(percents) > 50 for percents in loaded.percents.values())
    quiet = Pc().settled(FULL_LOAD, {FRONT: 20.0, REAR: 20.0})
    assert quiet[RAM] > LIMITS[RAM]


def test_temperatures_stay_under_their_limits(loaded: Run, usual: Run) -> None:
    for sensor, limit in LIMITS.items():
        assert np.max(loaded.temperatures[sensor]) < limit
        assert np.max(usual.temperatures[sensor]) < limit


def test_fans_do_not_swing_at_constant_load(loaded: Run) -> None:
    for percents in loaded.percents.values():
        assert count_turns(percents[-3000:], 1) == 0
        assert np.ptp(percents[-3000:]) < 6


def test_fans_never_rest_in_a_humming_range(loaded: Run, usual: Run) -> None:
    for percents in (*loaded.percents.values(), *usual.percents.values()):
        assert longest_rest_while_humming(percents) <= 1


def test_averaging_makes_fans_turn_less_often(
    config: dict[str, object], usual: Run
) -> None:
    plain = run(everyday(), without_averaging(config))
    before = sum(count_turns(p, 3) for p in plain.percents.values())
    after = sum(count_turns(p, 3) for p in usual.percents.values())
    assert before > 10
    assert after < before / 4


def test_quieter_than_full_speed_in_everyday_use(usual: Run) -> None:
    for percents in usual.percents.values():
        assert np.median(percents) < 40


def on_and_off() -> Watts:
    """As in a game with loading screens."""
    return [*full_load(300), *[(25.0, 20.0)] * 200] * 6


@pytest.mark.parametrize("room_c", range(18, 31))
def test_any_room_temperature(config: dict[str, object], room_c: float) -> None:
    constant = run(full_load(3600), config, room_c)
    changing = run(on_and_off(), config, room_c)
    for sensor, limit in LIMITS.items():
        assert np.max(constant.temperatures[sensor]) < limit
        assert np.max(changing.temperatures[sensor]) < limit
    for percents in constant.percents.values():
        assert count_turns(percents[-1800:], 1) == 0
    for percents in (*constant.percents.values(), *changing.percents.values()):
        assert longest_rest_while_humming(percents) <= 1
