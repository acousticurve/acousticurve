"""Every tunable number of the analysis, in one place."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Thresholds:
    """Starting values; the first real 5 % sweep is to check them."""

    tone_excess_db: float = 8.0
    """How far a peak must stand above the local noise floor to be a tone."""
    background_tone_excess_db: float = 6.0
    """The same for the background; lower, to recognise a faint room tone."""
    same_frequency_hz: float = 3.0
    constant_min_steps: int = 5
    """In a coarse sweep, tones of different origin meet by chance in a few steps."""
    same_speed: float = 0.02
    """Speeds that differ by a smaller share count as one: no fan holds it exactly."""
    follow_tolerance: float = 0.03
    """How far a tone may stray from exact proportion to fan speed."""
    follow_min_steps: int = 3
    bad_above_trend_db: float = 6.0
    background_margin_db: float = 3.0
    """A fan closer than this to the background cannot be told apart from it."""
    max_spread_db: float = 5.0
    """The most a recording may vary and still count as steady."""
    min_trend_steps: int = 5
    pulse_share: float = 0.6
    """How much of a tone's swelling must be regular for it to count as a pulse."""
    min_pulse_depth_db: float = 3.0
