"""internal-safety-helper.exe: gives the fans back when the app cannot.

A program of its own, so that Task Manager shows it under its own name.
"""

import sys

from acousticurve.fancontrol import watchdog

match sys.argv[1:]:
    case ["--launch", *rest]:
        sys.exit(watchdog.launch(rest))
    case ["--watchdog", *rest]:
        sys.exit(watchdog.main(rest))
    case []:  # somebody opened it
        watchdog.show_message(
            "This program is a part of AcoustiCurve, which starts it during a test. "
            "You don't need to open it. Open AcoustiCurve.exe instead."
        )
        sys.exit(2)
    case _:
        sys.exit(2)
