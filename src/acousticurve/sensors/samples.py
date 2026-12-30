"""Readings of many sensors, as numpy arrays and as a few bytes for the file."""

import zlib
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from ..dsp.arrays import Floats

type Whole = NDArray[np.int64]
type _Bits = NDArray[np.uint32]

STEPS = {
    "Temperature": 0.1,
    "Power": 0.1,
    "Control": 0.1,
    "UsagePercent": 0.1,
    "Rpm": 1.0,
    "Frequency": 1.0,
    "Voltage": 0.001,
}
"""How finely each kind is kept, by FanControl's word for it. Sensors are no better than
this. Any other kind is kept with all of its digits."""
PER_S = 10
"""Times are in tenths of a second."""
PERIOD_S = 300
_MISSING = 1 << 31
_MOST = (1 << 31) - 1


@dataclass(frozen=True)
class Channel:
    identifier: str
    kind: str
    name: str = ""
    origin: str = ""
    """The device that it belongs to."""


@dataclass(frozen=True, eq=False)
class Run:
    """A time in which the app recorded and the PC did not sleep. Each is an object of
    its own, also if two begin at the same time."""

    start_s: float
    """By the PC's clock, in seconds since 1970."""


@dataclass(frozen=True, eq=False)
class Block:
    """Readings in a row, of the same sensors."""

    run: Run
    channels: tuple[Channel, ...]
    time: Whole
    """Tenths of a second since the run began, by a clock that nobody can change."""
    values: Floats
    """One row for each reading, one column for each channel. NaN: no value."""

    @property
    def time_s(self) -> Floats:
        """By the PC's clock, in seconds since 1970."""
        return self.run.start_s + self.time / PER_S


@dataclass(frozen=True, eq=False)
class Packed:
    """A block as it is saved."""

    run: Run
    channels: tuple[Channel, ...]
    count: int
    start: int
    end: int
    data: bytes


def pack(block: Block) -> Packed:
    """Most sensors change little from one reading to the next. So each one's changes
    are saved one after the other, and take a few bits."""
    bits = _to_bits(block.values, block.channels)
    changes = np.diff(bits, axis=0, prepend=np.uint32(0))
    times = np.diff(block.time, prepend=block.time[:1]).astype(np.uint32)
    return Packed(
        block.run,
        block.channels,
        len(block.time),
        int(block.time[0]),
        int(block.time[-1]),
        zlib.compress(_apart(times) + _apart(changes.T), 6),
    )


def unpack(packed: Packed) -> Block:
    """Raises ValueError if the bytes are damaged."""
    count, width = packed.count, len(packed.channels)
    try:
        data = np.frombuffer(zlib.decompress(packed.data), np.uint8)
    except zlib.error as error:
        raise ValueError("damaged readings") from error
    if len(data) != 4 * count * (1 + width):
        raise ValueError("damaged readings")
    times = _together(data[: 4 * count])
    changes = _together(data[4 * count :]).reshape(width, count)
    bits = np.cumsum(changes, axis=1, dtype=np.uint32).T
    time = packed.start + np.cumsum(times.astype(np.int64))
    values = _from_bits(np.ascontiguousarray(bits), packed.channels)
    return Block(packed.run, packed.channels, time, values)


def _to_bits(values: Floats, channels: Sequence[Channel]) -> _Bits:
    bits = np.empty(values.shape, np.uint32)
    steps = np.array([STEPS.get(c.kind, np.nan) for c in channels])
    stepped = np.isfinite(steps)
    known = values[:, stepped]
    missing = ~np.isfinite(known)
    whole = np.rint(np.where(missing, 0.0, known) / steps[stepped])
    numbers = np.clip(whole, -_MOST, _MOST).astype(np.int64).astype(np.uint32)
    bits[:, stepped] = np.where(missing, np.uint32(_MISSING), numbers)
    with np.errstate(over="ignore"):
        exact = values[:, ~stepped].astype(np.float32)
    exact[~np.isfinite(exact)] = np.nan
    bits[:, ~stepped] = np.ascontiguousarray(exact).view(np.uint32)
    return bits


def _from_bits(bits: _Bits, channels: Sequence[Channel]) -> Floats:
    values = np.empty(bits.shape)
    steps = np.array([STEPS.get(c.kind, np.nan) for c in channels])
    stepped = np.isfinite(steps)
    numbers = np.ascontiguousarray(bits[:, stepped]).view(np.int32) * steps[stepped]
    values[:, stepped] = np.where(bits[:, stepped] == _MISSING, np.nan, numbers)
    exact = np.ascontiguousarray(bits[:, ~stepped]).view(np.float32)
    values[:, ~stepped] = exact.astype(np.float64)
    return values


def _apart(numbers: _Bits) -> bytes:
    """All lowest bytes first, as the higher ones are nearly all 0."""
    plain = np.ascontiguousarray(numbers.reshape(-1)).astype("<u4")
    return plain.view(np.uint8).reshape(-1, 4).T.tobytes()


def _together(data: NDArray[np.uint8]) -> _Bits:
    plain = np.ascontiguousarray(data.reshape(4, -1).T)
    return plain.view("<u4").reshape(-1).astype(np.uint32)


def joined(blocks: Sequence[Block]) -> Block:
    """Of blocks that follow each other. A sensor that came later had no value yet."""
    channels = tuple(dict.fromkeys(c for b in blocks for c in b.channels))
    column = {channel: i for i, channel in enumerate(channels)}
    time = np.concatenate([b.time for b in blocks])
    values = np.full((len(time), len(channels)), np.nan)
    first = 0
    for block in blocks:
        rows = np.arange(first, first + len(block.time))
        values[np.ix_(rows, [column[c] for c in block.channels])] = block.values
        first += len(block.time)
    return Block(blocks[0].run, channels, time, values)


@dataclass(frozen=True, eq=False)
class Averages:
    """Of five minutes each, which begin at a full five minutes of the PC's clock."""

    mean: Block
    low: Block
    high: Block


def averages(block: Block) -> Averages:
    period = np.floor(block.time_s / PERIOD_S).astype(np.int64)
    starts = np.flatnonzero(np.diff(period, prepend=period[:1] - 1))
    known = np.isfinite(block.values)
    count = np.add.reduceat(known.astype(np.int64), starts, axis=0)
    total = np.add.reduceat(np.where(known, block.values, 0.0), starts, axis=0)
    low = np.minimum.reduceat(np.where(known, block.values, np.inf), starts, axis=0)
    high = np.maximum.reduceat(np.where(known, block.values, -np.inf), starts, axis=0)
    since = period[starts] * PERIOD_S - block.run.start_s
    time = np.rint(since * PER_S).astype(np.int64)

    def made(values: Floats) -> Block:
        return replace(block, time=time, values=np.where(count > 0, values, np.nan))

    return Averages(made(total / np.maximum(count, 1)), made(low), made(high))
