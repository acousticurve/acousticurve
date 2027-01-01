"""A profile on disk: one JSON file, and the averaged spectra beside it.

Recordings are never kept: they were made in somebody's room.
"""

import json
import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import BinaryIO, get_args

import numpy as np

from ..analysis import FanResult, StepResult
from ..dsp.arrays import Floats
from ..dsp.badspeeds import BadRange, FixedTone
from ..dsp.pulsing import Pulse
from ..dsp.spectrum import Spectrum
from ..dsp.tones import Series, Tone
from ..measure.disturbance import Spread, Surroundings
from ..measure.heat_history import HeatHistory, HeatPhase, PartHeat, PhaseKind
from ..pairs import ListenedPair
from .json_object import JsonObject

_logger = logging.getLogger(__name__)

FORMAT_VERSION = 1

_ADDED_LATER: dict[str, object] = {
    "measured": None,
    "room_db": None,
    "full_speed_db": None,
    "dba_offset_db": None,
    "remaining": [],
    "loudness_compares": True,
    "surroundings": {},
    "ended": None,
    "ended_by": None,
    "unfinished": None,
    "heat": [],
    "temperatures": None,
    "pairs": [],
    "undecided_pairs": [],
}

_PHASE_KINDS: tuple[PhaseKind, ...] = get_args(PhaseKind.__value__)

_FAN_ADDED_LATER: dict[str, object] = {
    "followed": True,
    "silent": [],
    "alone": True,
}


@dataclass(frozen=True)
class FanToTest:
    identifier: str
    name: str


@dataclass(frozen=True)
class HeatAtEnd:
    """How warm a part was when the heat ended the test."""

    identifier: str
    name: str
    celsius: float
    limit_c: float


@dataclass(frozen=True)
class Profile:
    microphone: str
    microphone_kind: str
    """What the user says it is: a MicrophoneKind, or "unknown"."""
    mode: str
    """How the microphone was opened: "exclusive", "shared" or "file"."""
    calibration: str | None
    """The name of the calibration file that the levels were corrected with."""
    fans: list[FanResult]
    measured: str | None = None
    """When the test started, as in 2026-12-28T14:32."""
    room_db: float | None = None
    """The quiet room, with every tested fan off."""
    full_speed_db: float | None = None
    """All tested fans at full speed, to compare a later part of the test with."""
    dba_offset_db: float | None = None
    """What turns the levels into dB(A), where that is known."""
    remaining: list[FanToTest] = field(default_factory=list)
    """Chosen, but not tested yet when the test ended."""
    loudness_compares: bool = True
    """False when the microphone or the room changed between two parts of the test."""
    surroundings: Mapping[str, Surroundings] = field(default_factory=dict)
    """What else went on in the PC, to explain a strange figure. The keys are those of
    the spectra, such as "room" or "Exhaust/45"."""
    ended: str | None = None
    """Why the test ended early, for the user; None when finished normally."""
    ended_by: str | None = None
    """"stop", "microphone", "heat" or "fault"."""
    unfinished: FanResult | None = None
    """The fan that was being tested then, without a verdict. It is in remaining too."""
    heat: list[HeatAtEnd] = field(default_factory=list)
    """Only when that is what ended the test."""
    temperatures: HeatHistory | None = None
    """From its start to its end, with what the fans did."""
    pairs: list[ListenedPair] = field(default_factory=list)
    """Two fans at a time that were listened to together."""
    undecided_pairs: list[tuple[str, str]] = field(default_factory=list)
    """Those where that gave no answer, the latest one last."""


def save_profile(profile: Profile, spectra: Mapping[str, Spectrum], path: Path) -> None:
    arrays: dict[str, Floats] = {}
    for key, spectrum in spectra.items():
        arrays[f"{key}/freqs"] = spectrum.freqs
        arrays[f"{key}/level_db"] = spectrum.level_db
    write_whole(
        spectra_path(path),
        lambda file: np.savez_compressed(file, allow_pickle=False, **arrays),
    )
    text = json.dumps({"format_version": FORMAT_VERSION, **asdict(profile)}, indent=2)
    write_whole(path, lambda file: file.write(f"{text}\n".encode()))


def spectra_path(path: Path) -> Path:
    return path.with_suffix(".spectra.npz")


def write_whole(path: Path, write: Callable[[BinaryIO], object]) -> None:
    """A crash at any moment leaves the old file or the new one, never half of one."""
    partial = path.with_name(path.name + ".tmp")
    with partial.open("wb") as file:
        write(file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)


def load_spectra(path: Path) -> dict[str, Spectrum]:
    """Those of the profile at this path."""
    with np.load(spectra_path(path), allow_pickle=False) as arrays:
        keys = [
            name.removesuffix("/freqs") for name in arrays if name.endswith("/freqs")
        ]
        return {
            key: Spectrum(arrays[f"{key}/freqs"], arrays[f"{key}/level_db"])
            for key in keys
        }


def load_profile(path: Path) -> Profile:
    try:
        data = JsonObject(json.loads(path.read_text(encoding="utf-8")))
        version = data.integer("format_version")
        if version != FORMAT_VERSION:
            raise ValueError(f"it has format version {version}, not {FORMAT_VERSION}")
        data = data.filled(_ADDED_LATER)
        return Profile(
            data.text("microphone"),
            data.text("microphone_kind"),
            data.text("mode"),
            data.optional_text("calibration"),
            data.many("fans", _fan),
            data.optional_text("measured"),
            data.optional_number("room_db"),
            data.optional_number("full_speed_db"),
            data.optional_number("dba_offset_db"),
            data.many("remaining", _fan_to_test),
            data.flag("loudness_compares"),
            data.named("surroundings", _surroundings),
            data.optional_text("ended"),
            data.optional_text("ended_by"),
            data.optional("unfinished", _fan),
            data.many("heat", _heat),
            _chart(data),
            data.many("pairs", _pair),
            [_two(fans) for fans in data.items("undecided_pairs")],
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from error


def _fan_to_test(data: JsonObject) -> FanToTest:
    return FanToTest(data.text("identifier"), data.text("name"))


def _two(fans: object) -> tuple[str, str]:
    match fans:
        case [str(one), str(other)]:
            return one, other
        case _:
            raise ValueError("a pair is not two fans")


def _pair(data: JsonObject) -> ListenedPair:
    fans = [fan for fan in data.items("fans") if isinstance(fan, str)]
    percents = [p for p in data.items("percents") if isinstance(p, int | float)]
    if len(fans) != 2 or len(percents) != 2:
        raise ValueError("a pair is not two fans")
    return ListenedPair(
        (fans[0], fans[1]),
        (percents[0], percents[1]),
        data.number("freq_hz"),
        data.optional_number("rate_hz"),
        data.optional_number("depth_db"),
    )


def _heat(data: JsonObject) -> HeatAtEnd:
    return HeatAtEnd(
        data.text("identifier"),
        data.text("name"),
        data.number("celsius"),
        data.number("limit_c"),
    )


def _chart(data: JsonObject) -> HeatHistory | None:
    """A result is worth more than its chart of the temperatures."""
    try:
        return data.optional("temperatures", _temperatures)
    except (TypeError, ValueError) as error:
        _logger.warning("a result has lost its temperatures: %s", error)
        return None


def _temperatures(data: JsonObject) -> HeatHistory:
    return HeatHistory(
        tuple(at for at in data.items("at_s") if isinstance(at, int | float)),
        tuple(data.many("parts", _part_heat)),
        tuple(data.many("phases", _phase)),
        tuple(at for at in data.items("guards_s") if isinstance(at, int | float)),
    )


def _part_heat(data: JsonObject) -> PartHeat:
    return PartHeat(
        data.text("name"),
        data.number("guard_from_c"),
        tuple(
            celsius if isinstance(celsius, int | float) else None
            for celsius in data.items("celsius")
        ),
    )


def _phase(data: JsonObject) -> HeatPhase:
    kind = data.text("kind")
    known = next((k for k in _PHASE_KINDS if k == kind), None)
    if known is None:
        raise ValueError(f"{kind} is no phase of a test")
    return HeatPhase(
        known, data.number("start_s"), data.number("end_s"), data.text("fan")
    )


def _surroundings(data: JsonObject) -> Surroundings:
    return Surroundings(
        data.named("fans", _spread),
        data.named("usage", _spread),
        data.named("power_w", _spread),
    )


def _spread(data: JsonObject) -> Spread:
    return Spread(data.number("low"), data.number("typical"), data.number("high"))


def _fan(data: JsonObject) -> FanResult:
    data = data.filled(_FAN_ADDED_LATER)
    return FanResult(
        data.text("name"),
        data.optional_text("identifier"),
        data.many("steps", _step),
        data.many("series", _series),
        data.many("bad", _range),
        data.many("fixed", _fixed_tone),
        data.many("unavoidable", _fixed_tone),
        [str(note) for note in data.items("notes")],
        data.flag("followed"),
        [float(p) for p in data.items("silent") if isinstance(p, int | float)],
        data.flag("alone"),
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
