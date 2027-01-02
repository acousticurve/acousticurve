"""The site made of these pages, set up as LedFx's docs are.

Build it with: uv run --isolated --only-group docs sphinx-build -W docs docs/_build/html
"""

import tomllib
from pathlib import Path
from typing import ClassVar, override

from docutils import nodes
from sphinx.application import Sphinx
from sphinx.transforms import SphinxTransform

_DOCS = Path(__file__).parent
_PROJECT = tomllib.loads((_DOCS.parent / "pyproject.toml").read_text("utf-8"))
_REPOSITORY = "https://github.com/acousticurve/acousticurve"

project = "AcoustiCurve"
copyright = "2026, the AcoustiCurve contributors"
release = version = _PROJECT["project"]["version"]

extensions = [
    "myst_parser",
    "sphinx.ext.githubpages",
    "sphinx_copybutton",
    "sphinx_design",
]
exclude_patterns = ["_build", "superpowers"]
nitpicky = True
myst_heading_anchors = 3

html_theme = "furo"
html_title = project
html_baseurl = "https://acousticurve.github.io/acousticurve/"
html_favicon = "../src/acousticurve/ui/acousticurve.ico"
html_static_path = ["_static"]
html_copy_source = False
html_show_sphinx = False

# The colours of the app: src/acousticurve/ui/qml/Theme.qml has them with these names.
_LIGHT = {
    "canvas": "#F5F8F8",
    "rail": "#E8EEEE",
    "surface": "#FFFFFF",
    "raised": "#EDF2F2",
    "ink": "#132024",
    "ink2": "#4A5A60",
    "ink3": "#5A696F",
    "line": "#D5DEE0",
    "accent": "#0B6675",
}
_DARK = {
    "canvas": "#12181A",
    "rail": "#0C1012",
    "surface": "#1A2225",
    "raised": "#242E32",
    "ink": "#EDF2F3",
    "ink2": "#A8B6BB",
    "ink3": "#8E9DA3",
    "line": "#2B373B",
    "accent": "#52C2D1",
}


def _furo_colours(app: dict[str, str]) -> dict[str, str]:
    """Furo's variables, with the colours of the app."""
    return {
        "font-stack": "'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif",
        "color-brand-primary": app["accent"],
        "color-brand-content": app["accent"],
        "color-brand-visited": app["accent"],
        "color-background-primary": app["canvas"],
        "color-background-secondary": app["rail"],
        "color-background-hover": app["raised"],
        "color-background-border": app["line"],
        "color-foreground-primary": app["ink"],
        "color-foreground-secondary": app["ink2"],
        "color-foreground-muted": app["ink3"],
        "color-foreground-border": app["ink3"],
        "color-card-background": app["surface"],
        "color-code-background": app["raised"],
        "color-code-foreground": app["ink"],
        "color-inline-code-background": app["raised"],
        "color-sidebar-link-text": app["ink"],
        "color-sidebar-link-text--top-level": app["ink"],
        "color-sidebar-item-background--hover": app["line"],
    }


html_theme_options = {
    "light_css_variables": _furo_colours(_LIGHT),
    "dark_css_variables": _furo_colours(_DARK),
    "light_logo": "symbol-light.svg",
    "dark_logo": "symbol-dark.svg",
    "source_repository": _REPOSITORY,
    "source_branch": "main",
    "source_directory": "docs/",
}


class DarkPictures(SphinxTransform):
    """A page names only the light picture, as GitHub shows one. The site has both."""

    default_priority: ClassVar[int] = 300

    @override
    def apply(self, **_: object) -> None:
        for light in list(self.document.findall(nodes.image)):
            file: str = light["uri"]
            if file.endswith("-light.webp"):
                dark = light.deepcopy()
                dark["uri"] = file.replace("-light.webp", "-dark.webp")
                light["classes"].append("only-light")
                dark["classes"].append("only-dark")
                light.parent.insert(light.parent.index(light) + 1, dark)


class NamesOfHeadings(SphinxTransform):
    """Headings have the same address as on GitHub and in the help of the app."""

    default_priority: ClassVar[int] = 900

    @override
    def apply(self, **_: object) -> None:
        for section in self.document.findall(nodes.section):
            name: str = section.get("slug", "")
            if name and name not in section["ids"]:
                section["ids"].insert(0, name)


def _link_to_the_repository(_: Sphinx, name: str, source: list[str]) -> None:
    """What a page links to that is not on the site is shown by GitHub."""
    if "/" not in name:
        files = f"]({_REPOSITORY}/blob/main/"
        text = source[0].replace("](superpowers/", f"{files}docs/superpowers/")
        source[0] = text.replace("](../", files)


def setup(app: Sphinx) -> None:
    # After the style sheet of sphinx-design, which has the default, 500
    app.add_css_file("css/custom.css", priority=900)
    app.add_transform(DarkPictures)
    app.add_transform(NamesOfHeadings)
    app.connect("source-read", _link_to_the_repository)
