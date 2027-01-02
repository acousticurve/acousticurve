"""The new fan curves: what they do, and what became of them."""

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from itertools import pairwise
from typing import Literal

from ..curves.plan import CurveError, Point
from ..fancontrol.warmth import part_of
from ..limits import FITS_C
from ..measure.cooling_model import CoolingResult
from ..profile.store import Profile
from ..units import format_temperature
from .comparison import (
    fit_message,
    fit_notes,
    only_to_look,
    question,
    said_line,
    waits_for_fans,
)
from .cooling import Way
from .cooling_advice import unconfirmed_advice
from .cooling_results import (
    checked_message,
    few_cores_message,
    few_cores_notes,
    is_unconfirmed,
    is_whole,
    kept_cooler,
)
from .fans import Fans
from .fit import FanFit, Fit
from .gpu import Gpu
from .heat import along_bar
from .pages import CurveChart, CurvesPage, HeatRow, Message, Next, Points
from .services import (
    CoolingServices,
    ExpectedHeat,
    FanCurve,
    InUse,
    ProposedCurves,
    SavedCurves,
)
from .state import isolated, listed
from .worker import Worker, in_words

_LEAST_DB = 0.5
_ASK_EVERY_S = 5.0
_COLDEST_C = 20.0
_ABOVE_LIMIT_C = 5.0

_KEEP_GPU = Message(
    "unknown",
    "Keep the GPU source turned on in FanControl.",
    "Without it, your fans may not speed up when the GPU gets hot.",
)


def _keep_running(sensor: str) -> Message:
    return Message(
        "unknown",
        f"The new curves use {isolated(sensor)} as your GPU temperature.",
        "Keep the program that supplies it running. If it stops, FanControl can go on "
        "showing the last value, and your fans then do not speed up when the GPU gets "
        "hot.",
    )


_OTHERS = {"the RAM": {"RAM"}, "the drives": {"SSD", "Drive"}}
"""Parts that a test can do without."""

_logger = logging.getLogger(__name__)

type _State = Literal["", "saving", "saved", "switching", "in-use"]


class Curves:
    """Belongs to the window's thread, like the session."""

    def __init__(
        self,
        services: CoolingServices,
        fans: Fans,
        worker: Worker,
        sound: Callable[[], Profile | None],
        cooling: Callable[[], CoolingResult | None],
        way_to_check: Callable[[CoolingResult], Way],
        gpu: Gpu,
        too_high: Callable[[CoolingResult], Sequence[Message]],
        own_limits: Callable[[CoolingResult], Sequence[Message]],
        can_change_limits: Callable[[CoolingResult], bool],
        files: Callable[[], tuple[str, str]],
        fit: Callable[[], Fit | None],
        asked: Callable[[], Sequence[FanFit]],
        today: Callable[[], date],
    ) -> None:
        """worker: the thread that FanControl has. sound, cooling: the latest tests.
        way_to_check: what the cooling page offers for trying the speeds together.
        too_high: why a limit of the test gives no curves, if one is too high.
        own_limits: with which it would go on, if they are not those of the page.
        can_change_limits: whether the cooling page offers that for this test.
        files: the names of the files that sound and cooling are in.
        fit: whether the fans of now are those of the cooling test. None while that is
        not known. asked: those of which only people can say so."""
        self._fit = fit
        self._asked = asked
        self._today = today
        self._files = files
        self._can_change_limits = can_change_limits
        self._too_high = too_high
        self._own_limits = own_limits
        self._way_to_check = way_to_check
        self._gpu = gpu
        self._services = services
        self._fans = fans
        self._worker = worker
        self._sound = sound
        self._cooling = cooling
        self._made_from: tuple[Profile, CoolingResult] | None = None
        self._proposed: ProposedCurves | str | None = None
        """Or why there are none. None before they were calculated."""
        self._broken = ""
        """Why nothing could be calculated, such as a lost FanControl."""
        self._making = False
        self._state: _State = ""
        self._saved: SavedCurves | None = None
        self._failed = ""
        """Why the last thing that people asked for did not work."""
        self._went_back = False
        """FanControl has the user's own config again, by a request from here."""
        self.in_use: InUse | None = None
        """What FanControl has now. None while nobody has asked, or if it did not
        say."""
        self._asked_of: object = None
        self._ask_next = 0.0

    def look(self) -> None:
        """While the page is open: calculate what is missing. If a limit was too high,
        only to learn from it which config FanControl uses."""
        sound, cooling = self._sound(), self._measured()
        if sound is None or cooling is None or self._pumps(cooling):
            return
        self._gpu.look_once()
        found = self._fans.found
        made_from = self._made_from
        same = made_from is not None and (
            made_from[0] is sound and made_from[1] is cooling
        )
        if self._making or found is None or same:
            return
        self._making, self._made_from = True, (sound, cooling)
        self._proposed, self._broken = None, ""
        self._state, self._saved = "", None

        def make() -> ProposedCurves | str:
            try:
                return self._services.propose_curves(found.link, sound, cooling)
            except CurveError as error:
                return str(error)

        for_these = self._made_from

        def made(proposed: ProposedCurves | str) -> None:
            self._making = False
            if self._made_from is for_these:  # else people have opened others
                self._proposed = proposed

        def failed(text: str) -> None:
            self._making = False
            if self._made_from is for_these:
                self._broken = text

        self._worker.submit(make, made, failed)

    def again(self) -> None:
        """Forget what did not work, such as when the page is opened anew."""
        if self.is_busy:
            return
        if self._broken or isinstance(self._proposed, str):
            self._made_from, self._broken = None, ""
        if self._saved is None:
            self._failed = ""
            if isinstance(self._proposed, ProposedCurves) and self._proposed.ours:
                # People may have gone back to their own config by now.
                self._made_from = None

    @property
    def is_done(self) -> bool:
        return self._saved is not None

    @property
    def is_busy(self) -> bool:
        """FanControl is being asked for something that people wait for."""
        return self._state in ("saving", "switching")

    def _measured(self) -> CoolingResult | None:
        cooling = self._cooling()
        if cooling is None or self._sound() is None or not is_whole(cooling):
            return None
        return cooling if self._gpu.gives_curves(cooling) else None

    def _whole(self) -> CoolingResult | None:
        """One that gives curves."""
        cooling = self._measured()
        if cooling is None or self._too_high(cooling) or self._pumps(cooling):
            return None
        return cooling

    def _pumps(self, cooling: CoolingResult) -> str:
        """Why it gives no curves, as one of its fans could be a pump."""
        return self._fans.why_no_curves(cooling.plan.fans)

    def pump_in_use(self) -> Message | None:
        """That FanControl slows down what could be a pump, with curves from here."""
        used = self.in_use
        if used is None or not used.ours:
            return None
        pumps = self._fans.possible_pumps(used.fans)
        if not pumps:
            return None
        which = listed([fan.name for fan in pumps])
        name = used.path.stem
        return Message(
            "problem",
            f'FanControl is using "{name}", which has a new curve for {which}.',
            f"It could be a pump, and the curve can slow it down. "
            f"{to_go_back(used.own)} {self._fans.if_no_pump()}",
        )

    def look_for_pumps(self, now: float) -> None:
        """Whether FanControl uses such curves. Only asked where there can be any."""
        found = self._fans.found
        if found is None or self.is_busy or now < self._ask_next:
            return
        if not self._fans.possible_pumps():
            return
        is_known = self.in_use is not None and self._asked_of is found
        if is_known and self.pump_in_use() is None:
            return
        self._asked_of, self._ask_next = found, now + _ASK_EVERY_S
        self.look_in_use()

    def press(self) -> Literal["cooling", "check", "fans", "limits", "start", ""]:
        """The main button. Returns what else has to follow."""
        page = self.page()
        if page.next is None or not page.next.enabled:
            return ""
        if page.state == "none":
            if (cooling := self._measured()) is not None and self._pumps(cooling):
                return "fans"
            if self._whole() is None:
                return "cooling"
            if self._broken:
                self.again()
                return ""
            return "start" if self._made_from is None else "cooling"
        if only_to_look(self._fit()):
            return self._leads_on()
        if page.state == "ready":
            cooling = self._cooling()
            if cooling is not None and not self._is_checked(cooling):
                if is_unconfirmed(cooling):
                    return "cooling"
                leads_to = self._way_to_check(cooling).leads_to
                return leads_to if leads_to in ("fans", "limits") else "check"
            self._save()
        elif page.state == "saved":
            self._switch()
        return ""

    def _leads_on(self) -> Literal["cooling", "check", "fans", "limits"]:
        """From curves of other fans."""
        cooling, fit = self._cooling(), self._fit()
        if cooling is None or fit is None or fit.answer == "test":
            return "cooling"
        leads_to = self._way_to_check(cooling).leads_to
        return leads_to if leads_to in ("fans", "limits") else "check"

    def _only_to_look(self) -> str:
        """Why nobody may save or use these curves now. Empty if they may."""
        fit = self._fit()
        message = fit_message(fit)
        if message is None or not only_to_look(fit):
            return ""
        return f"{message.fact} {message.text}"

    def _not_compared(self) -> str:
        """Why an assistant has to wait for an answer about the fans."""
        asked = self._asked()
        if not waits_for_fans(self._fit(), asked):
            return ""
        if not asked:
            return (
                "AcoustiCurve is still comparing the fans with this test. Try again in "
                "a minute."
            )
        return (
            "First a person has to answer in AcoustiCurve whether these are still the "
            f"same fans. {' '.join(fan.why for fan in asked)}"
        )

    # For an assistant's request, which a person has to accept

    def proposed(self) -> ProposedCurves | str | None:
        """Or why there are none. None before look()."""
        known = self._gpu.is_known and self._whole() is not None
        return self._proposed if known else None

    def saved(self) -> SavedCurves | None:
        return self._saved

    def why_not_save(self) -> str:
        """Empty if the page offers to save the curves."""
        page = self.page()
        if why := self._only_to_look():
            return why
        if page.state == "making":
            return "The curves are still being calculated. Try again in a few seconds."
        if page.state == "ready" and (why := self._not_compared()):
            return why
        if page.state == "ready" and page.next is not None:
            if not page.next.enabled:
                why = [m.text for m in page.messages if m.mark == "problem"]
                return " ".join([*why, page.next.note]).strip() or page.title
            if self._is_checked(self._cooling()):
                return ""
        if page.state in ("saved", "in-use") and self._saved is not None:
            return f'These curves are already saved as "{self._saved.name}".'
        facts = [f"{m.fact} {m.text}".strip() for m in page.messages]
        return " ".join([page.title.rstrip(".") + ".", page.text, *facts]).strip()

    def save(self) -> None:
        if not self.why_not_save():
            self.press()

    def why_not_switch(self) -> str:
        """Empty if the page offers to switch to the new config."""
        page = self.page()
        if self._saved is None:
            return "No new curves have been saved since AcoustiCurve was opened."
        cooling = self._measured()
        if why := self._only_to_look() or (cooling and self._pumps(cooling)):
            return why
        if page.state == "saved" and (why := self._not_compared()):
            return why
        if page.state == "saved" and page.next is not None:
            return "" if page.next.enabled else page.next.note
        return f"{page.title}."

    @property
    def own_config(self) -> str:
        """The name of the user's own, while FanControl uses one that was saved here.
        Empty if it does not, or if nobody knows the name."""
        if self._state == "in-use" and self._saved is not None:
            return self._saved.before
        if self.in_use is not None:
            return self.in_use.own if self.in_use.ours else ""
        made = self._proposed
        return made.own if isinstance(made, ProposedCurves) and made.ours else ""

    @property
    def own_before(self) -> str:
        """The user's own config, to go back to after the next switch."""
        return "" if self.in_use is None else self.in_use.own

    def look_in_use(self) -> None:
        found = self._fans.found
        if found is None:
            return

        def done(used: InUse) -> None:
            self.in_use = used

        def failed(why: str) -> None:
            _logger.warning("the config in use is not known: %s", why)
            self.in_use = None

        self._worker.submit(lambda: self._services.in_use(found.link), done, failed)

    def forget(self) -> None:
        """The window works with other tests now. What FanControl uses stays."""
        self._made_from = self._proposed = None
        self._broken = self._failed = ""
        self._state, self._saved = "", None

    def why_not_use(self, cooling: CoolingResult) -> str:
        """Why FanControl may not switch to earlier curves from this test now, besides
        its fans. Empty if it may."""
        if why := self._pumps(cooling):
            return why
        if not self._gpu.is_known:
            return "Looking for your GPU..."
        if not self._gpu.gives_curves(cooling):
            return _unseen_text(cooling)
        if why_not := self._too_high(cooling):
            return " ".join(f"{m.fact} {m.text}" for m in why_not)
        return self._gpu.not_shown()

    def use(self, saved: SavedCurves, done: Callable[[str], None]) -> None:
        """Curves from earlier on. done: gets what went wrong, or nothing."""
        found = self._fans.found
        if found is None or self.is_busy:
            return
        before, self._state = self._state, "switching"

        def used(_: None) -> None:
            self.forget()
            self._went_back = False
            self.look_in_use()
            self._fans.connect(quietly=True)  # its fans have other curves now
            done("")

        def failed(text: str) -> None:
            self._state = before
            done(text)

        def work() -> None:
            with in_words():
                self._services.use_curves(found.link, saved)

        self._worker.submit(work, used, failed)

    def why_not_go_back(self) -> str:
        if self.is_busy:
            return "FanControl is busy with another config. Try again in a few seconds."
        if (waits := self._fans.why_not_ready()) is not None:
            return waits
        if self.own_config:
            return ""
        if self._went_back:
            return "FanControl already uses the person's own config again."
        if self._making:
            return "AcoustiCurve is still looking. Try again in a few seconds."
        return (
            "As far as AcoustiCurve knows, FanControl uses no config that AcoustiCurve "
            "has saved, or nobody knows which one was used before it."
        )

    def go_back(self, done: Callable[[str], None]) -> None:
        """done: gets what went wrong, or nothing."""
        found, own = self._fans.found, self.own_config
        if found is None or self.why_not_go_back():
            return
        before, self._state = self._state, "switching"

        def went_back(_: None) -> None:
            self._state, self._saved, self._failed = "", None, ""
            self._made_from, self._went_back = None, True
            self._proposed = self.in_use = None  # not the one from before
            self.look_in_use()
            self._fans.connect(quietly=True)  # its fans have other curves now
            done("")

        def failed(text: str) -> None:
            self._state = before
            done(text)

        def work() -> None:
            with in_words():
                self._services.use_own_config(found.link, own)

        self._worker.submit(work, went_back, failed)

    # What the button does

    def _is_checked(self, cooling: CoolingResult | None) -> bool:
        """Both have to say so: nothing is saved that was not tried."""
        proposed = self._proposed
        return (
            cooling is not None
            and bool(cooling.checked)
            and isinstance(proposed, ProposedCurves)
            and proposed.checked
        )

    def _save(self) -> None:
        found, proposed = self._fans.found, self._proposed
        if found is None or proposed is None or isinstance(proposed, str):
            return
        self._state, self._failed = "saving", ""
        files = self._files()

        def saved(curves: SavedCurves) -> None:
            self._state, self._saved = "saved", curves

        def failed(text: str) -> None:
            self._state, self._failed = "", text
            self._made_from = None  # whatever has changed, they fit again

        self._worker.submit(
            lambda: self._services.save_curves(found.link, proposed, *files),
            saved,
            failed,
        )

    def _switch(self) -> None:
        found, saved = self._fans.found, self._saved
        if found is None or saved is None:
            return
        self._state, self._failed = "switching", ""

        def switched(_: None) -> None:
            self._state = "in-use"
            self._went_back = False
            self.look_in_use()
            self._fans.connect(quietly=True)  # its fans have other curves now

        def failed(text: str) -> None:
            self._state, self._failed = "saved", text

        def work() -> None:
            with in_words():
                self._services.use_curves(found.link, saved)

        self._worker.submit(work, switched, failed)

    # The page

    def page(self) -> CurvesPage:
        cooling = self._cooling()
        if self._sound() is None and cooling is not None:
            return CurvesPage(
                "none",
                "No curves from this test",
                "The sound test of this cooling test is not known, so AcoustiCurve "
                "cannot tell which speeds hum.",
                Next("Go to the cooling test"),
            )
        if cooling is None:
            return CurvesPage(
                "none",
                "No curves yet",
                "Run the cooling test first. It measures how slowly each fan can run.",
                Next("Go to the cooling test"),
            )
        if not self._gpu.is_known and is_whole(cooling):
            # A GPU may have been added since the test.
            return _making_page()
        if not self._gpu.gives_curves(cooling):
            return CurvesPage(
                "none",
                "No curves from this test",
                "",
                Next("Go to the cooling test"),
                (Message("problem", "", _unseen_text(cooling)),),
            )
        if not is_whole(cooling):
            return CurvesPage(
                "none",
                "No curves yet",
                "The cooling test is not finished.",
                Next("Go to the cooling test"),
            )
        if why := self._pumps(cooling):
            used = self.pump_in_use()
            return CurvesPage(
                "none",
                "No new curve for a possible pump",
                "",
                Next("Go to the Fans page"),
                (Message("problem", "", why), *([used] if used else ())),
            )
        if why_not := self._too_high(cooling):
            return CurvesPage(
                "none",
                "The new speeds have to be checked again",
                "",
                Next("Go to the cooling test"),
                (*why_not, *self._too_high_in_use()),
            )
        proposed = self._proposed  # kept if FanControl is lost meanwhile
        if self._broken:
            return CurvesPage(
                "none",
                "The curves could not be created",
                "",
                Next("Try again"),
                (Message("problem", "", self._broken),),
            )
        if proposed is None:
            if (why := self._fans.why_not_ready()) is not None and not self._making:
                return CurvesPage(
                    "none",
                    "No curves yet",
                    "The new curves are made for your FanControl config.",
                    Next("Go to the Start page", why),
                )
            return _making_page()
        if isinstance(proposed, str):
            return CurvesPage(
                "none",
                "The curves could not be created",
                "",
                Next("Go to the cooling test"),
                (Message("problem", "", proposed),),
                can_change_limits=self._can_change_limits(cooling),
            )
        return self._ready(cooling, proposed)

    def _too_high_in_use(self) -> Sequence[Message]:
        """Curves with such a limit do not go away by themselves."""
        if self._state == "in-use" and self._saved is not None:
            fact = (
                f'FanControl is using "{self._saved.name}", which was made with this '
                "limit."
            )
            return (Message("problem", fact, to_go_back(self._saved.before)),)
        made = self._proposed
        ours = made.ours if isinstance(made, ProposedCurves) else ""
        if not ours:
            return ()
        return (
            Message(
                "problem",
                f'FanControl is using "{ours}" from AcoustiCurve.',
                "If it was made from this test, its limit is too high. "
                f"{to_go_back(self.own_config)}",
            ),
        )

    def _ready(self, cooling: CoolingResult, proposed: ProposedCurves) -> CurvesPage:
        fahrenheit = self._fans.fahrenheit
        title = "Your new curves"
        text = (
            "They are calculated so that no part gets warmer than its limit, and they "
            "skip the speeds that hum."
        )
        if self._is_checked(cooling):
            text = (
                "These speeds, or slower ones, were tried together under load, and "
                "no part got warmer than its limit. The curves skip the speeds that "
                "hum."
            )
        charts = tuple(_chart(fan, fahrenheit=fahrenheit) for fan in proposed.fans)
        messages: list[Message] = []
        few = few_cores_notes(cooling, fahrenheit=fahrenheit)
        notes = (*_not_known(cooling), *few, *proposed.notes)
        fit = self._fit()
        asked = self._asked()
        waits = self._fans.why_not_ready() or waits_for_fans(fit, asked) or None
        state: Literal["ready", "saving", "saved", "switching", "in-use"] = (
            self._state or "ready"
        )
        following: Next | None = Next(
            "Save as a new config", waits or "", enabled=waits is None
        )
        if not self._is_checked(cooling):
            if cooling.checked:
                # The plan needs slower speeds than those that were tried.
                cooling = replace(cooling, checked={}, checks=())
            advice = unconfirmed_advice(
                cooling,
                () if self._fans.found is None else self._fans.found.with_board,
                fahrenheit=fahrenheit,
            )
            messages.append(
                checked_message(cooling, fahrenheit=fahrenheit, advice=advice)
            )
            if is_unconfirmed(cooling):
                following = Next("Go to the cooling test")
            else:
                way = self._way_to_check(cooling)
                following = way.next
                if way.leads_to == "begin":
                    following = replace(following, label="Check them now")
                    messages += self._own_limits(cooling)
        elif state == "saving":
            following = Next("Save as a new config", "Saving...", enabled=False)
        elif state == "switching" and self._saved is None:  # back to the own config
            following = Next("Save as a new config", "Switching...", enabled=False)
        elif self._saved is not None:
            saved = self._saved
            notes = (*saved.notes, *notes)
            back = to_go_back(saved.before)
            if state == "in-use":
                title, text = "Your new curves are in use", ""
                messages.append(
                    Message("good", f'FanControl now uses "{saved.name}".', back)
                )
                following = None
            else:
                title, text = "Your new curves are saved", ""
                messages.append(
                    Message(
                        "good",
                        f'Saved as "{saved.name}".',
                        "Your own config has not changed.",
                    )
                )
                messages.append(
                    Message(
                        "unknown",
                        "",
                        "Unsaved changes in FanControl are lost when you switch. "
                        f"{back}",
                    )
                )
                switching = state == "switching"
                waits = waits or self._gpu.not_shown() or None
                following = Next(
                    "Switch to it now",
                    "Switching..." if switching else waits or "",
                    enabled=not switching and waits is None,
                )
        if about_few := few_cores_message(cooling, fahrenheit=fahrenheit):
            messages.append(about_few)
        if state == "ready":
            messages += _about_configs(proposed)
            if self._is_checked(cooling) and (cooler := kept_cooler(cooling)):
                messages.append(cooler)
            why = self._gpu.not_shown()
            if why and following is not None and self._is_checked(cooling):
                following = replace(following, note=why, enabled=False)
        elif (
            state in ("saved", "in-use")
            and cooling.has_gpu is not False
            and not cooling.gpu_sensor
        ):
            messages.append(_KEEP_GPU)
        if cooling.gpu_sensor:
            messages.append(_keep_running(cooling.temperature(cooling.gpu_sensor).name))
        if self._failed:
            fact = (
                "FanControl did not switch to the new config."
                if self._saved is not None
                else "The new config could not be saved."
            )
            messages.insert(0, Message("problem", fact, self._failed))
        if only_to_look(fit) and not self.is_busy:
            following = Next("Go to the cooling test")
            if self._leads_on() != "cooling":
                following = self._way_to_check(cooling).next
            if state == "ready":
                title = "The curves of this test"
                text = "They are for the fans and temperatures that your PC had then."
        if about_fans := fit_message(fit):
            messages.insert(0, about_fans)
        messages += fit_notes(fit)
        heat = _expected(proposed.expected, fahrenheit=fahrenheit)
        return CurvesPage(
            state,
            title,
            text,
            following,
            tuple(messages),
            charts,
            heat,
            _loudness(proposed),
            notes,
            can_change_limits=not self.is_busy and self._can_change_limits(cooling),
            same_fans=question(asked, following),
            said_same="" if following is None else said_line(fit, self._today()),
        )


def _making_page() -> CurvesPage:
    return CurvesPage(
        "making",
        "Calculating your new curves",
        "",
        Next("Save as a new config", "", enabled=False),
    )


def _unseen_text(cooling: CoolingResult) -> str:
    """Why this test gives no curves."""
    why = (
        "It did not measure your separate GPU under load, so AcoustiCurve cannot tell "
        "which fans the GPU needs."
    )
    if cooling.has_gpu is None:
        why = (
            "It is from an earlier version of AcoustiCurve, and it heated no GPU. So "
            "nobody can tell whether your PC has a separate GPU, and which fans that "
            "would need."
        )
    elif not cooling.has_gpu:
        why = (
            "Your PC has a separate GPU now, but had none in this test. So "
            "AcoustiCurve cannot tell which fans the GPU needs."
        )
    return f"{why} Run a new cooling test."


def to_go_back(own: str) -> str:
    """own: the name of the user's own config, or empty."""
    if own:
        return f"To go back, load {isolated(own)} in FanControl."
    return (
        "AcoustiCurve does not know which config you used before its own. To go back, "
        "load that one in FanControl."
    )


def _about_configs(proposed: ProposedCurves) -> list[Message]:
    """If FanControl uses a config that was saved here."""
    if not proposed.ours:
        return []
    base = "The new curves are made for this one."
    if proposed.own:
        base = (
            f"The new curves are made for your own config, {isolated(proposed.own)}. "
            "Changes that you have made to the config in use are not in them."
        )
    fact = f'FanControl is using "{proposed.ours}" from AcoustiCurve.'
    return [Message("unknown", fact, f"{base} {to_go_back(proposed.own)}")]


def _parts_known(cooling: CoolingResult) -> set[str]:
    """Of those with a temperature in the test, such as "GPU"."""
    return {part_of(cooling.temperature(sensor)).name for sensor in cooling.limits}


def _not_known(cooling: CoolingResult) -> tuple[str, ...]:
    known = _parts_known(cooling)
    parts = [text for text, names in _OTHERS.items() if not names & known]
    if not parts:
        return ()
    them = "it" if parts == ["the RAM"] else "them"
    text = (
        f"The curves cannot take {listed(parts)} into account, because FanControl "
        f"showed no temperature for {them} in the test."
    )
    return (text,)


def _expected(
    parts: Sequence[ExpectedHeat], *, fahrenheit: bool
) -> tuple[HeatRow, ...]:
    """A part that the test tells nothing about says so."""
    rows: list[HeatRow] = []
    for one in parts:
        reading = "Not known"
        limit = f"Limit {format_temperature(one.limit_c, fahrenheit=fahrenheit)}"
        known_c = one.celsius if one.heated else None
        if known_c is not None:
            reading = f"About {format_temperature(known_c, fahrenheit=fahrenheit)}"
        elif one.celsius is None:
            limit = f"The test did not measure it. {limit}"
        else:
            limit = f"The test did not heat it. {limit}"
        rows.append(
            HeatRow(
                one.name,
                reading,
                along_bar(known_c or 0.0),
                along_bar(one.limit_c),
                limit,
                one.name,
                warm=known_c is not None and known_c > one.limit_c + FITS_C,
            )
        )
    return tuple(rows)


def _loudness(proposed: ProposedCurves) -> str:
    """Under the load of the test."""
    if proposed.change_db > -_LEAST_DB:
        return "Your fans are then about as loud as at full speed."
    quieter = f"{-proposed.change_db:.0f} dB quieter"
    return f"Your fans are then about {quieter} than at full speed."


def _chart(fan: FanCurve, *, fahrenheit: bool) -> CurveChart:
    low_c = _COLDEST_C
    high_c = math.ceil((fan.limit_c + _ABOVE_LIMIT_C) / 10) * 10.0
    step = 10
    low, high = low_c, high_c
    if fahrenheit:
        step = 20
        low = math.floor(_degrees(low_c, fahrenheit=True) / step) * float(step)
        high = math.ceil(_degrees(high_c, fahrenheit=True) / step) * float(step)
    text = fan.text
    if not fan.now:
        text += (
            " Your current curve is not shown, because it is of a kind that cannot be "
            "drawn here."
        )
    points = [(_degrees(c, fahrenheit=fahrenheit), percent) for c, percent in fan.new]
    now = [(_degrees(c, fahrenheit=fahrenheit), percent) for c, percent in fan.now]
    unit = "°F" if fahrenheit else "°C"
    corners = _corners(points)
    spoken = listed([f"{percent:.0f}% at {at:.0f} {unit}" for at, percent in corners])
    return CurveChart(
        fan.name,
        text,
        fan.part,
        _between(now, low, high),
        _between(points, low, high),
        fan.skips,
        _degrees(fan.limit_c, fahrenheit=fahrenheit),
        (low, high),
        tuple(float(m) for m in range(int(low), int(high) + 1, step)),
        unit,
        f"{isolated(fan.name)}. {text} New curve: {spoken}.",
    )


def _the(part: str) -> str:
    return f"the {part.lower() if part == 'Drive' else part}"


def _degrees(celsius: float, *, fahrenheit: bool) -> float:
    return round(celsius * 9 / 5 + 32, 2) if fahrenheit else celsius


def _between(points: Sequence[Point], low: float, high: float) -> Points:
    """The part of a curve that the chart shows, from one edge to the other. Beyond its
    ends FanControl keeps the speed of the last point."""
    if not points:
        return ()
    inside = [(at, percent) for at, percent in points if low < at < high]
    return ((low, _at(points, low)), *inside, (high, _at(points, high)))


def _at(points: Sequence[Point], degrees: float) -> float:
    if degrees <= points[0][0]:
        return points[0][1]
    for (x1, y1), (x2, y2) in pairwise(points):
        if x1 <= degrees <= x2:
            return y2 if x1 == x2 else y1 + (y2 - y1) * (degrees - x1) / (x2 - x1)
    return points[-1][1]


def _corners(points: Sequence[Point]) -> list[Point]:
    """Without those in the middle of a flat part, for reading aloud."""
    kept: list[Point] = []
    for i, (at, percent) in enumerate(points):
        beside = [points[j][1] for j in (i - 1, i + 1) if 0 <= j < len(points)]
        if any(other != percent for other in beside) or len(points) == 1:
            kept.append((at, percent))
    return kept or list(points[:1])
