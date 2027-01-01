"""The window asks once whether it may look for a newer version, and then looks once a
day. Nothing here goes online."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from test_ui_session import EXHAUST, Rig, result_with

from acousticurve.settings import Settings, UpdateState, load_settings, save_settings
from acousticurve.ui.pages import UpdatePanel
from acousticurve.updates import Release, UpdateError

HOUR, DAY = 3600.0, 86400.0
NEWER = Release(
    "99.0.1", "https://github.com/acousticurve/acousticurve/releases/tag/v1"
)

type Opens = Callable[[], Rig]


@pytest.fixture
def opens(tmp_path: Path) -> Iterator[Opens]:
    """Each one is a start of the app, with the same settings."""
    rigs: list[Rig] = []

    def start() -> Rig:
        if rigs:
            close(rigs[-1])
        rigs.append(Rig(tmp_path))
        rigs[-1].connected()
        return rigs[-1]

    yield start
    close(rigs[-1])


def close(rig: Rig) -> None:
    rig.release.set()
    rig.session.close()


def panel(rig: Rig) -> UpdatePanel:
    return rig.session.update_panel()


def later(rig: Rig, seconds: float) -> None:
    """The window is open this long, and every look that is due has ended."""
    rig.ahead_s += seconds
    rig.session.pump()
    rig.until(lambda: panel(rig).can_check or rig.session.testing)


def test_without_an_answer_it_asks_and_never_goes_online(opens: Opens) -> None:
    rig = opens()
    assert panel(rig).asks and not panel(rig).allowed
    for _ in range(3):
        later(rig, DAY)
    assert rig.looks == 0
    assert panel(opens()).asks, "it asks again after the next start"


def test_a_no_is_remembered(opens: Opens) -> None:
    rig = opens()
    rig.session.allow_updates(False)
    assert not panel(rig).asks
    later(rig, 2 * DAY)
    rig = opens()
    assert not panel(rig).asks and not panel(rig).allowed
    later(rig, 2 * DAY)
    assert rig.looks == 0


def test_with_a_yes_it_looks_once_a_day(opens: Opens) -> None:
    rig = opens()
    rig.session.allow_updates(True)
    assert not panel(rig).asks and panel(rig).allowed
    later(rig, 20)
    assert rig.looks == 1
    later(rig, DAY - 60)
    assert rig.looks == 1
    later(rig, 120)
    assert rig.looks == 2


def test_it_looks_a_little_after_the_start(opens: Opens) -> None:
    opens().session.allow_updates(True)
    rig = opens()
    rig.session.pump()
    assert rig.looks == 0
    later(rig, 20)
    assert rig.looks == 1


def test_a_start_on_the_same_day_does_not_ask_again(opens: Opens) -> None:
    rig = opens()
    rig.newer = NEWER
    rig.session.allow_updates(True)
    later(rig, 20)
    assert panel(rig).found == "Version 99.0.1 is available"
    rig = opens()
    assert panel(rig).found == "Version 99.0.1 is available", "at once"
    assert panel(rig).url == NEWER.url
    later(rig, HOUR)
    assert rig.looks == 0


def test_the_notice_goes_once_that_version_runs(tmp_path: Path, opens: Opens) -> None:
    known = UpdateState(
        True, "", "2026-12-28T11:00", version="0.0.1", url="https://x", by="0.0.0"
    )
    save_settings(Settings(updates=known), tmp_path / "settings.json")
    rig = opens()
    assert panel(rig).found == panel(rig).url == ""
    assert panel(rig).last == "Last checked today at 11:00."


def test_a_look_that_fails_is_only_said_in_settings(opens: Opens) -> None:
    rig = opens()
    rig.newer = UpdateError("GitHub could not be reached.")
    rig.session.allow_updates(True)
    later(rig, 20)
    assert rig.looks == 1
    assert rig.session.problem is None and panel(rig).found == ""
    assert panel(rig).last == (
        "The check today at 12:00 did not work. GitHub could not be reached."
    )
    later(rig, HOUR - 60)
    assert rig.looks == 1
    rig.newer = None
    later(rig, 120)
    assert rig.looks == 2
    assert (
        panel(rig).last == "Last checked today at 13:01. You have the newest version."
    )


def test_a_restart_does_not_repeat_a_failed_look_at_once(opens: Opens) -> None:
    rig = opens()
    rig.newer = UpdateError("No.")
    rig.session.allow_updates(True)
    later(rig, 20)
    rig = opens()
    later(rig, HOUR / 2)
    assert rig.looks == 0
    later(rig, HOUR)
    assert rig.looks == 1


def test_a_failed_look_keeps_what_is_known(opens: Opens) -> None:
    rig = opens()
    rig.newer = NEWER
    rig.session.allow_updates(True)
    later(rig, 20)
    rig.newer = UpdateError("No.")
    later(rig, DAY)
    assert rig.looks == 2 and panel(rig).found == "Version 99.0.1 is available"


def test_people_can_check_themselves_without_a_yes(opens: Opens) -> None:
    rig = opens()
    assert panel(rig).last == "Not checked yet."
    rig.newer = NEWER
    rig.session.check_for_update()
    assert panel(rig).last == "Checking..." and not panel(rig).can_check
    rig.session.check_for_update()
    later(rig, 0)
    assert rig.looks == 1, "not twice at a time"
    assert panel(rig).found == "Version 99.0.1 is available"
    assert panel(rig).asks, "that was no answer"
    later(rig, 2 * DAY)
    assert rig.looks == 1


def test_it_never_looks_during_a_test(opens: Opens) -> None:
    rig = opens()
    rig.newer = NEWER
    rig.session.allow_updates(True)
    later(rig, 20)
    rig.listen()
    rig.session.start_test()
    rig.until(lambda: rig.session.testing)
    later(rig, 2 * DAY)
    rig.session.check_for_update()
    shown = panel(rig)
    assert shown.last != "Checking..." and rig.looks == 1
    assert shown.found == "" and not shown.can_check
    rig.outcome = result_with(EXHAUST)
    rig.release.set()
    rig.until(lambda: not rig.session.testing)
    later(rig, 1)
    assert rig.looks == 2 and panel(rig).found != ""


@pytest.mark.parametrize("asked", ["by itself", "by people"])
def test_a_test_ends_a_look_that_is_running(
    tmp_path: Path, opens: Opens, asked: str
) -> None:
    rig = opens()
    rig.newer = NEWER
    rig.listen()
    rig.session.allow_updates(True)
    rig.answers.clear()
    if asked == "by people":
        rig.session.check_for_update()
    else:
        rig.ahead_s += 20
        rig.session.pump()
    assert panel(rig).last == "Checking..."
    rig.session.start_test()
    rig.until(lambda: rig.looks_ended == 1)
    rig.until(lambda: rig.session.testing)
    assert panel(rig).last == "Not checked yet."
    assert load_settings(tmp_path / "settings.json").updates == UpdateState(True)
    rig.answers.set()
    rig.outcome = result_with(EXHAUST)
    rig.release.set()
    rig.until(lambda: not rig.session.testing)
    assert panel(rig).found == "", "the late answer was dropped"
    later(rig, 20)
    assert rig.looks == 2 and panel(rig).found != "", "it looks again after the test"


def test_it_does_not_ask_during_a_test(opens: Opens) -> None:
    rig = opens()
    rig.listen()
    assert panel(rig).asks
    rig.session.start_test()
    rig.until(lambda: rig.session.testing)
    assert not panel(rig).asks
    rig.outcome = result_with(EXHAUST)
    rig.release.set()
    rig.until(lambda: not rig.session.testing)
    assert panel(rig).asks


@pytest.mark.parametrize(("page", "looks"), [("test", 0), ("results", 1)])
def test_it_waits_where_a_test_may_begin_next(
    opens: Opens, page: str, looks: int
) -> None:
    rig = opens()
    rig.session.show("test" if page == "test" else "settings")
    rig.session.allow_updates(True)
    later(rig, 20)
    assert rig.looks == looks


def test_a_clock_that_was_wrong_does_not_stop_it(tmp_path: Path, opens: Opens) -> None:
    future = UpdateState(True, "2031-01-01T00:00", "2031-01-01T00:00")
    save_settings(Settings(updates=future), tmp_path / "settings.json")
    rig = opens()
    later(rig, 20)
    assert rig.looks == 1
    saved = load_settings(tmp_path / "settings.json").updates
    assert saved.looked.startswith("2026-12-28")


def test_a_full_disk_does_not_make_it_ask_all_the_time(
    opens: Opens, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = opens()
    rig.session.allow_updates(True)

    def full(*given: object) -> None:
        raise OSError("No space left")

    monkeypatch.setattr("acousticurve.ui.session.save_settings", full)
    later(rig, 20)
    later(rig, HOUR)
    assert rig.looks == 1
    assert rig.session.problem is None, "people did not change a setting"


def test_it_can_be_switched_off(opens: Opens) -> None:
    rig = opens()
    rig.session.allow_updates(True)
    later(rig, 20)
    rig.session.allow_updates(False)
    later(rig, 2 * DAY)
    assert rig.looks == 1
