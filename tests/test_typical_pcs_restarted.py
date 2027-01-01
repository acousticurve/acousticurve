"""From the tests to curves in use, and the app started again with nothing but its
files: what somebody notices who never changes a fan."""

import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import override

import pytest
from fake_link import nobody_checks
from test_typical_pcs_cooled import (
    Window,
    clock,
    saved_curves,
    shows_rpm,
    switched,
)
from typical_pcs import TYPICAL_PCS

from acousticurve.sensors.recorder import Recorder
from acousticurve.ui import real, real_cooling
from acousticurve.ui.library import DataFolder
from acousticurve.ui.own_config import OWN_CONFIGS, OwnConfigs
from acousticurve.ui.services import Services
from acousticurve.ui.session import Session

__all__ = ("clock",)


SEEN = next(pc for pc in TYPICAL_PCS if all(shows_rpm(pc, f) for f in pc.fans[:2]))
_BLIND = SEEN.fans[1].replace("/control/", "/fan/")
UNSEEN = replace(
    SEEN,
    sensors=[s for s in SEEN.sensors if s.identifier != _BLIND],
)


class Restarted(Window):
    """With the real files."""

    @override
    def open(self) -> None:
        pc, folder = self.pc, self.folder
        if not [*folder.glob("Results *.json")]:
            real._save(self._latest.result, None, folder)
        self.session = Session(
            Services(
                list_microphones=list,
                refresh_microphones=list,
                open_microphone=lambda device, on_block: pc,
                connect=lambda told: pc.link,
                run_sound_test=lambda *given: self._latest.result,
                check_position=nobody_checks,
                save_profile=lambda result, path: real._save(result, path, folder),
                load_latest=lambda: real._load_latest(folder),
                save_report=lambda place, result, said: None,
                cooling=real_cooling.real_cooling(
                    folder, folder / "pc" / "work", pc.link.user_config
                ),
                library=DataFolder(folder, lambda: OwnConfigs(folder / OWN_CONFIGS)),
                recorder=Recorder(folder / "sensors.sqlite3"),
                settings_path=folder / "settings.json",
            ),
            clock=lambda: time.monotonic() + self._ahead_s,
        )
        self.session.start()
        self.until(lambda: self.session.sound is not None)
        self.until(lambda: self.session.fans_page().fans != ())
        for fan in pc.link.fans():
            self.session.tick(fan.identifier, fan.identifier in self.fans)

    def asked(self, seconds: int) -> set[str]:
        """What people are asked about their fans meanwhile, on any page."""
        found: set[str] = set()
        session = self.session
        for _ in range(seconds):
            self.second()
            for page in (session.cooling_page(), session.curves_page()):
                if page.same_fans is not None:
                    found.add(page.same_fans.text)
        return found


@pytest.fixture
def window(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Restarted]:
    window = Restarted(tmp_path, monkeypatch, request.param)
    yield window
    window.session.close()


def _again(window: Restarted) -> None:
    window.session.close()
    window.open()
    window.session.show("curves")
    window.until(lambda: window.session.curves_page().state == "ready")


@pytest.mark.parametrize("window", [SEEN], indirect=True)
def test_somebody_who_never_changes_a_fan_is_asked_nothing(window: Restarted) -> None:
    window.run()
    assert window.session.cooling_page().next.label == "Create curves"
    saved_curves(window)
    switched(window)
    assert window.asked(3) == set()
    _again(window)
    assert window.asked(90) == set()
    page = window.session.curves_page()
    assert page.next is not None and page.next.enabled
    assert all(m.mark != "problem" for m in page.messages)


@pytest.mark.parametrize("window", [UNSEEN], indirect=True)
def test_a_fan_without_rpm_is_asked_about_once_and_never_again(
    window: Restarted,
) -> None:
    window.run()
    saved_curves(window)
    switched(window)
    assert window.asked(3) == set(), "the tests are from this window"
    _again(window)
    assert len(window.asked(90)) == 1
    assert window.session.cooling_page().same_fans is None
    window.session.answer_same_fans(True)
    assert window.session.curves_page().same_fans is None
    window.until(lambda: "same_fans" in _record(window))
    for _ in range(2):
        _again(window)
        assert window.asked(90) == set()
        page = window.session.curves_page()
        assert page.next is not None and page.next.enabled


def _record(window: Restarted) -> str:
    place = window.folder / "saved-results.json"
    return place.read_text(encoding="utf-8") if place.exists() else ""
