"""Does the microphone's own electronics leave the fans alone? And texts about it."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ..analysis import in_a_row
from ..dsp.arrays import Floats
from ..dsp.loudness import measure_loudness
from ..dsp.spectrum import Spectrum, compute_spectrum
from .model import MicrophoneKind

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
    "webcam": "Move the webcam closer to the PC.",
    "headset": "Take the headset off and put it next to the PC.",
    "bluetooth": "Take the headset off and put it next to the PC. Bluetooth "
    "headsets are not ideal for this; a webcam or a wired "
    "microphone works better.",
    "built-in": "A webcam or a headset next to the PC works better than a "
    "built-in microphone.",
}
_PLACE_ANY = "Move the microphone closer to the PC."
_SWITCH_OFF = (
    "Turn off noise suppression and automatic gain in the "
    "microphone's software, if it has any."
)
NO_SOUND = "No sound from the microphone. Is it muted?"
FADES = "The microphone fades out steady sounds"
FADES_0_0_1 = "The microphone lets steady sounds fade"
"""As in the results that version 0.0.1 saved."""
TOO_LOUD_0_0_1 = (
    "The fans are too loud for the microphone. Move it a little further away, or "
    "turn its volume down in Windows' sound settings."
)
TOO_LOUD = (
    "The fans are too loud for the microphone. Move it a little "
    "further away, or lower its input volume in Windows' sound "
    "settings."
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
        "The microphone picked up almost no difference. The selected fans at full "
        "speed may be quieter than the background noise: wait until the room is "
        f"quieter, or select a louder fan as well. {advice}"
    )


def goes_silent_text(kind: MicrophoneKind) -> str:
    return (
        "The microphone cuts out when the sound is quiet or steady. "
        f"{_electronics(kind)}"
    )


def fades_text(kind: MicrophoneKind) -> str:
    return f"{FADES}, so fans may measure quieter than they are. {_electronics(kind)}"


def cutoff_text(cutoff_hz: float, kind: MicrophoneKind) -> str:
    return (
        "The microphone does not pick up anything above about "
        f"{cutoff_hz / 1000:.0f} kHz, so high-pitched whine may be "
        f"missed.{_narrow_advice(kind)}"
    )


def closer_text(kind: MicrophoneKind) -> str:
    return _PLACE.get(kind, _PLACE_ANY)


def ignored_text(names: Sequence[str]) -> str:
    this, it = ("this fan", "it") if len(names) == 1 else ("these fans", "them")
    return (
        f"{in_a_row(names)} did not speed up when the test asked for it. Check that "
        f"FanControl can control {this}, or deselect {it} and test the others."
    )


def _electronics(kind: MicrophoneKind) -> str:
    if kind == "bluetooth":
        return f"{_SWITCH_OFF} A webcam or a wired microphone works better."
    return _SWITCH_OFF


def _narrow_advice(kind: MicrophoneKind) -> str:
    if kind == "bluetooth":
        return (
            " This is common with Bluetooth headsets; a webcam or a "
            "wired microphone works better."
        )
    if kind == "headset":
        return " If the headset is connected over Bluetooth, use a cable instead."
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
