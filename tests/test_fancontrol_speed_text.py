"""What stands in the files that FanControl reads the speeds from."""

import pytest

from acousticurve.fancontrol.restore import speed


@pytest.mark.parametrize(
    ("percent", "written"), [(0, b"000"), (5, b"005"), (55, b"055"), (100, b"100")]
)
def test_every_language_reads_the_same_number(percent: float, written: bytes) -> None:
    # FanControl reads it in its own language: with a point, 055.0 was 100 % in German,
    # and no speed at all in French.
    assert speed(percent) == written


@pytest.mark.parametrize(
    ("percent", "written"),
    [(33.2, b"034"), (99.5, b"100"), (0.2, b"001"), (45.04, b"045"), (0.04, b"000")],
)
def test_a_part_of_a_percent_never_makes_a_fan_slower(
    percent: float, written: bytes
) -> None:
    assert speed(percent) == written


@pytest.mark.parametrize("percent", [-1, 100.5, float("nan")])
def test_what_is_no_percent_is_refused(percent: float) -> None:
    with pytest.raises(ValueError, match="not a percent"):
        speed(percent)
