"""The slowest that a fan on its own curve may run during a test."""

from dataclasses import dataclass
from pathlib import Path

from .restore import when_free

_MOVED_PERCENT = 1.0
"""A board rounds what it is asked for by less than this."""
_MOST_EXCESS = 3.0
"""How much more than asked a board may show at most. Beyond that, it is the curve."""
_SETTLED_S = 5.0
"""Until a fan shows what a new floor has made of it."""


@dataclass
class Floor:
    file: Path
    offset: float
    """FanControl adds it to the user's curve and to the floor alike."""
    percent: float
    """What was written last, with that offset."""
    fixed: bool = False
    """It follows a tested fan. With that one it would rise to full speed and stay."""
    written_at: float | None = None
    excess: float = 0.0
    """How much more than the floor this board shows for it. Without this, a floor that
    keeps to what is shown would creep up to full speed."""
    known: bool = False
    """Whether that has been seen for the floor as it is now."""

    def write(self) -> None:
        percent = speed(min(max(self.percent - self.offset, 0.0), 100.0))
        when_free(lambda: overwrite(self.file, percent))

    def follow(self, shown: float | None, now: float) -> None:
        """Up only: a fan that changes its speed spoils recordings."""
        if self.written_at is None:
            self.written_at = now
        if self.fixed or shown is None:
            return
        more = shown - self.percent
        if 0 <= more <= _MOST_EXCESS and not self.known:
            if now - self.written_at >= _SETTLED_S:
                self.excess, self.known = more, True
            return
        if self.known and 0 <= more < self.excess:
            self.excess = more  # its curve had still held it above the floor
        if more > self.excess + _MOVED_PERCENT:
            self._raise_to(shown - self.excess, now)

    def _raise_to(self, percent: float, now: float) -> None:
        before, self.percent = self.percent, percent
        try:
            self.write()
        except OSError:
            self.percent = before  # its curve goes on, and the next look tries again
            return
        self.written_at, self.known = now, False


def speed(percent: float) -> bytes:
    """Always five characters, so that FanControl never reads a half-written number."""
    if not 0 <= percent <= 100:
        raise ValueError(f"{percent} is not a percent")
    return f"{percent:05.1f}".encode("ascii")


def overwrite(path: Path, content: bytes) -> None:
    with path.open("r+b", buffering=0) as file:
        file.write(content)
