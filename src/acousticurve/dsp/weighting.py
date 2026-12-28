"""A-weighting: how much quieter the ear hears each frequency."""

import numpy as np
from numpy.typing import NDArray


def a_weighting_db(freqs: NDArray) -> NDArray:
    """IEC 61672-1 A-weighting in dB, 0 dB at 1 kHz."""
    f2 = np.maximum(freqs, 1e-6) ** 2
    response = (12194.217**2 * f2**2) / (
        (f2 + 20.598997**2) * np.sqrt((f2 + 107.65265**2) * (f2 + 737.86223**2)) * (f2 + 12194.217**2)
    )
    return 20 * np.log10(response) + 1.9997
