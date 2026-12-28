"""The slowest that a fan on its own curve may run during a test."""

from dataclasses import dataclass
from pathlib import Path

from .restore import overwrite, speed, when_free

_MOVED_PERCENT = 1.0
"""A board rounds what it is asked for by less than this."""
_STEADY_PERCENT = 0.5
_USUAL_EXCESS = 10.0
"""How much more than asked a board may well show. More than that is first taken for the
user's own curve."""
_SETTLED_S = 5.0
"""Until a fan shows what a new floor has made of it, and keeps that."""


@dataclass
class Floor:
    """It has to tell whether the user's curve wants a fan faster, or whether the board
    only shows more than it is asked for. After such a board, a floor would creep up to
    full speed. Taking a curve for a board does little harm: the curve still holds."""

    file: Path
    offset: float
    """FanControl adds it to the user's curve and to the floor alike."""
    percent: float
    """What was written last, with that offset."""
    fixed: bool = False
    """It follows a tested fan. With that one it would rise to full speed and stay."""
    written_at: float | None = None
    excess: float = 0.0
    """How much more than the floor this board shows for it."""
    known: bool = False
    """Whether that has been seen for the floor as it is now."""
    more_before: float = 0.0
    """How much more was shown just before the floor was raised."""
    level: float = 0.0
    level_since: float = 0.0
    """What has been shown, and since when."""

    def write(self) -> None:
        percent = speed(min(max(self.percent - self.offset, 0.0), 100.0))
        when_free(lambda: overwrite(self.file, percent))

    def follow(self, shown: float | None, now: float) -> None:
        """Up only: a fan that changes its speed spoils recordings."""
        if self.fixed or shown is None:
            return
        if self.written_at is None:
            self.written_at = self.level_since = now
        if abs(shown - self.level) > _STEADY_PERCENT:
            self.level, self.level_since = shown, now
        more = shown - self.percent
        if not self.known:
            if now - self.level_since >= _SETTLED_S <= now - self.written_at:
                # Raising the floor by what a board shows too much raises that as well.
                same = abs(more - self.more_before) <= _MOVED_PERCENT
                if 0 <= more <= _USUAL_EXCESS or (self.more_before and same):
                    self.excess, self.known = more, True
                    return
            elif now - self.written_at < 2 * _SETTLED_S:
                return
        if 0 <= more < self.excess:
            self.excess = more  # its curve had still held it above the floor
        if more > self.excess + _MOVED_PERCENT:
            self._raise_to(shown - self.excess, now, more)

    def _raise_to(self, percent: float, now: float, more: float) -> None:
        before, self.percent = self.percent, percent
        try:
            self.write()
        except OSError:
            self.percent = before  # its curve goes on, and the next look tries again
            return
        self.written_at, self.known, self.more_before = now, False, more
