"""What the window shows while the microphone's position is being checked."""

from dataclasses import replace
from itertools import pairwise

import numpy as np
import pytest
from placement_sounds import DESK, RATE, Place, recordings

from acousticurve.analysis import record
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.disturbance import Surroundings
from acousticurve.measure.model import (
    Heard,
    HeardBefore,
    Progress,
    SoundTestPlan,
    Stage,
)
from acousticurve.measure.model import Place as PlaceNow
from acousticurve.measure.placement import judge_place
from acousticurve.measure.so_far import SoFar
from acousticurve.ui import checking
from acousticurve.ui.checking import LiveCheck
from acousticurve.ui.live import LiveFrame, LiveView, make_frame

ROOM, FULL = recordings(Place(), DESK, 3)
FULL_SPEED, BACKGROUND = record(FULL, RATE), record(ROOM, RATE)
GUIDE = PlaceNow("Move it.", 0.1, False, False, "", 10)
AGAIN = "There was a noise. This is being recorded again."


class Window:
    """Hears on the fake time of the test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, plan: SoundTestPlan) -> None:
        self.now = 1000.0
        monkeypatch.setattr(checking, "monotonic", self.clock)
        before = ROOM[: 2 * RATE]
        self.check = LiveCheck(plan, self.clock, before, RATE, alone=True)
        self.view = LiveView(RATE)
        self.view.add(before, False)
        self.frame: LiveFrame | None = None

    def clock(self) -> float:
        return self.now

    def tell(self, stage: Stage, so_far: SoFar | None = None) -> None:
        self.check.add(Progress(stage, "", 0, 10, so_far=so_far))

    def hear(self, samples: Floats, *, clipped: bool = False) -> None:
        """In tenths of a second, as the listener does at its slowest."""
        for block in np.split(samples, len(samples) * 10 // RATE):
            self.view.add(block, clipped)
            self.now += 0.1
            snapshot = self.view.snapshot()
            assert snapshot is not None
            self.frame = make_frame(snapshot, self.frame, self.now, self.check.recorded)
            self.check.hear(self.view, self.frame)

    def says(self, name: str) -> str:
        lines = self.check.page("CPU 50 °C").lines
        return next(line.text for line in lines if line.name == name)

    def states(self) -> dict[str, str]:
        return {p.name: p.state for p in self.check.page("CPU 50 °C").phases}


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Window:
    return Window(monkeypatch, SoundTestPlan(("/exhaust",)))


def test_one_phase_after_the_other(window: Window) -> None:
    window.tell("countdown")
    assert set(window.states().values()) == {"next"}, "no fan has changed yet"
    window.tell("microphone")
    assert list(window.states().values()) == ["now", "next", "next"]
    window.tell("flush", SoFar(full=FULL_SPEED))
    assert list(window.states().values()) == ["done", "now", "next"]
    cooling = window.check.page("CPU 50 °C").phases[1]
    assert (cooling.name, cooling.text) == ("Cooling down", "CPU 50 °C")
    window.tell("room", SoFar(full=FULL_SPEED))
    assert list(window.states().values()) == ["done", "done", "now"]
    place = judge_place(ROOM, FULL, RATE)
    window.tell("room", SoFar(full=FULL_SPEED, room=BACKGROUND, place=place))
    assert set(window.states().values()) == {"done"}
    assert window.check.page("").done


def test_the_time_left_only_goes_down(window: Window) -> None:
    shown: list[str] = []
    for stage in ("countdown", "microphone", "flush", "room"):
        window.tell(stage)
        shown.append(window.check.page("").time_left)
    assert shown[0] == "About 1 minute left"
    assert shown[-1] == "Less than a minute left"
    window.now += 500
    assert window.check.page("").time_left == "Less than a minute left"


def test_only_what_is_recorded_counts(window: Window) -> None:
    """While the fans change their speed, nothing is heard of use."""
    window.tell("microphone")
    window.hear(FULL[: 3 * RATE])
    assert window.says("Fans") == "Recorded first, at full speed."
    window.tell("microphone", SoFar(recording=True))
    window.hear(FULL[: RATE // 2])
    assert "At least" not in window.says("Fans")
    window.hear(FULL[: 4 * RATE])
    assert window.says("Fans").startswith("At least 2")
    window.tell("flush", SoFar(full=FULL_SPEED))
    window.hear(FULL[: 2 * RATE])
    window.tell("room", SoFar(full=FULL_SPEED))
    window.hear(FULL[: 2 * RATE])
    assert "About" not in window.says("Fans"), "the fans are still slowing down"
    window.tell("room", SoFar(recording=True, full=FULL_SPEED))
    window.hear(ROOM[: 4 * RATE])
    assert window.says("Fans").startswith("About 2")
    assert window.says("Background") == "Being recorded."


def test_a_noise_is_said_where_the_recording_is(window: Window) -> None:
    window.tell("room", SoFar(recording=True, full=FULL_SPEED))
    window.tell("room", SoFar(recording=True, full=FULL_SPEED, again=AGAIN))
    assert window.says("Recording") == AGAIN


def test_the_airflow_agrees_with_the_sentence_above_it(window: Window) -> None:
    """Beside "This is a good spot", it said "Listening"."""

    def place(advice: str, *, good: bool) -> None:
        now = PlaceNow(advice, 0.8, good, False, "", 0, at_least=True)
        so_far = SoFar(positioning=True)
        window.check.add(Progress("position", "", 0, 10, place=now, so_far=so_far))

    window.tell("countdown")
    place("Listening to the fans.", good=False)
    window.hear(FULL[:RATE])
    assert window.says("Airflow") == "Listening."
    place("This is a good spot.", good=True)
    assert window.says("Airflow") == "No sign of air so far."
    window.hear(FULL[RATE : 5 * RATE])
    assert window.says("Airflow") == "No strong low rumble."
    heard = window.says("Fans")
    window.tell("microphone", SoFar(recording=True))
    window.hear(FULL[5 * RATE : int(6.5 * RATE)])
    assert window.says("Airflow") == "No strong low rumble.", "it goes on"
    assert window.says("Fans").split(",")[0] == heard.split(",")[0]


def test_the_guide_has_the_page_for_itself(window: Window) -> None:
    window.tell("microphone", SoFar(recording=True))
    window.hear(FULL[: 4 * RATE])
    place = replace(judge_place(ROOM, FULL, RATE), verdict="not usable")
    window.tell("room", SoFar(full=FULL_SPEED, room=BACKGROUND, place=place))
    assert window.check.is_shown
    window.check.add(Progress("place", "", 0, 10, place=GUIDE))
    assert not window.check.is_shown
    window.tell("microphone")
    assert window.check.is_shown
    assert list(window.states()) == ["Fans at full speed", "Fans stopped"]
    assert window.check.recorded == (), "both were at another position"
    window.tell("microphone", SoFar(recording=True))
    window.hear(FULL[: 4 * RATE])
    assert "How loud they are is known once they have stopped." in window.says("Fans")


def test_in_the_same_place_only_the_background_is_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    around = Surroundings({}, {}, {})
    heard = HeardBefore(
        FULL_SPEED, around, FULL, ROOM, RATE, frozenset(), (), usable=True
    )
    plan = replace(SoundTestPlan(("/exhaust",)), heard=heard)
    window = Window(monkeypatch, plan)
    window.tell("room", SoFar(full=FULL_SPEED, is_earlier=True))
    assert window.states() == {"Fans stopped": "now"}
    assert window.says("Fans").startswith("Known from the last check.")


def test_the_findings_stay_until_the_first_speed_is_heard(window: Window) -> None:
    place = judge_place(ROOM, FULL, RATE)
    judged = SoFar(full=FULL_SPEED, room=BACKGROUND, place=place)
    window.tell("room", judged)
    window.tell("step", judged)
    assert window.check.is_shown and window.check.page("").done
    window.check.add(Progress("step", "", 4, 10, heard=Heard(20, 1, False)))
    assert not window.check.is_shown
    window.tell("flush", judged)
    assert not window.check.is_shown, "nor in a later break"


def test_nothing_is_left_when_it_ends_without_a_judgement(window: Window) -> None:
    window.tell("microphone", SoFar(recording=True))
    window.tell("restoring", SoFar(recording=True))
    assert not window.check.is_shown


def test_a_screen_reader_gets_changes_now_and_then_and_the_result_at_once(
    window: Window,
) -> None:
    window.tell("microphone", SoFar(recording=True))
    spoken = [window.check.page("").spoken]
    at = [window.now]
    for second in range(8):
        window.hear(FULL[second * RATE : (second + 1) * RATE])
        now = window.check.page("").spoken
        if now != spoken[-1]:
            spoken.append(now)
            at.append(window.now)
    assert all(b - a >= 8 for a, b in pairwise(at))
    assert spoken[0].startswith("So far. Fans: ")
    place = judge_place(ROOM, FULL, RATE)
    window.tell("room", SoFar(full=FULL_SPEED, room=BACKGROUND, place=place))
    result = window.check.page("").spoken
    assert result.startswith("Fans: 2") and "Recording: Clean" in result


def test_the_recordings_are_drawn_on_the_axis_of_the_live_line(window: Window) -> None:
    window.tell("room", SoFar(full=FULL_SPEED, room=BACKGROUND))
    window.hear(ROOM[: 2 * RATE])
    chart = window.check.chart(window.frame)
    full, room, now = (np.median(c.down) for c in (chart.peaks, chart.room, chart.now))
    assert full < room - 0.1, "louder is higher up"
    assert abs(now - room) < 0.05
    assert np.min(chart.peaks.down) > 0, "nothing is cut off"


def test_a_background_that_the_heat_interrupts_is_forgotten(window: Window) -> None:
    """The fans run at full speed again, and are not the room."""
    window.tell("microphone", SoFar(recording=True))
    window.hear(FULL[: 4 * RATE])
    window.tell("flush", SoFar(full=FULL_SPEED))
    window.tell("room", SoFar(full=FULL_SPEED))
    window.tell("room", SoFar(recording=True, full=FULL_SPEED))
    window.hear(ROOM[: 4 * RATE])
    assert window.says("Airflow") == "No sign of air."
    window.tell("flush", SoFar(full=FULL_SPEED))
    before = window.says("Airflow")
    assert before == "No strong low rumble.", "as before the background"
    rumbling = FULL + 30 * ROOM
    window.hear(rumbling[: 4 * RATE])
    assert window.says("Airflow") == before
    assert window.says("Fans").startswith("At least 2")
    window.tell("room", SoFar(full=FULL_SPEED))
    window.hear(FULL[: 2 * RATE])
    assert "About" not in window.says("Fans"), "the fans are still slowing down"
