"""When to look for a newer version, and what to say of it."""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from importlib.metadata import version as version_of
from queue import SimpleQueue

from ..settings import UpdateState
from ..updates import Release, is_newer
from .pages import UpdatePanel
from .state import day_text
from .worker import Action, Worker

_AFTER_START_S = 10.0
"""The window has better things to do before."""
_EVERY = timedelta(days=1)
_AGAIN = timedelta(hours=1)
"""After a look that failed, at the earliest."""

_logger = logging.getLogger(__name__)


class Updates:
    """Belongs to the window's thread."""

    def __init__(
        self,
        ask: Callable[[], Release | None],
        inbox: SimpleQueue[Action],
        clock: Callable[[], float],
        now: Callable[[], datetime],
        changed: Callable[[UpdateState], None],
    ) -> None:
        """ask: looks for a newer version, which takes a while. changed: gets what to
        keep for the next start."""
        self._ask = ask
        self._inbox = inbox
        self._clock = clock
        self._now = now
        self._changed = changed
        self._current = version_of("acousticurve")
        self._begun = clock()
        self._worker: Worker | None = None
        """Only once it is needed."""
        self._looking = False
        self._why = ""
        """Why the latest look failed."""
        self.state = UpdateState()

    def allow(self, allowed: bool) -> None:
        self.state = replace(self.state, allowed=allowed)

    def look_if_due(self) -> None:
        """Call it often, but not during a test."""
        if not self.state.allowed or self._clock() - self._begun < _AFTER_START_S:
            return
        if self._is_recent(self.state.tried, _AGAIN):
            return
        if not self._is_recent(self.state.looked, _EVERY):
            self.look()

    def look(self) -> None:
        if self._looking:
            return
        self._looking, self._why = True, ""
        # Before the answer, so that no start asks again if the app ends meanwhile.
        self._keep(replace(self.state, tried=self._now().isoformat(timespec="seconds")))

        def done(newer: Release | None) -> None:
            self._looking = False
            self._keep(
                replace(
                    self.state,
                    looked=self._now().isoformat(timespec="seconds"),
                    version="" if newer is None else newer.version,
                    url="" if newer is None else newer.url,
                    by=self._current,
                )
            )

        def failed(why: str) -> None:
            _logger.info("the look for a newer version failed: %s", why)
            self._looking, self._why = False, why

        if self._worker is None:
            self._worker = Worker("updates", self._inbox)
        self._worker.submit(self._ask, done, failed)

    def panel(self, *, testing: bool) -> UpdatePanel:
        """testing: nothing of this is shown then, and nobody may look."""
        state = self.state
        newer = is_newer(state.version, self._current) and not testing
        return UpdatePanel(
            asks=state.allowed is None and not testing,
            allowed=bool(state.allowed),
            found=f"Version {state.version} is available" if newer else "",
            url=state.url if newer else "",
            last=self._last(newer=newer),
            can_check=not self._looking and not testing,
        )

    def _last(self, *, newer: bool) -> str:
        if self._looking:
            return "Checking..."
        if self._why:
            when = self._when(self.state.tried)
            return f"The check {when} did not work. {self._why}"
        if not (when := self._when(self.state.looked)):
            return "Not checked yet."
        if newer or self.state.by != self._current:
            return f"Last checked {when}."
        return f"Last checked {when}. You have the newest version."

    def _when(self, text: str) -> str:
        if (then := _time(text)) is None:
            return ""
        return f"{day_text(then.date(), self._now().date())} at {then:%H:%M}"

    def _is_recent(self, text: str, span: timedelta) -> bool:
        """Not if it is in the future: then the clock of the PC was wrong."""
        then = _time(text)
        return then is not None and timedelta() <= self._now() - then < span

    def _keep(self, state: UpdateState) -> None:
        self.state = state
        self._changed(state)


def _time(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return None
