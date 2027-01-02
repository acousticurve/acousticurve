"""The window and the real sound test on the typical PCs, up to the pages of results."""

import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from cooling_pc import FakeMeter
from fake_cooling import no_cooling
from fake_fancontrol import Clock
from fake_link import nobody_checks
from running_pc import CardFans, RunningPC
from typical_pcs import TYPICAL_PCS, TypicalPC

from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.model import FanLink
from acousticurve.measure.model import Progress, SoundTestPlan, SoundTestResult
from acousticurve.measure.soundtest import SoundTest
from acousticurve.profile.store import save_profile
from acousticurve.sensors.recorder import Recorder
from acousticurve.ui.demo_library import DemoLibrary
from acousticurve.ui.pages import FanPage
from acousticurve.ui.services import LiveMicrophone, OnBlock, Services
from acousticurve.ui.session import Session

PERCENTS = tuple(float(p) for p in range(20, 101, 10))
RYZEN, WATER, _, _, _, EIGHT, *_ = TYPICAL_PCS
FRONT, CARD = RYZEN.fans[0], RYZEN.fans[3]
AMD_CASE, AMD_CARD = WATER.fans[2:]


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


class Window:
    """What a user does, on a typical PC."""

    def __init__(self, pc: RunningPC, folder: Path) -> None:
        self.pc = pc
        self.result: SoundTestResult | None = None
        self._folder = folder
        self._on_block: OnBlock = lambda samples, clipped: None
        device = InputDevice(1, "Microphone (HD Webcam)", 1, pc.rate)
        self.session = Session(
            Services(
                list_microphones=lambda: [device],
                refresh_microphones=lambda: [device],
                open_microphone=self._open,
                connect=lambda told: pc.link,
                run_sound_test=self._run,
                check_position=nobody_checks,
                save_profile=self._save,
                load_latest=lambda: None,
                save_report=lambda place, result, said: None,
                cooling=no_cooling(),
                library=DemoLibrary(),
                recorder=Recorder(folder / "sensors.sqlite3"),
                settings_path=folder / "settings.json",
            )
        )
        self.session.start()
        self._until(lambda: bool(self.session.fans_page().heat))
        self._until(lambda: self.session.microphone_page().state == "off")

    def ticked(self) -> list[str]:
        page = self.session.fans_page()
        return [f.identifier for f in (*page.fans, *page.maybe_pumps) if f.ticked]

    def test(self) -> None:
        session = self.session
        session.start_microphone()
        self._until(lambda: session.microphone_page().state == "on")
        noise = np.random.default_rng(1).normal(size=2 * self.pc.rate) * 0.01
        self._on_block(noise, False)
        self._until(lambda: session.test_page().next.enabled)
        session.start_test()
        assert session.testing
        self._until(lambda: not session.testing)

    def fan_page(self, fan: str) -> FanPage:
        assert self.result is not None
        fans = [f.identifier for f in self.result.profile.fans]
        self.session.show_fan(fans.index(fan))
        return self.session.fan_page()

    def _until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 120
        while not condition():
            assert time.monotonic() < deadline, "it never happened"
            self.session.pump()
            time.sleep(0.002)

    def _open(self, device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        self._on_block = on_block
        return self.pc

    def _run(
        self,
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: Event,
    ) -> SoundTestResult:
        test = SoundTest(
            link,
            microphone,
            replace(plan, percents=PERCENTS, countdown_s=1),
            Thresholds(),
            self.pc.clock,
            self.pc.sleep,
            FakeMeter(None),
        )
        self.result = test.run(on_progress, cancelled)
        return self.result

    def _save(self, result: SoundTestResult, path: Path | None) -> Path:
        path = path or self._folder / "result.json"
        save_profile(result.profile, result.spectra, path)
        return path


type Open = Callable[..., Window]


@pytest.fixture
def open_window(tmp_path: Path) -> Iterator[Open]:
    opened: list[Window] = []

    def open_window(
        pc: TypicalPC, hums: dict[str, float], card: CardFans = "stops"
    ) -> Window:
        folder = tmp_path / str(len(opened))
        running = RunningPC(pc, folder, card=card, hums=hums)
        opened.append(Window(running, folder))
        return opened[-1]

    yield open_window
    for window in opened:
        window.session.close()


def check_result(window: Window, fans: Sequence[str], hums: dict[str, float]) -> None:
    """Whatever was tested: the hum is where it was put, and the fans are back."""
    assert window.pc.fake.current_config() == window.pc.fake.config
    assert window.session.page == "results"
    assert window.result is not None
    results = window.result.profile.fans
    assert [f.identifier for f in results] == [*fans]
    found = {
        f.identifier: [(b.low_percent, b.high_percent) for b in f.bad] for f in results
    }
    assert found == {fan: [(p, p)] if (p := hums.get(fan)) else [] for fan in fans}
    rows = {row.index: row for row in window.session.results_page().rows}
    verdicts = {fan: rows[i].verdict for i, fan in enumerate(fans)}
    hidden = {
        f.identifier
        for f in results
        if 2 * sum(s.at_background for s in f.steps) > len(f.steps)
    }
    assert verdicts == {
        fan: "hums" if fan in hums else "unknown" if fan in hidden else "fine"
        for fan in fans
    }


@pytest.mark.parametrize(
    "pc", [pc for pc in TYPICAL_PCS if pc.fans], ids=lambda pc: pc.name
)
def test_a_typical_pc_as_the_window_sets_it_up(
    pc: TypicalPC, open_window: Open
) -> None:
    hums = {pc.fans[0]: 60.0}
    window = open_window(pc, hums)
    fans = [f for f in pc.fans if f not in pc.pumps and "/gpu-" not in f]
    assert window.ticked() == []
    assert window.session.fans_page().water == "ask"
    window.session.answer_water("yes" if pc.pumps else "no")
    if pc.pumps:
        assert window.ticked() == []
        for fan in fans:
            window.session.tick(fan, True)
    assert window.ticked() == fans
    has_card = any("/gpu-" in fan for fan in pc.fans)
    about_cards = "GPU fans are not selected by default"
    assert (about_cards in window.session.fans_page().unused) is has_card

    window.test()

    check_result(window, fans, hums)
    assert window.result is not None
    followed = {i for f in window.pc.link.fans() if f.maybe_pump for i in f.follows}
    for fan in window.result.profile.fans:
        along = [note for note in fan.notes if "ran at the same time" in note]
        assert fan.notes == along and bool(along) == (fan.identifier in followed)
    for fan in fans:
        about_the_tone = fan in hums
        most = 1 + about_the_tone + (fan in followed)
        notes = window.fan_page(fan).notes
        assert sum("when they run together" not in n.fact for n in notes) <= most


def test_without_water_the_fans_on_pump_headers_are_tested_like_the_others(
    open_window: Open,
) -> None:
    """As on many boards: the processor has an air cooler, and case fans hang there."""
    hums = {EIGHT.pumps[0]: 60.0}
    window = open_window(EIGHT, hums)
    assert [f.identifier for f in window.session.fans_page().maybe_pumps] == [
        *EIGHT.pumps
    ]
    window.session.answer_water("no")
    assert window.session.fans_page().maybe_pumps == ()
    fans = [f for f in EIGHT.fans if "/gpu-" not in f]
    assert window.ticked() == fans and {*EIGHT.pumps} < {*fans}
    window.test()
    check_result(window, fans, hums)


ROOM = "GPU Fan 1 did not stop, so the background noise recording includes its sound"
BACKGROUND = (
    "GPU Fan 1 did not stop, so its background noise recording includes its own "
    "sound and a hum may be missed"
)
LEFT_OUT = "20% was skipped because FanControl ran the fan at 30% instead"


@pytest.mark.parametrize("signal", [True, False], ids=["rpm", "no rpm"])
@pytest.mark.parametrize(
    ("card", "stays"), [("held", True), ("stops", False), ("restless", True)]
)
def test_a_graphics_card_that_the_user_ticks(
    card: CardFans, stays: bool, signal: bool, open_window: Open
) -> None:
    sensors = [
        replace(s, value=None) if s.kind == "Rpm" and "/gpu-" in s.identifier else s
        for s in RYZEN.sensors
    ]
    pc = RYZEN if signal else replace(RYZEN, sensors=sensors)
    hums = {FRONT: 50.0, CARD: 70.0}
    window = open_window(pc, hums, card)
    for fan in pc.fans:
        window.session.tick(fan, fan in hums)

    window.test()

    check_result(window, [FRONT, CARD], hums)
    assert window.result is not None
    front, tested_card = window.result.profile.fans
    if card == "restless":  # it may rest while the room is recorded
        stays = ROOM in front.notes
    assert front.notes == [ROOM] * stays
    assert tested_card.notes[-1] == LEFT_OUT
    assert set(tested_card.notes) <= {ROOM, BACKGROUND, LEFT_OUT}
    assert (ROOM in tested_card.notes) is stays


def test_an_amd_card_with_a_speed_sensor(open_window: Open) -> None:
    hums = {AMD_CARD: 70.0}
    window = open_window(WATER, hums, "restless")
    for fan in WATER.fans:
        window.session.tick(fan, fan in (AMD_CASE, AMD_CARD))
    window.test()
    check_result(window, [AMD_CASE, AMD_CARD], hums)


def test_a_ticked_card_hides_more_of_the_other_fans(open_window: Open) -> None:
    """Why the window does not tick it."""
    hidden: list[int] = []
    for chosen in ([FRONT], [FRONT, CARD]):
        window = open_window(RYZEN, {}, "held")
        for fan in RYZEN.fans:
            window.session.tick(fan, fan in chosen)
        window.test()
        check_result(window, chosen, {})
        assert window.result is not None
        front = window.result.profile.fans[0]
        hidden.append(sum(step.at_background for step in front.steps))
        assert (ROOM in front.notes) is (CARD in chosen)
    alone, with_card = hidden
    assert alone < with_card
