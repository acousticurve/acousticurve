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
from acousticurve.curves.avoid import Apart, from_quiet, keep_apart, louder_than
from acousticurve.curves.builder import build_plan
from acousticurve.curves.explain import ABOVE_A_LIMIT, why
from acousticurve.curves.plan import CurvePlan
from acousticurve.curves.speeds import Speeds, total_level, usable_speeds
from acousticurve.dsp.tones import Series, Tone
from acousticurve.pairs import ListenedPair, Pulsing, pulsing
from acousticurve.profile.store import Profile

ALL = (FRONT, REAR, FLOOR)
LIMITS = {CPU: 80.0, GPU: 75.0, RAM: 50.0}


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
    return search(tones.at, speeds_of(*fans), percents, held, is_safe)


def search(
    pulsing: Callable[[Mapping[str, float]], Sequence[Pulsing]],
    speeds: Mapping[str, Speeds],
    percents: Mapping[str, float],
    held: Mapping[str, float] | None = None,
    is_safe: Callable[[Mapping[str, float]], bool] = lambda _: True,
) -> Apart:
    louder = louder_than(speeds, percents)
    return keep_apart(pulsing, speeds, percents, held or {}, louder, is_safe)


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


def with_step(levels_db: Sequence[float], fans: Sequence[str]) -> dict[str, Speeds]:
    """Fans of -60 dB at 40%, each so much louder at any faster speed."""
    one = usable_speeds(sound(FRONT), 20)
    return {
        fan: replace(one, levels={p: -60 + more * (p > 40) for p in one.levels})
        for fan, more in zip(fans, levels_db, strict=True)
    }


@pytest.mark.parametrize(("heard", "worth_db"), [(True, 3.0), (False, 1.0)])
def test_all_fans_together_get_no_louder_than_it_is_worth(
    tones: Tones, worth_db: float, *, heard: bool
) -> None:
    start = {FRONT: 40.0, REAR: 40.0}
    for step_db in (0.5, 1.5, 2.5, 4.5, 5.5, 8.0):
        tones({FRONT: 4, REAR: 4}, heard=heard)
        kept = search(tones.at, with_step([step_db] * 2, (FRONT, REAR)), start)
        more_db = total_level([-60 + step_db, -60.0]) - total_level([-60.0, -60.0])
        assert (kept.percents != start) == (more_db <= worth_db)
        assert bool(kept.left) == (kept.percents == start)


def test_two_pairs_do_not_make_it_worth_more(tones: Tones) -> None:
    """Each could be ended for 0.7 dB."""
    fans = (FRONT, REAR, FLOOR, "/fan/3")
    tones(dict.fromkeys(fans, 4), heard=False, more_hz={FLOOR: 900, "/fan/3": 900})
    start = dict.fromkeys(fans, 40.0)
    speeds = with_step([2.4] * 4, fans)
    kept = search(tones.at, speeds, start)
    assert len(kept.left) == 1 and len(kept.because) == 1
    assert 0 < louder_than(speeds, start)(kept.percents) <= 1


def test_fans_that_still_pulse_do_not_get_louder(tones: Tones) -> None:
    """One of three like fans can be moved away, but the other two go on."""
    tones({FRONT: 4, REAR: 4, FLOOR: 4})
    start = dict.fromkeys(ALL, 40.0)
    speeds = with_step([0.1, 20, 20], ALL)
    kept = search(tones.at, speeds, start)
    assert kept.percents == start and not kept.because
    (group,) = kept.left
    assert group.percents == start and group.heard


def test_a_fan_that_goes_on_to_pulse_with_others_stays(tones: Tones) -> None:
    """The front intakes could only leave the exhaust for the other two fans."""
    fans = (FRONT, REAR, FLOOR, "/fan/3")
    tones(dict.fromkeys(fans, 4), more_hz={FLOOR: 20, "/fan/3": 20})
    start = dict.fromkeys(fans, 40.0)
    speeds = with_step([0.1, 20, 20, 20], fans)
    speeds[FRONT] = replace(speeds[FRONT], clear=(40, 45))
    kept = search(tones.at, speeds, start)
    assert kept.percents == start and len(kept.left) == 2


@pytest.mark.parametrize("bad", [(95, 100), (50, 100), (20, 100)])
def test_no_fan_is_sent_to_a_speed_at_which_it_hums(
    tones: Tones, bad: tuple[float, float]
) -> None:
    tones({FRONT: 4, REAR: 4})
    fans = [sound(FRONT, loud=-30), sound(REAR, loud=-52, bad=[bad])]
    start = {FRONT: 45.0, REAR: 45.0}
    if bad == (95, 100):
        start = dict.fromkeys(start, 90.0)
    kept = apart_from(tones, start, fans)
    assert kept.percents[REAR] == start[REAR]


def test_full_speed_counts_only_if_it_was_measured() -> None:
    fan = sound(FRONT)
    assert usable_speeds(fan, 20).clear[-1] == 100
    slow = replace(fan, steps=fan.steps[:-1])
    assert usable_speeds(slow, 20).allowed[-1] == 100
    assert usable_speeds(slow, 20).clear[-1] == 95
    skipped = usable_speeds(fan, 20, unwanted=[(60, 70)])
    assert not {60, 65, 70} & {*skipped.clear}


def test_a_long_search_ends(tones: Tones) -> None:
    fans = [replace(sound(FRONT), identifier=f"/fan/{i}") for i in range(12)]
    asked = 0

    def pulsing_always(percents: Mapping[str, float]) -> list[Pulsing]:
        nonlocal asked
        asked += 1
        return tones.at(percents)

    tones(dict.fromkeys(speeds_of(*fans), 0.01))
    start = dict.fromkeys(speeds_of(*fans), 40.0)
    kept = search(pulsing_always, speeds_of(*fans), start)
    assert kept.percents == start and not kept.unchecked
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
    assert kept.unchecked
    full = apart_from(tones, {FRONT: 100.0, REAR: 100.0})
    assert full.left and not full.unchecked


def test_a_later_quiet_speed_leaves_the_ranges_below_it() -> None:
    fan = sound(FRONT, bad=[(30, 35), (60, 65)])
    before = usable_speeds(fan, 20)
    after = from_quiet(before, 40)
    assert after.quiet == min(after.allowed) == 40
    assert after.skips == ((60, 65),) and len(before.skips) == 2
    assert [gap.low for gap in after.gaps] == [55]


def made(limits: Mapping[str, float] = LIMITS, *, checked: bool = False) -> CurvePlan:
    fans = profile(sound(FRONT), sound(REAR, loud=-50), sound(FLOOR, loud=-55))
    result = checked_result() if checked else cooling(STEPS, limits)
    return build_plan(fans, result, {})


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
    for part in ("CPU", "DIMM #1"):
        assert value(graph(after, f"Exhaust from {part}"), 20) == 25
    front, rear, _ = after.fans
    assert "Runs at" not in front.why
    assert rear.why.endswith(
        " Runs at 25% instead of 20% while your PC is cool, because it would pulse "
        "with Front intakes."
    )
    assert after.notes == before.notes


@pytest.mark.parametrize("lower_c", [0, 2])
@pytest.mark.parametrize("checked", [True, False])
def test_the_needed_speeds_do_not_pulse_and_stay_as_cool(
    tones: Tones, lower_c: float, *, checked: bool
) -> None:
    limits = {sensor: limit - lower_c for sensor, limit in LIMITS.items()}
    before = made(limits, checked=checked)
    needed = needed_of(before)
    # Alike under load, and far apart while the PC is cool.
    apart = 8 * needed[FRONT] - 4 * needed[REAR]
    tones({FRONT: 8, REAR: 4}, more_hz={REAR: apart})
    after = made(limits, checked=checked)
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


def with_blades() -> Profile:
    """9 blades each, one fan 2% faster."""

    def with_tones(fan: FanResult, faster: float) -> FanResult:
        steps = [
            replace(
                step,
                rpm=round(20 * faster * step.percent),
                tones=[Tone(3 * faster * step.percent, step.level_db - 6, 25)],
            )
            for step in fan.steps
        ]
        return replace(fan, steps=steps, series=[Series(9, len(steps))])

    return profile(
        with_tones(sound(FRONT), 1),
        with_tones(sound(REAR, loud=-46), 1.02),
        sound(FLOOR),
    )


def test_tones_of_a_sound_test_are_avoided() -> None:
    """With nothing made up in between."""
    fans = with_blades()
    before = made()
    assert pulsing(fans, quiet_of(before)) and pulsing(fans, needed_of(before))
    after = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert not pulsing(fans, quiet_of(after))
    assert not pulsing(fans, needed_of(after))
    assert any("because it may pulse with" in fan.why for fan in after.fans)


@pytest.mark.parametrize(
    ("at", "depth_db", "moves"),
    [(20, None, False), (20, 2.0, False), (20, 6.0, True), (90, None, True)],
)
def test_what_was_listened_to_counts_close_to_those_speeds(
    at: float, depth_db: float | None, *, moves: bool
) -> None:
    """Nobody hears a swell of 2 dB, so no fan gets louder for it."""
    rate_hz = None if depth_db is None else 1.2
    pair = ListenedPair((FRONT, REAR), (at, at), 3.06 * at, rate_hz, depth_db)
    fans = replace(with_blades(), pairs=[pair])
    after = build_plan(fans, cooling(STEPS, LIMITS), {})
    assert (quiet_of(after) != dict.fromkeys(ALL, 20)) == moves
    assert not any("pulse together" in n and "PC is cool" in n for n in after.notes)


def test_one_note_for_all_that_still_pulses(tones: Tones) -> None:
    # Every speed of all sounds alike.
    tones(dict.fromkeys(ALL, 0.01), heard=False)
    after = made()
    assert quiet_of(after) == quiet_of(made())
    (note,) = [note for note in after.notes if "pulse together" in note]
    front, rear, floor = (f"{fan.needed_percent:g}%" for fan in after.fans)
    assert note == (
        "Front intakes, Exhaust and Floor intake may pulse together: at 20%, 20% and "
        f"20% while your PC is cool, and at {front}, {rear} and {floor} under load. "
        "Nothing was found that avoids it without making your fans more than 1 dB "
        "louder or one of them hum, so these speeds stay."
    )
    tones(dict.fromkeys(ALL, 0.01), heard=True)
    assert "more than 3 dB louder" in made().notes[-1]


def test_two_fans_with_one_name_stay_two(tones: Tones) -> None:
    fans = profile(
        replace(sound(FRONT, loud=-30), name="Case Fan"),
        replace(sound(REAR), name="Case Fan"),
        sound(FLOOR),
    )
    called = {str(fan.identifier): fan.name for fan in fans.fans}
    result = replace(cooling(STEPS, LIMITS), fans=called)
    tones({FRONT: 0.01, REAR: 0.01})
    note = build_plan(fans, result, {}).notes[-1]
    assert note.startswith("Case Fan and Case Fan pulse together: at 20% and 20% while")
    fans = replace(fans, fans=[fans.fans[1], *fans.fans[::2]])
    tones({FRONT: 4, REAR: 4.4})
    rear = next(f for f in build_plan(fans, result, {}).fans if f.identifier == REAR)
    assert "because it would pulse with the other Case Fan." in rear.why


def test_a_faster_quiet_speed_must_not_pulse_under_load(tones: Tones) -> None:
    """The exhaust gets away from the front intakes at 30%, but that is where they meet
    under load, and it hums at any faster speed."""
    fans = profile(
        sound(FRONT, loud=-30), sound(REAR, loud=-60, bad=[(35, 100)]), sound(FLOOR)
    )
    result = cooling(STEPS, dict.fromkeys(LIMITS, 100.0))
    before = build_plan(fans, result, {})
    assert needed_of(before)[FRONT] == needed_of(before)[REAR] == 25
    tones({FRONT: 4, REAR: 1.8}, more_hz={FRONT: 80, REAR: 124})
    assert tones.at(quiet_of(before)) and not tones.at(needed_of(before))
    assert not tones.at({FRONT: 20, REAR: 30}) and tones.at({FRONT: 25, REAR: 30})
    after = build_plan(fans, result, {})
    assert quiet_of(after) == quiet_of(before)
    assert needed_of(after) == needed_of(before)


def test_a_speed_against_pulsing_is_not_needed_to_cool() -> None:
    fan = usable_speeds(sound(FRONT), 20)
    text = why([], (), {}, fan, 45, 40, {}, {}, until=ABOVE_A_LIMIT)
    assert "cool enough with this one at 40% under load." in text
    text = why([], (), {}, fan, 45, None, {}, {}, until=ABOVE_A_LIMIT)
    assert "stays at 20% until a part gets above its limit." in text


def test_a_faster_quiet_speed_counts_under_load_too(tones: Tones) -> None:
    """The exhaust needs 25% under load, and is by far the loudest fan there."""
    limits = dict.fromkeys(LIMITS, 100.0)
    before = made(limits)
    tones({FRONT: 2, REAR: 2}, heard=False)
    after = made(limits)
    for percents, former in (
        (quiet_of(after), quiet_of(before)),
        (needed_of(after), needed_of(before)),
    ):
        fans = (sound(FRONT), sound(REAR, loud=-50), sound(FLOOR, loud=-55))
        assert louder_than(speeds_of(*fans), former)(percents) <= 1


def test_a_fan_with_its_own_constant_speed_counts_too(tones: Tones) -> None:
    """Its curve stays, so nobody can move it out of the way."""
    fans = profile(sound(FRONT, loud=-50), sound(REAR), sound(FLOOR))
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
