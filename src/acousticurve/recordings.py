"""Read a sweep recorded beforehand: WAV files, and a CSV that says what each one is."""

import csv
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from .analysis import Recording, Step, choose_background, record
from .dsp.arrays import Floats
from .dsp.thresholds import Thresholds

COLUMNS = ("fan", "role", "percent", "rpm", "wav")
ROLES = ("room", "reference", "step", "repeat")


@dataclass(frozen=True)
class FanSweep:
    name: str
    steps: list[Step]
    reference: Recording


@dataclass(frozen=True)
class _Row:
    number: int
    fan: str
    role: str
    percent: float | None
    rpm: float | None
    recording: Recording
    rate: int
    wav: str


def read_wav(path: Path) -> tuple[Floats, int]:
    """The first channel, from -1 to 1, and the sample rate."""
    with warnings.catch_warnings():
        # Recorders add chunks of their own, which scipy warns about and skips.
        warnings.simplefilter("ignore", wavfile.WavFileWarning)
        rate, data = wavfile.read(path)
    samples: Floats = (data if data.ndim == 1 else data[:, 0]).astype(np.float64)
    if data.dtype == np.uint8:
        samples = (samples - 128) / 128
    elif data.dtype.kind == "i":
        samples = samples / 2.0 ** (8 * data.dtype.itemsize - 1)
    return samples, rate


def read_sweeps(path: Path, th: Thresholds) -> tuple[Recording, list[FanSweep]]:
    """The room, and each fan's steps. Errors name the row or file at fault."""
    rows = _read_rows(path)
    rooms = [r for r in rows if r.role == "room"]
    if not rooms:
        raise ValueError(f"{path.name} has no row with the role room")
    room = choose_background([r.recording for r in rooms], th)
    fans = dict.fromkeys(r.fan for r in rows if r.role == "step")
    return room, [_sweep(name, rows, rooms, room, th) for name in fans]


def _sweep(
    name: str, rows: list[_Row], rooms: list[_Row], room: Recording, th: Thresholds
) -> FanSweep:
    own = [r for r in rows if r.fan == name and r.role != "room"]
    references = [r for r in own if r.role == "reference"]
    rate = (references or rooms)[0].rate
    for row in [*rooms, *own]:
        if row.rate != rate:
            raise ValueError(
                f"row {row.number}: {row.wav} has a sample rate of {row.rate} Hz, "
                f"but its background has {rate} Hz"
            )
    repeats = {r.percent: r.recording for r in own if r.role == "repeat"}
    steps = [
        Step(r.percent, r.rpm, r.recording, repeats.get(r.percent))
        for r in own
        if r.role == "step" and r.percent is not None
    ]
    reference = (
        choose_background([r.recording for r in references], th) if references else room
    )
    return FanSweep(name, sorted(steps, key=lambda s: s.percent), reference)


def _read_rows(path: Path) -> list[_Row]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        header = [cell.strip().lower() for cell in next(reader, [])]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            raise ValueError(f"{path.name} has no column {missing[0]}")
        return [
            _read_row(
                number, dict(zip(header, map(str.strip, cells), strict=False)), path
            )
            for number, cells in enumerate(reader, start=2)
            if any(cell.strip() for cell in cells)
        ]


def _read_row(number: int, cells: dict[str, str], path: Path) -> _Row:
    try:
        role = cells.get("role", "").lower()
        if role not in ROLES:
            raise ValueError(f"the role is {role!r}, not one of {', '.join(ROLES)}")
        percent = _number(cells, "percent")
        if percent is None and role in ("step", "repeat"):
            raise ValueError("percent is missing")
        wav = cells.get("wav", "")
        if not wav:
            raise ValueError("wav is missing")
        samples, rate = read_wav(path.parent / wav)
        try:
            recording = record(samples, rate)
        except ValueError as error:
            raise ValueError(f"{wav}: {error}") from error
        rpm = _number(cells, "rpm")
        return _Row(
            number, cells.get("fan", ""), role, percent, rpm, recording, rate, wav
        )
    except FileNotFoundError as error:
        raise ValueError(f"row {number}: there is no file {cells['wav']}") from error
    except OSError as error:
        raise ValueError(f"row {number}: {cells['wav']!r} cannot be read") from error
    except ValueError as error:
        raise ValueError(f"row {number}: {error}") from error


def _number(cells: dict[str, str], column: str) -> float | None:
    text = cells.get(column, "")
    try:
        return float(text) if text else None
    except ValueError:
        raise ValueError(f"{column} is {text!r}, not a number") from None
