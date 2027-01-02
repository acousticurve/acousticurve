"""The notes of a release, as its page on GitHub needs them: notes.py FILE > NOTES

GitHub shows each line end there as a new line, and the title above them itself.
"""

import re
import sys
from pathlib import Path

_STARTS = re.compile(r"(#{1,6} |[-*+] |\d+[.)] |\||> |```)")
"""Something that begins on a line of its own."""


def for_release_page(notes: str) -> str:
    lines: list[str] = []
    joins = code = False
    for line in notes.splitlines():
        text = line.strip()
        fence = text.startswith("```")
        if joins and text and not code and not _STARTS.match(text):
            lines[-1] += f" {text}"
            continue
        code ^= fence
        joins = bool(text) and not code and not fence and text[0] not in "#|"
        lines.append(line)
    if lines and lines[0].startswith("# "):
        del lines[0]
    return "\n".join(lines).strip() + "\n"


if __name__ == "__main__":
    notes = Path(sys.argv[1]).read_text(encoding="utf-8")
    sys.stdout.buffer.write(for_release_page(notes).encode())
