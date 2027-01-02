"""The names of tones stay, and chance peaks get none."""

import numpy as np
import pytest

from acousticurve.dsp.lasting import (
    LEAST_EXCESS_DB,
    Lasting,
    follow,
    name_loudest,
    named,
)
from acousticurve.dsp.tones import Tone

EVERY_S = 0.3


def tone(hz: float, level_db: float = -60.0, excess_db: float = 15.0) -> Tone:
    return Tone(hz, level_db, excess_db)


class Ears:
    def __init__(self, most: int = 5) -> None:
        self.known: tuple[Lasting, ...] = ()
        self.at = 100.0
        self.most = most

    def look(self, *tones: Tone) -> list[int]:
        self.at += EVERY_S
        self.known = name_loudest(follow(self.known, tones, self.at), self.most)
        return [round(t.freq_hz) for t in named(self.known)]

    def looks(self, seconds: float, *tones: Tone) -> list[list[int]]:
        return [self.look(*tones) for _ in range(round(seconds / EVERY_S))]


def test_a_tone_gets_its_name_after_two_more_seconds() -> None:
    """Each look is at two seconds of sound, so that makes four."""
    shown = Ears().looks(3, tone(218))
    first = shown.index([218]) * EVERY_S
    assert 1.8 <= first <= 2.5
    assert shown[-1] == [218]


def test_chance_peaks_get_no_name() -> None:
    rng = np.random.default_rng(4)
    ears = Ears()
    for _ in range(400):
        peaks = rng.uniform(100, 4000, 6).tolist()
        assert ears.look(tone(218), *map(tone, peaks)) in ([], [218])


def test_a_peak_that_is_there_every_second_time_gets_no_name() -> None:
    ears = Ears()
    for i in range(60):
        assert ears.look(*[tone(450)] * (i % 2)) == []


def test_a_tone_that_is_missed_now_and_then_keeps_its_name() -> None:
    ears = Ears()
    ears.looks(4, tone(164))
    for _ in range(10):
        assert ears.looks(1.5) == [[164]] * 5
        assert ears.look(tone(164)) == [164]


def test_a_tone_that_is_gone_loses_its_name_after_two_seconds() -> None:
    ears = Ears()
    ears.looks(4, tone(164))
    shown = ears.looks(3)
    assert 1.5 <= shown.index([]) * EVERY_S <= 2.1


def test_a_known_tone_may_get_weaker_than_a_new_one() -> None:
    weak = tone(218, excess_db=LEAST_EXCESS_DB + 0.5)
    assert Ears().looks(6, weak)[-1] == []
    ears = Ears()
    ears.looks(4, tone(218))
    assert ears.looks(6, weak)[-1] == [218]


def test_its_number_stays() -> None:
    rng = np.random.default_rng(2)
    ears = Ears()
    ears.looks(4, tone(336))
    numbers = {ears.look(tone(hz))[0] for hz in rng.uniform(334.9, 337.1, 200).tolist()}
    assert len(numbers) == 1


@pytest.mark.parametrize("share", [0.005, -0.005])
def test_a_fan_that_changes_its_speed_slowly_is_followed(share: float) -> None:
    ears = Ears()
    hz = 400.0
    ears.looks(4, tone(hz))
    for _ in range(60):
        hz *= 1 + share * EVERY_S
        (shown,) = ears.look(tone(hz))
        assert shown == pytest.approx(hz, rel=0.012)


def test_a_fan_that_changes_its_speed_quickly_leaves_no_wrong_name() -> None:
    ears = Ears()
    ears.looks(4, tone(400))
    shown = [ears.look(tone(400 + 40 * i)) for i in range(1, 20)]
    assert all(names == [] for names in shown[8:])
    assert ears.looks(4, tone(1200))[-1] == [1200]


def test_two_of_almost_equal_level_keep_their_places() -> None:
    rng = np.random.default_rng(7)
    ears = Ears()
    shown: list[list[int]] = []
    for _ in range(100):
        one, other = (-60 + rng.normal(size=2)).tolist()
        shown.append(ears.look(tone(164, one), tone(335, other)))
    assert len({tuple(s) for s in shown if s}) == 1


def test_the_loudest_have_a_name_and_do_not_take_turns() -> None:
    rng = np.random.default_rng(7)
    ears = Ears(most=2)
    sets: set[tuple[int, ...]] = set()
    for _ in range(100):
        levels = (np.array([-50, -60, -60]) + rng.normal(size=3)).tolist()
        shown = ears.look(*map(tone, (218, 438, 656), levels))
        if shown:
            sets.add(tuple(shown))
    assert len(sets) == 1 and next(iter(sets))[0] == 218
    louder = ears.looks(5, tone(218, -50), tone(438), tone(656), tone(164, -40))[-1]
    assert louder == [164, 218]
