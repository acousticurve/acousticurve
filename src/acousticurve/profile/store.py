"""A profile on disk: one JSON file, and the averaged spectra beside it.

Recordings are never kept: they were made in somebody's room.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from ..analysis import FanResult, StepResult
from ..dsp.arrays import Floats
from ..dsp.badspeeds import BadRange, FixedTone
from ..dsp.pulsing import Pulse
from ..dsp.spectrum import Spectrum
from ..dsp.tones import Series, Tone
from .json_object import JsonObject

FORMAT_VERSION = 1


@dataclass(frozen=True)
class Profile:
    microphone: str
    microphone_kind: str
    """What the user says it is: a MicrophoneKind, or "unknown"."""
    mode: str
    """How the microphone was opened: "exclusive", "shared" or "file"."""
    calibration: str | None
    fans: list[FanResult]


def save_profile(profile: Profile, spectra: Mapping[str, Spectrum], path: Path) -> None:
    arrays: dict[str, Floats] = {}
    for key, spectrum in spectra.items():
        arrays[f"{key}/freqs"] = spectrum.freqs
        arrays[f"{key}/level_db"] = spectrum.level_db
    beside = path.with_suffix(".spectra.npz")
    partial = beside.with_name(beside.name + ".tmp")
    with partial.open("wb") as file:
        np.savez_compressed(file, allow_pickle=False, **arrays)
    os.replace(partial, beside)

    text = json.dumps({"format_version": FORMAT_VERSION, **asdict(profile)}, indent=2)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(text + "\n", encoding="utf-8")
    os.replace(partial, path)


def load_profile(path: Path) -> Profile:
    try:
        data = JsonObject(json.loads(path.read_text(encoding="utf-8")))
        version = data.integer("format_version")
        if version != FORMAT_VERSION:
            raise ValueError(f"it has format version {version}, not {FORMAT_VERSION}")
        return Profile(
            data.text("microphone"),
            data.text("microphone_kind"),
            data.text("mode"),
            data.optional_text("calibration"),
            data.many("fans", _fan),
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from error


def _fan(data: JsonObject) -> FanResult:
    return FanResult(
        data.text("name"),
        data.optional_text("identifier"),
        data.many("steps", _step),
        data.many("series", _series),
        data.many("bad", _range),
        data.many("fixed", _fixed_tone),
        data.many("unavoidable", _fixed_tone),
        [str(note) for note in data.items("notes")],
    )


def _step(data: JsonObject) -> StepResult:
    return StepResult(
        data.number("percent"),
        data.optional_number("rpm"),
        data.number("level_db"),
        data.number("spread_db"),
        data.flag("at_background"),
        data.flag("steady"),
        data.many("tones", _tone),
        data.many("pulses", _pulse),
    )


def _series(data: JsonObject) -> Series:
    return Series(data.number("order"), data.integer("run"))


def _pulse(data: JsonObject) -> Pulse:
    return Pulse(
        data.number("freq_hz"), data.number("rate_hz"), data.number("depth_db")
    )


def _tone(data: JsonObject) -> Tone:
    return Tone(
        data.number("freq_hz"), data.number("level_db"), data.number("excess_db")
    )


def _range(data: JsonObject) -> BadRange:
    return BadRange(
        data.number("low_percent"),
        data.number("high_percent"),
        data.optional_number("low_rpm"),
        data.optional_number("high_rpm"),
    )


def _fixed_tone(data: JsonObject) -> FixedTone:
    steps = [i for i in data.items("steps") if isinstance(i, int)]
    return FixedTone(data.number("freq_hz"), tuple(steps), data.flag("confirmed"))
