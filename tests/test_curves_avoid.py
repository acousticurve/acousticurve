"""Curves on which no two fans pulse together."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations

import pytest
from test_curves_builder import checked_result, graph, value, with_floor
from test_curves_samples import (
    CPU,
    FLOOR,
    FRONT,
    GPU,
    RAM,
    REAR,
    cooling,
    one_at_a_time,
    profile,
    sound,
)

from acousticurve.analysis import FanResult
from acousticurve.curves import builder
from acousticurve.curves.avoid import Apart, from_quiet, keep_apart
from acousticurve.curves.builder import build_plan
from acousticurve.curves.plan import CurvePlan
from acousticurve.curves.speeds import Speeds, total_level, usable_speeds
from acousticurve.dsp.tones import Series, Tone
from acousticurve.pairs import Pulsing, pulsing
from acousticurve.profile.store import Profile

ALL = (FRONT, REAR, FLOOR)
LIMITS = {CPU: 85.0, GPU: 80.0, RAM: 55.0}


@dataclass
class Tones:
    """Fans have a tone of so many Hz at each percent of their speed. Those less than
    10 Hz apart pulse."""

    per_percent: Mapping[str, float] = field(default_factory=dict)
    more_hz: Mapping[str, float] = field(default_factory=dict)
    depth_db: float = 20
    heard: bool = True

    def __call__(
        self,
        per_percent: Mapping[str, float],
        depth_db: float = 20,
        *,
        heard: bool = True,
        more_hz: Mapping[str, float] | None = None,
    ) -> None:
        self.per_percent, self.depth_db, self.heard = per_percent, depth_db, heard
        self.more_hz = more_hz or {}

    def at(self, percents: Mapping[str, float]) -> list[Pulsing]:
        hz = {
            fan: percent * self.per_percent[fan] + self.more_hz.get(fan, 0)
            for fan, percent in percents.items()
            if fan in self.per_percent
        }
        return [
            Pulsing(
                (one, other),
                (percents[one], percents[other]),
                hz[one],
                abs(hz[one] - hz[other]),
                self.depth_db,
                self.heard,
            )
            for one, other in combinations(hz, 2)
            if abs(hz[one] - hz[other]) < 10
        ]


@pytest.fixture
def tones(monkeypatch: pytest.MonkeyPatch) -> Tones:
    made_up = Tones()

    def pulses(_: Profile) -> Tones:
        return made_up

    monkeypatch.setattr(builder, "Pulses", pulses)
    return made_up


def speeds_of(*fans: FanResult) -> dict[str, Speeds]:
    return {str(fan.identifier): usable_speeds(fan, 20) for fan in fans}


def apart_from(
    tones: Tones,
    percents: Mapping[str, float],
    fans: Sequence[FanResult] = (sound(FRONT), sound(REAR)),
    held: Mapping[str, float] | None = None,
    is_safe: Callable[[Mapping[str, float]], bool] = lambda _: True,
) -> Apart:
    return keep_apart(tones.at, speeds_of(*fans), percents, held or {}, is_safe)


def test_speeds_at_which_nothing_pulses_stay(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 6})
    kept = apart_from(tones, {FRONT: 40.0, REAR: 40.0})
    assert kept.percents == {FRONT: 40, REAR: 40}
    assert not kept.because and not kept.left


def test_the_fan_that_adds_the_least_loudness_gets_faster(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 4})
    for quieter in (FRONT, REAR):
        fans = [sound(f, loud=-55 if f == quieter else -40) for f in (FRONT, REAR)]
        kept = apart_from(tones, {FRONT: 40.0, REAR: 40.0}, fans)
        assert kept.percents == {FRONT: 40, REAR: 40, quieter: 45}
        (pair,) = kept.because[quieter]
        assert set(pair.fans) == {FRONT, REAR}
        assert not kept.left


def test_no_fan_gets_slower_even_if_that_helped(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 4})
    kept = apart_from(tones, {FRONT: 95.0, REAR: 95.0})
    assert kept.percents in ({FRONT: 95, REAR: 100}, {FRONT: 100, REAR: 95})


def test_a_way_out_must_not_pulse_with_a_third_fan(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 4, FLOOR: 4})
    fans = [sound(FRONT), sound(REAR, loud=-55), sound(FLOOR)]
    kept = apart_from(tones, {FRONT: 40.0, REAR: 40.0, FLOOR: 45.0}, fans)
    assert kept.percents == {FRONT: 40, REAR: 50, FLOOR: 45}


def test_it_must_not_cost_more_than_the_pulsing_is_worth(tones: Tones) -> None:
    """A deep one is worth 5 dB, a faint one 3, and one that nobody notices nothing."""
    for depth_db, worth_db in ((2.0, 0.0), (3.0, 3.0), (10.0, 5.0), (40.0, 5.0)):
        for costs_db in (1, 2.5, 3.5, 4.5, 5.5):
            tones({FRONT: 4, REAR: 4}, depth_db)
            one = usable_speeds(sound(FRONT), 20)
            alike = {p: -60 + (costs_db if p > 40 else 0.0) for p in one.levels}
            pair = {FRONT: replace(one, levels=alike), REAR: replace(one, levels=alike)}
            start = {FRONT: 40.0, REAR: 40.0}
            more_db = total_level([-60 + costs_db, -60.0]) - total_level([-60.0, -60.0])
            kept = keep_apart(tones.at, pair, start, {})
            assert (kept.percents != start) == (more_db < worth_db)
            if kept.left:
                assert kept.more_db == pytest.approx(more_db)


def test_several_pairs_are_not_worth_more_than_one_deep_one(tones: Tones) -> None:
    """The three pairs of these fans pulse, and any way out makes them 6 dB louder."""
    tones({FRONT: 4, REAR: 4, FLOOR: 4})
    one = usable_speeds(sound(FRONT), 20)
    levels = {p: -60 + (9.0 if p > 40 else 0.0) for p in one.levels}
    alike = dict.fromkeys(ALL, replace(one, levels=levels))
    start = dict.fromkeys(ALL, 40.0)
    kept = keep_apart(tones.at, alike, start, {})
    assert kept.percents == start and len(kept.left) == 3
    assert kept.more_db is not None and kept.more_db > 5


def test_a_long_search_ends(tones: Tones) -> None:
    fans = [replace(sound(FRONT), identifier=f"/fan/{i}") for i in range(12)]
    asked = 0

    def pulsing_always(percents: Mapping[str, float]) -> list[Pulsing]:
        nonlocal asked
        asked += 1
        return tones.at(percents)

    tones(dict.fromkeys(speeds_of(*fans), 0.01))
    start = dict.fromkeys(speeds_of(*fans), 40.0)
    kept = keep_apart(pulsing_always, speeds_of(*fans), start, {})
    assert kept.percents == start and kept.more_db is None and not kept.unchecked
    assert asked < 1100


def test_a_fan_that_cannot_be_changed_is_avoided_by_the_others(tones: Tones) -> None:
    tones({FRONT: 4, FLOOR: 4})
    kept = apart_from(tones, {FRONT: 40.0, REAR: 40.0}, held={FLOOR: 40.0})
    assert kept.percents == {FRONT: 45, REAR: 40}


def test_only_safe_speeds_count_and_the_others_need_a_test(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 4})
    start = {FRONT: 40.0, REAR: 40.0}
    kept = apart_from(tones, start, is_safe=lambda p: p[FRONT] <= 40)
    assert kept.percents == {FRONT: 40, REAR: 45} and not kept.unchecked
    kept = apart_from(tones, start, is_safe=lambda p: p == start)
    assert kept.percents == start and kept.left
    assert kept.unchecked and kept.more_db is None
    full = apart_from(tones, {FRONT: 100.0, REAR: 100.0})
    assert full.left and full.more_db is None and not full.unchecked


def test_a_later_quiet_speed_leaves_the_ranges_below_it() -> None:
    fan = sound(FRONT, bad=[(30, 35), (60, 65)])
    before = usable_speeds(fan, 20)
    after = from_quiet(before, 40)
    assert after.quiet == min(after.allowed) == 40
    assert after.skips == ((60, 65),) and len(before.skips) == 2
    assert [gap.low for gap in after.gaps] == [55]


def made(
    limits: Mapping[str, float] = LIMITS, cooler_c: float = 0, *, checked: bool = False
) -> CurvePlan:
    fans = profile(sound(FRONT), sound(REAR, loud=-50), sound(FLOOR, loud=-55))
    result = checked_result() if checked else cooling(STEPS, limits)
    return build_plan(fans, result, {}, cooler_c)


STEPS = one_at_a_time(with_floor, ALL)


def quiet_of(plan: CurvePlan) -> dict[str, float]:
    return {fan.identifier: fan.quiet_percent for fan in plan.fans}


def needed_of(plan: CurvePlan) -> dict[str, float]:
    return {fan.identifier: fan.needed_percent for fan in plan.fans}


def test_the_quiet_speeds_of_a_plan_do_not_pulse(tones: Tones) -> None:
    before = made()
    assert quiet_of(before) == dict.fromkeys(ALL, 20)
    tones({FRONT: 4, REAR: 4.4})
    after = made()
    assert quiet_of(after) == {FRONT: 20, REAR: 25, FLOOR: 20}
    assert needed_of(after) == needed_of(before)
    for part in ("CPU", "GPU", "DIMM #1"):
        assert value(graph(after, f"Exhaust from {part}"), 20) == 25
    front, rear, _ = after.fans
    assert "Runs at" not in front.why
    assert rear.why.endswith(
        " Runs at 25% instead of 20% while your PC is cool, because it would pulse "
        "with Front intakes."
    )
    assert after.notes == before.notes


@pytest.mark.parametrize("checked", [True, False])
@pytest.mark.parametrize("cooler_c", [0, 5, 10])
def test_the_needed_speeds_do_not_pulse_and_stay_as_cool(
    tones: Tones, cooler_c: float, *, checked: bool
) -> None:
    before = made(cooler_c=cooler_c, checked=checked)
    needed = needed_of(before)
    # Alike under load, and far apart while the PC is cool.
    apart = 8 * needed[FRONT] - 4 * needed[REAR]
    tones({FRONT: 8, REAR: 4}, more_hz={REAR: apart})
    after = made(cooler_c=cooler_c, checked=checked)
    assert quiet_of(after) == quiet_of(before)
    faster = {f: p for f, p in needed_of(after).items() if p != needed[f]}
    assert len(faster) == 1 and all(p > needed[f] for f, p in faster.items())
    assert after.checked == before.checked == checked
    warm = {t.name: t.predicted_c or 0 for t in before.temperatures}
    for one in after.temperatures:
        assert (one.predicted_c or 0) <= warm[one.name] + 0.1
    (changed,) = [fan for fan in after.fans if fan.identifier in faster]
    assert (
        f" Runs at {changed.needed_percent:g}% instead of "
        f"{needed[changed.identifier]:g}% under load, because it would pulse with "
    ) in changed.why


def test_a_pair_that_was_only_calculated_may_pulse(tones: Tones) -> None:
    tones({FRONT: 4, REAR: 4}, heard=False)
    assert "because it may pulse with Front intakes." in made().fans[1].why


def test_a_quiet_speed_above_the_needed_one_raises_both(tones: Tones) -> None:
    limits = dict.fromkeys(LIMITS, 100.0)
    before = made(limits)
    assert needed_of(before)[REAR] == 25
    tones({FRONT: 2, REAR: 2})
    after = made(limits)
    rear = after.fans[1]
    assert rear.quiet_percent <= rear.needed_percent
    for fan in after.fans:
        assert fan.points[0][1] <= fan.points[-1][1]
        assert fan.quiet_percent <= fan.needed_percent


def test_no_quiet_speed_makes_another_part_warmer_under_load(tones: Tones) -> None:
    """Here the exhaust takes the air from the graphics card."""

    def heat(percents: Mapping[str, float]) -> dict[str, float]:
        temperatures = with_floor(percents)
        return {**temperatures, GPU: temperatures[GPU] + 0.1 * percents[REAR]}

    fans = profile(
        sound(FRONT, loud=-50), sound(REAR, loud=-60), sound(FLOOR, loud=-30)
    )
    limits = dict.fromkeys(LIMITS, 100.0)
    result = cooling(one_at_a_time(heat, ALL), limits)
    before = build_plan(fans, result, {})
    tones({FRONT: 8, REAR: 1.5}, more_hz={REAR: 130})
    after = build_plan(fans, result, {})
    assert quiet_of(after) == {FRONT: 25, REAR: 20, FLOOR: 20}, "the exhaust is quieter"
    warm = {t.name: t.predicted_c or 0 for t in before.temperatures}
    for one in after.temperatures:
        assert (one.predicted_c or 0) <= warm[one.name] + 0.1


def test_tones_of_a_sound_test_are_avoided() -> None:
    """With nothing made up in between: 9 blades each, one 2% faster."""

    def with_tones(fan: FanResult, faster: float) -> FanResult:
        steps = [
            replace(
                step,
                rpm=round(20 * faster * step.percent),
                tones=[Tone(3 * faster * step.percent, step.level_db - 6, 15)],
            )
            for step in fan.steps
        ]
        return replace(fan, steps=steps, series=[Series(9, len(steps))])

    fans = profile(
        with_tones(sound(FRONT), 1), with_tones(sound(REAR), 1.02), sound(FLOOR)
    )
    before = made()
    assert pulsing(fans, quiet_of(before)) and pulsing(fans, needed_of(before))
    after = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert not pulsing(fans, quiet_of(after))
    assert not pulsing(fans, needed_of(after))
    assert any("because it may pulse with" in fan.why for fan in after.fans)


def test_says_why_a_pair_still_pulses(tones: Tones) -> None:
    # Every speed of both sounds alike.
    tones({FRONT: 0.01, REAR: 0.01})
    after = made()
    assert quiet_of(after) == quiet_of(made())
    notes = [note for note in after.notes if "pulse together" in note]
    front, rear = (f"{fan.needed_percent:g}%" for fan in after.fans[:2])
    never = "No faster speeds were found that avoid that."
    assert notes == [
        f"Front intakes and Exhaust pulse together at {speeds}. {never}"
        for speeds in (
            "20% and 20%, their speeds while your PC is cool",
            f"{front} and {rear}, their speeds under load",
        )
    ]


def test_a_fan_with_its_own_constant_speed_counts_too(tones: Tones) -> None:
    """Its curve stays, so nobody can move it out of the way."""
    fans = profile(sound(FRONT), sound(REAR), sound(FLOOR))
    result = cooling(one_at_a_time(with_two, (FRONT, REAR)), LIMITS)
    tones({FRONT: 4, FLOOR: 4})
    for percent, quiet in ((20, 25), (60, 20)):
        config: dict[str, object] = {
            "FanControl": {
                "Controls": [
                    {
                        "Identifier": FLOOR,
                        "Enable": True,
                        "ManualControl": True,
                        "ManualControlValue": percent,
                    }
                ]
            }
        }
        plan = build_plan(fans, result, config)
        assert quiet_of(plan)[FRONT] == quiet
        assert ("pulse with Floor intake" in plan.fans[0].why) == (quiet == 25)
    assert quiet_of(build_plan(fans, result, {}))[FRONT] == 20


def with_two(percents: Mapping[str, float]) -> dict[str, float]:
    return with_floor({**percents, FLOOR: 50.0})
