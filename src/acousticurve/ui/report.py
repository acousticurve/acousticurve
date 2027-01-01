"""Save a report: what is in it, then where to put it, then where it is."""

import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path

from .pages import ReportPanel, ResultsPage
from .services import Services
from .state import day_name
from .worker import Worker

_CLOSED = ReportPanel("closed")
_COOLING = (
    "Your latest cooling test: the temperatures, fan speeds and power draw of each "
    "step, and your limits."
)
_LOGS = "Logs: versions, temperatures, what happened in each test, and any warnings."
_NAMES = "The names of your fans, microphone and FanControl config."

_logger = logging.getLogger(__name__)


class Report:
    def __init__(
        self, services: Services, worker: Worker, today: Callable[[], date]
    ) -> None:
        self.panel = _CLOSED
        self._services = services
        self._worker = worker
        self._today = today
        self._place: Path | None = None
        """Where it is being saved."""

    def open(
        self,
        results: ResultsPage,
        *,
        seen: bool,
        earlier: bool,
        warmth: bool,
        cooling: bool,
    ) -> None:
        """seen: the result is on the page behind the panel. earlier: it is not the
        newest. warmth: it has the temperatures. cooling: there is a cooling test
        too."""
        what = [
            "the measurements at each speed",
            "the average frequency spectrum of each recording",
        ]
        if warmth:
            what.append("the temperatures during the test")
        name = "Your latest result"
        if seen or earlier:
            name = "The result you are viewing" if seen else "The result you opened"
        result = f"{name}: {', '.join(what[:-1])}, and {what[-1]}."
        self._place = None
        self.panel = ReportPanel(
            "open",
            "Save a report",
            (
                "Creates one zip file for whoever is helping you. "
                "AcoustiCurve never sends anything itself."
            ),
            (
                *([] if results.saved_file is None else [result]),
                *([_COOLING] if cooling else []),
                _LOGS,
                _NAMES,
            ),
            "It contains no audio.",
            f"AcoustiCurve report {day_name(self._today())}.zip",
        )

    def close(self) -> None:
        self._place = None
        self.panel = _CLOSED

    def save(self, place: Path, results: ResultsPage) -> None:
        self._place = place
        self.panel = ReportPanel("saving", "Saving the report", name=place.name)
        where = place.parent.name or str(place.parent)
        result = None if results.saved_file is None else Path(results.saved_file)
        said = [results.title, results.text, results.loudest]
        said += [f"{m.fact} {m.text}".strip() for m in results.messages]

        def saved(_: None) -> None:
            if self._place is place:
                self.panel = ReportPanel(
                    "saved",
                    f"Saved in {where}",
                    f"{place.name} is ready to send.",
                    name=place.name,
                    file=str(place),
                )

        def failed(why: str) -> None:
            _logger.warning("The report was not saved: %s", why)
            if self._place is place:
                self.panel = ReportPanel(
                    "failed",
                    "The report was not saved",
                    f"Could not write to {where}. Choose another folder.",
                    name=place.name,
                )

        self._worker.submit(
            lambda: self._services.save_report(place, result, said), saved, failed
        )
