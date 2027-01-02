"""A microphone that is plugged in or out, without a press on Refresh."""

import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from test_ui_session import CALIBRATION, EXHAUST, RATE, UMIK, WEBCAM, Rig, result_with

from acousticurve.audio.capture import MicrophoneError
from acousticurve.audio.devices import InputDevice
from acousticurve.ui.pages import MicrophonePage, Page

MOVED = InputDevice(7, UMIK.name, 1, RATE)
"""The same one, after others were plugged in."""


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    rig = Rig(tmp_path)
    rig.connected()
    yield rig
    rig.release.set()
    rig.answers_refresh.set()
    rig.session.close()


def page(rig: Rig) -> MicrophonePage:
    return rig.session.microphone_page()


def chosen(rig: Rig) -> list[str]:
    return [row.label for row in (*page(rig).real, *page(rig).virtual) if row.chosen]


def labels(rig: Rig) -> list[str]:
    return [row.label for row in page(rig).real]


def plug(rig: Rig, *devices: InputDevice, changed: bool | None = True) -> None:
    """Now these are there. Windows tells it on a thread of its own."""
    rig.devices = [*devices]
    told = threading.Thread(target=rig.devices_changed, args=(changed,))
    told.start()
    told.join()


def pumped(rig: Rig) -> None:
    for _ in range(20):
        time.sleep(0.002)
        rig.session.pump()


def listening_again(rig: Rig, opened: int) -> None:
    """So many were opened by now, and the last one is heard."""
    rig.until(lambda: len(rig.opened) == opened)
    pumped(rig)
    rig.hear(0.01)
    pumped(rig)


def settled(rig: Rig, looks: int) -> None:
    """After so many looks for microphones."""
    rig.until(lambda: rig.refreshed == looks)
    for _ in range(10):  # until the window has the answer
        time.sleep(0.01)
        rig.session.pump()


def use_umik(rig: Rig) -> None:
    """Chosen and set up by people."""
    plug(rig, WEBCAM, UMIK)
    settled(rig, 1)
    rig.session.choose_device(1)
    rig.session.choose_kind("measurement")
    file = rig.folder / "7000001.txt"
    file.write_text(CALIBRATION, encoding="ascii")
    rig.session.load_calibration(file)
    rig.session.confirm_volume(True)


def test_a_new_microphone_appears_and_the_choice_stays(rig: Rig) -> None:
    plug(rig, UMIK, WEBCAM)
    settled(rig, 1)
    assert labels(rig) == ["Umik-1  Gain: 18dB", "HD Webcam"]
    assert chosen(rig) == ["HD Webcam"]
    plug(rig, WEBCAM)
    settled(rig, 2)
    assert labels(rig) == chosen(rig) == ["HD Webcam"]


def test_the_first_one_is_chosen_if_there_was_none(rig: Rig) -> None:
    rig.devices = []
    rig.session.refresh_microphones()
    rig.until(lambda: page(rig).state == "off")
    assert page(rig).message.fact == "No microphone found."
    plug(rig, UMIK)
    settled(rig, 2)
    assert chosen(rig) == ["Umik-1  Gain: 18dB"]
    assert page(rig).kind == "measurement"


def test_nobody_sees_a_look_that_finds_nothing_new(rig: Rig) -> None:
    """Such as after headphones were plugged in."""
    before = page(rig)
    same = InputDevice(WEBCAM.index, WEBCAM.name, WEBCAM.channels, RATE)
    rig.answers_refresh.clear()
    plug(rig, same)
    rig.until(lambda: rig.refreshed == 1)
    assert page(rig) == before, "nothing is greyed out meanwhile"
    rig.answers_refresh.set()
    settled(rig, 1)
    assert page(rig) == before


def test_one_that_went_and_came_back_is_as_it_was(rig: Rig) -> None:
    use_umik(rig)
    before = page(rig)
    plug(rig, WEBCAM)
    settled(rig, 2)
    gone = page(rig)
    assert labels(rig) == ["HD Webcam"] and chosen(rig) == []
    assert gone.message.mark == "problem"
    assert gone.message.text == (
        "Umik-1  Gain: 18dB is not connected. Plug it in again, or choose another "
        "microphone."
    )
    plug(rig, WEBCAM, MOVED)
    settled(rig, 3)
    after = page(rig)
    assert chosen(rig) == ["Umik-1  Gain: 18dB"]
    assert (after.kind, after.calibration, after.volume_confirmed) == (
        "measurement",
        "7000001.txt",
        True,
    )
    assert after.message == before.message


def test_one_that_is_gone_is_looked_for_before_it_starts(rig: Rig) -> None:
    """Its old number may be that of another one by now."""
    use_umik(rig)
    plug(rig, WEBCAM)
    settled(rig, 2)
    rig.session.start_microphone()
    settled(rig, 3)
    assert page(rig).state == "off" and rig.opened == []
    assert "not connected" in page(rig).message.text
    rig.devices = [WEBCAM, MOVED]
    rig.session.start_microphone()
    rig.until(lambda: page(rig).state == "on")
    assert [m.name for m in rig.opened] == [UMIK.name]


def test_a_press_on_one_that_was_just_pulled_out_ends_the_other_first(
    rig: Rig,
) -> None:
    """The library must not start again under a microphone that is still open."""
    use_umik(rig)
    rig.session.choose_device(0)
    rig.session.show("microphone")
    rig.listen()
    rig.answers_refresh.clear()
    plug(rig, WEBCAM)
    rig.until(lambda: rig.refreshed == 2)
    rig.session.choose_device(1)  # it is still in the list
    rig.answers_refresh.set()
    rig.until(lambda: rig.refreshed == 3)
    settled(rig, 3)
    assert all(microphone.stopped for microphone in rig.opened)
    assert page(rig).state == "off"
    assert "not connected" in page(rig).message.text
    assert rig.session.microphone_page().next.enabled is False


def test_refresh_gives_up_on_one_that_is_gone(rig: Rig) -> None:
    use_umik(rig)
    plug(rig, WEBCAM)
    settled(rig, 2)
    rig.session.refresh_microphones()
    rig.until(lambda: page(rig).state == "off")
    assert chosen(rig) == ["HD Webcam"]


def test_a_new_one_appears_while_another_listens(rig: Rig) -> None:
    """The usual case: the app listens as soon as somebody is on the page."""
    rig.session.show("microphone")
    rig.listen()
    plug(rig, UMIK, InputDevice(5, WEBCAM.name, 1, RATE))
    listening_again(rig, 2)
    assert labels(rig) == ["Umik-1  Gain: 18dB", "HD Webcam"]
    assert chosen(rig) == ["HD Webcam"] and page(rig).state == "on"
    assert rig.opened[0].stopped and rig.opened[1].index == 5
    assert rig.refreshed == 1


def test_people_see_nothing_of_the_restart_but_the_list(rig: Rig) -> None:
    use_umik(rig)
    rig.session.show("microphone")
    rig.listen()
    rig.hear(0.5)
    rig.until(lambda: page(rig).message.mark == "good")
    before = page(rig)
    rig.answers_refresh.clear()
    plug(rig, WEBCAM)
    rig.devices = [WEBCAM, MOVED]
    rig.until(lambda: rig.refreshed == 2)
    during = page(rig)
    assert replace(during, check=None) == replace(before, check=None)
    check = during.check
    assert check is not None and not check.next.enabled, "nothing to hear it with"
    rig.answers_refresh.set()
    rig.until(lambda: len(rig.opened) == 2)
    pumped(rig)
    after = page(rig)
    assert replace(after, real=()) == replace(before, real=())
    assert (after.kind, after.calibration, after.volume_confirmed) == (
        "measurement",
        "7000001.txt",
        True,
    )


@pytest.mark.parametrize("where", ["microphone", "live", "start"])
def test_headphones_interrupt_nothing(rig: Rig, where: Page) -> None:
    rig.session.show(where)
    rig.listen()
    plug(rig, WEBCAM, changed=False)
    pumped(rig)
    assert rig.refreshed == 0 and not rig.opened[0].stopped
    assert page(rig).hint == ""


@pytest.mark.parametrize("where", ["live", "start", "test"])
def test_elsewhere_the_list_waits_until_people_are_back(rig: Rig, where: Page) -> None:
    rig.listen()
    rig.session.show(where)
    plug(rig, WEBCAM, UMIK)
    plug(rig, WEBCAM, UMIK, changed=False)
    pumped(rig)
    assert rig.refreshed == 0 and not rig.opened[0].stopped
    rig.session.show("microphone")
    listening_again(rig, 2)
    assert labels(rig) == ["HD Webcam", "Umik-1  Gain: 18dB"]


def test_it_also_appears_while_sensors_are_recorded(rig: Rig) -> None:
    """That goes on for days, and needs no microphone."""
    rig.session.record_sensors(True)
    rig.until(lambda: rig.session.recording_page().on)
    rig.session.show("microphone")
    rig.listen()
    plug(rig, WEBCAM, UMIK)
    listening_again(rig, 2)
    assert len(labels(rig)) == 2


def test_it_says_so_if_nobody_can_tell_what_was_plugged_in(rig: Rig) -> None:
    rig.session.show("microphone")
    rig.listen()
    plug(rig, WEBCAM, UMIK, changed=None)
    plug(rig, WEBCAM, UMIK, changed=False)
    pumped(rig)
    assert rig.refreshed == 0 and not rig.opened[0].stopped
    assert page(rig).hint == (
        "A microphone may have been connected. Press Refresh to look for it."
    )
    rig.session.refresh_microphones()
    listening_again(rig, 2)
    assert page(rig).hint == "" and len(labels(rig)) == 2


def test_no_hint_while_the_list_can_change_by_itself(rig: Rig) -> None:
    plug(rig, WEBCAM, UMIK, changed=None)
    assert page(rig).hint == ""
    settled(rig, 1)
    assert page(rig).hint == "" and len(labels(rig)) == 2


def restarting(rig: Rig) -> None:
    """Another one was plugged in, and the library has not answered yet."""
    rig.session.show("microphone")
    rig.listen()
    rig.answers_refresh.clear()
    plug(rig, UMIK, InputDevice(5, WEBCAM.name, 1, RATE))
    rig.until(lambda: rig.refreshed == 1)


def test_stop_during_the_restart_counts(rig: Rig) -> None:
    restarting(rig)
    rig.session.stop_microphone()
    rig.answers_refresh.set()
    rig.until(lambda: page(rig).state == "off")
    assert all(microphone.stopped for microphone in rig.opened)


def test_a_choice_during_the_restart_counts(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK]
    rig.session.refresh_microphones()
    settled(rig, 1)
    rig.refreshed = 0
    restarting(rig)
    rig.session.choose_device(1)
    rig.answers_refresh.set()
    rig.until(lambda: chosen(rig) == ["Umik-1  Gain: 18dB"])
    rig.until(lambda: rig.opened[-1].name == UMIK.name)
    pumped(rig)
    assert rig.opened[-1].index == UMIK.index and page(rig).state == "on"


def test_a_restart_that_fails_says_why(rig: Rig) -> None:
    restarting(rig)
    rig.open_error = MicrophoneError("Could not open it.")
    rig.answers_refresh.set()
    rig.until(lambda: page(rig).state == "off")
    after = page(rig)
    assert after.message.text == "Could not open it." and after.can_retry
    assert after.level is None and not after.next.enabled
    pumped(rig)
    assert rig.refreshed == 1, "it does not try for ever"


def test_the_chosen_one_may_be_gone_before_it_says_so(rig: Rig) -> None:
    use_umik(rig)
    rig.session.show("microphone")
    rig.listen()
    plug(rig, WEBCAM)
    settled(rig, 2)
    assert "is not connected" in page(rig).message.text
    assert page(rig).state == "off" and chosen(rig) == []
    assert page(rig).level is None and rig.refreshed == 2


def test_one_that_is_pulled_out_while_it_listens_says_so(rig: Rig) -> None:
    use_umik(rig)
    rig.listen()
    rig.opened[-1].lost = "Umik-1 stopped. Was it unplugged?"
    plug(rig, WEBCAM)
    settled(rig, 2)
    assert page(rig).message.text == "Umik-1 stopped. Was it unplugged?"
    assert labels(rig) == ["HD Webcam"] and chosen(rig) == []
    plug(rig, WEBCAM, MOVED)
    settled(rig, 3)
    assert chosen(rig) == ["Umik-1  Gain: 18dB"]
    assert page(rig).message.text.startswith("Start listening")


def test_an_error_stays_if_only_something_else_was_plugged_in(rig: Rig) -> None:
    rig.open_error = MicrophoneError("Could not open it.")
    rig.session.start_microphone()
    rig.until(lambda: page(rig).can_retry)
    plug(rig, WEBCAM, UMIK)
    settled(rig, 1)
    assert len(labels(rig)) == 2
    assert page(rig).message.text == "Could not open it."


def test_start_during_a_look_waits_for_it(rig: Rig) -> None:
    """The library cannot open a microphone by its number of before."""
    rig.answers_refresh.clear()
    plug(rig, UMIK, InputDevice(5, WEBCAM.name, 1, RATE))
    rig.until(lambda: rig.refreshed == 1)
    rig.session.start_microphone()
    assert page(rig).state == "busy"
    rig.answers_refresh.set()
    rig.until(lambda: page(rig).state == "on")
    assert [m.index for m in rig.opened] == [5]


def test_nothing_is_looked_for_during_a_test(rig: Rig) -> None:
    rig.listen()
    rig.session.show("test")
    rig.session.start_test()
    rig.until(lambda: rig.session.testing)
    plug(rig, WEBCAM, UMIK)
    rig.opened[0].lost = "Unplugged?"
    for _ in range(20):
        rig.session.pump()
    assert rig.refreshed == 0
    rig.finish(result_with(EXHAUST))
    rig.until(lambda: not rig.session.testing)
    settled(rig, 1)
    assert labels(rig) == ["HD Webcam", "Umik-1  Gain: 18dB"]


def test_a_look_that_fails_changes_nothing(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    before = page(rig)
    rig.refresh_error = MicrophoneError("PortAudio is not initialized")
    plug(rig, WEBCAM, UMIK)
    settled(rig, 1)
    assert page(rig) == before and rig.session.problem is None
    assert "PortAudio is not initialized" in caplog.text
    rig.refresh_error = None
    rig.session.refresh_microphones()
    rig.until(lambda: len(labels(rig)) == 2)


def test_it_ends_with_the_window(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.connected()
    assert not rig.watch_ended
    rig.session.close()
    assert rig.watch_ended
