"""AcoustiCurve safety helper.exe: gives the fans back when the app cannot.

A program of its own, so that Task Manager shows it under its own name.
"""

import sys

from acousticurve.fancontrol import watchdog

match sys.argv[1:]:
    case ["--launch", *rest]:
        sys.exit(watchdog.launch(rest))
    case ["--watchdog", *rest]:
        sys.exit(watchdog.main(rest))
    case _:  # AcoustiCurve starts it; by itself it has nothing to do
        sys.exit(2)
