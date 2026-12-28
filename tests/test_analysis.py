from collections.abc import Mapping, Sequence
from functools import cache

import numpy as np
import pytest
from sweeps import PERCENTS, TH
from synth import RATE, fan_audio

from acousticurve.analysis import (
    FanResult,
    Recording,
    Step,
    analyse_fan,
    choose_background,
    record,
)
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.dsp.loudness import Loudness

ROOM = record(fan_audio(2, seed=99), RATE)


@cache
def recording(
    rpm: float,
    seed: int,
    bumps: tuple[tuple[int, float], ...] = (),
    constant: tuple[tuple[float, float], ...] = (),
) -> Recording:
    audio = fan_audio(rpm, seed=seed, bumps=dict(bumps), constant=constant)
    return record(audio, RATE)


def analyse(
    bumps: Mapping[float, Mapping[int, float]],
    *,
    rpm: Mapping[float, float | None] | None = None,
    percents: Sequence[float] = tuple(PERCENTS.tolist()),
    constant: Sequence[tuple[float, float]] = (),
) -> FanResult:
    """rpm: what the speed signal says, where that is not the simulated speed."""
    steps = [
        Step(
            p,
            (rpm or {}).get(p, p * 15),
            recording(p * 15, i, tuple(bumps.get(p, {}).items()), tuple(constant)),
        )
        for i, p in enumerate(percents)
    ]
    return analyse_fan("Fan", None, steps, ROOM, ROOM)


HUM = {50.0: {1: 15.0}, 55.0: {1: 15.0}}


def test_hum_reaches_the_result() -> None:
    result = analyse(HUM)
    assert result.bad == [BadRange(50, 55, 750, 825)]
    assert result.notes == []


def test_stalled_step_is_left_out() -> None:
    result = analyse(HUM, rpm={10: 0})
    assert result.bad == [BadRange(50, 55, 750, 825)]
    assert [s.percent for s in result.steps] == PERCENTS.tolist()


def test_all_zero_rpm_uses_percent() -> None:
    result = analyse({55: {1: 15}}, rpm=dict.fromkeys(PERCENTS.tolist(), 0.0))
    assert result.bad == [BadRange(55, 55, None, None)]


def test_missing_rpm_uses_percent() -> None:
    result = analyse({55: {1: 15}}, rpm=dict.fromkeys(PERCENTS.tolist()))
    assert result.bad == [BadRange(55, 55, None, None)]


def test_quiet_fan_is_at_background() -> None:
    steps = [Step(p, p * 15, ROOM) for p in PERCENTS.tolist()]
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert all(s.at_background for s in result.steps)


def test_loud_fan_is_not_at_background() -> None:
    assert not analyse({}).steps[-1].at_background


def test_few_steps_are_not_judged() -> None:
    result = analyse({50: {1: 15}}, percents=[25, 50, 75, 100])
    assert result.bad == [] and result.notes == ["Not enough speeds to look for hums"]


def test_tone_at_every_speed_is_reported_but_not_bad() -> None:
    result = analyse({}, constant=[(440, 2e-2)])
    assert result.bad == []
    assert [round(t.freq_hz / 10) for t in result.unavoidable] == [44]


def test_unsteady_step_is_noted() -> None:
    x = fan_audio(750, seed=8)
    x[: 3 * RATE] *= 10
    steps = [Step(50, 750, record(x, RATE))]
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert not result.steps[0].steady
    assert "The recording at 50% was unsteady" in result.notes


def test_silent_step_is_noted() -> None:
    steps = [Step(50, 750, record(np.zeros(8 * RATE), RATE))]
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert "No signal at 50%. Was the microphone muted?" in result.notes


def test_pulsing_fans_are_steady_and_reported() -> None:
    audio = fan_audio(1300, seed=1, second_fan=True, second_ratio=1.01)
    audio += 0.05 * np.sin(2 * np.pi * 195 * np.arange(len(audio)) / RATE)
    audio += 0.05 * np.sin(2 * np.pi * 196.95 * np.arange(len(audio)) / RATE)
    pulsing = record(audio, RATE)
    assert pulsing.loudness.spread_db > TH.max_spread_db
    result = analyse_fan("Fan", None, [Step(85, 1300, pulsing)], ROOM, ROOM)
    (step,) = result.steps
    assert step.steady and step.spread_db == pulsing.loudness.spread_db
    assert step.pulses[0].rate_hz == pytest.approx(1.95, abs=0.15)
    assert choose_background([pulsing], TH) is pulsing


def test_swelling_with_a_fan_that_holds_its_speed_is_no_pulse() -> None:
    time = np.arange(8 * RATE) / RATE
    own, other = (0.01 * np.sin(2 * np.pi * f * time) for f in (120, 128))
    room = record(fan_audio(2, seed=99) + other, RATE)
    both = Step(50, 800, record(fan_audio(2, seed=98) + own + other, RATE))
    assert both.recording.pulses
    (step,) = analyse_fan("Fan", None, [both], room, room).steps
    assert step.tones and step.pulses == []


def test_a_fan_whose_sound_follows_nothing_is_not_judged() -> None:
    """Its speed is unknown, and its tones may be its usual sound."""
    speeds = [900, 400, 1200, 600, 1500, 500, 1000]
    steps = [
        Step(40 + 10 * i, None, recording(rpm, i, ((1, 15.0),)))
        for i, rpm in enumerate(speeds)
    ]
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert not result.followed
    assert result.bad == result.fixed == []
    assert analyse({}, rpm=dict.fromkeys(PERCENTS.tolist())).followed


def test_pulse_of_a_background_tone_is_not_the_fans() -> None:
    time = np.arange(8 * RATE) / RATE
    hum = 0.01 * (np.sin(2 * np.pi * 120 * time) + np.sin(2 * np.pi * 122 * time))
    room = record(fan_audio(2, seed=99) + hum, RATE)
    assert room.pulses != ()
    step = Step(50, 750, record(fan_audio(750, seed=8) + hum, RATE))
    (result,) = analyse_fan("Fan", None, [step], room, room).steps
    assert result.pulses == []


def test_followed_series_are_kept() -> None:
    (series,) = analyse({}).series
    assert series.order == pytest.approx(9.0, abs=0.05)


@pytest.mark.parametrize("hz", [700.0, 709.0, 990.0])
def test_confirmed_rattle_is_kept_and_bad(hz: float) -> None:
    """Also close to the 8th and on the 11th multiple of the fan's own 90 Hz."""
    steps: list[Step] = []
    for i, p in enumerate(PERCENTS.tolist()):
        rattle = ((hz, 2e-3),) if p == 40 else ()
        once, again = (recording(p * 15, seed, (), rattle) for seed in (i, 50 + i))
        steps.append(Step(p, p * 15, once, again))
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert result.bad == [BadRange(40, 40, 600, 600)]
    (tone,) = result.fixed
    assert tone.confirmed and tone.steps == (6,)


def test_a_rattle_is_told_from_the_fans_own_tone_without_a_speed_signal() -> None:
    """Even at one speed, as its own tone is followed there."""
    steps: list[Step] = []
    for i, p in enumerate(PERCENTS.tolist()):
        rattle = ((700.0, 2e-3),) if p == 40 else ()
        once, again = (recording(p * 15, seed, (), rattle) for seed in (i, 50 + i))
        steps.append(Step(p, None, once, again))
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert result.bad == [BadRange(40, 40, None, None)] and result.followed
    (tone,) = result.fixed
    assert tone.confirmed and tone.freq_hz == pytest.approx(700, abs=3)


def test_a_tone_where_the_fans_speed_is_unknown_leaves_it_unclear() -> None:
    """Below 60% nothing follows its speed, and at 40% something is heard twice."""
    steps: list[Step] = []
    for i, p in enumerate(PERCENTS.tolist()):
        if p >= 60:
            steps.append(Step(p, None, recording(p * 15, i)))
            continue
        tone = ((300.0, 2e-3),) if p == 40 else ()
        once, again = (recording(2, seed, (), tone) for seed in (i, 50 + i))
        steps.append(Step(p, None, once, again))
    result = analyse_fan("Fan", None, steps, ROOM, ROOM)
    assert result.bad == [] and not result.followed


def test_tone_at_every_speed_without_a_speed_signal() -> None:
    """The fan's own tone moves meanwhile, so this one is not its speed."""
    result = analyse({}, constant=[(440, 2e-2)], rpm=dict.fromkeys(PERCENTS.tolist()))
    assert result.bad == [] and result.followed
    assert [round(t.freq_hz / 10) for t in result.unavoidable] == [44]


def at_level(level_db: float, spread_db: float) -> Recording:
    return Recording(ROOM.spectrum, Loudness(level_db, spread_db))


def test_unsteady_background_is_never_chosen() -> None:
    quiet_but_unsteady, louder, loudest = (
        at_level(-90, 19),
        at_level(-80, 2),
        at_level(-70, 2),
    )
    chosen = choose_background([loudest, quiet_but_unsteady, louder], TH)
    assert chosen is louder
    with pytest.raises(ValueError, match="no steady recording of the background noise"):
        choose_background([quiet_but_unsteady], TH)
