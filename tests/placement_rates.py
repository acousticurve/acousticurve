"""Print how often a place for the microphone is judged wrongly, over many seeds.

Usage: uv run python tests/placement_rates.py [SEEDS]
"""

import sys

from placement_sounds import MICS, RATE, Air, Mic, Place, recordings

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


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
