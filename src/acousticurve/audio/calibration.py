"""A measuring microphone's own response, from the text file its maker supplies."""

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..dsp.arrays import Floats

_SENSITIVITY = re.compile(r"Sens Factor\s*=\s*(-?[\d.]+)\s*dB", re.IGNORECASE)
_UMIK_1_FULL_SCALE_DB = 94 + 18 + 3.01
"""A UMIK-1 reads -18 dB below full scale at 94 dB; 3.01 turns peak into RMS."""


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
        or "umik-1" not in microphone.lower()
    ):
        return None
    return _UMIK_1_FULL_SCALE_DB - calibration.sensitivity_db
