"""Real fans: recordings made on 2026-11-11, kept only as averaged spectra."""

from pathlib import Path

import numpy as np
import pytest
from sweeps import TH

from acousticurve.analysis import (
    FanResult,
    Recording,
    Step,
    analyse_fan,
    choose_background,
)
from acousticurve.dsp.following import belongs, find_lines
from acousticurve.dsp.loudness import Loudness, is_steady
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import (
    Tone,
    constant_frequencies,
    find_tones,
    without,
)

DATA = Path(__file__).parent / "data" / "owner-2026-11-11.npz"


class Owner:
    def __init__(self) -> None:
        self.steps: dict[str, list[Step]] = {}
        with np.load(DATA) as data:
            for i, group in enumerate(data["group"].tolist()):
                level: np.ndarray[tuple[int], np.dtype[np.float64]] = data["level_db"][
                    i
                ].astype(np.float64)
                recording = Recording(
                    Spectrum(data["freqs"], level),
                    Loudness(
                        float(data["loudness_db"][i]), float(data["spread_db"][i])
                    ),
                )
                rpm = float(data["rpm"][i])
                step = Step(
                    float(data["percent"][i]),
                    None if np.isnan(rpm) else rpm,
                    recording,
                )
                self.steps.setdefault(str(group), []).append(step)
        self.baselines = [s.recording for s in self.steps["baseline"]]
        self.background = choose_background(self.baselines, TH)

    def tones(self, group: str, percent: float) -> list[Tone]:
        (step,) = (s for s in self.steps[group] if s.percent == percent)
        constants = constant_frequencies(
            [], [self.background.spectrum], np.array([]), TH
        )
        return without(find_tones(step.recording.spectrum, 8.0), constants, TH)

    def series_tones(self, group: str) -> list[Tone]:
        """Tones taken to be the fan's own."""
        steps = self.steps[group]
        specs = [s.recording.spectrum for s in steps]
        speeds = np.array([(s.rpm or np.nan) / 60 for s in steps])
        percents = np.array([s.percent for s in steps])
        background = [self.background.spectrum]
        constants = constant_frequencies(specs, background, speeds, TH)
        tones = [without(find_tones(s, 8.0), constants, TH) for s in specs]
        lines = find_lines(tones, percents, speeds, constants, TH)
        return [
            tone
            for i, step in enumerate(tones)
            for tone in step
            if any(belongs(tone.freq_hz, float(line.freqs[i])) for line in lines)
        ]

    def analyse_baselines_as_sweep(self) -> FanResult:
        speeds = [(25, 375), (40, 600), (55, 825), (70, 1050), (85, 1275), (100, 1500)]
        steps = [
            Step(percent, rpm, recording)
            for (percent, rpm), recording in zip(speeds, self.baselines, strict=True)
        ]
        return analyse_fan("None", None, steps, self.background, self.background, TH)


@pytest.fixture(scope="module")
def owner() -> Owner:
    return Owner()


def test_only_the_spoiled_baselines_are_unsteady(owner: Owner) -> None:
    unsteady = [not is_steady(r.loudness, TH) for r in owner.baselines]
    assert unsteady == [True, False, False, False, True, False]


@pytest.mark.parametrize(
    ("group", "percent", "hz"),
    [
        ("bottom_intakes", 75, 243),
        ("bottom_intakes", 100, 306),
        ("cpu", 100, 221),
        ("cpu", 100, 231),
    ],
)
def test_known_fan_tones_are_found(
    owner: Owner, group: str, percent: float, hz: float
) -> None:
    assert any(abs(t.freq_hz - hz) <= 3 for t in owner.tones(group, percent))


@pytest.mark.parametrize("group", ["cpu", "bottom_intakes", "exhaust", "gpu"])
def test_microphone_tones_are_not_the_fans(owner: Owner, group: str) -> None:
    for tone in owner.series_tones(group):
        nearest = 1000 * round(tone.freq_hz / 1000)
        assert nearest == 0 or abs(tone.freq_hz - nearest) > 3


def test_cpu_and_exhaust_fans_are_followed(owner: Owner) -> None:
    assert owner.series_tones("cpu") and owner.series_tones("exhaust")


def test_baselines_posing_as_a_sweep(owner: Owner) -> None:
    result = owner.analyse_baselines_as_sweep()
    assert result.series == [] and result.bad == []
    assert not any(t.confirmed for t in result.fixed)
