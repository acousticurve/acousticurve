"""The pages as GitHub shows them. check_site.py looks at the site made of them."""

import re
import runpy
from pathlib import Path
from urllib.parse import unquote

import pytest
from draw_docs import listed
from markdown_it import MarkdownIt

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
PAGES = [ROOT / "README.md", *sorted(DOCS.glob("*.md"))]
PAGES += sorted((DOCS / "release-notes").glob("*.md"))
_LINK = re.compile(r'\]\(<?([^)>\s]+)|(?:src|srcset)="([^"]+)"')


def headings(page: Path) -> set[str]:
    """What a link to a heading of this page can end with."""
    finish = runpy.run_path(str(ROOT / "packaging" / "finish.py"))
    tokens = MarkdownIt("commonmark").parse(page.read_text("utf-8"))
    finish["name_headings"](tokens)
    return {
        str(token.attrGet("id")) for token in tokens if token.type == "heading_open"
    }


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_links_lead_somewhere(page: Path) -> None:
    dead: list[str] = []
    for markdown, html in _LINK.findall(page.read_text("utf-8")):
        link: str = markdown or html
        if re.match(r"https?:", link):
            continue  # somebody else's page
        file, _, heading = link.partition("#")
        there = page.parent / unquote(file) if file else page
        if not there.is_file() or (heading and heading not in headings(there)):
            dead.append(link)
    assert not dead


def test_every_picture_is_shown_and_has_words() -> None:
    shown: set[str] = set()
    for page in [*PAGES, DOCS / "index.rst"]:
        text = page.read_text("utf-8")
        shown |= set(re.findall(r"pictures/([\w-]+)-(?:light|dark)\.webp", text))
        assert "![](" not in text
        assert text.count("<img ") == len(re.findall(r'<img [^>]*alt="[^"]+"', text))
    assert shown == {picture.name for picture in listed()}


def test_every_page_is_on_the_site() -> None:
    index = (DOCS / "index.rst").read_text("utf-8")
    listed_there = set(re.findall(r"^   ([\w.-]+)$", index, re.MULTILINE))
    assert {page.stem for page in DOCS.glob("*.md")} == listed_there
