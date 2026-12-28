import pytest

from acousticurve.units import TemperatureUnit, format_temperature, shows_fahrenheit


@pytest.mark.parametrize(
    ("celsius", "fahrenheit", "text"),
    [
        (45.4, False, "45 °C"),
        (45.0, True, "113 °F"),
        (-0.4, False, "0 °C"),
        (None, True, "no reading"),
    ],
)
def test_formats_a_celsius_value(
    celsius: float | None, fahrenheit: bool, text: str
) -> None:
    assert format_temperature(celsius, fahrenheit=fahrenheit) == text


@pytest.mark.parametrize(
    ("unit", "fancontrol", "expected"),
    [
        ("same", True, True),
        ("same", False, False),
        ("celsius", True, False),
        ("fahrenheit", False, True),
    ],
)
def test_the_setting_wins_over_fancontrol(
    unit: TemperatureUnit, fancontrol: bool, expected: bool
) -> None:
    assert shows_fahrenheit(unit, fancontrol=fancontrol) is expected
