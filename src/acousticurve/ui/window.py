"""Stands in for the real window, which is built on the branch ui-qt."""

from .pages import Pages
from .services import Services


def run_window(services: Services) -> int:
    raise NotImplementedError("The window is on the branch ui-qt.")


def show_pages(pages: Pages) -> int:
    raise NotImplementedError("The window is on the branch ui-qt.")
