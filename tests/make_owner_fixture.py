"""Turn a folder of real recordings into averaged spectra that hold no audio.

Usage: uv run python tests/make_owner_fixture.py FOLDER OUT.npz
FOLDER has WAV files and steps_robust.csv with columns group, level, rpm and wav.
"""

import csv
import sys
from pathlib import Path

import numpy as np

from acousticurve.analysis import record
from acousticurve.recordings import read_wav


def main(folder: Path, out: Path) -> None:
    with (folder / "steps_robust.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    recordings = [record(*read_wav(folder / row["wav"])) for row in rows]
    freqs = recordings[0].spectrum.freqs
    kept = freqs <= 8000
    np.savez_compressed(
        out,
        freqs=freqs[kept],
        level_db=np.array([r.spectrum.level_db[kept] for r in recordings], np.float16),
        group=np.array([row["group"] for row in rows]),
        percent=np.array([float(row["level"]) for row in rows]),
        rpm=np.array([float(row["rpm"] or "nan") for row in rows]),
        loudness_db=np.array([r.loudness.level_db for r in recordings]),
        spread_db=np.array([r.loudness.spread_db for r in recordings]),
    )
    print(f"{len(rows)} recordings, {out.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
