"""Print how well the cooling test does on random PCs whose fans share airflow, with all
fans slowed together first and with the others always at 100%.

Usage: uv run python tests/cooling_designs.py [PCS] [quick|full] [JOBS]
"""

import logging
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from multiprocessing import Pool

import numpy as np
from airflow_pcs import AirflowPC, Overlap, random_pc
from cooling_pc import FULL, FakeMeter

from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import CurveCheck
from acousticurve.curves.effects import CoolingModel
from acousticurve.curves.plan import AveragedSensor, CurvePlan, GraphCurve
from acousticurve.measure.cooling import CoolingProgress, CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    Shares,
    SpeedCheck,
)
from acousticurve.measure.cooling_together import is_shared

_FIRST = 2000
"""Of the seeds. Those below were used while the test was designed."""
_LITTLE_ROOM_C = 8.0
_QUIET = (25.0, 30.0, 35.0, 40.0, 45.0, 50.0, 55.0, 60.0, 70.0)


@dataclass(frozen=True)
class Outcome:
    overlap: Overlap
    room_c: float
    """Of the part closest to its limit, under the load with all fans at 100%."""
    minutes: float
    rounds: int
    hot_rounds: int
    confirmed: bool
    shared: float
    over_c: float
    errors: Sequence[float] = field(default_factory=tuple)
    """Of the temperatures that the model expects at random quiet speeds."""
    full_db: float = math.nan
    """How much quieter than at 100% the new curves are under full load."""
    part_db: float = math.nan
    """The same at 60% load."""


def outcome(seed: int, plan: CoolingTestPlan) -> Outcome | None:
    """None if heat ended the test."""
    pc = random_pc(seed)
    began = pc.now
    test = CoolingTest(
        pc,
        pc,
        replace(plan, fans=tuple(pc.names)),
        pc.limits,
        pc.clock,
        pc.sleep,
        FakeMeter(None),
        spins_from=pc.spins_from,
        has_gpu=pc.has_gpu,
    )
    seen: list[CoolingProgress] = []

    def make_check(result: CoolingResult) -> SpeedCheck:
        return CurveCheck(pc.sounds(), result)

    try:
        result = test.run(seen.append, lambda: False, make_check=make_check)
    except CoolingTestError as error:
        if error.ended_by != "heat":
            raise
        return None
    shares = {load: much for load, much in result.load_shares.items() if much}
    shares = shares or dict.fromkeys(result.plan.loads[0], 1.0)
    at_full = pc.settles_at(shares, dict.fromkeys(pc.names, FULL))
    found = Outcome(
        pc.overlap,
        min(pc.limits[sensor] - celsius for sensor, celsius in at_full.items()),
        (pc.now - began) / 60,
        max(now.round for now in seen),
        _hot_rounds(seen),
        bool(result.checked),
        _others_ran_at(result),
        pc.over_c,
        _errors(pc, result, shares, seed),
    )
    if not result.checked:
        return found
    curves = build_plan(pc.sounds(), result, {})
    return replace(
        found,
        full_db=_level_db(pc, curves, shares),
        part_db=_level_db(pc, curves, {k: 0.6 * v for k, v in shares.items()}),
    )


def _hot_rounds(seen: Sequence[CoolingProgress]) -> int:
    checking, hot = False, set[int]()
    for now in seen:
        checking = checking or now.stage == "check"
        if checking and "is heating up" in now.message:
            hot.add(now.round)
    return len(hot)


def _others_ran_at(result: CoolingResult) -> float:
    last = [step for step in result.steps if step.fan is None][-1]
    return last.asked if is_shared(last) else FULL


def _errors(
    pc: AirflowPC, result: CoolingResult, shares: Shares, seed: int
) -> list[float]:
    model = CoolingModel(result.steps, result.left_out)
    rng = np.random.default_rng(seed + 5)
    errors: list[float] = []
    for _ in range(40):
        speeds = {f: max(float(rng.choice(_QUIET)), pc.spins_from[f]) for f in pc.names}
        errors += [
            model.temperature(sensor, speeds) - celsius
            for sensor, celsius in pc.settles_at(shares, speeds).items()
            if sensor in model.sensors and celsius < pc.limits[sensor] + 3
        ]
    return errors


def _level_db(pc: AirflowPC, plan: CurvePlan, shares: Shares) -> float:
    """Once the new curves have settled."""
    curves = {curve.name: curve for curve in plan.curves}
    followed = {sensor.identifier: sensor for sensor in plan.sensors}

    def celsius(sensor: str, now: Mapping[str, float]) -> float:
        if sensor in now:
            return now[sensor]
        one = followed[sensor]
        sources = [one.source] if isinstance(one, AveragedSensor) else one.sources
        return max(celsius(source, now) for source in sources)

    def speed(name: str, now: Mapping[str, float]) -> float:
        curve = curves[name]
        if isinstance(curve, GraphCurve):
            degrees, percents = zip(*curve.points, strict=True)
            return float(np.interp(celsius(curve.sensor, now), degrees, percents))
        return max(speed(one, now) for one in curve.curves)

    now = pc.settles_at(shares, dict.fromkeys(pc.names, 40.0))
    speeds: dict[str, float] = {}
    for _ in range(300):
        speeds = dict.fromkeys(pc.names, FULL)
        speeds |= {fan.identifier: speed(fan.curve, now) for fan in plan.fans}
        aims = pc.settles_at(shares, speeds)
        now = {sensor: c + 0.1 * (aims[sensor] - c) for sensor, c in now.items()}
    return pc.level_db(speeds)


def _line(name: str, found: Sequence[Outcome]) -> str:
    errors = np.concatenate([one.errors for one in found])
    done = [one for one in found if one.confirmed]
    minutes = [one.minutes for one in found]
    at_once = np.mean([one.confirmed and one.rounds == 1 for one in found])
    shared = [one.shared for one in found]
    return (
        f"{name:22} {len(found):4} PCs | off by {np.median(np.abs(errors)):.2f}, "
        f"worst 1% {np.percentile(errors, 1):+.1f} C | first round {at_once:.0%}, "
        f"rounds {np.mean([one.rounds for one in found]):.2f}, "
        f"too hot {np.mean([one.hot_rounds for one in found]):.2f}, "
        f"unconfirmed {np.mean([not one.confirmed for one in found]):.1%} | "
        f"{np.mean([one.full_db for one in done]):.2f} dB, "
        f"at 60% load {np.mean([one.part_db for one in done]):.2f} | "
        f"{np.mean(minutes):.0f} min, 95% {np.percentile(minutes, 95):.0f} | "
        f"nearest to a limit {max(one.over_c for one in found):+.2f} C | others at "
        + ", ".join(f"{p:.0f}%: {shared.count(p)}" for p in sorted(set(shared)))
    )


def _paired(before: Sequence[Outcome | None], after: Sequence[Outcome | None]) -> str:
    """Of the PCs whose speeds both confirmed."""
    both = [
        (a, b)
        for a, b in zip(before, after, strict=True)
        if a is not None and b is not None and a.confirmed and b.confirmed
    ]

    def told(read: Callable[[Outcome], float]) -> str:
        apart = np.array([read(b) - read(a) for a, b in both])
        return f"{apart.mean():+.2f} +- {apart.std() / math.sqrt(len(apart)):.2f}"

    return (
        f"  difference on {len(both)} PCs: {told(lambda one: one.full_db)} dB, at 60% "
        f"load {told(lambda one: one.part_db)} dB, {told(lambda one: one.minutes)} min"
    )


def main(pcs: int, plan: CoolingTestPlan, jobs: int) -> None:
    seeds = range(_FIRST, _FIRST + pcs)
    with Pool(jobs) as pool:
        before = pool.starmap(
            outcome, [(seed, replace(plan, shared=())) for seed in seeds], 2
        )
        after = pool.starmap(outcome, [(seed, plan) for seed in seeds], 2)
    for label, found in (("others at 100%", before), ("together", after)):
        hot = [seed for seed, one in zip(seeds, found, strict=True) if one is None]
        print(f"{label}: {len(hot)} of {pcs} tests ended for heat, PCs {hot}")
    groups: dict[str, Callable[[Outcome], bool]] = {
        "all": lambda one: True,
        "little room": lambda one: one.room_c < _LITTLE_ROOM_C,
        **{kind: _is(kind) for kind in dict.fromkeys(o.overlap for o in after if o)},
    }
    for name, chosen in groups.items():
        print(name)
        for label, found in (("others at 100%", before), ("together", after)):
            some = [one for one in found if one is not None and chosen(one)]
            if some:
                print(" ", _line(label, some))
        print(
            _paired(
                [one if one is not None and chosen(one) else None for one in before],
                after,
            )
        )


def _is(kind: Overlap) -> Callable[[Outcome], bool]:
    return lambda one: one.overlap == kind


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    given = sys.argv[1:] + ["", "", ""][len(sys.argv) - 1 :]
    kind = CoolingTestPlan.full if given[1] == "full" else CoolingTestPlan.quick
    main(int(given[0] or 40), kind(()), int(given[2] or 1))
