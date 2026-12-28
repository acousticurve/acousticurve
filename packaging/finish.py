"""The last step of a package: add licences and help, refuse what must not be in it.

Run by build.ps1 with the folder that PyInstaller made.
"""

import shutil
import sys
from importlib.metadata import Distribution, distribution, version
from pathlib import Path, PurePath

from markdown_it import MarkdownIt
from packaging.requirements import Requirement
from PySide6.QtCore import qVersion

HERE = Path(__file__).parent
FANCONTROL = ("fancontrol", "grpc", "google.protobuf")
"""How the files begin that only FanControl's own licence covers."""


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
        for file in library.files or []:
            # Qt's are above; its own packages name only the one that costs money.
            if is_licence(file) and "Qt-Commercial" not in file.name:
                inside = file.relative_to(file.parts[0])
                copy(
                    Path(str(file.locate())),
                    folder / "libraries" / library.name / inside,
                )


def is_licence(file: PurePath) -> bool:
    return ".dist-info" in file.parts[0] and (
        "licenses" in file.parts or "licen" in file.name.lower()
    )


def write_help(folder: Path) -> None:
    """As HTML, because most PCs have nothing that opens a Markdown file."""
    folder.mkdir(parents=True, exist_ok=True)
    frame = (HERE / "help.html").read_text(encoding="utf-8")
    for file in (HERE.parent / "docs").glob("*.md"):
        text = file.read_text(encoding="utf-8")
        title = text.partition("\n")[0].removeprefix("# ")
        body = MarkdownIt("commonmark").enable("table").render(text)
        page = frame.replace("TITLE", title).replace("BODY", body)
        (folder / f"{file.stem}.html").write_text(page, encoding="utf-8")


def libraries(name: str, seen: set[str]) -> list[Distribution]:
    """What this one needs to run, and what that needs, and so on."""
    found: list[Distribution] = []
    for line in distribution(name).requires or []:
        needed = Requirement(line)
        if needed.name in seen or (needed.marker and not needed.marker.evaluate()):
            continue
        seen.add(needed.name)
        found += [distribution(needed.name), *libraries(needed.name, seen)]
    return found


def copy(file: Path, to: Path) -> None:
    to.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, to)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
