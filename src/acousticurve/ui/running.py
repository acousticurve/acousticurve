"""A sound test while it runs: what happens now, what is done, and how long it takes."""

import math
from collections.abc import Callable, Mapping

from ..fancontrol.model import Readings
from ..measure.model import Heard, Progress, SoundTestPlan
from ..measure.soundtest import fan_seconds, start_seconds
from .pages import Bar, FanInTest, Message, PartOfTest, Strip
from .results import LEAST_TOP_DB, fan_strip, judge, loudest_db, quiet_room_db

_ROOM_UNITS = 3
"""What the progress counts before the first fan: the microphone twice, the room."""
_TRUST_PLAN_S = 180.0
"""The plan's word counts for as much as this long measured."""


class RunningTest:
    def __init__(
        self, plan: SoundTestPlan, names: Mapping[str, str], clock: Callable[[], float]
    ) -> None:
        """names: of the fans, by identifier."""
        self._plan = plan
        self._names = names
        self._clock = clock
        self._fans = plan.still_to_test
        self._units = 1 + len(plan.percents)
        """What the progress counts for each fan: the background and every speed."""
        self._now: Progress | None = None
        self._heard: dict[str, dict[float, Heard]] = {f: {} for f in self._fans}
        self._profile = None if plan.earlier is None else plan.earlier.profile
        self._fans_since: float | None = None
        self._ends_at: float | None = None
        self._minutes: int | None = None

    def add(self, progress: Progress) -> None:
        self._now = progress
        if progress.fan is not None and progress.heard is not None:
            self._heard[progress.fan][progress.heard.percent] = progress.heard
        if progress.result is not None:
            self._profile = progress.result.profile
        self._estimate(progress.done - _ROOM_UNITS)

    @property
    def title(self) -> str:
        return "Starting" if self._now is None else self._now.message

    @property
    def text(self) -> str:
        now = self._now
        if now is None or now.detail or now.fan is None:
            return "" if now is None else now.detail
        place = self._fans.index(now.fan) + 1
        return f"Fan {place} of {len(self._fans)}. It gets loud at times."

    @property
    def finished(self) -> int:
        """How many fans, without those of an earlier part."""
        if self._profile is None:
            return 0
        return sum(fan.identifier in self._fans for fan in self._profile.fans)

    def minutes_left(self) -> int | None:
        """None until the first fan's turn. It never goes up."""
        if self._ends_at is None:
            return None
        left = max(1, math.ceil((self._ends_at - self._clock()) / 60))
        self._minutes = min(left, self._minutes or left)
        return self._minutes

    def parts(self) -> tuple[PartOfTest, ...]:
        room_s, fan_s = start_seconds(self._plan), fan_seconds(self._plan)
        total_s = room_s + fan_s * len(self._fans)
        done = 0 if self._now is None else self._now.done
        room = PartOfTest(
            "Room", room_s / total_s, min(done / _ROOM_UNITS, 1.0), done < _ROOM_UNITS
        )
        current = None if self._now is None else self._now.fan
        return (
            room,
            *(
                PartOfTest(
                    self._names[fan],
                    fan_s / total_s,
                    min(max((done - _ROOM_UNITS) / self._units - i, 0.0), 1.0),
                    fan == current,
                )
                for i, fan in enumerate(self._fans)
            ),
        )

    def fans(self, readings: Readings | None) -> tuple[FanInTest, ...]:
        return tuple(self._fan(fan, readings) for fan in self._plan.fans)

    def _estimate(self, done: int) -> None:
        """done: units of the fans' part."""
        if done < 0 or (done == 0 and self._now is not None and self._now.fan is None):
            return
        now = self._clock()
        if self._fans_since is None:
            self._fans_since = now
        unit_s = fan_seconds(self._plan) / self._units
        left_s = (len(self._fans) * self._units - done) * unit_s
        measured_s = now - self._fans_since
        pace = (measured_s + _TRUST_PLAN_S) / (done * unit_s + _TRUST_PLAN_S)
        self._ends_at = now + left_s * pace

    def _fan(self, fan: str, readings: Readings | None) -> FanInTest:
        name = self._names[fan]
        top_db = self._top_db()
        if self._profile is not None:
            for result in self._profile.fans:
                if result.identifier == fan:
                    judged = judge(result)
                    good = judged.verdict == "fine"
                    unknown = judged.verdict == "unknown"
                    mark = "good" if good else "unknown" if unknown else "problem"
                    strip = fan_strip(
                        result,
                        quiet_room_db(self._profile),
                        self._plan.percents,
                        top_db,
                    )
                    return FanInTest(name, Message(mark, "", judged.short), strip)
        now = self._now
        if now is None or now.fan != fan:
            waiting = Message("none", "", "Waiting")
            return FanInTest(name, waiting, self._strip(fan, None, top_db))
        return FanInTest(
            name,
            Message("none", "", _speed_text(now, readings)),
            self._strip(fan, now.percent, top_db),
        )

    def _strip(self, fan: str, measuring: float | None, top_db: float) -> Strip:
        heard = self._heard[fan]
        bars: list[Bar] = []
        for percent in self._plan.percents:
            found = heard.get(percent)
            if found is not None:
                state = "hidden" if found.at_background else "measured"
                bars.append(Bar(percent, max(found.above_room_db, 0) / top_db, state))
            else:
                state = "measuring" if percent == measuring else "waiting"
                bars.append(Bar(percent, 0.0, state))
        count = f"{len(heard)} of {len(bars)} speeds measured"
        return Strip(tuple(bars), f"{self._names[fan]}: {count}")

    def _top_db(self) -> float:
        heard = [h.above_room_db for fan in self._heard.values() for h in fan.values()]
        finished = LEAST_TOP_DB if self._profile is None else loudest_db(self._profile)
        return max([finished, *heard])


def _speed_text(now: Progress, readings: Readings | None) -> str:
    if now.percent is None or now.fan is None:
        return "Off, to hear everything else"
    rpm = None if readings is None else readings.rpm.get(now.fan)
    turning = "" if rpm is None else f", {rpm:,.0f} rpm"
    return f"Now at {now.percent:g} %{turning}"
