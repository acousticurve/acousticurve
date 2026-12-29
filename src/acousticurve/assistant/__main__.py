"""python -m acousticurve.assistant: the MCP server, without the window's libraries."""

import sys

from acousticurve.assistant.server import main

if __name__ == "__main__":
    sys.exit(main())
