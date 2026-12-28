from dataclasses import replace

import pytest

from acousticurve.measure.heat_history import HeatHistory, HeatPhase, PartHeat
from acousticurve.ui.heat_chart import NO_READING, heat_chart, spoken_now, spoken_whole
from acousticurve.ui.pages import HeatBand, HeatKey, HeatLine

HISTORY = HeatHistory(
    (0, 60, 120, 180, 240),
    (
        PartHeat("CPU", 75, (45, 50, 62, 71.4, 52)),
        PartHeat("Graphics", 70, (None,) * 5),
        PartHeat("Memory", 60, (40, 41, None, 42, None)),
    ),
    (
        HeatPhase("full speed", 5, 60),
        HeatPhase("off", 60, 90),
        HeatPhase("fan", 90, 210, "Exhaust"),
        HeatPhase("full speed", 210, 240),
    ),
)
KEY = (
    HeatKey("full speed", "All ticked fans at full speed"),
    HeatKey("off", "Ticked fans off"),
    HeatKey("fan", "With a name: that fan is listened to"),
)


def test_one_line_for_each_part_that_was_read() -> None:
    chart = heat_chart(HISTORY, fahrenheit=False)
    assert chart.minutes == (0, 1, 2, 3, 4)
    assert chart.lines == (
        HeatLine("CPU", "52 °C", (45, 50, 62, 71.4, 52)),
        HeatLine("Memory", "no reading", (40, 41, None, 42, None)),
    )
    assert (chart.speeds_up_from, chart.limits) == (75, (30, 90))
    assert (chart.levels, chart.unit) == ((30, 40, 50, 60, 70, 80, 90), "°C")


def test_a_band_for_each_phase() -> None:
    chart = heat_chart(HISTORY, fahrenheit=False)
    assert chart.bands == (
        HeatBand("full speed", 5 / 60, 1, "All ticked fans at full speed"),
        HeatBand("off", 1, 1.5, "Ticked fans off"),
        HeatBand("fan", 1.5, 3.5, "Exhaust"),
        HeatBand("full speed", 3.5, 4, "All ticked fans at full speed"),
    )
    assert (chart.key, chart.present) == (KEY, "")


def test_in_fahrenheit() -> None:
    chart = heat_chart(HISTORY, fahrenheit=True)
    cpu = chart.lines[0]
    assert (cpu.reading, cpu.values[:2]) == ("126 °F", (113, 122))
    assert chart.speeds_up_from == 167
    assert (chart.limits, chart.unit) == ((100, 200), "°F")
    assert "126 °F" in spoken_now(HISTORY, fahrenheit=True)


def test_while_it_runs_the_present_phase_is_named_and_there_is_room_to_grow() -> None:
    chart = heat_chart(HISTORY, fahrenheit=False, live=True, going=True)
    assert chart.present == "All ticked fans at full speed"
    assert (chart.until, chart.times) == (5, (0, 1, 2, 3, 4, 5))
    listening = replace(HISTORY, phases=HISTORY.phases[:3])
    assert (
        heat_chart(listening, fahrenheit=False, live=True, going=True).present
        == "Exhaust"
    )
    ending = heat_chart(HISTORY, fahrenheit=False, live=True, going=False)
    assert (ending.present, ending.until) == ("", 5)


@pytest.mark.parametrize(
    ("seconds", "live", "until", "times"),
    [
        (12, False, 0.2, (0,)),
        (27 * 60, False, 27, (0, 5, 10, 15, 20, 25)),
        (27 * 60, True, 30, (0, 5, 10, 15, 20, 25, 30)),
        (3600, False, 60, (0, 10, 20, 30, 40, 50, 60)),
        (10 * 3600, True, 600, (0, 120, 240, 360, 480, 600)),
    ],
)
def test_the_time_below(
    seconds: float, live: bool, until: float, times: tuple[float, ...]
) -> None:
    history = replace(HISTORY, at_s=(0, 1, 2, 3, seconds), phases=())
    chart = heat_chart(history, fahrenheit=False, live=live)
    assert (chart.until, chart.times) == (until, times)


def test_what_does_not_always_happen_is_in_the_key_when_it_did() -> None:
    phases = (HeatPhase("slow", 0, 60), HeatPhase("break", 60, 60))
    history = replace(HISTORY, phases=phases, guards_s=(90,))
    chart = heat_chart(history, fahrenheit=False)
    assert [b.kind for b in chart.bands] == ["off", "break"]
    assert chart.guards == (1.5,)
    assert chart.key == (
        KEY[0],
        HeatKey("off", "Ticked fans off or slow"),
        KEY[2],
        HeatKey("guard", "Too warm: a guard sped the fans up"),
        HeatKey("break", "The test went on later"),
    )


def test_without_any_reading_there_is_no_chart() -> None:
    nothing = HeatHistory((), (PartHeat("CPU", 75, ()),))
    assert heat_chart(nothing, fahrenheit=False) is NO_READING
    asleep = HeatHistory((0,), (PartHeat("Graphics", 70, (None,)),))
    assert heat_chart(asleep, fahrenheit=False) is NO_READING
    assert NO_READING.lines == ()


def test_without_the_processor_nothing_says_where_its_guard_starts() -> None:
    history = replace(HISTORY, parts=HISTORY.parts[2:])
    chart = heat_chart(history, fahrenheit=False)
    assert (chart.speeds_up_from, chart.limits) == (None, (30, 50))


def test_a_screen_reader_says_the_phase_and_the_readings() -> None:
    assert spoken_now(HISTORY, fahrenheit=False) == (
        "Temperatures. Now: all ticked fans at full speed. CPU 52 °C, "
        "Memory no reading."
    )
    listening = replace(HISTORY, phases=HISTORY.phases[:3])
    assert "Now: listening to Exhaust. CPU" in spoken_now(listening, fahrenheit=False)
    before = replace(HISTORY, phases=())
    assert spoken_now(before, fahrenheit=False).startswith("Temperatures. CPU 52 °C")


def test_a_screen_reader_says_what_the_whole_chart_shows() -> None:
    assert spoken_whole(HISTORY, fahrenheit=False) == (
        "Temperatures during the test, 4 minutes. The chart shows CPU at 45 to 71 °C, "
        "Memory at 40 to 42 °C."
    )
    steady = replace(HISTORY, parts=(PartHeat("Drive", 70, (47, 47.2)),))
    assert spoken_whole(steady, fahrenheit=False).endswith("shows Drive at 47 °C.")
    guarded = replace(HISTORY, guards_s=(90, 100))
    assert spoken_whole(guarded, fahrenheit=False).endswith(
        "A guard sped the fans up 2 times, because a part got too warm."
    )
