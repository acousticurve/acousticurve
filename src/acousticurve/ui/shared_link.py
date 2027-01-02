"""The connection to FanControl while a test has it."""

import threading
from collections.abc import Callable, Mapping, Sequence

from ..fancontrol.model import (
    Fan,
    FanControlError,
    FansStandStillError,
    Finding,
    LongTestLink,
    PossiblePump,
    Readings,
    Temperature,
    UnusedHeader,
)


class SharedLink:
    """The test's connection. The window shows what the test reads, and learns from here
    what became of the fans, however the test tells of it."""

    def __init__(
        self,
        link: LongTestLink,
        show: Callable[[Readings], None],
        given_back: threading.Event,
        on_trouble: Callable[[], None] = lambda: None,
        *,
        tells_still: bool = False,
    ) -> None:
        """given_back: set while no fan is under the test's control.

        on_trouble: FanControl does not take the fans back at once.

        tells_still: the test wants to know itself that a fan does not turn, as it may
        have to end for that.
        """
        self._link = link
        self._show = show
        self._given_back = given_back
        self._on_trouble = on_trouble
        self._tells_still = tells_still
        self._taken = False
        self.still = ""
        """That a fan does not turn, although the user's settings are back."""
        self.lost = ""
        """Why the fans are not back, once nothing tries any more."""

    @property
    def restart_covered(self) -> bool:
        return self._link.restart_covered

    def fans(self) -> list[Fan]:
        return self._link.fans()

    def unused_headers(self) -> list[UnusedHeader]:
        return self._link.unused_headers()

    def possible_pumps(self) -> list[PossiblePump]:
        return self._link.possible_pumps()

    def temperatures(self) -> list[Temperature]:
        return self._link.temperatures()

    def findings(self) -> list[Finding]:
        return self._link.findings()

    def uses_fahrenheit(self) -> bool:
        return self._link.uses_fahrenheit()

    def read(self) -> Readings:
        readings = self._link.read()
        self._show(readings)
        return readings

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: threading.Event | None = None,
    ) -> None:
        self._taken = True  # before that is sure, as a fault can come at any moment
        self._given_back.clear()
        self.still = ""
        self._link.begin(
            fans,
            percent,
            limits,
            hold_others=hold_others,
            air_cooled=air_cooled,
            cancelled=cancelled,
        )

    def set_percent(self, fan: str, percent: float) -> None:
        self._link.set_percent(fan, percent)

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        def tell() -> None:
            self._on_trouble()
            if on_trouble is not None:
                on_trouble()

        standing: FansStandStillError | None = None
        try:
            self._link.end(tell)
        except FansStandStillError as error:
            standing = error
            self.still = str(error)
        except FanControlError as error:
            self.lost = str(error)
            raise
        self.lost = ""
        self._taken = False
        self._given_back.set()
        if standing is not None and self._tells_still:
            raise standing

    def make_sure(self) -> None:
        """After a test: that its fans were given back, or that lost says why not."""
        if self._taken and not self.lost:
            try:
                self.end()
            except FanControlError:
                pass  # lost has it
        self._given_back.set()
