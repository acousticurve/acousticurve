"""Checks that every link and picture of the built site leads somewhere inside it.

Run it with: python tests/check_site.py docs/_build/html
Sphinx checks the links between pages, but not what the theme and the cards make of it.
"""

import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import override
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self, file: Path) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: set[str] = set()
        self.without_words: list[str] = []
        """Pictures that a screen reader cannot tell."""
        self.feed(file.read_text("utf-8"))

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        self.ids |= {given[name] for name in ("id", "name") if name in given}
        self.links |= {given[name] for name in ("href", "src") if name in given}
        if tag == "img" and "alt" not in given:
            self.without_words.append(given.get("src", ""))


def faults(site: Path) -> list[str]:
    pages = {file.resolve(): Page(file) for file in site.rglob("*.html")}
    found: list[str] = []
    for file, page in pages.items():
        name = file.relative_to(site.resolve())
        found += [f"{name}: {picture} has no alt" for picture in page.without_words]
        for link in sorted(page.links):
            parts = urlsplit(link)
            if parts.scheme or parts.netloc:
                continue  # somebody else's page
            there = file.parent / unquote(parts.path) if parts.path else file
            there = there.resolve()
            if there.is_dir():
                there /= "index.html"
            heading = unquote(parts.fragment)
            known = pages[there].ids if there in pages else set[str]()
            if not there.is_file() or (heading and known and heading not in known):
                found.append(f"{name}: {link}")
    return found if pages else [f"{site} has no pages"]


if __name__ == "__main__":
    wrong = faults(Path(sys.argv[1]))
    print("\n".join(wrong) or "Every link leads somewhere.")
    sys.exit(bool(wrong))
