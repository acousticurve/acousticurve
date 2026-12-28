"""Results that version 0.0.1 saved keep their warnings, which it worded differently."""

import datetime as dt
from dataclasses import replace

import pytest
from shared_results import EXAMPLES

from acousticurve.ui.results import results_page

FADES = (
    "The microphone lets steady sounds fade, so fans may seem quieter than they are. "
    "Switch off noise removal."
)
TOO_LOUD = (
    "The fans are too loud for the microphone. Move it a little further away, or turn "
    "its volume down in Windows' sound settings."
)


@pytest.mark.parametrize("note", [FADES, TOO_LOUD])
def test_a_warning_about_the_microphone_from_0_0_1_is_still_shown(note: str) -> None:
    profile = EXAMPLES["one"].profile
    fans = [replace(fan, notes=[note]) for fan in profile.fans]
    page = results_page(replace(profile, fans=fans), dt.date(2026, 12, 29))
    kept = "fade" if note == FADES else "too loud"
    assert [m.text for m in page.messages if kept in m.text] != []
