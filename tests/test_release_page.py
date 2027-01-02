from pathlib import Path

import pytest

from acousticurve.ui import desktop


@pytest.mark.parametrize(
    "page",
    [
        "https://github.com/acousticurve/acousticurve/releases/../../../other/app",
        "https://github.com/acousticurve/acousticurve/releases/%2e%2e/%2e%2e/x",
        "https://github.com/acousticurve/acousticurve/releases/download/v1/x.exe",
        "https://github.com/acousticurve/acousticurve/releases/tag/v1.0.0?a=b",
    ],
)
def test_only_the_page_of_a_release_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: str
) -> None:
    opened: list[str] = []

    class Services:
        @staticmethod
        def openUrl(url: desktop.QUrl) -> None:  # noqa: N802
            opened.append(url.toString())

    monkeypatch.setattr(desktop, "QDesktopServices", Services)
    shown = desktop.Desktop(tmp_path)
    shown.show_release(page)
    assert opened == []
    good = "https://github.com/acousticurve/acousticurve/releases/tag/v1.0.0"
    shown.show_release(good)
    assert opened == [good]
