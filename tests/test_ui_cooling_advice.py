"""What people can do about a part that came too close to its limit."""

from collections.abc import Mapping
from dataclasses import replace

import pytest
from cooling_results import CPU, GPU, LIMITS, WHOLE

from acousticurve.fancontrol.model import Temperature
from acousticurve.ui.cooling_advice import can_rise, too_close, unconfirmed_advice

CPU_NAME, GPU_NAME = "CPU Package", "GPU Core"
VRM = "/lpc/x/temperature/3"
FOUND = [
    Temperature(CPU, CPU_NAME, 90),
    Temperature(GPU, GPU_NAME, 85),
    Temperature(VRM, "VRM", 80),
]
"""So the page allows 85 and 80 °C, and any limit up to 97 °C for the VRM."""
CLOSE = "{} got above its limit with every tested fan at full speed."


@pytest.mark.parametrize(
    ("name", "limits", "can"),
    [
        (CPU_NAME, LIMITS, False),
        (CPU_NAME, {**LIMITS, CPU: 84.0}, True),
        (CPU_NAME, {**LIMITS, GPU: 60.0}, False),
        (GPU_NAME, {**LIMITS, GPU: 60.0}, True),
        ("VRM", {**LIMITS, VRM: 60.0}, True),
        ("Something else", {**LIMITS, GPU: 60.0}, None),
        ("Something else", LIMITS, False),
    ],
)
def test_a_limit_can_only_rise_up_to_what_the_page_allows(
    name: str, limits: Mapping[str, float], can: bool | None
) -> None:
    names = {**WHOLE.names, VRM: "VRM"}
    assert can_rise(too_close(CLOSE.format(name), names), limits, FOUND) is can


def test_the_words_of_an_older_version_are_known_too() -> None:
    note = "The new speeds are not confirmed: with them, GPU Core still came too "
    text = f"{note}close to its limit under load."
    assert too_close(text, WHOLE.names) == (GPU,)


def test_without_fancontrol_nobody_knows_how_high_a_limit_can_be() -> None:
    assert can_rise((CPU,), LIMITS, ()) is None


def test_the_longest_name_is_the_one_that_is_meant() -> None:
    names = {"a": "CPU", "b": "CPU Package", "c": "GPU"}
    assert too_close(CLOSE.format("CPU Package"), names) == ("b",)
    assert too_close(CLOSE.format("CPU"), names) == ("a",)
    assert too_close("The GPU load did not start.", names) is None


def test_a_part_that_no_limit_can_help_says_how_hot_it_gets_at_full_speed() -> None:
    note = (
        "The new speeds are not confirmed: with them, CPU Package still got above "
        "its limit under load."
    )
    failed = replace(WHOLE, notes=[note])
    text = unconfirmed_advice(failed, FOUND, fahrenheit=False)
    assert "With all fans at 100%, it reached 70 °C. Its limit is 85 °C." in text
    assert "cannot set its limit any higher" in text and "dust filters" in text
    assert "158 °F. Its limit is 185 °F" in unconfirmed_advice(
        failed, FOUND, fahrenheit=True
    )
    lower = replace(failed, limits={**LIMITS, CPU: 80.0})
    assert unconfirmed_advice(lower, FOUND, fahrenheit=False) == (
        "Set a higher limit if the part allows it, then check again."
    )
