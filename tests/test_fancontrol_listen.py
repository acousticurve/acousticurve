"""What the recorder hears, and that it costs FanControl nothing."""

import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import override

import pytest
from fake_fancontrol import CPU, EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.listen import own_names
from acousticurve.fancontrol.rpc import Sensor


class Helper:
    def stop(self) -> None: ...


class Listener:
    def __init__(self) -> None:
        self.on = True
        self.heard: list[Sequence[Sensor]] = []
        self.names: Mapping[str, str] = {}

    def hear(self, sensors: Sequence[Sensor]) -> None:
        self.heard.append(sensors)

    def name(self, names: Mapping[str, str]) -> None:
        self.names = names


class Counting(FakeFanControl):
    asked = 0

    @override
    def sensors(self) -> list[Sensor]:
        self.asked += 1
        found = super().sensors()
        self.asked -= 1  # the fake asks itself for the values
        return found

    @override
    def values(self, identifiers: Iterable[str]) -> dict[str, float | None]:
        self.asked += 1
        return super().values(identifiers)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


def start_helper(state_file: Path) -> Helper:
    assert state_file.exists()
    return Helper()


def linked(folder: Path, listener: Listener | None) -> tuple[Counting, FanControlLink]:
    fake = Counting(folder)
    made = FakeFanControl.with_config(folder)
    fake.config = made.config
    link = FanControlLink(
        *(fake, folder / "work", FakeStartup(), start_helper),
        listener=listener,
    )
    return fake, link


def test_one_question_serves_the_window_and_the_recorder(tmp_path: Path) -> None:
    listener = Listener()
    fake, link = linked(tmp_path, listener)
    link.fans()
    listener.heard.clear()
    fake.asked = 0
    readings = link.read()
    assert fake.asked == 1
    (heard,) = listener.heard
    assert {s.identifier for s in heard} >= {CPU, EXHAUST}
    listener.on = False
    assert link.read() == readings
    assert fake.asked == 2
    assert len(listener.heard) == 1


def test_a_test_asks_no_more_than_without_a_recorder(
    tmp_path: Path, clock: Clock
) -> None:
    asked: list[int] = []
    listener = Listener()
    for name, who in (("with", listener), ("without", None)):
        (tmp_path / name).mkdir()
        fake, link = linked(tmp_path / name, who)
        link.begin([EXHAUST], 100)
        listener.heard.clear()
        fake.asked = 0
        for _ in range(20):
            clock.now += 1
            link.read()
        asked.append(fake.asked)
        if who is not None:
            assert len(listener.heard) >= 15
        link.end()
    assert asked[0] <= asked[1] + 1


def test_the_names_come_before_the_first_sensors(tmp_path: Path) -> None:
    """Else what is recorded begins with FanControl's own names."""

    class Ordered(Listener):
        @override
        def hear(self, sensors: Sequence[Sensor]) -> None:
            super().hear(sensors)
            assert self.names

    listener = Ordered()
    _, link = linked(tmp_path, listener)
    link.fans()
    assert listener.heard


def test_a_new_name_is_noticed_while_it_listens(tmp_path: Path) -> None:
    listener = Listener()
    fake, link = linked(tmp_path, listener)
    link.fans()
    text = fake.config.read_text(encoding="utf-8-sig")
    old = listener.names[EXHAUST]
    fake.config.write_text(text.replace(f'"{old}"', '"My fan"'), encoding="utf-8-sig")
    os.utime(fake.config, ns=(1, 1))
    asked = fake.asked
    link.read()
    assert fake.asked == asked + 1
    assert listener.names[EXHAUST] == "My fan"
    fake.config.write_text("{ half of", encoding="utf-8")
    os.utime(fake.config, ns=(2, 2))
    link._name_again(listener)
    fake.config.unlink()
    link._name_again(listener)
    assert listener.names[EXHAUST] == "My fan"


def test_people_named_some_of_their_sensors() -> None:
    config = {
        "FanControl": {
            "Controls": [{"Identifier": "a", "NickName": "Rear"}],
            "FanSensors": [{"Identifier": "b", "NickName": ""}, {"NickName": "c"}],
            "TemperatureSensors": None,
        }
    }
    assert own_names(config) == {"a": "Rear"}


def test_the_recorder_learns_those_names(tmp_path: Path) -> None:
    listener = Listener()
    _, link = linked(tmp_path, listener)
    link.fans()
    assert listener.names[EXHAUST]
