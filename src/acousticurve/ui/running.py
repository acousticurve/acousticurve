"""A sound test while it runs: what happens now, what is done, and how long it takes."""

import math
from collections.abc import Callable, Mapping

from ..fancontrol.model import Readings
from ..measure.heat_history import HeatHistory
from ..measure.model import Heard, Progress, SoundTestPlan, Stage
from ..measure.placement import GOOD_SHARE
from ..measure.soundtest import (
    START_UNITS,
    TYPICAL_REPEATS,
    fan_shares,
    pair_count,
    pairs_seconds,
    start_seconds,
)
from .checking import LiveCheck
from .heat_chart import NO_READING, heat_chart, spoken_now
from .pages import Bar, FanInTest, HeatChart, Message, PartOfTest, PlaceNow, Strip
from .results import (
    LEAST_TOP_DB,
    fan_strip,
    judge,
    lines_every_10_db,
    loudest_db,
    quiet_room_db,
)

_TRUST_PLAN = 0.75
"""The plan's word counts for as much as this many measured fans."""

_PAUSES: tuple[Stage, ...] = "flush", "background"
"""What a cooling break is made of."""

_ROUGH_FROM = 20
"""Above it, the minutes left are shown in steps of 5."""
_ROUGH_OFF = 4.0
"""So far from what is shown there, the minutes left are shown anew."""
_MORE = 3.0
"""Below it they only go down, unless there are more left than shown by this many."""

_SLOW = (
    "The test is taking much longer than planned. It will stop "
    "at three times the planned time and keep the results of "
    "finished fans."
)


class RunningTest:
    def __init__(
        self,
        plan: SoundTestPlan,
        names: Mapping[str, str],
        clock: Callable[[], float],
        *,
        only_position: bool = False,
    ) -> None:
        """names: of the fans, by identifier. only_position: it is the check of the
        microphone's position."""
        self._only_position = only_position
        self._plan = plan
        self._names = names
        self._clock = clock
        self._fans = plan.still_to_test
        self._shares = fan_shares(plan)
        self._fan_units = sum(share.units for share in self._shares)
        self._pair_s = pairs_seconds(plan) / max(pair_count(plan), 1)
        self._pairs_left = pair_count(plan)
        self._done = 0
        """As the progress counts, which begins again with the first fan."""
        self._now: Progress | None = None
        self.check: LiveCheck | None = None
        """What the microphone hears until its position is judged."""
        self._heard: dict[str, dict[float, Heard]] = {f: {} for f in self._fans}
        self._repeats: dict[str, int] = {}
        """Of each fan, how many speeds are recorded again, once that is known."""
        self._profile = None if plan.earlier is None else plan.earlier.profile
        self._fans_since: float | None = None
        self._breaks = 0
        self._recorded_at_break = 0
        """How many recordings were done at the latest one."""
        self._pause_since: float | None = None
        self._paused_s = 0.0
        self._ends_at: float | None = None
        self._minutes: int | None = None
        self._heat: HeatHistory | None = None
        self._chart: tuple[tuple[HeatHistory, bool, bool], HeatChart] | None = None
        """And what it was made from, as drawing asks 30 times a second."""
        self._spoken: tuple[tuple[int, bool], str] | None = None
        """And the phase, counted, that it is about."""

    @property
    def has_fans(self) -> bool:
        """Else it only listens to pairs of them."""
        return bool(self._fans)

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
        self._now = progress
        if self.check is not None:
            self.check.add(progress)
        if progress.fan is not None and progress.heard is not None:
            self._heard[progress.fan][progress.heard.percent] = progress.heard
        # The first message about them says how many. Without one, there were none.
        if progress.fan is not None and (progress.to_repeat or progress.finished):
            self._repeats.setdefault(progress.fan, progress.to_repeat)
        if progress.result is not None:
            self._profile = progress.result.profile
        done = progress.done - START_UNITS
        self._done = min(done, self._fan_units)
        fans_left = self._fan_units - self._done
        self._pairs_left = max(progress.total - progress.done - fans_left, 0)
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
    def hears_pairs(self) -> bool:
        """All fans are finished, so the rest can be left out."""
        return self._now is not None and self._now.stage == "pair"

    @property
    def lost(self) -> bool:
        """The test is over, but FanControl does not take the fans back."""
        return self._now is not None and self._now.lost

    @property
    def place(self) -> PlaceNow | None:
        if self._now is None or (now := self._now.place) is None:
            return None
        ending = "" if now.minutes_left == 1 else "s"
        until = f"test waits {now.minutes_left} more minute{ending}"
        if self._only_position:
            until = f"check ends by itself in {now.minutes_left} minute{ending}"
        waits = f"The selected fans run at full speed in the meantime. The {until}."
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
        """None until the first fan's turn. It can go up, when the PC needs more cooling
        breaks than planned, but it does not follow every small change."""
        if self._ends_at is None:
            return None
        left = (self._ends_at - self._clock()) / 60
        shown = self._minutes
        if shown is None:
            stays = False
        elif shown > _ROUGH_FROM:
            stays = abs(left - shown) < _ROUGH_OFF
        else:
            stays = shown - 1 < left <= shown + _MORE
        if shown is None or not stays:
            rough = left > _ROUGH_FROM
            shown = 5 * round(left / 5) if rough else max(1, math.ceil(left))
            self._minutes = shown
        return shown

    def parts(self) -> tuple[PartOfTest, ...]:
        room_s = start_seconds(self._plan)
        pairs_s = pairs_seconds(self._plan)
        total_s = room_s + sum(share.seconds for share in self._shares) + pairs_s
        done = 0 if self._now is None else self._now.done
        room = PartOfTest(
            "Setup", room_s / total_s, min(done / START_UNITS, 1.0), done < START_UNITS
        )
        current = None if self._now is None else self._now.fan
        pairs = ()
        if pairs_s:
            left = self._pairs_left * self._pair_s / pairs_s
            pairs = (
                PartOfTest("Pairs", pairs_s / total_s, 1 - left, self.hears_pairs),
            )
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
            *pairs,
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
        now = self._clock()
        if not self._shares:
            self._ends_at = now + self._pairs_left * self._pair_s
            return
        if self._done == 0 and self._now is not None and self._now.fan is None:
            return
        if self._fans_since is None:
            self._fans_since = now
        recorded = self._done + sum(self._repeats.values()) - self._repeating()
        self._count_break(now, recorded)
        units_left = self._fan_units - self._done
        left_s = self._left_s(now, recorded, units_left)
        self._ends_at = now + left_s + self._pairs_left * self._pair_s

    def _left_s(self, now: float, recorded: int, units_left: int) -> float:
        """At the pace of the test so far: of its recordings, and of its breaks."""
        planned = self._shares[0]
        plan_recorded = _TRUST_PLAN * (planned.units + TYPICAL_REPEATS)
        plan_paused_s = _TRUST_PLAN * planned.break_s
        plan_recorded_s = _TRUST_PLAN * planned.seconds - plan_paused_s
        pause_s = 0.0 if self._pause_since is None else now - self._pause_since
        taken_s = now - self._fans_since if self._fans_since is not None else 0.0
        recording_s = (taken_s - self._paused_s - pause_s + plan_recorded_s) / (
            recorded + plan_recorded
        )
        finished = self._breaks - (self._pause_since is not None)
        break_s = (self._paused_s + plan_paused_s) / (finished + _TRUST_PLAN)

        # From break to break, so that the time left does not go up and down with each.
        since = recorded - self._recorded_at_break
        between = max(
            since,
            (self._recorded_at_break + plan_recorded) / (self._breaks + _TRUST_PLAN),
        )
        left = units_left + self._repeats_left()
        # On average, the test ends halfway between two of them.
        breaks_left = max(0.0, (left + since) / between - 0.5) if left else 0.0
        left_s = left * recording_s + breaks_left * break_s
        if self._pause_since is not None:
            left_s += max(0.0, break_s - pause_s)
        return left_s

    def _count_break(self, now: float, recorded: int) -> None:
        """A flush with the background after it, or a background alone."""
        pauses = self._now is not None and self._now.stage in _PAUSES
        if pauses and self._pause_since is None:
            self._pause_since = now
            self._breaks += 1
            self._recorded_at_break = recorded
        elif not pauses and self._pause_since is not None:
            self._paused_s += now - self._pause_since
            self._pause_since = None

    def _repeating(self) -> int:
        """How many speeds of the present fan are still to be recorded again."""
        return 0 if self._now is None else self._now.to_repeat

    def _repeats_left(self) -> float:
        """Of all fans. One whose number is not known yet gets the mean of the others,
        with the plan's word as one of them."""
        mean = (TYPICAL_REPEATS + sum(self._repeats.values())) / (
            1 + len(self._repeats)
        )
        return self._repeating() + mean * (len(self._fans) - len(self._repeats))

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
        spoken = f"{self._names[fan]}: {count}"
        return Strip(tuple(bars), spoken, lines_every_10_db(top_db))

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
