"""A measuring microphone's own response, from the text file its maker supplies."""

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..dsp.arrays import Floats

_SENSITIVITY = re.compile(r"Sens Factor\s*=\s*(-?[\d.]+)\s*dB", re.IGNORECASE)
_UMIK_1_FACTOR_AT_DB = 100
"""A UMIK-1's factor is the level it reads at this sound level, with its input volume at
100 % and its gain switch at 18 dB. By the author of REW, after miniDSP:
https://www.hometheatershack.com/threads/understanding-spl-offset-umik-1.134857/
Others say 94, so it stays an estimate."""
_UMIK_1 = re.compile(r"umik-1\s+gain:\s*18\s*db", re.IGNORECASE)


@dataclass(frozen=True, eq=False)
class Calibration:
    freqs: Floats
    gain_db: Floats
    sensitivity_db: float | None

    def correction_db(self, freqs: Floats) -> Floats:
        """What to subtract at each frequency; held level beyond the table."""
        return np.interp(freqs, self.freqs, self.gain_db)


def load_calibration(path: Path) -> Calibration:
    """Read miniDSP's format: a header with the sensitivity, then frequency and gain."""
    sensitivity: float | None = None
    rows: list[tuple[float, float]] = []
    for line in path.read_text(encoding="latin-1").splitlines():
        if (match := _SENSITIVITY.search(line)) is not None:
            sensitivity = float(match[1])
            continue
        try:
            freq, gain = (float(cell) for cell in line.split()[:2])
        except ValueError:
            continue
        rows.append((freq, gain))
    if not rows:
        raise ValueError(f"{path.name} is not a microphone calibration file")
    rows.sort()
    table: Floats = np.array(rows, dtype=np.float64)
    return Calibration(table[:, 0], table[:, 1], sensitivity)


def estimated_dba_offset(
    microphone: str, calibration: Calibration | None, *, volume_confirmed: bool
) -> float | None:
    """What to add to a level to get dB(A), where that can be known at all.

    It takes a known microphone, its own sensitivity, and an input volume of 100 %.
    """
    if (
        calibration is None
        or calibration.sensitivity_db is None
        or not volume_confirmed
        or _UMIK_1.search(microphone) is None
    ):
        return None
    return _UMIK_1_FACTOR_AT_DB - calibration.sensitivity_db
