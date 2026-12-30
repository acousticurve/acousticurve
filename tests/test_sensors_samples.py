import numpy as np
import pytest

from acousticurve.sensors.samples import (
    STEPS,
    Block,
    Channel,
    Run,
    averages,
    joined,
    pack,
    unpack,
)

KINDS = (*STEPS, "Data")
CHANNELS = tuple(Channel(f"/lpc/x/{kind}", kind) for kind in KINDS)
NOON = 1_800_014_400.0


def block(values: np.ndarray, first: int = 0, start_s: float = NOON) -> Block:
    count = len(values)
    time = first + np.arange(count) * 10
    return Block(Run(start_s), CHANNELS[: values.shape[1]], time, values.astype(float))


def test_every_kind_comes_back_as_finely_as_it_is_kept() -> None:
    rng = np.random.default_rng(1)
    before = block(rng.uniform(-3000, 90000, (200, len(KINDS))))
    before.values[rng.random(before.values.shape) < 0.2] = np.nan
    after = unpack(pack(before))
    np.testing.assert_array_equal(after.time, before.time)
    np.testing.assert_array_equal(np.isnan(after.values), np.isnan(before.values))
    off = np.nanmax(np.abs(after.values - before.values), axis=0)
    assert (off[:-1] <= np.array(list(STEPS.values())) / 2 + 1e-9).all()
    exact = before.values[:, -1].astype(np.float32)
    np.testing.assert_array_equal(after.values[:, -1], exact)


def test_a_huge_number_of_an_unknown_kind_is_kept() -> None:
    values = np.zeros((2, len(KINDS)))
    values[:, -1] = 3.5e12, 1e300
    after = unpack(pack(block(values))).values[:, -1]
    assert after[0] == pytest.approx(3.5e12)
    assert np.isnan(after[1])


@pytest.mark.parametrize("value", [1e12, -1e12])
def test_an_absurd_value_does_not_become_a_usual_one(value: float) -> None:
    after = unpack(pack(block(np.array([[value], [20.0]]))))
    assert abs(after.values[0, 0]) > 1e8
    assert after.values[1, 0] == pytest.approx(20)


def test_infinite_is_no_value() -> None:
    assert np.isnan(unpack(pack(block(np.array([[np.inf]])))).values).all()


def test_damaged_bytes_are_noticed() -> None:
    packed = pack(block(np.random.default_rng(2).uniform(20, 90, (60, 3))))
    for at in range(0, len(packed.data), 7):
        data = bytearray(packed.data)
        data[at] ^= 0x55
        with pytest.raises(ValueError, match="damaged"):
            unpack(
                type(packed)(
                    *(packed.run, packed.channels, packed.count),
                    *(packed.start, packed.end, bytes(data)),
                )
            )


def test_joined_blocks_hold_all_readings() -> None:
    parts = [block(np.full((5, 1), i), first=i * 50) for i in range(3)]
    whole = joined(parts)
    assert whole.time.tolist() == list(range(0, 150, 10))
    assert whole.values[:, 0].tolist() == [0.0] * 5 + [1.0] * 5 + [2.0] * 5


def test_averages_are_of_full_five_minutes_of_the_clock() -> None:
    values = np.arange(400.0)[:, None].repeat(2, axis=1)
    values[:, 1] = np.nan
    values[350, 1] = 7.0
    found = averages(block(values, start_s=NOON - 100))
    assert found.mean.time_s.tolist() == [NOON - 300, NOON]
    assert found.mean.values[:, 0].tolist() == [49.5, 249.5]
    assert found.low.values[:, 0].tolist() == [0, 100]
    assert found.high.values[:, 0].tolist() == [99, 399]
    assert np.isnan(found.mean.values[0, 1])
    assert found.low.values[1, 1] == found.high.values[1, 1] == 7
