"""A profile on disk: one JSON file, and the averaged spectra beside it.

Recordings are never kept: they were made in somebody's room.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from ..analysis import FanResult, StepResult
from ..dsp.arrays import Floats
from ..dsp.badspeeds import BadRange, FixedTone
from ..dsp.pulsing import Pulse
from ..dsp.spectrum import Spectrum
from ..dsp.tones import Series, Tone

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
        data = _Fields(json.loads(path.read_text(encoding="utf-8")))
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


class _Fields:
    """A JSON object whose values are checked as they are read."""

    def __init__(self, value: object) -> None:
        if not isinstance(value, dict):
            raise TypeError("expected an object")
        self._values: dict[object, object] = dict(value)

    def _get(self, key: str) -> object:
        if key not in self._values:
            raise ValueError(f"{key} is missing")
        return self._values[key]

    def text(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str):
            raise TypeError(f"{key} is not text")
        return value

    def optional_text(self, key: str) -> str | None:
        return None if self._get(key) is None else self.text(key)

    def flag(self, key: str) -> bool:
        value = self._get(key)
        if not isinstance(value, bool):
            raise TypeError(f"{key} is not true or false")
        return value

    def number(self, key: str) -> float:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(f"{key} is not a number")
        return value

    def optional_number(self, key: str) -> float | None:
        return None if self._get(key) is None else self.number(key)

    def integer(self, key: str) -> int:
        value = self.number(key)
        if not isinstance(value, int):
            raise TypeError(f"{key} is not a whole number")
        return value

    def items(self, key: str) -> list[object]:
        value = self._get(key)
        if not isinstance(value, list):
            raise TypeError(f"{key} is not a list")
        return list(value)

    def many[T](self, key: str, read: Callable[[_Fields], T]) -> list[T]:
        return [read(_Fields(item)) for item in self.items(key)]


def _fan(data: _Fields) -> FanResult:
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


def _step(data: _Fields) -> StepResult:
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


def _series(data: _Fields) -> Series:
    return Series(data.number("order"), data.integer("run"))


def _pulse(data: _Fields) -> Pulse:
    return Pulse(
        data.number("freq_hz"), data.number("rate_hz"), data.number("depth_db")
    )


def _tone(data: _Fields) -> Tone:
    return Tone(
        data.number("freq_hz"), data.number("level_db"), data.number("excess_db")
    )


def _range(data: _Fields) -> BadRange:
    return BadRange(
        data.number("low_percent"),
        data.number("high_percent"),
        data.optional_number("low_rpm"),
        data.optional_number("high_rpm"),
    )


def _fixed_tone(data: _Fields) -> FixedTone:
    steps = [i for i in data.items("steps") if isinstance(i, int)]
    return FixedTone(data.number("freq_hz"), tuple(steps), data.flag("confirmed"))
