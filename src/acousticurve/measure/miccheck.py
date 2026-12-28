"""Can this microphone hear the fans, and does its own electronics leave them alone?"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ..analysis import in_a_row
from ..dsp.arrays import Floats
from ..dsp.loudness import measure_loudness
from ..dsp.spectrum import Spectrum, compute_spectrum
from .model import MicrophoneKind

_logger = logging.getLogger(__name__)

_NO_SIGNAL_DB = -100.0
"""Quieter than the hiss of any microphone that is on."""
_LEAST_RISE_DB = 3.0
_FADED_DB = 3.0
_CLIPPED = 0.999
_FEWEST_CLIPPED = 10
"""Fewer samples than this may be one knock on the desk."""
_CLIFF_DB = 20.0
"""Fan noise gets weaker towards high tones, but never by this much at once."""
_CUTOFFS_HZ = range(3000, 8501, 250)

_PLACE: dict[MicrophoneKind, str] = {
    "webcam": "Put the webcam closer to the PC.",
    "headset": "Lay the headset next to the PC; do not wear it.",
    "bluetooth": "Lay the headset next to the PC; do not wear it. Bluetooth headsets "
    "are poor for this: a webcam or a microphone with a cable works better.",
    "built-in": "A webcam or a headset next to the PC works better than a "
    "built-in microphone.",
}
_PLACE_ANY = "Put the microphone closer to the PC."
_SWITCH_OFF = (
    "Switch off noise removal and automatic volume in the maker's app, if the "
    "microphone has one."
)


@dataclass(frozen=True)
class MicrophoneCheck:
    warnings: tuple[str, ...]
    """For the user, with advice. Only the reason to stop when it is not usable."""
    usable: bool


def check_microphone(
    hold: Floats,
    full: Floats,
    rate: int,
    kind: MicrophoneKind,
    ignoring: Sequence[str] = (),
) -> MicrophoneCheck:
    """hold: the fans at their quiet speed. full: the same fans at full speed.

    ignoring: the names of those whose speed signal shows that they stayed as they were.
    """
    quiet, loud = (measure_loudness(x, rate).level_db for x in (hold, full))
    _logger.info("Microphone check: %.1f dB slow, %.1f dB at full speed", quiet, loud)
    if max(quiet, loud) < _NO_SIGNAL_DB:
        return _stop("There is no sound from the microphone. Is it muted?")
    if min(quiet, loud) < _NO_SIGNAL_DB:
        return _stop(
            f"The microphone goes silent when the sound is steady. {_electronics(kind)}"
        )
    clipped = any(
        np.count_nonzero(np.abs(x) >= _CLIPPED) >= _FEWEST_CLIPPED for x in (hold, full)
    )
    too_loud = (
        "The fans are too loud for the microphone. Move it a little further away, or "
        "turn its volume down in Windows' sound settings."
    )
    if loud - quiet < _LEAST_RISE_DB:
        if clipped:
            return _stop(too_loud)
        if ignoring:
            return _stop(_ignored(ignoring))
        place = _PLACE.get(kind, _PLACE_ANY)
        advice = place if kind == "measurement" else f"{place} {_SWITCH_OFF}"
        return _stop(
            "The microphone hears almost no difference between slow and full speed. "
            "The ticked fans may be quieter than your room: wait until it is quieter, "
            f"or tick a louder fan too. {advice}"
        )

    warnings: list[str] = []
    if clipped:
        warnings.append(too_loud)
    if any(_fades(x, rate) for x in (hold, full)):
        warnings.append(
            "The microphone lets steady sounds fade, so fans may seem quieter than "
            f"they are. {_electronics(kind)}"
        )
    if (cutoff := _cutoff_hz(compute_spectrum(full, rate))) is not None:
        warnings.append(
            f"The microphone hears nothing above about {cutoff / 1000:.0f} kHz, so "
            f"high whines may be missed.{_narrow_advice(kind)}"
        )
    return MicrophoneCheck(tuple(warnings), usable=True)


def _stop(reason: str) -> MicrophoneCheck:
    return MicrophoneCheck((reason,), usable=False)


def _ignored(names: Sequence[str]) -> str:
    its, this, it = ("its speed", "this fan", "it")
    if len(names) > 1:
        its, this, it = ("their speeds", "these fans", "them")
    return (
        f"{in_a_row(names)} did not change {its} when the test asked for more. Check "
        f"in FanControl that it can set {this}, or untick {it} and test the others."
    )


def _electronics(kind: MicrophoneKind) -> str:
    if kind == "bluetooth":
        return f"{_SWITCH_OFF} A webcam or a microphone with a cable works better."
    return _SWITCH_OFF


def _narrow_advice(kind: MicrophoneKind) -> str:
    if kind == "bluetooth":
        return (
            " Bluetooth headsets do that; a webcam or a microphone with a cable "
            "works better."
        )
    if kind == "headset":
        return " If the headset uses Bluetooth, connect it with a cable."
    return ""


def _fades(samples: Floats, rate: int) -> bool:
    third = len(samples) // 3
    first, last = (
        measure_loudness(x, rate).level_db for x in (samples[:third], samples[-third:])
    )
    return first - last >= _FADED_DB


def _cutoff_hz(spectrum: Spectrum) -> float | None:
    """Where the sound ends, if it ends at once and far below what people hear."""
    highest = float(spectrum.freqs[-1])
    if highest <= _CUTOFFS_HZ[-1]:
        return highest
    for cutoff in _CUTOFFS_HZ:
        above = range(cutoff + 500, int(min(highest, 16000)) - 499, 500)
        loudest_above = max(_level(spectrum, low, low + 500) for low in above)
        if _level(spectrum, cutoff - 1000, cutoff) - loudest_above >= _CLIFF_DB:
            return cutoff
    return None


def _level(spectrum: Spectrum, low_hz: float, high_hz: float) -> float:
    inside = (spectrum.freqs >= low_hz) & (spectrum.freqs < high_hz)
    return float(np.median(spectrum.level_db[inside]))
