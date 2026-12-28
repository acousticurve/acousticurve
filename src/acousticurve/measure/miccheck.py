"""Can this microphone hear the fans, and does its own electronics leave them alone?"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from ..analysis import in_a_row
from ..dsp.arrays import Floats
from ..dsp.loudness import measure_loudness
from ..dsp.spectrum import Correction, Spectrum, compute_spectrum
from .model import MicrophoneKind

_logger = logging.getLogger(__name__)

_NO_SIGNAL_DB = -100.0
"""Quieter than the hiss of any microphone that is on."""
LEAST_RISE_DB = 3.0
"""What the fans at full speed have to add to the room."""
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
NO_SOUND = "There is no sound from the microphone. Is it muted?"
TOO_LOUD = (
    "The fans are too loud for the microphone. Move it a little further away, or "
    "turn its volume down in Windows' sound settings."
)


@dataclass(frozen=True)
class MicrophoneFaults:
    """What a quiet and a loud recording show about the microphone itself."""

    silent: bool
    """In both recordings."""
    goes_silent: bool
    """In one of them."""
    clipped: bool
    fades: bool
    cutoff_hz: float | None
    """It hears nothing above this."""


@dataclass(frozen=True)
class MicrophoneCheck:
    warnings: tuple[str, ...]
    """For the user, with advice. Only the reason to stop when it is not usable."""
    usable: bool
    fans_at_fault: bool = False
    """It is not usable, but no other microphone would do better."""


def check_microphone(
    room: Floats,
    full: Floats,
    rate: int,
    kind: MicrophoneKind,
    ignoring: Sequence[str] = (),
    correction_db: Correction | None = None,
) -> MicrophoneCheck:
    """room: the ticked fans off, as far as they stop. full: at full speed.

    ignoring: the names of those whose speed signal shows that they stayed as they were.
    """
    quiet, loud = (
        measure_loudness(x, rate, correction_db).level_db for x in (room, full)
    )
    _logger.info(
        "Microphone check: %.1f dB with the fans off, %.1f dB at full speed",
        quiet,
        loud,
    )
    faults = find_faults(room, full, rate)
    if faults.silent:
        return _stop(NO_SOUND)
    if faults.goes_silent:
        return _stop(goes_silent_text(kind))
    if loud - quiet < LEAST_RISE_DB:
        if faults.clipped:
            return _stop(TOO_LOUD)
        if ignoring:
            return replace(_stop(ignored_text(ignoring)), fans_at_fault=True)
        return _stop(hardly_heard_text(kind))

    warnings: list[str] = []
    if faults.clipped:
        warnings.append(TOO_LOUD)
    if faults.fades:
        warnings.append(fades_text(kind))
    if faults.cutoff_hz is not None:
        warnings.append(cutoff_text(faults.cutoff_hz, kind))
    return MicrophoneCheck(tuple(warnings), usable=True)


def _stop(reason: str) -> MicrophoneCheck:
    return MicrophoneCheck((reason,), usable=False)


def find_faults(quiet: Floats, loud: Floats, rate: int) -> MicrophoneFaults:
    both = (quiet, loud)
    silent = [measure_loudness(x, rate).level_db < _NO_SIGNAL_DB for x in both]
    if any(silent):
        return MicrophoneFaults(all(silent), not all(silent), False, False, None)
    return MicrophoneFaults(
        silent=False,
        goes_silent=False,
        clipped=any(is_clipped(x) for x in both),
        # Not the quiet one, which may well get quieter by itself.
        fades=_fades(loud, rate),
        cutoff_hz=_cutoff_hz(compute_spectrum(loud, rate)),
    )


def is_clipped(samples: Floats) -> bool:
    return int(np.count_nonzero(np.abs(samples) >= _CLIPPED)) >= _FEWEST_CLIPPED


def hardly_heard_text(kind: MicrophoneKind) -> str:
    place = closer_text(kind)
    advice = place if kind == "measurement" else f"{place} {_SWITCH_OFF}"
    return (
        "The microphone heard almost no difference. The ticked fans at full speed "
        "may be quieter than your room: wait until it is quieter, or tick a "
        f"louder fan too. {advice}"
    )


def goes_silent_text(kind: MicrophoneKind) -> str:
    return (
        "The microphone goes silent when there is little to hear or the sound is "
        f"steady. {_electronics(kind)}"
    )


def fades_text(kind: MicrophoneKind) -> str:
    return (
        "The microphone lets steady sounds fade, so fans may seem quieter than "
        f"they are. {_electronics(kind)}"
    )


def cutoff_text(cutoff_hz: float, kind: MicrophoneKind) -> str:
    return (
        f"The microphone hears nothing above about {cutoff_hz / 1000:.0f} kHz, so "
        f"high whines may be missed.{_narrow_advice(kind)}"
    )


def closer_text(kind: MicrophoneKind) -> str:
    return _PLACE.get(kind, _PLACE_ANY)


def ignored_text(names: Sequence[str]) -> str:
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
