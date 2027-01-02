"""The page with everything that is saved, and which of it is open."""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from ..fancontrol.warmth import part_of
from ..measure.cooling_model import CoolingResult
from ..units import format_temperature
from .comparison import (
    COMPARING,
    Comparison,
    fit_message,
    fit_notes,
    only_to_look,
    question,
    said_line,
    waits_for_fans,
)
from .curves import Curves, to_go_back
from .fans import Fans
from .fit import FanFit, FanKey, Fit, SameFan
from .library import Kind, Library, SavedEntry
from .pages import (
    Message,
    Next,
    OpenedLine,
    Page,
    SavedChoice,
    SavedPage,
    SavedRow,
)
from .services import SavedCooling, SavedCurves, SavedResult
from .state import day_name, day_text, isolated, listed
from .worker import Worker, in_words

_KINDS: Mapping[Kind, str] = {
    "sound": "Sound test",
    "cooling": "Cooling test",
    "curves": "Curves",
}
_PAGES: Mapping[Kind, Page] = {
    "sound": "results",
    "cooling": "cooling",
    "curves": "curves",
}
type _There = tuple[Sequence[SavedEntry], Sequence[Kind], Mapping[FanKey, SameFan]]
"""What is saved, what of it cannot be read, and the fans that are still the same."""
_COMPARED_AT_ONCE = 4
"""Results for each look, so that many of them never hold up the window."""
_USE = "Use these curves"
_EMPTY = (
    "Nothing is saved yet. Every sound test, cooling test and set of new curves "
    "appears here. Begin with the sound test."
)
_TEXT = (
    "Every test and all curves that you have saved stay here. Open one to see it on "
    "the other pages."
)
_NO_SOUND = Message(
    "unknown",
    "The sound test of this cooling test is not known.",
    "You can look at the result. For new curves, run both tests.",
)
_NO_TESTS = Message(
    "unknown",
    "The tests of these curves are not known.",
    "AcoustiCurve cannot compare your fans with them. You can still load this config "
    "in FanControl.",
)
_CHANGED = Message(
    "unknown",
    "This config was changed after AcoustiCurve saved it.",
    "Nobody has checked how warm your PC gets with it. The cooling test was made for "
    "the curves as they were.",
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Opened:
    """What a window works with from now on."""

    sound: SavedResult | None
    cooling: SavedCooling | None


@dataclass
class _Loaded:
    """What the rows need of a cooling test, while the page is open."""

    cooling: SavedCooling
    sound: SavedResult | None
    fit: Fit | None = None

    @property
    def result(self) -> CoolingResult:
        return self.cooling.result


@dataclass
class _Rows:
    """Each one as it was made last, and from what: they are asked for 30 times a
    second."""

    known: dict[str, tuple[object, SavedRow]] = field(default_factory=dict)


class Saved:
    """Belongs to the window's thread, like the session."""

    def __init__(
        self,
        library: Library,
        worker: Worker,
        fans: Fans,
        comparison: Comparison,
        curves: Curves,
        today: Callable[[], date],
        open_now: Callable[[], tuple[str, str]],
        fit_now: Callable[[], Fit | None],
        asked_now: Callable[[], Sequence[FanFit]],
        show: Callable[[Opened, Page | None], None],
        why_busy: Callable[[], str],
    ) -> None:
        """worker: the thread that has the files.
        open_now: the keys of the sound test and the cooling test that the window works
        with, fit_now: whether the fans still are those of the latter, and asked_now:
        the fans of which only people can say so.
        show: makes others the ones it works with, and goes to the page if there is one.
        why_busy: why nothing can be opened or used now, or nothing."""
        self._library = library
        self._worker = worker
        self._fans = fans
        self._comparison = comparison
        self._curves = curves
        self._today = today
        self._open_now = open_now
        self._fit_now = fit_now
        self._asked_now = asked_now
        self._show = show
        self._why_busy = why_busy

        self._entries: Sequence[SavedEntry] = ()
        self._left_out: Sequence[Kind] = ()
        """The kinds of those that cannot be read."""
        self._looked = False
        """Whether there was an answer, so that an empty list means something."""
        self._pair = ("", "")
        """What was open when the entries were asked for last."""
        self._remembered = ("", "")
        self._is_open = False
        self._chosen = ""
        self._asks: Literal["", "use", "back"] = ""
        self._news: Message | None = None
        self._loaded: dict[str, _Loaded] = {}
        """By the key of the cooling test."""
        self._unreadable: set[str] = set()
        self._loading = False
        self._turn = 0
        self._rows = _Rows()

    # When the app starts

    def open_last(self, otherwise: Callable[[], None]) -> None:
        """What was open last, or else what belongs to `otherwise`: the newest."""

        def work() -> tuple[tuple[str, str], Opened | None]:
            keys = self._library.opened()
            return keys, self._load(*keys) if any(keys) else None

        def done(found: tuple[tuple[str, str], Opened | None]) -> None:
            self._remembered, opened = found
            if opened is None:
                otherwise()
            elif not self._why_busy() and not any(self._open_now()):
                self._show(opened, None)

        def failed(why: str) -> None:
            _logger.warning("what was open last is not there: %s", why)
            self._remembered = ("?", "?")  # so that the newest is remembered
            otherwise()

        self._worker.submit(work, done, failed)

    # What is open

    def look(self) -> None:
        """Not during a test, whose thread has the files then."""
        pair = self._open_now()
        if pair != self._pair:
            self._pair = pair
            self.refresh()
        if self._is_open:
            self._compare_some()
        self._forget_wrong()

    def line(self, page: Page) -> OpenedLine | None:
        """For the pages that show a result: that it is not the newest one."""
        sound, cooling = self._pair
        shown = {
            "results": (sound,),
            "fan": (sound,),
            "cooling": (cooling, sound),
            "curves": (cooling, sound),
        }.get(page, ())
        newest = self._newest()
        for key in shown:
            entry = self._entry(key)
            if entry is None or key in newest:
                continue
            name = f'"{isolated(entry.name)}", ' if entry.name else ""
            day = day_text(entry.made.date(), self._today()).removeprefix("on ")
            what = _KINDS[entry.kind].lower()
            return OpenedLine(
                f"Earlier result: {name}{what} from {day}.",
                Next("Open the newest", why := self._why_busy(), not why),
            )
        return None

    def open_newest(self, page: Page) -> None:
        self._open(*self._newest(), page if page in _PAGES.values() else "results")

    def _newest(self) -> tuple[str, str]:
        found = {"sound": "", "cooling": ""}
        for entry in self._entries:
            if not found.get(entry.kind, "-"):
                found[entry.kind] = entry.key
        return found["sound"], found["cooling"]

    def _entry(self, key: str) -> SavedEntry | None:
        return next((one for one in self._entries if one.key == key), None)

    def refresh(self) -> None:
        """Look at the files again."""

        def work() -> _There:
            library = self._library
            return library.entries(), library.unreadable(), library.same_fans()

        def found(there: _There) -> None:
            entries, self._left_out, same = there
            self._comparison.remember(same)
            self._entries = sorted(entries, key=lambda one: one.made, reverse=True)
            self._looked = True
            self._rows.known = {
                key: row
                for key, row in self._rows.known.items()
                if self._entry(key) is not None
            }
            self._remember()
            self._load_next()

        def failed(why: str) -> None:
            self._looked = True
            self._comparison.remember({})
            self._news = Message("problem", "The list could not be read.", why)

        self._worker.submit(work, found, failed)

    def _remember(self) -> None:
        """For the next start. The newest ones are not remembered by name, as the next
        test makes others the newest."""
        sound, cooling = pair = self._pair
        known = all(self._entry(key) is not None for key in pair if key)
        if not (sound or cooling) or not known:
            return
        wanted = ("", "") if pair == self._newest() else pair
        if wanted == self._remembered:
            return
        self._remembered = wanted

        def failed(why: str) -> None:
            _logger.warning("what is open was not remembered: %s", why)

        self._worker.submit(
            lambda: self._library.remember_opened(*wanted), lambda _: None, failed
        )

    def _load(self, sound: str, cooling: str) -> Opened:
        """On the thread of the files."""
        with in_words():
            return Opened(
                self._library.open_sound(sound) if sound else None,
                self._library.open_cooling(cooling) if cooling else None,
            )

    def _open(self, sound: str, cooling: str, page: Page) -> None:
        if self._why_busy() or not (sound or cooling):
            return
        self._news = None

        def done(opened: Opened) -> None:
            # A test may have begun meanwhile, which has its own result.
            if not self._why_busy():
                self._show(opened, page)

        def failed(why: str) -> None:
            self._news = Message("problem", "This result could not be opened.", why)

        self._worker.submit(lambda: self._load(sound, cooling), done, failed)

    # What people do on the page

    def opened(self) -> None:
        """People came to the page."""
        self._is_open = True
        self._asks, self._news = "", None
        self.refresh()
        self._curves.look_in_use()

    def left(self) -> None:
        self._is_open = False
        self._asks = ""
        self._loaded.clear()
        self._unreadable.clear()

    def choose(self, key: str) -> None:
        """Empty for none."""
        if key != self._chosen:
            self._asks = ""
        self._chosen = key

    def open(self, key: str) -> None:
        entry = self._entry(key)
        if entry is None or not self._way_to_open(entry).enabled:
            return
        self._open(*self._tests_of(entry), _PAGES[entry.kind])

    def _tests_of(self, entry: SavedEntry) -> tuple[str, str]:
        if entry.kind == "curves":
            return entry.sound, entry.cooling
        if entry.kind == "cooling":
            return entry.sound, entry.key
        newest = self._newest()
        if entry.key == newest[0]:
            return newest
        its = (e for e in self._entries if e.kind == "cooling" and e.sound == entry.key)
        cooling = next(its, None)
        return entry.key, "" if cooling is None else cooling.key

    def rename(self, key: str, name: str) -> None:
        entry = self._entry(key)
        if entry is not None and entry.name == " ".join(name.split()):
            return
        self._news = None

        def failed(why: str) -> None:
            self._news = Message("problem", "The name was not saved.", why)

        def work() -> None:
            with in_words():
                self._library.rename(key, name)

        self._worker.submit(work, lambda _: self.refresh(), failed)

    def ask_to_use(self, asks: bool) -> None:
        self._asks = "use" if asks else ""

    def ask_to_go_back(self, asks: bool) -> None:
        self._asks = "back" if asks else ""

    def use(self, key: str) -> None:
        """Only after ask_to_use."""
        entry = self._entry(key)
        if self._asks != "use" or entry is None or key != self._chosen:
            return
        if not self._way_to_use(entry).enabled:
            return
        self._asks, self._news = "", None
        path, before = Path(entry.key), self._curves.own_before
        saved = SavedCurves(path.stem, path, before, ())

        def done(why: str) -> None:
            self._news = Message(
                "good", f'FanControl now uses "{path.stem}".', to_go_back(before)
            )
            if why:
                fact = "FanControl did not switch to these curves."
                self._news = Message("problem", fact, why)
                self.refresh()  # its file may be gone

        self._curves.use(saved, done)

    def answer_same_fans(self, same: bool) -> None:
        """Of the row that people selected, unless the window works with it."""
        entry = self._entry(self._chosen)
        loaded = None if entry is None else self._loaded.get(_cooling_of(entry))
        if loaded is not None:
            self.say_of_fans(loaded.cooling, same)

    def say_of_fans(self, cooling: SavedCooling, same: bool) -> None:
        fans, made = self._comparison.answer(cooling, same=same), cooling.saved
        self._forget_wrong()
        if not same or not fans or made is None:
            return

        def failed(why: str) -> None:
            _logger.warning("the answer about the fans was not remembered: %s", why)

        self._worker.submit(
            lambda: self._library.remember_same_fans(fans, made),
            lambda _: None,
            failed,
        )

    def _forget_wrong(self) -> None:
        if not (fans := self._comparison.to_forget()):
            return

        def failed(why: str) -> None:
            _logger.warning("an answer about the fans was not forgotten: %s", why)

        self._worker.submit(
            lambda: self._library.forget_same_fans(fans), lambda _: None, failed
        )

    @property
    def chose_the_open_one(self) -> bool:
        """The selected row belongs to the cooling test that the window works with."""
        entry = self._entry(self._chosen)
        return entry is not None and _cooling_of(entry) == self._pair[1] != ""

    def go_back(self) -> None:
        """Only after ask_to_go_back."""
        own = self._curves.own_config
        if self._asks != "back" or self._why_busy() or self._curves.why_not_go_back():
            return
        self._asks, self._news = "", None

        def done(why: str) -> None:
            self._news = Message("good", f"FanControl uses {isolated(own)} again.")
            if why:
                fact = "FanControl did not switch to your own config."
                self._news = Message("problem", fact, why)

        self._curves.go_back(done)

    # The fans of every row

    def _load_next(self) -> None:
        """One after the other, so that people can open one in between."""
        if not self._is_open or self._loading:
            return
        wanted = (_cooling_of(entry) for entry in self._entries)
        known = self._loaded.keys() | self._unreadable
        key = next((k for k in wanted if k and k not in known), "")
        entry = self._entry(key)
        if entry is None:
            return
        self._loading = True

        def load() -> _Loaded:
            sound: SavedResult | None = None
            if entry.sound:
                try:
                    whole = self._library.open_sound(entry.sound)
                    # Only to compare the fans, and the spectra have about 20 MB.
                    sound = replace(whole, result=replace(whole.result, spectra={}))
                except (OSError, ValueError) as error:
                    _logger.warning("a sound test is missing: %s", error)
            with in_words():
                return _Loaded(self._library.open_cooling(key), sound)

        def done(loaded: _Loaded) -> None:
            self._loading = False
            if self._is_open:
                self._loaded[key] = loaded
                self._load_next()

        def failed(why: str) -> None:
            _logger.warning("a cooling test cannot be read: %s", why)
            self._loading = False
            self._unreadable.add(key)
            self._load_next()

        self._worker.submit(load, done, failed)

    def _compare_some(self) -> None:
        those = [*self._loaded.values()]
        for _ in range(min(_COMPARED_AT_ONCE, len(those))):
            self._turn = (self._turn + 1) % len(those)
            one = those[self._turn]
            one.fit = self._comparison.of(one.cooling, one.sound)

    def _fit(self, entry: SavedEntry) -> Fit | None:
        """None for a sound test, and as long as nobody knows."""
        cooling = _cooling_of(entry)
        if not cooling:
            return None
        if cooling == self._pair[1]:
            return self._fit_now()
        loaded = self._loaded.get(cooling)
        return None if loaded is None else loaded.fit

    def _asked(self, entry: SavedEntry) -> Sequence[FanFit]:
        cooling = _cooling_of(entry)
        if cooling and cooling == self._pair[1]:
            return self._asked_now()
        loaded = self._loaded.get(cooling)
        return () if loaded is None else self._comparison.asked(loaded.cooling)

    def _gone(self, entry: SavedEntry) -> list[str]:
        """Of a sound test: the fans that FanControl does not have any more."""
        found = self._fans.found
        if found is None or entry.kind != "sound":
            return []
        now = {(fan.identifier, fan.name) for fan in found.fans}
        return [isolated(fan[1]) for fan in entry.fans if fan not in now]

    # The page

    def about_unreadable(self, *kinds: Kind) -> str:
        """Empty if every result of these kinds can be read."""
        count = sum(kind in kinds for kind in self._left_out)
        if not count:
            return ""
        if count == 1:
            return (
                "1 saved result cannot be read. It may be damaged or from another "
                "version of AcoustiCurve. You can run the test again."
            )
        return (
            f"{count} saved results cannot be read. They may be damaged or from "
            "another version of AcoustiCurve. You can run the tests again."
        )

    def page(self) -> SavedPage:
        own = self._curves.own_config
        used = self._curves.in_use
        config, back = "", Next("", enabled=False)
        if used is not None and not used.ours:
            config = f"FanControl is using {isolated(used.own)}."
        elif used is not None:
            config = f'FanControl is using "{used.path.stem}" from AcoustiCurve.'
            if own:
                config += f" Your own config is {isolated(own)}."
                why = self._why_busy() or self._curves.why_not_go_back()
                back = Next("Go back to your own config", why, not why)
            else:
                config += f" {to_go_back('')}"
        chosen, today = self._entry(self._chosen), self._today()
        unread = self.about_unreadable("sound", "cooling")
        text = f"{_TEXT} {unread}".strip()
        if self._looked and not self._entries:
            text = unread or _EMPTY
        return SavedPage(
            text=text,
            looking=not self._looked,
            rows=tuple(self._row(entry, today) for entry in self._entries),
            chosen=self._chosen if chosen is not None else "",
            choice=None if chosen is None else self._choice(chosen),
            news=self._news,
            config=config,
            go_back=back,
            asks_to_go_back=self._asks == "back" and back.enabled,
        )

    def _row(self, entry: SavedEntry, today: date) -> SavedRow:
        marks = self._marks(entry)
        loaded = self._loaded.get(_cooling_of(entry))
        before = self._rows.known.get(entry.key)
        limits = "" if before is None else before[1].limits
        fahrenheit = self._fans.fahrenheit
        made_from = (entry, marks, loaded is None, fahrenheit, today)
        if before is not None and before[0] == made_from:
            return before[1]
        if loaded is not None:
            limits = _limits(entry, loaded.result, fahrenheit=fahrenheit)
        row = _row(entry, marks, limits, today)
        self._rows.known[entry.key] = made_from, row
        return row

    def _marks(self, entry: SavedEntry) -> tuple[str, ...]:
        marks: list[str] = []
        if entry.key in self._pair:
            marks.append("Open now")
        used = self._curves.in_use
        if used is not None and entry.kind == "curves" and _same(used.path, entry.key):
            marks.append("In use")
        fit = self._fit(entry)
        if only_to_look(fit) or self._gone(entry):
            marks.append("Other fans")
        elif fit is not None and fit.answer == "fits":
            marks.append("Matches your fans")
        return tuple(marks)

    def _choice(self, entry: SavedEntry) -> SavedChoice:
        messages: list[Message] = []
        fit = self._fit(entry)
        finished = entry.kind == "curves" or entry.finished
        if about_fans := fit_message(fit, finished=finished):
            messages.append(about_fans)
        if entry.changed:
            messages.append(_CHANGED)
        if gone := self._gone(entry):
            messages.append(
                Message(
                    "unknown",
                    "Your fans have changed since this test.",
                    f"FanControl no longer shows {listed(gone)}. You can look at the "
                    "result.",
                )
            )
        if entry.kind == "curves" and not entry.cooling:
            messages.append(_NO_TESTS)
        elif entry.kind != "sound" and not entry.sound:
            messages.append(_NO_SOUND)
        messages += fit_notes(fit)
        use = self._way_to_use(entry)
        return SavedChoice(
            key=entry.key,
            name=entry.name,
            open=self._way_to_open(entry),
            use=use,
            asks=self._asks == "use" and use.enabled,
            messages=tuple(messages),
            same_fans=question(self._asked(entry), use),
            said_same=said_line(fit, self._today()) if use.label else "",
        )

    def _way_to_open(self, entry: SavedEntry) -> Next:
        is_open = self._tests_of(entry) == self._pair
        label = "Show it" if is_open else "Open"
        if entry.kind == "curves" and not entry.cooling:
            return Next(label, "", enabled=False)
        why = self._why_busy()
        return Next(label, why, not why)

    def _way_to_use(self, entry: SavedEntry) -> Next:
        if entry.kind != "curves":
            return Next("", enabled=False)
        used = self._curves.in_use
        if used is not None and _same(used.path, entry.key):
            return Next("", enabled=False)
        if not entry.sound or not entry.cooling:
            return Next(_USE, "", enabled=False)
        fit, loaded = self._fit(entry), self._loaded.get(entry.cooling)
        if only_to_look(fit):
            return Next(_USE, "", enabled=False)
        why = self._why_busy() or self._fans.why_not_ready() or ""
        if not why and entry.cooling in self._unreadable:
            why = "The cooling test of these curves cannot be read."
        if not why and (loaded is None or used is None):
            why = COMPARING
        why = why or waits_for_fans(fit, self._asked(entry))
        if not why and loaded is not None:
            why = self._curves.why_not_use(loaded.result)
        return Next(_USE, why, not why)


def _cooling_of(entry: SavedEntry) -> str:
    return {"cooling": entry.key, "curves": entry.cooling}.get(entry.kind, "")


def _same(path: Path, key: str) -> bool:
    return str(path).casefold() == key.casefold()


def _limits(entry: SavedEntry, result: CoolingResult, *, fahrenheit: bool) -> str:
    """One for each part. Some parts of it, such as a GPU's hot spot, may be hotter."""
    parts: dict[str, float] = {}
    for sensor, limit in entry.limits.items():
        part = part_of(result.temperature(sensor, limit)).name
        parts[part] = min(limit, parts.get(part, limit))
    shown = [
        f"{part} {format_temperature(limit, fahrenheit=fahrenheit)}"
        for part, limit in parts.items()
    ]
    return f"Limits: {', '.join(shown)}" if shown else ""


def _made(made: datetime, today: date) -> str:
    day = made.date()
    text = "Today" if day == today else day_name(day)
    year = "" if day.year == today.year else f" {day.year}"
    return f"{text}{year}, {made:%H:%M}"


def _state(entry: SavedEntry) -> Message:
    if not entry.finished:
        return Message("unknown", "", "Not finished")
    if entry.kind == "sound":
        return Message("none", "", "Finished")
    if entry.checked:
        return Message("good", "", "Speeds confirmed under load")
    if entry.kind == "curves" and not entry.cooling:
        return Message("unknown", "", "Tests not known")
    if entry.changed:
        return Message("unknown", "", "Changed since it was saved")
    return Message("unknown", "", "Speeds not confirmed under load")


def _row(
    entry: SavedEntry, marks: tuple[str, ...], limits: str, today: date
) -> SavedRow:
    kind, made, state = _KINDS[entry.kind], _made(entry.made, today), _state(entry)
    names = [isolated(name or identifier) for identifier, name in entry.fans]
    fans = f"{'Fan' if len(names) == 1 else 'Fans'}: {listed(names)}" if names else ""
    config = f'Config "{Path(entry.key).stem}"' if entry.kind == "curves" else ""
    about = (made, *marks, config, fans, limits, state.text)
    spoken = [isolated(entry.name), kind] if entry.name else [kind]
    return SavedRow(
        key=entry.key,
        title=entry.name or kind,
        name=entry.name,
        kind=kind,
        made=made,
        marks=marks,
        config=config,
        fans=fans,
        limits=limits,
        state=state,
        spoken=". ".join([*spoken, *(text for text in about if text)]) + ".",
    )
