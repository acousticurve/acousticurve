"""acousticurve-cli.exe: the command line."""

import io
import sys

from acousticurve.cli import main

if isinstance(sys.stdout, io.TextIOWrapper):
    # Written to a file, Windows' old encodings lack letters that names may have.
    sys.stdout.reconfigure(errors="replace")
sys.exit(main())
