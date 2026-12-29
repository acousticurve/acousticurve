"""acousticurve-cli.exe: the command line, and the MCP server for AI assistants."""

import io
import sys

if sys.argv[1:2] == ["mcp"]:
    # Before the command line, which takes seconds to import. An assistant starts this
    # with every session and waits for it.
    from acousticurve.assistant.server import main as serve

    sys.exit(serve(sys.argv[2:]))

from acousticurve.cli import main

if isinstance(sys.stdout, io.TextIOWrapper):
    # Written to a file, Windows' old encodings lack letters that names may have.
    sys.stdout.reconfigure(errors="replace")
sys.exit(main())
