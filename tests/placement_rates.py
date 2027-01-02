"""Print how often a place for the microphone is judged wrongly, over many seeds, or how
often the app thinks that the microphone was moved.

Usage: uv run python tests/placement_rates.py [SEEDS] [moves]
"""

import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from placement_sounds import (
    DESK,
    HEADSET,
    MICS,
    RATE,
    Air,
    Mic,
    Place,
    carried,
    recordings,
    running,
    suppressed,
    warming,
    with_door,
    with_voice,
)

from acousticurve.dsp.airflow import MOMENTS_PER_S, hear_moments
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.moving import SURE_S, Stillness, is_moved, may_be_moved
from acousticurve.measure.placement import Placement, judge_place

DRY = {
    "fans far": Place(nearer_db=-10),
    "fans near": Place(),
    "fans very near": Place(nearer_db=20),
    "big slow fan": Place(big_fan=True, nearer_db=10),
    "air conditioner": Place(conditioner_db=-85),
    "air conditioner stops": Place(conditioner_db=-85, conditioner_stops=True),
    "bumps": Place(bumps=6),
    "bumps, very near": Place(bumps=6, nearer_db=20),
    "speech": Place(talking=True),
    "automatic volume": Place(volume=0.6),
}
WET = {
    f"air {rumble} dB, gusts {gusts} dB": Place(air=Air(rumble, gusts))
    for rumble in (-85, -75, -65, -55, -45)
    for gusts in (2, 4, 6)
}

type Sound = Callable[[Mic, int, float], Floats]
"""With the time at which something happens."""

BEFORE_S, RECORDED_S, AFTER_S = 3, 8, 12
ALL_S = BEFORE_S + RECORDED_S + AFTER_S
NEAR, FAR = Place(), Place(nearer_db=-10)


def _carried(one: Place, other: Place, *, quietly: bool = False) -> Sound:
    return lambda mic, seed, at_s: carried(
        (one, other), mic, seed, ALL_S, at_s, quietly=quietly
    )


def _stays(place: Place) -> Sound:
    return lambda mic, seed, _: running(place, mic, seed, ALL_S)


def _faded(depth_db: float, fades_s: float, since_s: float) -> Sound:
    return lambda mic, seed, _: suppressed(
        running(NEAR, mic, seed, ALL_S), depth_db, fades_s, since_s
    )


MOVES: dict[str, Sound] = {
    "3 dB nearer": _carried(NEAR, Place(nearer_db=3)),
    "4.5 dB nearer": _carried(NEAR, Place(nearer_db=4.5)),
    "6 dB nearer": _carried(NEAR, Place(nearer_db=6)),
    "6 dB nearer, no hand heard": _carried(NEAR, Place(nearer_db=6), quietly=True),
    "6 dB further away": _carried(NEAR, Place(nearer_db=-6)),
    "10 dB nearer, from far": _carried(FAR, NEAR),
    "out of weak air": _carried(Place(air=Air(-65, 5)), NEAR),
    "out of air": _carried(Place(air=Air(-55, 6)), NEAR),
    "into air": _carried(NEAR, Place(air=Air(-55, 6))),
}
STAYS: dict[str, Sound] = {
    "nothing": _stays(NEAR),
    "nothing, far": _stays(FAR),
    "talks all the time": _stays(Place(talking=True)),
    "talks all the time, far": _stays(Place(nearer_db=-10, talking=True)),
    "says something": lambda m, s, t: with_voice(NEAR, m, s, ALL_S, t, t + 2.5),
    "says something, far": lambda m, s, t: with_voice(FAR, m, s, ALL_S, t, t + 2.5),
    "speaks for 10 s, far": lambda m, s, t: with_voice(FAR, m, s, ALL_S, t, t + 10),
    "door": lambda m, s, t: with_door(NEAR, m, s, ALL_S, t),
    "door, far": lambda m, s, t: with_door(FAR, m, s, ALL_S, t),
    "bumps": _stays(Place(bumps=12)),
    "warmer, 1.5 dB": lambda m, s, _: warming(NEAR, m, s, ALL_S, 1.5),
    "warmer, 3 dB": lambda m, s, _: warming(NEAR, m, s, ALL_S, 3),
    "weak air": _stays(Place(air=Air(-65, 5))),
    "air": _stays(Place(air=Air(-55, 6))),
    "strong air": _stays(Place(air=Air(-45, 6))),
    "suppressed 12 dB in 1 s": _faded(12, 1, 7),
    "suppressed 20 dB in 2 s": _faded(20, 2, 7),
    "suppressed 20 dB in 4 s": _faded(20, 4, 7),
    "suppressed 20 dB in 8 s": _faded(20, 8, 7),
}


def main(seeds: int) -> None:
    print("Share of seeds: air found / good / usable / not usable")
    for name, place in (DRY | WET).items():
        print(f"{name:28}", *(f"{m.kind}: {_rates(place, m, seeds)} " for m in MICS))


def _rates(place: Place, mic: Mic, seeds: int) -> str:
    seen = [_judge(place, mic, 100 + s) for s in range(seeds)]
    counts = [sum(p.airflow.state == "blowing" for p in seen)]
    counts += [
        sum(p.verdict == v for p in seen) for v in ("good", "usable", "not usable")
    ]
    return "/".join(f"{100 * c // seeds}" for c in counts)


def _judge(place: Place, mic: Mic, seed: int) -> Placement:
    room, full = recordings(place, mic, seed)
    return judge_place(room, full, RATE)


def moves(seeds: int) -> None:
    """Something happens while the fans are recorded. Also how much of the time before
    the recording would count as still."""
    print("Share of seeds: moved by the recording / by 12 s after it. Still, in %")
    names = [*MOVES, *STAYS]
    with ProcessPoolExecutor(8) as pool:
        for name, line in zip(
            names, pool.map(_line, names, [seeds] * len(names)), strict=True
        ):
            print(f"{name:28}{line}", flush=True)


def _line(name: str, seeds: int) -> str:
    told: list[str] = []
    for mic in (DESK, HEADSET):
        found = [_follow((MOVES | STAYS)[name], mic, 100 + s) for s in range(seeds)]
        now, later, still = (100 * float(np.mean(x)) for x in zip(*found, strict=True))
        told.append(f"{mic.kind}: {now:.0f}/{later:.0f} {still:.0f}")
    return "  ".join(told)


def _follow(sound: Sound, mic: Mic, seed: int) -> tuple[bool, bool, float]:
    at_s = BEFORE_S + float(np.random.default_rng(seed).uniform(0.5, 6))
    heard = hear_moments(sound(mic, seed, at_s), RATE)
    first, last = (s * MOMENTS_PER_S for s in (BEFORE_S, BEFORE_S + RECORDED_S))
    recorded = heard[first:last]
    before = heard[first - 2 * MOMENTS_PER_S : first]
    later = heard[last : last + SURE_S * MOMENTS_PER_S]
    moved = may_be_moved(recorded, before) and is_moved(recorded, before, later)
    stillness = Stillness()
    calm = 0
    for i in range(first):
        stillness.add(heard[i : i + 1])
    stillness.keep(recorded)
    for i in range(last, len(heard)):
        stillness.add(heard[i : i + 1])
        calm += stillness.still_s > 0
    return moved, moved or stillness.moved, calm / (len(heard) - last)


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    if "moves" in sys.argv:
        moves(count)
    else:
        main(count)
