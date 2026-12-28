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
_LOGS = (
    "The logs: versions, temperatures, what each test did, and the warnings you saw."
)
_NAMES = "The names of your fans, your microphone and your FanControl config."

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

    def open(self, results: ResultsPage, *, seen: bool, warmth: bool) -> None:
        """seen: the result is on the page behind the panel. warmth: it has the
        temperatures."""
        what = ["what was measured at each speed", "the average loudness at each pitch"]
        if warmth:
            what.append("the temperatures during the test")
        name = "The result you see here" if seen else "Your latest result"
        result = f"{name}: {', '.join(what[:-1])}, and {what[-1]}."
        self._place = None
        self.panel = ReportPanel(
            "open",
            "Save a report",
            "One zip file for whoever helps you. AcoustiCurve sends nothing by itself.",
            (*([] if results.saved_file is None else [result]), _LOGS, _NAMES),
            "There is no sound in it.",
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
                    f"It could not be written in {where}. Choose another folder.",
                    name=place.name,
                )

        self._worker.submit(
            lambda: self._services.save_report(place, result, said), saved, failed
        )
