"""Where assistants ask, on the window's own thread.

An assistant reads, and it places a request. Only a person at the window makes that
happen, and what then runs is what the window's own buttons run. So everything that the
app refuses to a person it refuses here, with the same words.

The pipe only calls answer(), arrived() and left(). Nothing that comes through it can
reach accept() and the other methods for people.
"""

import logging
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, override

from ..ui.pages import (
    AssistantRequest,
    Assistants,
    Fact,
    Message,
    Next,
)
from ..ui.state import isolated, listed
from . import live
from .folder import HOW_TO_ALLOW
from .protocol import (
    Ask,
    Call,
    CoolingRequest,
    ProtocolError,
    RefusedError,
    Request,
    SaveRequest,
    SoundRequest,
    SwitchRequest,
    plain,
    read_request,
    short_name,
)

if TYPE_CHECKING:
    from ..ui.session import Session

_LASTS_S = 600.0
_PAUSE_S = 10.0
"""After a request that nobody accepted. Otherwise an assistant could keep the line in
the window flickering."""
_OLD = "Nobody accepted it within 10 minutes."
_CHANGED = (
    "Something that it was based on has changed, such as the selected fans, the "
    "microphone, a limit, a result or the connection to FanControl."
)
_OFF = "The setting for AI assistants was turned off."
_CLOSING = "AcoustiCurve is being closed."
_PERSON = "Only the person at this PC can do that, in the window of AcoustiCurve."
_UNSAVED = Message(
    "problem",
    "",
    "Unsaved changes in FanControl are lost when it switches to another config.",
)
_SAVE_FIRST = Message(
    "problem",
    "Have you changed anything in FanControl?",
    "Save it in FanControl first. Unsaved changes are lost when the test starts.",
)
_OPTIONS = {"quietest": "Quietest", "balanced": "Balanced", "coolest": "Coolest"}

type _State = Literal["waiting", "accepted", "declined", "withdrawn", "ended"]

_logger = logging.getLogger(__name__)


class _Same:
    """Equal only to the very same object: a result is large, and arrays in it have no
    plain answer to whether they are equal."""

    def __init__(self, what: object) -> None:
        self._what = what

    @override
    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Same) and other._what is self._what

    @override
    def __hash__(self) -> int:
        return id(self._what)


@dataclass(frozen=True)
class _Placed:
    number: int
    wanted: Request
    client: str
    short: str
    """For the line in the window: "start a sound test"."""
    shown: AssistantRequest
    basis: object
    until: float
    state: _State = "waiting"
    why: str = ""


class Desk:
    def __init__(self, session: Session, clock: Callable[[], float]) -> None:
        self._session = session
        self._clock = clock
        self._last: _Placed | None = None
        """The open request, or what became of the latest one."""
        self._looked_at = False
        self._wait_until = 0.0
        self._news: Message | None = None
        self._here: dict[int, str] = {}

    # For the pipe

    def arrived(self, connection: int, client: str) -> None:
        self._here[connection] = short_name(client)

    def left(self, connection: int) -> None:
        self._here.pop(connection, None)

    def answer(self, call: Call) -> Mapping[str, object]:
        """Raises RefusedError."""
        if not self._session.assistants:
            raise RefusedError(HOW_TO_ALLOW)
        if self._session.closing:
            raise RefusedError(_CLOSING)
        self.look()
        found = plain(self._found(call))
        assert isinstance(found, dict)
        return {str(key): value for key, value in found.items()}

    def _found(self, call: Call) -> Mapping[str, object]:
        match call.ask:
            case "status":
                return {**live.status(self._session), "request": self._told()}
            case "fans":
                return live.fans(self._session)
            case "temperatures":
                return live.temperatures(self._session)
            case "curves":
                points = call.given.get("points") is True
                return live.curves(self._session, points=points)
            case "progress":
                return {**live.progress(self._session), "request": self._told()}
            case "withdraw-request":
                return self._withdraw()
            case "stop-test":
                return self._stop(call.client)
            case (
                "request-sound-test"
                | "request-cooling-test"
                | "request-save-curves"
                | "request-switch-config"
            ):
                return self._place(call.ask, call.given, call.client)

    def _stop(self, client: str) -> Mapping[str, object]:
        """Stopping is always safe, so nobody has to accept it."""
        if not self._session.testing:
            raise RefusedError("No test is running.")
        self._session.stop_test()
        _logger.info("An assistant stopped the test: %s", short_name(client))
        self._news = Message("unknown", "", f"{_who(client)} stopped the test.")
        return {
            "stopping": True,
            "text": "The load stops and the fan settings are restored. That can take "
            "a minute. Finished fans and steps are kept.",
        }

    # Requests

    @property
    def _open(self) -> _Placed | None:
        last = self._last
        return last if last is not None and last.state == "waiting" else None

    def _place(
        self, ask: Ask, given: Mapping[str, object], client: str
    ) -> Mapping[str, object]:
        if self._open is not None:
            raise RefusedError(
                f"Request {self._open.number} is still open. There can only be one. "
                "Wait for the person, or withdraw it first."
            )
        if self._clock() < self._wait_until:
            raise RefusedError(
                "The last request was not accepted. Wait 10 seconds before the next "
                "one, and ask the person first."
            )
        try:
            wanted = read_request(ask, given)
        except ProtocolError as error:
            raise RefusedError(str(error)) from error
        if self._session.testing:
            raise RefusedError("A test is running. Wait until it has ended.")
        self._session.calculate_curves()  # nobody may have opened their page yet
        self._check(wanted)
        if why := self._why_not_now(wanted):
            raise RefusedError(why)
        number = 1 if self._last is None else self._last.number + 1
        short, shown = self._describe(number, wanted)
        self._last = _Placed(
            number,
            wanted,
            client,
            short,
            shown,
            self._basis(wanted),
            self._clock() + _LASTS_S,
        )
        self._looked_at = False
        self._news = None
        _logger.info("Request %d of %s: %s", number, short_name(client), shown.title)
        return {
            "request": self._told(),
            "next": "Tell the person to press Show request at the top of the window of "
            "AcoustiCurve. A panel says all that would happen, and only its button "
            "accepts it. Then follow it with get_test_progress.",
        }

    def _withdraw(self) -> Mapping[str, object]:
        if self._open is None:
            raise RefusedError("There is no open request.")
        self._close("withdrawn", "")
        return {"request": self._told()}

    def look(self) -> None:
        """Whether the open request still counts. Called with every turn of the
        window's clock, and before anything is done with it."""
        request = self._open
        if request is None:
            return
        if not self._session.assistants:
            self._close("ended", _OFF)
        elif self._session.closing:
            self._close("ended", _CLOSING)
        elif self._clock() >= request.until:
            self._close("ended", _OLD)
        elif self._basis(request.wanted) != request.basis:
            self._close("ended", _CHANGED)

    def _close(self, state: _State, why: str) -> None:
        request = self._open
        assert request is not None
        self._last = replace(request, state=state, why=why)
        if state != "accepted":
            self._wait_until = self._clock() + _PAUSE_S
        if self._looked_at and state in ("ended", "withdrawn"):
            # It goes away before the eyes of somebody who reads it.
            text = why or f"{_who(request.client)} has withdrawn it."
            self._news = Message("unknown", "The request has ended.", text)
        self._looked_at = False
        _logger.info("Request %d: %s %s", request.number, state, why)

    def _told(self) -> Mapping[str, object] | None:
        last = self._last
        if last is None:
            return None
        left = max(0.0, last.until - self._clock()) if last.state == "waiting" else 0.0
        return {
            "number": last.number,
            "what": last.shown.title,
            "state": last.state,
            "why": last.why,
            "text": "It is waiting for the person at the PC."
            if last.state == "waiting"
            else "",
            "waits_for": self._why_not_now(last.wanted)
            if last.state == "waiting"
            else "",
            "ends_in_s": round(left),
        }

    # For people

    def shown(self) -> Assistants:
        connected = ""
        if self._session.assistants:
            clients = dict.fromkeys(self._here.values())
            connected = listed([_small(_who(client)) for client in clients])
        request = self._open
        if request is None:
            return Assistants(connected=connected, news=self._news)
        waits = self._why_not_now(request.wanted)
        accept = request.shown.accept
        if waits:
            accept = replace(accept, note=waits, enabled=False)
        return Assistants(
            connected,
            f"{_who(request.client)} asks to {request.short}.",
            replace(request.shown, accept=accept),
            self._looked_at,
            self._news,
        )

    def show_request(self) -> None:
        self._looked_at = self._open is not None

    def hide_request(self) -> None:
        self._looked_at = False

    def close_news(self) -> None:
        self._news = None

    def tell_no_connection(self, why: str) -> None:
        """The setting is on, but the pipe could not be opened."""
        self._news = Message("problem", "AI assistants cannot connect.", why)

    def decline(self, number: int) -> None:
        if self._open is not None and self._open.number == number:
            self._close("declined", "The person declined it.")

    def accept(self, number: int) -> None:
        self.look()
        request = self._open
        if request is None or request.number != number or not self._looked_at:
            return
        if self._why_not_now(request.wanted):
            return  # the panel says for what it waits
        self._close("accepted", "")
        session = self._session
        match request.wanted:
            case SoundRequest(fans):
                session.start_test_of(fans)
            case CoolingRequest(fans, full, limits_c):
                session.start_cooling_of(fans, limits_c, full=full)
            case SaveRequest(option):
                session.save_curves(option)
            case SwitchRequest("new"):
                session.use_new_curves()
            case SwitchRequest():
                own = session.own_config
                session.use_own_config(lambda why: self._went_back(own, why))
        is_test = isinstance(request.wanted, SoundRequest | CoolingRequest)
        if is_test and not session.testing:
            self._last = replace(request, state="ended", why="It could not start.")

    def _went_back(self, own: str, why: str) -> None:
        self._news = Message(
            "good",
            "",
            f"FanControl uses your own config again: {isolated(own)}.",
        )
        if why:
            fact = "FanControl did not switch to your own config."
            self._news = Message("problem", fact, why)

    # What can be asked for

    def _check(self, wanted: Request) -> None:
        """What no waiting changes."""
        if isinstance(wanted, SoundRequest | CoolingRequest):
            self._check_fans(wanted)
        if isinstance(wanted, CoolingRequest):
            self._check_limits(wanted.limits_c)

    def _check_fans(self, wanted: SoundRequest | CoolingRequest) -> None:
        session, found = self._session, self._session.found
        if found is None:
            raise RefusedError(session.fancontrol_waits_for())
        names = {fan.identifier: fan.name for fan in found.fans}
        if not wanted.fans:
            raise RefusedError("Name at least one fan. list_fans has the identifiers.")
        if unknown := [fan for fan in wanted.fans if fan not in names]:
            raise RefusedError(
                f"FanControl has no fan with the identifier {listed(unknown)}. "
                "list_fans has the identifiers."
            )
        if session.fans_page().water == "ask":
            raise RefusedError(f"{session.why_not_select()} {_PERSON}")
        if isinstance(wanted, SoundRequest):
            left = [names[f] for f in wanted.fans if not session.may_be_tested(f)]
            if left:
                raise RefusedError(
                    f"Not selected on the Fans page: {listed(left)}. This may be a "
                    f"pump, or a fan that the person has deselected. {_PERSON}"
                )
            self._check_unfinished(wanted.fans, names)
            return
        usable = session.cooling_fans()
        left = [names[f] for f in wanted.fans if f not in usable]
        # Without any, the reason is one for the whole test, and that comes next.
        if left and usable:
            raise RefusedError(
                f"Not possible in the cooling test: {listed(left)}. Only selected fans "
                "with a finished sound test can be in it."
            )

    def _check_unfinished(self, fans: Sequence[str], names: Mapping[str, str]) -> None:
        """A new test would leave the finished fans out of the result, and so out of
        new curves. That is no by-product to accept with a test of one fan."""
        session = self._session
        left = session.can_be_added()
        if left and session.continues(fans) is None:
            raise RefusedError(
                "The last sound test is not finished, and a request can only continue "
                "it. Ask for one or more of the fans that are left, and for no other: "
                f"{listed([f'{names[fan]} (id {fan})' for fan in left])}. Only the "
                "person can start again with all fans, in the window of AcoustiCurve."
            )

    def _check_limits(self, limits_c: Mapping[str, int]) -> None:
        rows = {row.part: row for row in self._session.limits}
        for part, wanted in limits_c.items():
            row = rows.get(part)
            if row is None:
                raise RefusedError(
                    f"There is no limit for {part}. There are limits for "
                    f"{listed(list(rows)) or 'no part'}."
                )
            if wanted > row.degrees:
                raise RefusedError(
                    f"The limit for {part} is {row.degrees} °C. A request can only "
                    "name a lower one. Only the person can raise it, on the Cooling "
                    "test page."
                )
            if wanted < row.lowest:
                raise RefusedError(f"The lowest limit for {part} is {row.lowest} °C.")

    def _why_not_now(self, wanted: Request) -> str:
        """What to do first, in the words of the window. Empty if nothing."""
        session = self._session
        match wanted:
            case SoundRequest(fans):
                following = session.sound_test_of(fans).next
                return "" if following.enabled else following.note
            case CoolingRequest(fans, full, limits_c):
                setup = session.cooling_test_of(fans, limits_c, full=full)
                return session.why_not_cool(setup)
            case SaveRequest(option):
                return session.why_not_save(option)
            case SwitchRequest("new"):
                return session.why_not_switch()
            case SwitchRequest():
                return session.why_not_go_back()

    def _basis(self, wanted: Request) -> object:
        """What may not change while the request is open. Without what changes by
        itself, such as a temperature: that only makes the button wait."""
        session = self._session
        fancontrol = (
            session.testing,
            _Same(session.found),
            session.fancontrol_waits_for(),
        )
        match wanted:
            case SoundRequest():
                fans, heard = session.fans_page(), session.microphone_page()
                rows = (*fans.fans, *fans.maybe_pumps)
                return (
                    *fancontrol,
                    fans.water,
                    tuple(row.identifier for row in rows if row.ticked),
                    tuple(r.label for r in (*heard.real, *heard.virtual) if r.chosen),
                    (heard.state, heard.kind),
                    (heard.calibration, heard.volume_confirmed),
                    _Same(session.sound),
                )
            case CoolingRequest(fans, full, limits_c):
                setup = session.cooling_test_of(fans, limits_c, full=full)
                return (
                    *fancontrol,
                    None if setup is None else (setup.plan, setup.has_gpu),
                    tuple((row.part, row.degrees) for row in session.limits),
                    _Same(session.sound),
                )
            case SaveRequest(option):
                chosen = [o.key for o in session.curves_page().options if o.chosen]
                return (
                    *fancontrol,
                    _Same(session.proposed_curves().get(option)),
                    chosen,
                )
            case SwitchRequest("new"):
                return *fancontrol, _Same(session.saved_curves())
            case SwitchRequest():
                return *fancontrol, session.own_config

    # What the window shows of it

    def _describe(self, number: int, wanted: Request) -> tuple[str, AssistantRequest]:
        session = self._session
        match wanted:
            case SoundRequest(fans):
                names = self._names(fans)
                page = session.sound_test_of(fans)
                chosen = session.microphone_page()
                microphone = [
                    r.label for r in (*chosen.real, *chosen.virtual) if r.chosen
                ]
                facts = [Fact("Fans", names), Fact("Microphone", listed(microphone))]
                title, text = f"Start a sound test of {names}", page.text
                messages = [_SAVE_FIRST]
                if page.warning is not None:
                    messages.insert(0, page.warning)
                finished = session.continues(fans)
                if finished is not None:
                    title = f"Continue the sound test with {names}"
                    text += " The results of the finished fans are kept."
                    facts.insert(1, Fact("Also stopped", self._names(finished)))
                elif session.left_to_test() and session.sound is not None:
                    tested = [isolated(fan.name) for fan in session.sound.fans]
                    messages.append(
                        Message(
                            "problem",
                            "The unfinished sound test is not continued.",
                            f"The new results replace those of {listed(tested)}.",
                        )
                    )
                return "start a sound test", AssistantRequest(
                    number,
                    title,
                    text,
                    Next("Start the sound test"),
                    tuple(messages),
                    tuple(facts),
                    page.steps,
                )
            case CoolingRequest(fans, full, limits_c):
                names = self._names(fans)
                setup = session.cooling_test_of(fans, limits_c, full=full)
                assert setup is not None  # else there was a reason against it
                page = session.before_cooling(setup, limits_c)
                rows = [f"{row.part} {row.text}" for row in page.limits]
                kind = "Full" if full else "Quick"
                return "start a cooling test", AssistantRequest(
                    number,
                    f"Start a cooling test of {names}",
                    page.text,
                    Next(page.next.label),  # its note is the time, which is below
                    page.messages,
                    (
                        Fact("Fans", names),
                        Fact("Test", f"{kind}, {_small(page.next.note)}"),
                        Fact("Temperature limits", ", ".join(rows)),
                    ),
                    page.steps,
                )
            case SaveRequest(option):
                return "save new curves", self._describe_curves(number, option)
            case SwitchRequest("new"):
                saved = session.saved_curves()
                name = "" if saved is None else saved.name
                page = session.curves_page()
                return "switch FanControl to the new curves", AssistantRequest(
                    number,
                    f"Switch FanControl to {isolated(name)}",
                    "Your fans then follow the new curves.",
                    Next("Switch to it now"),
                    tuple(m for m in page.messages if m.mark != "good"),
                )
            case SwitchRequest():
                own = isolated(session.own_config)
                return "switch FanControl back to your own config", AssistantRequest(
                    number,
                    f"Switch FanControl back to {own}",
                    "This is the config that you used before the new curves. Your fans "
                    "then follow your own curves again.",
                    Next("Switch back now"),
                    (_UNSAVED,),
                )

    def _describe_curves(
        self, number: int, option: Literal["quietest", "balanced", "coolest"]
    ) -> AssistantRequest:
        page = self._session.curves_page_for(option)
        about = next((o for o in page.options if o.key == option), None)
        facts = [Fact(fan.name, fan.text) for fan in page.fans]
        if about is not None:
            facts.insert(0, Fact(about.name, f"{about.text} {about.facts[0]}."))
        facts += [
            Fact(f"{row.name} under load", f"{row.reading}. {row.limit_text}.")
            for row in page.heat
        ]
        return AssistantRequest(
            number,
            f'Save the curves "{_OPTIONS[option]}" as a new config',
            f"{page.text} Your own config is not changed, and FanControl does not "
            "switch to the new one yet.",
            Next("Save as a new config"),
            page.messages,
            tuple(facts),
        )

    def _names(self, fans: Sequence[str]) -> str:
        found = self._session.found
        if found is None:
            return ""
        return listed([isolated(f.name) for f in found.fans if f.identifier in fans])


def _who(client: str) -> str:
    """Always with these words: a program could call itself AcoustiCurve."""
    name = _within_quotes(short_name(client))
    return f'The assistant "{isolated(name)}"' if name else "An AI assistant"


def _within_quotes(name: str) -> str:
    """Without what could pass for the closing quotation mark. There are dozens, so only
    ASCII and the letters and digits of all scripts stay."""
    kept = "".join(
        letter if _is_plain(letter) else " "
        for letter in unicodedata.normalize("NFC", name)
    )
    kept = kept.replace('"', "'").replace("`", "'")
    while "''" in kept:
        kept = kept.replace("''", "'")
    return " ".join(kept.split())


def _is_plain(letter: str) -> bool:
    if letter.isascii():
        return True
    # Accents that stand alone: two of them look like a quotation mark.
    accent = "\u02b0" <= letter <= "\u036f"
    return unicodedata.category(letter)[0] in "LMN" and not accent


def _small(text: str) -> str:
    return text[:1].lower() + text[1:]
