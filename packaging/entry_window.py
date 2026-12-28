"""AcoustiCurve.exe: the window, without a console."""

import sys

from acousticurve.cli import main

# There is no Python in the package, so helpers are this program started again.
helper = sys.argv[1:2] in (["--watchdog"], ["--restore"], ["--load"])
sys.exit(main(sys.argv[1:] if helper else []))
