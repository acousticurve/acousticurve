"""The page Saved results, and a window that works with an earlier one."""

import gc
import weakref
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar, override

import pytest
from assistants import ask, let_in
from cooling_rig import CHECKED, HALF, WHOLE, CoolingRig, PumpLink
from test_ui_session import EXHAUST, INTAKE, result_with

from acousticurve.dsp.spectrum import Spectrum
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.model import SoundTestResult
from acousticurve.ui import session
from acousticurve.ui.comparison import COMPARING
from acousticurve.ui.fit import FanFit, Fit
from acousticurve.ui.pages import Message, SavedChoice, SavedRow
from acousticurve.ui.services import SavedCooling, SavedResult
from acousticurve.ui.worker import Worker

SPRING = datetime(2026, 4, 3, 9, 5)
SUMMER = datetime(2026, 7, 9, 18, 30)
NOW = datetime(2026, 12, 28, 14, 0)
OLD_SOUND = result_with(EXHAUST)
NEW_SOUND = result_with(EXHAUST, INTAKE)
OLD = replace(CHECKED, sound_file="Results 3 April.json")
NEW = replace(CHECKED, sound_file="Results 9 July.json")
MINE = "AcoustiCurve quiet (3 April)"
TEST = Fit("test", ("FanControl no longer shows Intake.",))


class _Counted(Worker):
    """Knows of each job whether what follows from it was taken in."""

    open_jobs: ClassVar[set[object]] = set()

    @override
    def submit[T](
        self,
        work: Callable[[], T],
        done: Callable[[T], None],
        failed: Callable[[str], None],
    ) -> None:
        job = object()
        self.open_jobs.add(job)

        def then(result: T) -> None:
            done(result)
            self.open_jobs.discard(job)

        def else_(why: str) -> None:
            failed(why)
            self.open_jobs.discard(job)

        super().submit(work, then, else_)


class SavedRig(CoolingRig):
    """With two sound tests, a cooling test of each, and curves of the older ones."""

    def add_sound(self, result: SoundTestResult, name: str, made: datetime) -> str:
        return self.library.add_sound(
            SavedResult(result, self.folder / f"{name}.json"), made
        )

    def add_cooling(
        self, result: CoolingResult, name: str, made: datetime, sound: str
    ) -> str:
        path = self.folder / f"{name}.json"
        saved = SavedCooling(result, path, made.date(), made)
        return self.library.add_cooling(saved, made, sound)

    def fill(self) -> None:
        library = self.library
        old = self.add_sound(OLD_SOUND, "Results 3 April", SPRING)
        cooled = self.add_cooling(
            OLD, "Cooling 3 April", SPRING + timedelta(hours=1), old
        )
        self.config = library.add_curves(
            self.folder / f"{MINE}.json", SPRING + timedelta(hours=2), cooled
        )
        new = self.add_sound(NEW_SOUND, "Results 9 July", SUMMER)
        newest = self.add_cooling(
            NEW, "Cooling 9 July", SUMMER + timedelta(hours=1), new
        )
        self.latest = library.sounds[new]
        self.latest_cooling = library.coolings[newest]

    def open_page(self) -> None:
        self.connected()
        self.read(1)
        self.session.show("saved")
        self.settle()

    def settle(self) -> None:
        """Until every worker is done and its answers are taken in."""
        self.until(lambda: not _Counted.open_jobs)
        for _ in range(3):  # to compare the fans of every row
            self.session.pump()
        self.until(lambda: not _Counted.open_jobs)

    def row(self, key: str) -> SavedRow:
        return next(r for r in self.session.saved_page().rows if r.key == key)

    def choose(self, key: str) -> SavedChoice:
        self.session.choose_entry(key)
        self.settle()
        choice = self.session.saved_page().choice
        assert choice is not None and choice.key == key
        return choice

    def open_entry(self, key: str) -> None:
        self.choose(key)
        self.session.open_entry(key)
        self.settle()


@pytest.fixture
def counted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "Worker", _Counted)
    _Counted.open_jobs.clear()


@pytest.fixture
def rig(tmp_path: Path, counted: None) -> Iterator[SavedRig]:
    rig = SavedRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


@pytest.fixture
def full(rig: SavedRig) -> SavedRig:
    rig.fill()
    return rig


def test_it_is_beside_the_path_and_leads_back(rig: SavedRig) -> None:
    rig.connected()
    rig.session.show("fans")
    rig.session.show("saved")
    assert rig.session.page == "saved"
    rig.session.back()
    assert rig.session.page == "fans"


def test_without_any_result_it_says_how_to_get_one(rig: SavedRig) -> None:
    rig.open_page()
    page = rig.session.saved_page()
    assert page.rows == () and page.choice is None and not page.looking
    assert "sound test" in page.text


def test_results_that_cannot_be_read_are_told_of(rig: SavedRig) -> None:
    """Also at the start, where there is nothing else to show."""
    rig.library.left_out = ["sound", "cooling"]
    rig.connected()
    rig.settle()
    told = (
        "2 saved results cannot be read. They may be damaged or from another version "
        "of AcoustiCurve. You can run the tests again."
    )
    assert told in rig.session.results_page().text
    rig.fill()
    rig.session.show("saved")
    rig.settle()
    page = rig.session.saved_page()
    assert told in page.text and len(page.rows) == 5


def test_the_cooling_page_tells_of_cooling_tests_that_cannot_be_read(
    rig: SavedRig,
) -> None:
    """Their sound tests may open all the same."""
    rig.library.left_out = ["sound", "cooling"]
    rig.with_sound()
    rig.settle()
    rig.session.show("cooling")
    told = (
        "1 saved result cannot be read. It may be damaged or from another version of "
        "AcoustiCurve. You can run the test again."
    )
    assert [m.text for m in rig.session.cooling_page().messages].count(told) == 1
    rig.fill()
    rig.session.show("saved")
    rig.settle()
    rig.open_entry("Cooling 3 April.json")
    page = rig.session.cooling_page()
    assert page.fans and told not in [m.text for m in page.messages]


def test_a_damaged_sound_test_is_nothing_for_the_cooling_page(rig: SavedRig) -> None:
    rig.library.left_out = ["sound"]
    rig.with_sound()
    rig.settle()
    rig.session.show("cooling")
    messages = rig.session.cooling_page().messages
    assert not any("cannot be read" in m.text for m in messages)


def test_the_newest_is_first_and_rows_say_what_they_are(full: SavedRig) -> None:
    full.open_page()
    rows = full.session.saved_page().rows
    assert [row.kind for row in rows] == [
        "Cooling test",
        "Sound test",
        "Curves",
        "Cooling test",
        "Sound test",
    ]
    cooling = rows[0]
    assert cooling.made == "9 July, 19:30"
    assert cooling.fans == "Fans: Exhaust and Intake"
    assert cooling.limits == "Limits: CPU 85 °C, GPU 80 °C"
    assert cooling.state == Message("good", "", "Speeds confirmed under load")
    assert rows[1].limits == ""
    assert MINE in rows[2].config
    for part in ("Cooling test", "9 July, 19:30", "Exhaust", "85 °C", "confirmed"):
        assert part in cooling.spoken


def test_a_result_of_another_year_says_so(rig: SavedRig) -> None:
    rig.add_sound(OLD_SOUND, "Results 3 April", SPRING.replace(year=2025))
    rig.add_sound(NEW_SOUND, "Results 9 July", NOW)
    rig.open_page()
    made = [row.made for row in rig.session.saved_page().rows]
    assert made == ["Today, 14:00", "3 April 2025, 09:05"]


def test_what_is_not_finished_or_not_confirmed_says_so(rig: SavedRig) -> None:
    key = rig.add_cooling(HALF, "Cooling 3 April", SPRING, "")
    other = rig.add_cooling(WHOLE, "Cooling 9 July", SUMMER, "")
    rig.open_page()
    assert rig.row(key).state.text == "Not finished"
    assert rig.row(other).state.text == "Speeds not confirmed under load"


def test_marks_say_what_is_open_in_use_and_of_these_fans(full: SavedRig) -> None:
    full.fits = [(OLD, TEST)]
    full.open_page()
    marks = {row.key: row.marks for row in full.session.saved_page().rows}
    assert marks == {
        "Cooling 9 July.json": ("Open now", "Matches your fans"),
        "Results 9 July.json": ("Open now",),
        full.config: ("Other fans",),
        "Cooling 3 April.json": ("Other fans",),
        "Results 3 April.json": (),
    }


def test_where_nobody_can_tell_there_is_no_mark_about_fans(full: SavedRig) -> None:
    full.fit = Fit("cannot-tell")
    full.open_page()
    assert full.row("Cooling 3 April.json").marks == ()


def test_a_sound_test_of_a_fan_that_is_gone_says_so(rig: SavedRig) -> None:
    gone = replace(EXHAUST, identifier="gone", name="Side")
    key = rig.add_sound(result_with(gone), "Results 3 April", SPRING)
    rig.add_sound(NEW_SOUND, "Results 9 July", SUMMER)
    rig.open_page()
    assert rig.row(key).marks == ("Other fans",)
    (message,) = rig.choose(key).messages
    assert "Side" in message.text


def test_people_give_names(full: SavedRig) -> None:
    full.open_page()
    key = "Cooling 3 April.json"
    assert full.row(key).title == "Cooling test"
    full.choose(key)
    full.session.rename_entry(key, "Old case")
    full.settle()
    row = full.row(key)
    assert (row.title, row.name, row.kind) == ("Old case", "Old case", "Cooling test")
    full.session.rename_entry(key, "")
    full.settle()
    assert full.row(key).title == "Cooling test"


def test_a_name_that_cannot_be_saved_says_why(full: SavedRig) -> None:
    full.open_page()
    full.session.rename_entry("not there", "Old case")
    full.settle()
    news = full.session.saved_page().news
    assert news is not None and news.mark == "problem"
    assert news.fact == "The name was not saved."


def test_an_opened_result_is_what_every_page_shows(full: SavedRig) -> None:
    full.open_page()
    full.open_entry("Cooling 3 April.json")
    session = full.session
    assert session.page == "cooling"
    assert session.cooling_result is OLD
    assert session.sound == OLD_SOUND.profile
    session.show("results")
    assert session.results_page().saved_file == str(
        full.folder / "Results 3 April.json"
    )
    line = session.opened_line()
    assert line is not None and "3 April" in line.text
    session.show("curves")
    full.settle()
    assert session.curves_page().state == "ready"
    session.show_next()
    full.settle()
    assert full.made_from == ("Results 3 April.json", "Cooling 3 April.json")


def test_a_report_and_an_assistant_say_which_result_is_open(full: SavedRig) -> None:
    full.open_page()
    full.open_entry("Cooling 3 April.json")
    window = full.session
    window.show("settings")
    window.open_report()
    assert window.report_panel().parts[0].startswith("The result you opened: ")
    let_in(window)
    status = ask(window, "status")
    sound, cooling = status["sound_test"], status["cooling_test"]
    assert isinstance(sound, dict) and isinstance(cooling, dict)
    assert sound["name_of_result_in_window"] == "Results 3 April"
    assert cooling["name_of_result_in_window"] == "Cooling 3 April"


@pytest.mark.parametrize(
    ("key", "page"),
    [
        ("Results 3 April.json", "results"),
        ("Cooling 3 April.json", "cooling"),
        ("curves", "curves"),
    ],
)
def test_each_kind_opens_both_tests_and_its_own_page(
    full: SavedRig, key: str, page: str
) -> None:
    full.open_page()
    full.open_entry(full.config if key == "curves" else key)
    assert full.session.page == page
    assert full.session.sound == OLD_SOUND.profile
    assert full.session.cooling_result is OLD
    assert full.library.opened() == ("Results 3 April.json", "Cooling 3 April.json")


def test_the_line_leads_back_to_the_newest(full: SavedRig) -> None:
    full.open_page()
    session = full.session
    assert session.opened_line() is None
    full.open_entry("Cooling 3 April.json")
    for page in ("results", "cooling", "curves"):
        session.show(page)
        assert session.opened_line() is not None
    session.show("fans")
    assert session.opened_line() is None
    session.show("curves")
    session.open_newest()
    full.settle()
    assert session.page == "curves"
    assert session.cooling_result is NEW and session.sound == NEW_SOUND.profile
    assert session.opened_line() is None
    assert full.library.opened() == ("", "")


def test_a_name_is_in_the_line(full: SavedRig) -> None:
    full.library.rename("Cooling 3 April.json", "Old case")
    full.open_page()
    full.open_entry("Cooling 3 April.json")
    line = full.session.opened_line()
    assert line is not None and "Old case" in line.text


def test_what_was_open_last_is_opened_again(full: SavedRig) -> None:
    full.library.remember_opened("Results 3 April.json", "Cooling 3 April.json")
    full.connected()
    full.until(lambda: full.session.cooling_result is OLD)
    assert full.session.sound == OLD_SOUND.profile
    full.settle()
    full.session.show("results")
    assert full.session.opened_line() is not None


def test_if_that_is_gone_the_newest_is_opened(full: SavedRig) -> None:
    full.library.remember_opened("Results 1 March.json", "")
    full.connected()
    full.until(lambda: full.session.cooling_result is NEW)
    assert full.session.sound == NEW_SOUND.profile


def test_a_result_that_cannot_be_read_changes_nothing(full: SavedRig) -> None:
    full.open_page()
    del full.library.sounds["Results 3 April.json"]
    full.open_entry("Cooling 3 April.json")
    session = full.session
    assert session.page == "saved" and session.cooling_result is NEW
    news = session.saved_page().news
    assert news is not None and news.fact == "This result could not be opened."


def test_a_cooling_test_without_its_sound_test_is_only_to_look_at(
    rig: SavedRig,
) -> None:
    key = rig.add_cooling(CHECKED, "Cooling 3 April", SPRING, "")
    rig.add_sound(NEW_SOUND, "Results 9 July", SUMMER)
    rig.latest = rig.library.sounds["Results 9 July.json"]
    rig.open_page()
    (message,) = rig.choose(key).messages
    assert message.fact == "The sound test of this cooling test is not known."
    rig.open_entry(key)
    session = rig.session
    assert session.page == "cooling" and session.sound is None
    page = session.cooling_page()
    assert page.fans and page.next.label == "Go to the sound test"
    assert not page.can_change_limits
    assert [step.enabled for step in session.rail()][-2:] == [True, True]
    session.show("curves")
    rig.settle()
    curves = session.curves_page()
    assert curves.state == "none" and "sound test" in curves.text
    assert session.why_not_save()


def test_a_new_test_takes_the_place_of_an_opened_one(full: SavedRig) -> None:
    full.open_page()
    full.open_entry("Cooling 3 April.json")
    full.session.begin_cooling_afresh()
    full.session.show_next()
    full.until(lambda: full.session.testing)
    assert full.setups[0].sound_file == "Results 3 April.json"
    assert full.session.opened_line() is None
    full.end_cooling(CHECKED)
    result = full.session.cooling_result
    assert result is not None and result.sound_file == "Results 3 April.json"


def test_what_became_of_an_earlier_test_is_not_said_of_an_opened_one(
    full: SavedRig,
) -> None:
    full.open_page()
    window = full.session
    window.show("cooling")
    window.begin_cooling_afresh()
    window.show_next()
    full.until(lambda: window.testing)
    full.link.never_ends = True
    full.end_cooling(CHECKED)
    assert window.fans_left is not None
    full.link.never_ends = False
    full.later(20)
    full.until(lambda: window.fans_left is None)
    assert "restored" in f"{window.cooling_page().messages}"
    window.show("saved")
    full.settle()
    full.open_entry("Cooling 3 April.json")
    texts = [f"{m.fact} {m.text}" for m in window.cooling_page().messages]
    assert not any("restored" in text for text in texts)


def test_nothing_is_opened_while_a_test_runs(full: SavedRig) -> None:
    full.open_page()
    session = full.session
    session.show("cooling")
    session.begin_cooling_afresh()
    session.show_next()
    full.until(lambda: session.testing)
    session.show("saved")
    assert session.page == "cooling"
    session.open_entry("Cooling 3 April.json")
    session.open_newest()
    session.use_entry(full.config)
    for _ in range(20):
        full.later(0)
    assert session.testing and session.sound == NEW_SOUND.profile
    assert full.asked.used == 0


def test_saved_curves_are_used_after_a_question(full: SavedRig) -> None:
    full.open_page()
    choice = full.choose(full.config)
    assert choice.use.label == "Use these curves" and choice.use.enabled
    session = full.session
    session.use_entry(full.config)
    full.settle()
    assert full.asked.used == 0, "people were not asked yet"
    session.ask_to_use(True)
    page = session.saved_page()
    assert page.choice is not None and page.choice.asks
    session.use_entry(full.config)
    full.settle()
    assert full.asked.used == 1
    assert "In use" in full.row(full.config).marks
    page = session.saved_page()
    assert page.news is not None and MINE in page.news.fact
    assert page.choice is not None and not page.choice.use.label


def test_curves_for_a_possible_pump_cannot_be_used(full: SavedRig) -> None:
    """They are from a time when people said that there is none."""
    full.link = PumpLink()
    full.open_page()
    assert full.choose(full.config).use.enabled
    session = full.session
    session.ask_to_use(True)
    session.answer_water("yes")
    use = full.choose(full.config).use
    assert not use.enabled and "Pump Fan could be a pump" in use.note
    session.use_entry(full.config)
    full.settle()
    assert full.asked.used == 0


def test_curves_of_other_fans_cannot_be_used(full: SavedRig) -> None:
    full.fits = [(OLD, TEST)]
    full.open_page()
    choice = full.choose(full.config)
    assert not choice.use.enabled
    assert "no longer shows Intake" in choice.messages[0].text
    full.session.ask_to_use(True)
    full.session.use_entry(full.config)
    full.settle()
    assert full.asked.used == 0


def test_curves_wait_until_their_fans_were_compared(full: SavedRig) -> None:
    full.fits = [(OLD, Fit("cannot-tell"))]
    full.open_page()
    use = full.choose(full.config).use
    assert (use.enabled, use.note) == (False, COMPARING)
    full.session.ask_to_use(True)
    full.session.use_entry(full.config)
    full.settle()
    assert full.asked.used == 0


@pytest.mark.parametrize("same", [True, False])
def test_people_say_whether_the_fans_of_a_row_are_the_same(
    full: SavedRig, same: bool
) -> None:
    unseen = FanFit("b", "Intake", "cannot-tell", "Intake shows no RPM.", waits=False)
    full.fits = [(OLD, Fit("cannot-tell", (unseen.why,), (unseen,)))]
    full.open_page()
    assert full.choose("Cooling 3 April.json").same_fans is None, "nothing waits for it"
    choice = full.choose(full.config)
    assert choice.same_fans is not None and not choice.use.enabled
    full.session.answer_same_fans(same)
    full.settle()
    choice = full.choose(full.config)
    assert choice.same_fans is None
    assert choice.use.enabled == same
    assert ("Other fans" in full.row(full.config).marks) != same
    assert [*full.library.same_fans()] == ([unseen.key] if same else [])
    if same:
        assert "that Intake is still the same fan." in choice.said_same
        assert full.choose("Cooling 3 April.json").said_same == ""
        full.choose(full.config)
        full.session.answer_same_fans(False)
        full.settle()
        choice = full.choose(full.config)
        assert choice.said_same == "" and not choice.use.enabled
        assert [*full.library.same_fans()] == []


def test_a_config_that_was_changed_is_not_called_confirmed(full: SavedRig) -> None:
    full.library.change(full.config)
    full.open_page()
    assert full.row(full.config).state.text == "Changed since it was saved"
    messages = full.choose(full.config).messages
    assert any("was changed after" in m.fact for m in messages)


def test_a_config_that_is_gone_says_so(full: SavedRig) -> None:
    full.open_page()
    full.choose(full.config)
    full.curve_error = FileNotFoundError(2, "No such file or directory", full.config)
    full.session.ask_to_use(True)
    full.session.use_entry(full.config)
    full.settle()
    news = full.session.saved_page().news
    assert news is not None and news.mark == "problem"
    assert news.text == f"{MINE}.json is not there any more."


def test_curves_whose_tests_are_not_known_cannot_be_used(rig: SavedRig) -> None:
    key = rig.library.add_curves(rig.folder / f"{MINE}.json", SPRING)
    rig.open_page()
    choice = rig.choose(key)
    assert not choice.use.enabled and not choice.open.enabled
    assert "not known" in choice.messages[0].fact


def test_what_keeps_the_curves_page_from_switching_counts_here(
    full: SavedRig,
) -> None:
    """Such as a limit that is too high since a maximum is known."""
    full.library.coolings["Cooling 3 April.json"] = replace(
        full.library.coolings["Cooling 3 April.json"],
        result=replace(OLD, limits=dict.fromkeys(OLD.limits, 109.0)),
    )
    full.open_page()
    assert not full.choose(full.config).use.enabled


def test_people_go_back_to_their_own_config(full: SavedRig) -> None:
    full.open_page()
    session = full.session
    page = session.saved_page()
    assert page.config == "FanControl is using Mine." and not page.go_back.label
    full.choose(full.config)
    session.ask_to_use(True)
    session.use_entry(full.config)
    full.settle()
    page = session.saved_page()
    assert MINE in page.config and "Mine" in page.config and page.go_back.enabled
    session.go_back_to_own()
    full.settle()
    assert "In use" in full.row(full.config).marks, "people were not asked yet"
    session.ask_to_go_back(True)
    assert session.saved_page().asks_to_go_back
    session.go_back_to_own()
    full.settle()
    page = session.saved_page()
    assert page.config == "FanControl is using Mine."
    assert "In use" not in full.row(full.config).marks


def test_a_hundred_entries_are_read_one_after_the_other(rig: SavedRig) -> None:
    for day in range(100):
        made = SPRING + timedelta(days=day)
        rig.add_cooling(replace(CHECKED), f"Cooling {day}", made, "")
    rig.open_page()
    assert len(rig.session.saved_page().rows) == 100
    for _ in range(20):
        rig.settle()
    rows = rig.session.saved_page().rows
    assert all("85 °C" in row.limits for row in rows)


def test_going_away_forgets_questions_and_news(full: SavedRig) -> None:
    full.open_page()
    full.choose(full.config)
    full.session.ask_to_use(True)
    full.session.back()
    full.session.show("saved")
    full.settle()
    choice = full.session.saved_page().choice
    assert choice is None or not choice.asks


class _Spectra(dict[str, Spectrum]):
    """About 20 MB in a real one."""


def test_visits_do_not_keep_the_spectra_of_every_sound_test(
    full: SavedRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    library, seen = full.library, list[weakref.ref[_Spectra]]()
    open_sound = library.open_sound

    def from_the_file(key: str) -> SavedResult:
        saved, spectra = open_sound(key), _Spectra()
        seen.append(weakref.ref(spectra))
        return replace(saved, result=replace(saved.result, spectra=spectra))

    full.open_page()
    monkeypatch.setattr(library, "open_sound", from_the_file)
    for _ in range(3):
        full.session.back()
        full.session.show("saved")
        full.settle()
    gc.collect()
    assert len(seen) >= 6 and [ref for ref in seen if ref() is not None] == []
