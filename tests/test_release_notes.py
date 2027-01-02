import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
NOTES = sorted((ROOT / "docs/release-notes").glob("*.md"))


def for_the_page(file: Path) -> str:
    """As the workflow calls it."""
    script = ROOT / "packaging/notes.py"
    done = subprocess.run(
        [sys.executable, script, file], check=True, capture_output=True
    )
    return done.stdout.decode().replace("\r\n", "\n")


def test_only_the_line_ends_within_a_paragraph_go(tmp_path: Path) -> None:
    """GitHub's page of a release shows each of them as a new line."""
    file = tmp_path / "1.0.0.md"
    file.write_text(
        "# AcoustiCurve 1.0.0\n\nTwo lines\nof text.\n\n## New\n\n- One\n  point:\n"
        "  <https://example.org>.\n- Another\n\n| a | b |\n| - | - |\n\n"
        "```\nuv run\nuv lock\n```\nThe end.\n",
        encoding="utf-8",
    )
    assert for_the_page(file) == (
        "Two lines of text.\n\n## New\n\n- One point: <https://example.org>.\n"
        "- Another\n\n"
        "| a | b |\n| - | - |\n\n```\nuv run\nuv lock\n```\nThe end.\n"
    )


@pytest.mark.parametrize("file", NOTES, ids=lambda file: file.stem)
def test_no_word_of_our_notes_is_lost(file: Path) -> None:
    title, _, rest = file.read_text(encoding="utf-8").partition("\n")
    assert title.startswith("# ")
    page = for_the_page(file)
    assert page.split() == rest.split()
    assert not re.search(r"[a-z,]\n *[a-z]", page)
