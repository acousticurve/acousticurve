"""What people paste to tell their assistant about AcoustiCurve."""

import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

_NAME = "acousticurve"
_QUOTES = re.compile("(['\u2018\u2019\u201a\u201b])")
"""PowerShell takes each of these for the end of a text in single quotes."""


def server_command(folder: Path) -> tuple[str, ...]:
    """How to start the MCP server of this copy of the app. folder: with its data."""
    if getattr(sys, "frozen", False):
        # The window's own program has no console, and so no stdin and stdout.
        program = Path(sys.executable).with_name("internal-cli.exe")
        return str(program), "mcp"
    place = str(folder.resolve())
    # Without -P, Python would import from the folder that the assistant works in, and a
    # project there could have a module with the name of one that we use.
    return sys.executable, "-P", "-m", "acousticurve.assistant", "--data", place


def for_claude_code(command: Sequence[str]) -> str:
    """For PowerShell. In single quotes nothing has a meaning but the quotes, so a
    folder can have any name; in double quotes a $ would not survive."""
    words = [_quoted(word) for word in command]
    # PowerShell drops a "--" before it starts some programs, so only where an argument
    # would else be taken for one of Claude Code's.
    rest = ["--"] if any(word.startswith("-") for word in command) else []
    return " ".join(["claude mcp add --scope user", _NAME, *rest, *words])


def for_others(command: Sequence[str]) -> str:
    """The JSON that Claude Desktop, Cursor and most other assistants read."""
    program, *arguments = command
    server = {"command": program, "args": arguments}
    return json.dumps({"mcpServers": {_NAME: server}}, ensure_ascii=False, indent=2)


def _quoted(word: str) -> str:
    # Not with a backslash: bash, which many use in WSL, would drop it without a word.
    if re.fullmatch(r"[\w./:-]+", word, re.ASCII):
        return word
    return f"'{_QUOTES.sub(r'\1\1', word)}'"
