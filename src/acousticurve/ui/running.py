"""A sound test while it runs: what happens now, what is done, and how long it takes."""

import math
from collections.abc import Callable, Mapping

from ..fancontrol.model import Readings
from ..measure.heat_history import HeatHistory
from ..measure.model import Heard, Progress, SoundTestPlan
from ..measure.placement import GOOD_SHARE
from ..measure.soundtest import START_UNITS, fan_shares, start_seconds
from .heat_chart import NO_READING, heat_chart, spoken_now
from .pages import Bar, FanInTest, HeatChart, Message, PartOfTest, PlaceNow, Strip
from .results import LEAST_TOP_DB, fan_strip, judge, loudest_db, quiet_room_db

_TRUST_PLAN_S = 180.0
"""The plan's word counts for as much as this long measured."""

_SLOW = (
    "The test is taking much longer than planned. It will stop "
    "at three times the planned time and keep the results of "
    "finished fans."
)


class RunningTest:
    def __init__(
        self, plan: SoundTestPlan, names: Mapping[str, str], clock: Callable[[], float]
    ) -> None:
        """names: of the fans, by identifier."""
        self._plan = plan
        self._names = names
        self._clock = clock
        self._fans = plan.still_to_test
        self._shares = fan_shares(plan)
        self._done = 0
        """As the progress counts, which begins again with the first fan."""
        self._now: Progress | None = None
        self._heard: dict[str, dict[float, Heard]] = {f: {} for f in self._fans}
        self._profile = None if plan.earlier is None else plan.earlier.profile
        self._fans_since: float | None = None
        self._ends_at: float | None = None
        self._minutes: int | None = None
        self._heat: HeatHistory | None = None
        self._chart: tuple[tuple[HeatHistory, bool, bool], HeatChart] | None = None
        """And what it was made from, as drawing asks 30 times a second."""
        self._spoken: tuple[tuple[int, bool], str] | None = None
        """And the phase, counted, that it is about."""

    def show_heat(self, history: HeatHistory) -> None:
        self._heat = history

    def temperatures(self, *, fahrenheit: bool) -> HeatChart:
        history = self._heat
        if history is None:
            return NO_READING
        going = self._now is None or self._now.stage != "restoring"
        made_from = history, fahrenheit, going
        if self._chart is None or self._chart[0] != made_from:
            phase = len(history.phases), fahrenheit
            if self._spoken is None or self._spoken[0] != phase:
                self._spoken = phase, spoken_now(history, fahrenheit=fahrenheit)
            chart = heat_chart(
                history,
                fahrenheit=fahrenheit,
                live=True,
                going=going,
                spoken=self._spoken[1],
            )
            self._chart = made_from, chart
        return self._chart[1]

    def add(self, progress: Progress) -> None:
        if progress.slow and not (self._now is not None and self._now.slow):
            self._minutes = None
        self._now = progress
        if progress.fan is not None and progress.heard is not None:
            self._heard[progress.fan][progress.heard.percent] = progress.heard
        if progress.result is not None:
            self._profile = progress.result.profile
        self._done = progress.done - START_UNITS
        self._estimate()

    @property
    def title(self) -> str:
        return "Starting" if self._now is None else self._now.message

    @property
    def text(self) -> str:
        now = self._now
        if now is None:
            return ""
        text = now.detail
        if not text and now.fan is not None:
            text = f"Fan {self._fans.index(now.fan) + 1} of {len(self._fans)}."
        slow = now.slow and now.stage != "restoring"
        return f"{text} {_SLOW}".strip() if slow else text

    @property
    def lost(self) -> bool:
        """The test is over, but FanControl does not take the fans back."""
        return self._now is not None and self._now.lost

    @property
    def place(self) -> PlaceNow | None:
        if self._now is None or (now := self._now.place) is None:
            return None
        minutes = f"{now.minutes_left} more minute"
        waits = (
            "The selected fans run at full speed in the meantime. The "
            f"test waits {minutes}{'' if now.minutes_left == 1 else 's'}."
        )
        return PlaceNow(
            now.advice,
            now.share,
            GOOD_SHARE,
            now.good,
            now.can_go_on,
            now.hint,
            waits,
        )

    @property
    def finished(self) -> int:
        """How many fans, without those of an earlier part."""
        if self._profile is None:
            return 0
        return sum(fan.identifier in self._fans for fan in self._profile.fans)

    def minutes_left(self) -> int | None:
        """None until the first fan's turn. It never goes up, but for once when the test
        turns out to take much longer."""
        if self._ends_at is None:
            return None
        left = max(1, math.ceil((self._ends_at - self._clock()) / 60))
        self._minutes = min(left, self._minutes or left)
        return self._minutes

    def parts(self) -> tuple[PartOfTest, ...]:
        room_s = start_seconds(self._plan)
        total_s = room_s + sum(share.seconds for share in self._shares)
        done = 0 if self._now is None else self._now.done
        room = PartOfTest(
            "Setup", room_s / total_s, min(done / START_UNITS, 1.0), done < START_UNITS
        )
        current = None if self._now is None else self._now.fan
        return (
            room,
            *(
                PartOfTest(
                    self._names[fan],
                    share.seconds / total_s,
                    done,
                    fan == current,
                )
                for fan, share, done in zip(
                    self._fans, self._shares, self._done_of_fans(), strict=True
                )
            ),
        )

    def fans(self, readings: Readings | None) -> tuple[FanInTest, ...]:
        return tuple(self._fan(fan, readings) for fan in self._plan.fans)

    def _done_of_fans(self) -> list[float]:
        """Of each, from 0 to 1."""
        left = self._done
        done: list[float] = []
        for share in self._shares:
            done.append(min(max(left / share.units, 0.0), 1.0))
            left -= share.units
        return done

    def _estimate(self) -> None:
        if self._done < 0:
            return
        if self._done == 0 and self._now is not None and self._now.fan is None:
            return
        now = self._clock()
        if self._fans_since is None:
            self._fans_since = now
        planned_s = sum(
            share.seconds * done
            for share, done in zip(self._shares, self._done_of_fans(), strict=True)
        )
        left_s = sum(share.seconds for share in self._shares) - planned_s
        measured_s = now - self._fans_since
        pace = (measured_s + _TRUST_PLAN_S) / (planned_s + _TRUST_PLAN_S)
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
    if now.stage == "flush":
        return "Full speed, cooling the PC"
    if now.percent is None or now.fan is None:
        return "Stopped, recording background noise"
    rpm = None if readings is None else readings.rpm.get(now.fan)
    turning = "" if rpm is None else f", {rpm:,.0f} RPM"
    return f"Now at {now.percent:g}%{turning}"
