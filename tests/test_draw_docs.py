from dataclasses import replace

import pytest
from draw_docs import LIST, PictureError, find, listed, shown
from PySide6.QtGui import QGuiApplication

PICTURES = listed()


@pytest.mark.parametrize("state", sorted({one.state for one in PICTURES}))
def test_every_block_of_the_list_is_in_the_window(
    application: QGuiApplication, state: str
) -> None:
    """Only its name counts. What it says may change freely."""
    pictures = [one for one in PICTURES if one.state == state]
    for picture, window, _ in shown(application, pictures):
        block = find(window.view, picture)
        assert min(block.width(), block.height()) > 20


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"block": "fans.nothing"}, "fans.nothing"),
        ({"page": "nowhere"}, "nowhere"),
        ({"state": "nothing"}, "nothing"),
        ({"page": "start"}, "fans.list"),
    ],
)
def test_a_block_that_is_not_there_is_named(
    application: QGuiApplication, change: dict[str, str], said: str
) -> None:
    picture = next(one for one in PICTURES if one.block == "fans.list")
    picture = replace(
        picture,
        state=change.get("state", picture.state),
        page=change.get("page", picture.page),
        block=change.get("block", picture.block),
    )
    with pytest.raises(PictureError, match=said):
        for one, window, _ in shown(application, [picture]):
            find(window.view, one)


def test_the_folder_has_the_pictures_of_the_list_and_no_others() -> None:
    wanted = {one.file(colours) for one in PICTURES for colours in one.colours}
    assert {*LIST.parent.glob("*.*")} - {LIST} == wanted
