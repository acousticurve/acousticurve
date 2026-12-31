"""What a limit means: under full load, a part may settle at it.

So whatever protects a part begins above its limit, in the test and in the new curves.
All of it is in effect before a part gets to its maximum, as no limit can be closer to a
known one than 5 degrees. These are degrees above a limit.
"""

FITS_C = 0.5
"""A part that settles this much higher is still at its limit, as no measurement is any
more exact."""
FASTER_FROM_C = 1.0
"""FanControl's overheat protection in the cooling test begins to speed the fans up."""
TOO_WARM_C = 1.5
"""The cooling test ends a step if a part is this warm on average. Until here, that
protection asks for less than the slowest speed that a fan is tested at."""
FULL_SPEED_C = 3.0
"""Every fan is at 100% in the test, and with the new curves those that may cool it."""
AT_ONCE_C = 4.0
"""Two readings in a row are enough for the cooling test to act."""
ALL_FANS_FROM_C, ALL_FANS_C = 4.0, 5.0
"""If that was not enough, the new curves speed up all other fans between these."""
