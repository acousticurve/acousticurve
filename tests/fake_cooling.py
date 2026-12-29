"""The cooling test's side of the window's services, for tests that do not use it."""

from pathlib import Path

from acousticurve.ui.demo_cooling import DemoCooling, DemoHeat, cooling_services
from acousticurve.ui.services import CoolingServices


def no_cooling() -> CoolingServices:
    """Nothing is saved, as nothing runs."""
    pc = DemoCooling(DemoHeat(lambda: 0.0), lambda seconds: None)
    return cooling_services(pc, Path())
