"""The last step of a package: add licences and help, refuse what must not be in it.

Run by build.ps1 with the folder that PyInstaller made.
"""

import posixpath
import re
import shutil
import sys
from collections import Counter
from importlib.metadata import Distribution, PackagePath, distribution, version
from itertools import pairwise
from pathlib import Path, PurePath

from markdown_it import MarkdownIt
from markdown_it.token import Token
from packaging.requirements import Requirement
from PySide6.QtCore import qVersion

HERE = Path(__file__).parent
FANCONTROL = ("fancontrol", "grpc", "google.protobuf")
"""How the files begin that only FanControl's own licence covers."""
OUR_FILES = "https://github.com/acousticurve/acousticurve/blob/main/"
"""Where a link leads whose file is not in the package."""


def main(package: Path) -> int:
    foreign = [
        str(file.relative_to(package))
        for file in package.rglob("*.dll", case_sensitive=False)
        if file.name.lower().startswith(FANCONTROL)
    ]
    if foreign:
        print(f"FanControl's libraries must not be in the package: {foreign}")
        return 1
    write_licences(package / "licences")
    write_help(package / "docs")
    return 0


def write_licences(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE.parent / "LICENSE", folder / "GPL-3.0.txt")
    shutil.copyfile(HERE / "licences" / "LGPL-3.0.txt", folder / "LGPL-3.0.txt")
    notice = (HERE / "licences" / "NOTICE.txt").read_text(encoding="utf-8")
    qt = qVersion()
    (folder / "NOTICE.txt").write_text(
        notice.format(
            qt=qt,
            qt_minor=qt.rpartition(".")[0],
            pyside=version("pyside6-essentials"),
        ),
        encoding="utf-8",
    )
    python = next(
        file
        for place in (sys.base_prefix, Path(shutil.__file__).parent)
        if (file := Path(place) / "LICENSE.txt").exists()
    )
    copy(python, folder / "libraries" / "Python" / python.name)
    for library in libraries("acousticurve", set()):
        for file in licences_of(library):
            copy(
                Path(str(file.locate())),
                folder / "libraries" / library.name / without_info(file),
            )


def licences_of(library: Distribution) -> list[PackagePath]:
    """Where they should be, or if there are none, wherever they are."""
    files = library.files or []
    found = [file for file in files if is_licence(file)]
    if not found:  # as with pywin32
        found = [
            f for f in files if re.search("licen[cs]e|copying", f.name, re.IGNORECASE)
        ]
    # Qt's are above; its own packages name only the one that costs money.
    return [file for file in found if "Qt-Commercial" not in file.name]


def without_info(file: PurePath) -> PurePath:
    return file.relative_to(file.parts[0]) if is_licence(file) else file


def is_licence(file: PurePath) -> bool:
    return ".dist-info" in file.parts[0] and (
        "licenses" in file.parts or "licen" in file.name.lower()
    )


def write_help(folder: Path) -> None:
    """As HTML, because most PCs have nothing that opens a Markdown file."""
    folder.mkdir(parents=True, exist_ok=True)
    frame = (HERE / "help.html").read_text(encoding="utf-8")
    markdown = MarkdownIt("commonmark").enable("table")
    files = list((HERE.parent / "docs").glob("*.md"))
    packed = {file.name for file in files}
    for file in files:
        text = file.read_text(encoding="utf-8")
        title = text.partition("\n")[0].removeprefix("# ")
        tokens = without_pictures(markdown.parse(text))
        name_headings(tokens)
        for token in tokens:
            for part in token.children or []:
                if part.type == "link_open":
                    part.attrSet("href", in_package(str(part.attrGet("href")), packed))
        body = markdown.renderer.render(tokens, markdown.options, {})
        page = frame.replace("TITLE", title).replace("BODY", body)
        (folder / f"{file.stem}.html").write_text(page, encoding="utf-8")


def without_pictures(tokens: list[Token]) -> list[Token]:
    """They show the app, which people have open here, and would make the zip larger."""
    alone = {
        number
        for number, token in enumerate(tokens)
        if token.children and all(part.type == "image" for part in token.children)
    }  # each in a paragraph of its own
    return [
        token
        for number, token in enumerate(tokens)
        if not alone & {number - 1, number, number + 1}
    ]


def name_headings(tokens: list[Token]) -> None:
    """Give each heading the id that GitHub gives it, so that links to it work."""
    seen: Counter[str] = Counter()
    for heading, inside in pairwise(tokens):
        if heading.type == "heading_open":
            words = "".join(part.content for part in inside.children or [])
            name = re.sub(r"[^\w\- ]", "", words.lower()).replace(" ", "-")
            heading.attrSet("id", f"{name}-{seen[name]}" if seen[name] else name)
            seen[name] += 1


def in_package(link: str, packed: set[str]) -> str:
    """Where a link of a page in docs/ leads from the same page in the package."""
    file, mark, heading = link.partition("#")
    if not file or ":" in file:  # a heading of the same page, or a website
        return link
    if file in packed:
        return file.removesuffix(".md") + ".html" + mark + heading
    return OUR_FILES + posixpath.normpath(f"docs/{file}") + mark + heading


def libraries(
    name: str, seen: set[str], extras: frozenset[str] = frozenset()
) -> list[Distribution]:
    """What this one needs to run, and what that needs, and so on. extras: of its own
    options, those that are used, as "crypto" in pyjwt[crypto]."""
    found: list[Distribution] = []
    for line in distribution(name).requires or []:
        needed = Requirement(line)
        used = [{"extra": extra} for extra in ("", *extras)]
        if needed.marker and not any(needed.marker.evaluate(one) for one in used):
            continue
        wanted = f"{needed.name} {sorted(needed.extras)}".lower()
        if wanted in seen:
            continue
        seen.add(wanted)
        found.append(distribution(needed.name))
        found += libraries(needed.name, seen, frozenset(needed.extras))
    return list({library.name: library for library in found}.values())


def copy(file: Path, to: Path) -> None:
    to.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, to)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
