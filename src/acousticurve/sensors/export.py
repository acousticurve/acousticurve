"""The recorded sensors as a CSV file, for a spreadsheet."""

import csv
import errno
import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Literal

import numpy as np

from .samples import PERIOD_S, Block, Channel
from .store import KEEP_DAYS, UNITS, SensorFileError, Store
from .style import Style

type Period = Literal["hour", "day", "readings", "averages"]
"""The last hour, the last 24 hours, every reading there is, or five minutes of all."""

_LENGTH_S = {"hour": 3600.0, "day": 86400.0, "readings": (KEEP_DAYS + 1) * 86400.0}
_DIGITS = {"Rpm": 0, "Frequency": 0, "Voltage": 3}
_AVERAGES = ("", " lowest", " highest")
_STARTS_A_FORMULA = ("=", "+", "-", "@", "\t", "\r")
"""At the start of a cell, for a spreadsheet. Names of sensors can be anything."""
_AT_ONCE = 200
"""Rows. In between, the window and the spectrum get their turn."""


_FULL = "The disk is full."
_CANNOT_WRITE = (
    "The file cannot be written there. If it is open in another program, close it "
    "there first."
)


_PLAIN = Style()


class StoppedError(SensorFileError):
    """Somebody has stopped it."""


def export_csv(
    recorded: Path,
    place: Path,
    period: Period,
    cancelled: threading.Event,
    clock: Callable[[], float] = time.time,
    style: Style = _PLAIN,
) -> int:
    """How many rows it wrote. Leaves nothing behind if it fails.

    Raises SensorFileError."""
    partial = place.with_name(f"{place.name}.tmp")
    try:
        with Store(recorded, is_new=False) as store:
            rows = _write(store, partial, period, cancelled, style, clock())
        os.replace(partial, place)
    except BaseException as error:
        with suppress(OSError):
            partial.unlink()
        if isinstance(error, OSError):
            is_full = error.errno == errno.ENOSPC
            raise SensorFileError(_FULL if is_full else _CANNOT_WRITE) from error
        raise
    return rows


def _write(
    store: Store,
    partial: Path,
    period: Period,
    cancelled: threading.Event,
    style: Style,
    now_s: float,
) -> int:
    start_s = 0.0 if period == "averages" else now_s - _LENGTH_S[period]
    channels = store.channels(start_s)
    if period == "averages":
        older = store.channels(0.0, "statistics")
        channels = list(dict.fromkeys([*older, *channels]))
    # Without the name, as people may change that meanwhile.
    column = {(c.identifier, c.kind): i for i, c in enumerate(channels)}
    each = len(_AVERAGES) if period == "averages" else 1
    formats = [_format(channel) for channel in channels for _ in range(each)]
    line = style.separator.join(["%s", "%g", *formats]) + "\n"
    titles = headings(channels)
    if period == "averages":
        titles = [f"{title}{which}" for title in titles for which in _AVERAGES]
    rows = 0
    # With its mark, as Excel takes a file without one for another alphabet.
    with partial.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, delimiter=style.separator, lineterminator="\n")
        writer.writerow(["Time", "Hours from UTC", *titles])
        for block, *others in _blocks(store, period, start_s):
            places = [column.get((c.identifier, c.kind), -1) for c in block.channels]
            known = np.array(places) >= 0  # one that is new came too late
            places = np.array(places)[known] * each
            values = np.full((len(block.time), len(titles)), np.nan)
            for i, part in enumerate((block, *others)):
                values[:, places + i] = part.values[:, known]
            time_s = block.time_s
            if period == "averages":
                # Times are kept in tenths of a second since a start at any fraction.
                time_s = np.rint(time_s / PERIOD_S) * PERIOD_S
            wanted = time_s >= start_s
            times, values = time_s[wanted].tolist(), values[wanted]
            for first in range(0, len(times), _AT_ONCE):
                if cancelled.is_set():
                    raise StoppedError("The export was stopped.")
                began = time.perf_counter()
                some = values[first : first + _AT_ONCE].tolist()
                text = "".join(
                    line % (*_local(at), *row)
                    for at, row in zip(times[first:], some, strict=False)
                )
                file.write(text.replace("nan", "").replace(".", style.decimal))
                rows += len(some)
                time.sleep(time.perf_counter() - began)
    if not rows:
        raise SensorFileError("Nothing was recorded in this period.")
    return rows


def _blocks(store: Store, period: Period, start_s: float) -> Iterator[Sequence[Block]]:
    """Blocks of the same times, for the columns beside each other."""
    if period == "averages":
        yield from ((s.mean, s.low, s.high) for s in store.statistics())
    else:
        yield from ((block,) for block in store.readings(start_s))


def headings(channels: Sequence[Channel]) -> list[str]:
    """Such as "GPU Core [Some Card] (°C)", each only once."""
    found: list[str] = []
    for channel in channels:
        origin = f" [{channel.origin}]" if channel.origin else ""
        unit = f" ({UNITS[channel.kind]})" if channel.kind in UNITS else ""
        name = f"{channel.name or channel.identifier}{origin}"
        if name.startswith(_STARTS_A_FORMULA):
            name = f"'{name}"
        heading, number = f"{name}{unit}", 1
        while heading in found:
            number += 1
            heading = f"{name} {number}{unit}"
        found.append(heading)
    return found


def _format(channel: Channel) -> str:
    if channel.kind in UNITS:
        return f"%.{_DIGITS.get(channel.kind, 1)}f"
    return "%.7g"


def _local(at_s: float) -> tuple[str, float]:
    """The time, and how far it is from UTC: one hour comes twice in autumn."""
    at = time.localtime(at_s)
    return time.strftime("%Y-%m-%d %H:%M:%S", at), at.tm_gmtoff / 3600
