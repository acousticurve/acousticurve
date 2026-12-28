"""AcoustiCurve.exe: the window, without a console."""

import sys

from acousticurve.cli import main

# There is no Python in the package, so the watchdog is this program started again.
watchdog = sys.argv[1:2] == ["--watchdog"]
sys.exit(main(sys.argv[1:] if watchdog else []))
