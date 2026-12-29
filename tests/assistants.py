"""An assistant at the desk of the demo, for tests."""

from collections.abc import Mapping

import pytest

from acousticurve.assistant.desk import Desk
from acousticurve.assistant.protocol import Ask, Call, RefusedError
from acousticurve.ui.session import Session


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def let_in(session: Session) -> Clock:
    """Turns the setting on. The clock is only that of the requests."""
    clock = Clock()
    session.desk = Desk(session, clock)
    session.choose_assistants(True)
    return clock


def ask(session: Session, what: Ask, **given: object) -> Mapping[str, object]:
    return session.desk.answer(Call(1, what, given, "Some client"))


def refused(session: Session, what: Ask, **given: object) -> str:
    with pytest.raises(RefusedError) as why:
        ask(session, what, **given)
    return str(why.value)


def number_of_request(session: Session) -> int:
    request = session.desk.shown().request
    assert request is not None
    return request.number


def accept(session: Session) -> None:
    """As a person does: look at it, then press the button."""
    number = number_of_request(session)
    session.desk.show_request()
    session.desk.accept(number)
