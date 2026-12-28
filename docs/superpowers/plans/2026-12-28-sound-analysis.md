# Sound Analysis (Piece 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tell, from recordings of one fan at known speeds, how loud each speed is and which speeds hum, and show the chosen microphone live, shipped as a portable Windows zip.

**Architecture:** Pure functions in `dsp/` turn audio into spectra, loudness, tones and bad ranges. `analysis.py` joins them, `profile/` saves the result, a command line runs it on WAV files. `audio/` and `ui/` are thin Windows-only layers on top.

**Tech Stack:** Python 3.14, uv, numpy, scipy, sounddevice 0.5.6, dearpygui 2.3.1, pytest, PyInstaller 6.22.

**Spec:** `docs/superpowers/specs/2026-12-28-acousticurve-design.md` (section 8; packaging in section 6)

## Global Constraints

- `requires-python = ">=3.14,<3.15"`; `.python-version` is `3.14`.
- `sounddevice`, `dearpygui` and `pyinstaller` carry the marker `sys_platform == 'win32'`. Import them inside functions, so every module imports on Linux.
- `dsp/` does no I/O and imports nothing from the other packages.
- Every threshold lives in `dsp/thresholds.py`; no numeric threshold elsewhere.
- Levels are relative. The text "dB(A)" appears only as "dB(A), estimated", for a UMIK-1 with its calibration file and input volume confirmed at 100 %.
- Live markers say "tone", never "fan tone".
- Never commit audio, or the UMIK-1 calibration file. Raw audio is never saved by the app.
- Nothing in this piece talks to FanControl or moves a fan.
- **Lint, added by the owner 2026-12-28:** ruff and pyrefly at the LedFx repositories' strictest settings (`pyproject.toml`), on `src`, `tests` and `typings`, with no baseline, `noqa` or `type: ignore`. Every task ends with both clean. Libraries without types get a stub in `typings/`.
- Linux tests: `uv run pytest`. Windows work happens in a copy at `E:\Build\acousticurve` (`/mnt/e/Build/acousticurve`), with `/mnt/e/scoop/shims/uv.exe`; never share the Linux `.venv`.

## Review Focus

1. A muted microphone gives digital silence: say "no signal", never `-inf`, `nan` or a very quiet fan. (Tasks 2, 7)
2. A fan reads 0 rpm at a low percentage but works higher up: leave that step out of speed tracking, no division by zero. (Task 5)
3. The microphone is unplugged, or taken by another program, during the live view: show a message, keep the window open. (Tasks 7, 8)
4. A recording is too short, or its sample rate differs from its reference: name the file in the error. (Task 6)
5. The CSV was saved by Excel (BOM, blank lines) or names a missing file: accept the first, name the row for the second. (Task 6)

## Files

| File in `src/acousticurve/` | Responsibility |
| --- | --- |
| `dsp/thresholds.py` | `Thresholds`, the only home for tunable numbers |
| `dsp/weighting.py` | A-weighting |
| `dsp/spectrum.py` | `Spectrum`, averaged spectrum and noise floor |
| `dsp/loudness.py` | Loudness, steadiness, background subtraction |
| `dsp/tones.py` | Tones, constant tones, speed-following series |
| `dsp/badspeeds.py` | Trend, bad steps, fixed tones, ranges |
| `analysis.py` | One fan's sweep in, `FanResult` out |
| `profile/store.py` | `Profile`, JSON and spectra files |
| `cli.py`, `recordings.py` | `analyse` command; CSV and WAV reading |
| `audio/calibration.py`, `audio/devices.py`, `audio/capture.py` | Calibration file, WASAPI list, live input |
| `ui/live.py`, `ui/app.py` | Live-view state (no GUI); the window |
| `packaging/` (repository root) | PyInstaller spec and build script |

---

### Task 1: Project setup and A-weighting

**Files:** Modify `pyproject.toml`, `.python-version`, `.gitignore`. Create `src/acousticurve/dsp/{__init__,thresholds,weighting}.py`, `tests/test_weighting.py`.

**Produces:** `a_weighting_db(freqs: NDArray) -> NDArray` (finite at 0 Hz: clamp frequency to 1e-6); frozen dataclass `Thresholds` with defaults `tone_excess_db=8.0, background_tone_excess_db=6.0, same_frequency_hz=3.0, follow_tolerance=0.03, follow_min_steps=3, follow_min_steps_no_rpm=5, bad_above_trend_db=6.0, background_margin_db=3.0, max_spread_db=5.0, min_trend_steps=5`.

- [ ] **Step 1: Commit what exists.** On `main`: `git add .gitignore .python-version README.md pyproject.toml src docs && git commit -m "Start AcoustiCurve: scaffold, design and first plan"`, then `git switch -c sound-analysis`.
- [ ] **Step 2: Set up.** Apply the version and dependency constraints; description "Finds the quiet speeds of your PC's fans with a microphone"; dev group `pytest` and `pyinstaller`. Ignore `data/`, `*.wav`, `*.zip`. Run `uv sync`; expect success on 3.14.
- [ ] **Step 3: Write the failing test.**

```python
NOMINAL = {20:-50.5,25:-44.7,31.5:-39.4,40:-34.6,50:-30.2,63:-26.2,80:-22.5,100:-19.1,125:-16.1,160:-13.4,
  200:-10.9,250:-8.6,315:-6.6,400:-4.8,500:-3.2,630:-1.9,800:-0.8,1000:0,1250:.6,1600:1.0,2000:1.2,2500:1.3,
  3150:1.2,4000:1.0,5000:.5,6300:-.1,8000:-1.1,10000:-2.5,12500:-4.3,16000:-6.6,20000:-9.3}

def test_matches_iec_61672_at_exact_band_frequencies():
    nominal = np.array(list(NOMINAL))
    exact = 1000 * 10 ** (np.round(10 * np.log10(nominal / 1000)) / 10)  # 158.49 for "160"
    assert np.abs(a_weighting_db(exact) - np.array(list(NOMINAL.values()))).max() < 0.1

def test_zero_hertz_is_finite():
    assert np.isfinite(a_weighting_db(np.array([0.0]))).all()
```

- [ ] **Step 4:** Run `uv run pytest`; expect an import error.
- [ ] **Step 5: Implement** with the IEC constants 20.598997, 107.65265, 737.86223, 12194.217 and offset +1.9997 dB.
- [ ] **Step 6:** Run `uv run pytest`; expect 2 passed. Commit "Add A-weighting".

### Task 2: Spectrum and loudness

**Files:** Create `dsp/spectrum.py`, `dsp/loudness.py`, `tests/synth.py`, `tests/test_spectrum.py`, `tests/test_loudness.py`.

**Consumes:** `a_weighting_db`, `Thresholds`.

**Produces:**
- `Spectrum(freqs, level_db)`, frozen; cached `floor_db` (running median, 81 bins) and `excess_db = level_db - floor_db`.
- `compute_spectrum(samples, rate, correction_db: Callable[[NDArray], NDArray] | None = None) -> Spectrum`: A-weighted Welch PSD in dB, Hann, 50 % overlap, segment = smallest power of two >= 0.6 * rate (32768 at 48 kHz), mean removed, power floored at 1e-20. `correction_db(freqs)` is subtracted. Raises `ValueError("recording is shorter than 2 seconds")`.
- `Loudness(level_db: float, spread_db: float, silent: bool)`; `measure_loudness(samples, rate, correction_db=None) -> Loudness`: A-weighted power of each 100 ms Hann block, 20 Hz to min(20 kHz, rate/2); median, and 90th minus 10th percentile. All-zero samples: `silent=True, level_db=-200.0, spread_db=0.0`.
- `is_steady(loudness, th) -> bool`: not silent and spread <= `max_spread_db`.
- `above_background(level_db, background_db, th) -> tuple[float, bool]`: power-subtracted level and `False`; when less than `background_margin_db` above, `(level_db, True)`, meaning "at most this".
- `tests/synth.py`: `fan_audio(rpm, *, seed, blades=9, seconds=8, bumps={}, second_fan=False, constant=(), clicks=False) -> NDArray` at 48 kHz.

- [ ] **Step 1: Write `tests/synth.py`** exactly so, because later tests depend on its levels:

```python
RATE = 48000
def _noise(rng, n, amp):
    w = np.fft.rfft(rng.normal(size=n)); f = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(w / np.sqrt(1 + f / 300), n) * amp

def fan_audio(rpm, *, seed, blades=9, seconds=8, bumps={}, second_fan=False, constant=(), clicks=False):
    """bumps: {harmonic: extra dB}; constant: [(hz, amplitude)]; second_fan runs 4.5 % faster."""
    rng = np.random.default_rng(seed); n = seconds * RATE; t = np.arange(n) / RATE; g = (rpm / 1500) ** 2.5
    x = _noise(rng, n, 1e-3) + _noise(rng, n, 2e-2 * g)
    for rev in [rpm / 60] + ([rpm / 60 * 1.045] if second_fan else []):
        for k, a in ((1, 3e-3), (2, 1e-3), (3, 6e-4)):
            x += a * g * 10 ** (bumps.get(k, 0) / 20) * np.sin(2 * np.pi * rev * blades * k * t + rng.uniform(0, 6))
    for f, a in [(2000, 1.5e-4), (3000, 1.5e-4), (6000, 1.5e-4), (7000, 1.5e-4), *constant]:  # the mic's own tones
        x += a * np.sin(2 * np.pi * f * t)
    if clicks:
        for p in rng.integers(0, n - 500, 6): x[p:p + 400] += rng.normal(size=400) * 0.05
    return x
```

- [ ] **Step 2: Write the failing tests.**

```python
def test_sine_peaks_at_its_frequency():
    s = compute_spectrum(0.1 * np.sin(2 * np.pi * 440 * np.arange(8 * RATE) / RATE), RATE)
    assert abs(s.freqs[np.argmax(s.excess_db)] - 440) < 1.5
def test_short_recording_is_refused():
    with pytest.raises(ValueError, match="shorter than 2 seconds"): compute_spectrum(np.zeros(RATE), RATE)
def test_doubling_amplitude_adds_6_db():
    x = fan_audio(1000, seed=1)
    assert measure_loudness(2 * x, RATE).level_db - measure_loudness(x, RATE).level_db == pytest.approx(6.02, abs=0.01)
def test_clicks_barely_change_loudness():
    a, b = (measure_loudness(fan_audio(1000, seed=1, clicks=c), RATE) for c in (False, True))
    assert abs(a.level_db - b.level_db) < 0.5
def test_noise_burst_makes_it_unsteady():
    x = fan_audio(600, seed=1); assert is_steady(measure_loudness(x, RATE), Thresholds())
    x[: 3 * RATE] *= 10; assert not is_steady(measure_loudness(x, RATE), Thresholds())
def test_silence_is_reported_not_measured():
    m = measure_loudness(np.zeros(8 * RATE), RATE)
    assert m.silent and np.isfinite(m.level_db) and not is_steady(m, Thresholds())
def test_background_subtraction():
    assert above_background(-60.0, -70.0, Thresholds()) == (pytest.approx(-60.46, abs=0.01), False)
    assert above_background(-68.0, -70.0, Thresholds()) == (-68.0, True)
```

- [ ] **Step 3:** Run; expect import errors. **Step 4: Implement both modules.** **Step 5:** Run `uv run pytest`; expect all passed. Commit "Measure spectrum and loudness".

### Task 3: Tones and speed-following series

**Files:** Create `dsp/tones.py`, `tests/test_tones.py`.

**Consumes:** `Spectrum`, `Thresholds`, `fan_audio`.

**Produces:**
- `Tone(freq_hz: float, level_db: float, excess_db: float)`, frozen.
- `find_tones(spec, min_excess_db, low_hz=20.0, high_hz=8000.0) -> list[Tone]` (`find_peaks` on `excess_db`, distance 4).
- `constant_frequencies(steps: list[Spectrum], backgrounds: list[Spectrum], th) -> list[float]`: every background tone, plus any frequency found within `same_frequency_hz` in at least `max(3, len(steps) // 2)` steps; both searched at `background_tone_excess_db`.
- `without(tones, freqs, th) -> list[Tone]` drops tones within `same_frequency_hz` of any of `freqs`.
- `Series(order: float, run: int)`, frozen: `order` is Hz per (revolution per second).
- `find_series(tones: list[list[Tone]], rev_per_s: NDArray, min_run: int, th, orders=(2.0, 20.0)) -> list[Series]`.
- `find_series_without_rpm(tones, percents, th) -> tuple[NDArray, list[Series]]`: pseudo speeds and series.

- [ ] **Step 1: Write the failing tests.** Shared helper: `sweep(**kw)` gives spectra of `fan_audio(p * 15, seed=i, **kw)` for `p` in 10, 15 ... 100; `tones_of(specs, constants)` applies `find_tones` at 8 dB, then `without`. The background is `fan_audio(2, seed=99)`.

```python
def orders(series): return sorted(s.order for s in series)
def test_blade_tone_is_followed():        # 9 blades
    assert orders(series_of(sweep())) == [pytest.approx(9.0, abs=0.05)]
def test_two_fans_on_one_header_are_both_followed():
    found = orders(series_of(sweep(second_fan=True)))
    assert any(abs(o - 9.0) < 0.05 for o in found) and any(abs(o - 9.405) < 0.05 for o in found)
def test_constant_tone_is_not_a_fan():
    specs = sweep(constant=[(440, 2e-3)])
    assert any(abs(f - 440) < 3 for f in constant_frequencies(specs, [BACKGROUND], Thresholds()))
    assert orders(series_of(specs)) == [pytest.approx(9.0, abs=0.05)]
def test_no_fan_gives_no_series():
    assert series_of([compute_spectrum(fan_audio(2, seed=i), RATE) for i in range(19)]) == []
def test_fan_without_speed_signal():      # real speed is (percent + 4) * 15 rpm, unknown to the code
    specs = [compute_spectrum(fan_audio((p + 4) * 15, seed=i), RATE) for i, p in enumerate(PERCENTS)]
    _, series = find_series_without_rpm(tones_of(specs), PERCENTS, Thresholds())
    assert series and series[0].run >= 15
```

- [ ] **Step 2:** Run; expect import errors.
- [ ] **Step 3: Implement.** The search, proven in a prototype on real and simulated recordings:

```text
find_series: repeat until no candidate is left:
  for every remaining tone (step i) with order q = freq / rev[i] inside `orders`:
      in each step j take the tone whose order is nearest q; it hits if within follow_tolerance of q
      run = longest streak of neighbouring steps that hit; keep the candidate if run >= min_run
  take the candidate with the longest run, ties to the smallest mean error
  order = median of its hits' orders; record Series(order, run)
  remove from every step all tones within 2 % of 1..12 times that order
finally drop any series whose order is within 1 % of a whole multiple (>= 2) of another's
find_series_without_rpm: for offset in -5..20 step 1 (skip if any percent + offset <= 0):
  rev = (percent + offset) / 100 * 25; find_series(min_run=follow_min_steps_no_rpm, orders=(1, 40))
  return the offset whose first series has the longest run; no series: offset 0 and []
```

- [ ] **Step 4:** Run `uv run pytest`; expect all passed. Commit "Find tones that follow fan speed".

### Task 4: Bad speeds

**Files:** Create `dsp/badspeeds.py`, `tests/test_badspeeds.py`.

**Consumes:** Task 3's names.

**Produces:**
- `bad_steps(steps: list[Spectrum], rev_per_s, series, constants, th) -> NDArray[bool]`.
- `FixedTone(freq_hz: float, steps: tuple[int, ...], confirmed: bool)`; `fixed_tones(steps, repeats: list[Spectrum | None], rev_per_s, series, constants, th) -> list[FixedTone]`: tones over 8 dB, not constant and not within 2 % of any series' multiples 1-12, grouped within `same_frequency_hz`. Confirmed when every step holding it has a repeat that shows it too.
- `BadRange(low_percent, high_percent, low_rpm: float | None, high_rpm: float | None)`; `merge_ranges(percents, rpms, bad) -> list[BadRange]`.

- [ ] **Step 1: Write the failing tests** (`bad_percents(bumps_by_percent, **kw)` runs a sweep, 10-100 % in fives, and returns the bad percentages).

```python
@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_hum_is_found(width):
    hum = [50 + 5 * i for i in range(width)]
    assert bad_percents({p: {1: 15} for p in hum}) == hum
def test_harmonic_loud_at_one_speed_is_found(): assert bad_percents({55: {2: 15}}) == [55]
def test_hum_with_two_fans(): assert bad_percents({60: {1: 15}}, second_fan=True) == [60]
@pytest.mark.parametrize("kw", [{}, {"clicks": True}, {"second_fan": True}, {"constant": [(440, 2e-3)]}])
def test_no_false_alarms(kw): assert bad_percents({}, **kw) == []
def test_rattle_counts_only_when_repeated():
    # 700 Hz at 2e-3, only in the 40 and 45 % recordings; once with repeats that contain it, once without
    assert [(t.steps, t.confirmed) for t in rattle(repeated=True)] == [((6, 7), True)]
    assert [t.confirmed for t in rattle(repeated=False)] == [False]
def test_ranges_merge_neighbours():
    assert merge_ranges([10, 15, 20, 25], [150, 225, 300, None], np.array([False, True, True, False])) == [BadRange(15, 20, 225, 300)]
```

- [ ] **Step 2:** Run; expect import errors.
- [ ] **Step 3: Implement.** Per series and harmonic 1-8 (skip above 8 kHz):

```text
level at expected frequency f: search bins within max(3 Hz, 1 % of f); drop bins within 4 Hz of a constant tone, and
  bins nearer another series' harmonic than f; if under 40 % of the bins (or fewer than 2) remain: nan
  else the bin with the largest excess gives (level, excess)
trend: skip the harmonic with fewer than min_trend_steps values. Theil-Sen of level on log10(rev_per_s); then up to
  three times refit on steps with residual < 4 dB, stopping if fewer than max(5, half the values) remain
bad where residual >= bad_above_trend_db and excess >= tone_excess_db
```

- [ ] **Step 4:** Run `uv run pytest`; expect all passed. Commit "Find the speeds that hum".

### Task 5: Fan analysis and saved profile

**Files:** Create `analysis.py`, `profile/{__init__,store}.py`, `tests/test_analysis.py`, `tests/test_profile.py`.

**Produces:**
- `Recording(spectrum: Spectrum, loudness: Loudness)`; `Step(percent: float, rpm: float | None, recording: Recording, repeat: Recording | None = None)`.
- `StepResult(percent, rpm, level_db, at_background: bool, steady: bool, tones: list[Tone])`; `FanResult(name, identifier: str | None, steps: list[StepResult], bad: list[BadRange], unconfirmed: list[FixedTone], unavoidable: list[FixedTone], notes: list[str])`.
- `choose_background(candidates: list[Recording], th) -> Recording`: quietest steady one; `ValueError("no steady background recording")` if none.
- `analyse_fan(name, identifier, steps, room: Recording, reference: Recording, th=Thresholds()) -> FanResult`. Confirmed fixed tones in fewer than half the steps make those steps bad; in half or more they go to `unavoidable`. If no step has rpm above 0, use the no-rpm path. Fewer than five usable steps: no bad speeds, and the note "Too few speeds to judge hums".
- `Profile(microphone: str, mode: str, calibration: str | None, fans: list[FanResult])`; `save_profile(profile, spectra: dict[str, Spectrum], path)` writes `path` (JSON, `"format_version": 1`) and `path` with suffix `.spectra.npz`, each through a temporary file and rename; `load_profile(path) -> Profile` raises `ValueError` naming the version when it is not 1.

- [ ] **Step 1: Write the failing tests:**
  - `test_hum_reaches_the_result`: 15 dB bump at 50 and 55 %; `bad == [BadRange(50, 55, 750, 825)]`.
  - `test_stalled_step_is_left_out`: the 10 % step has `rpm=0`; same `bad`, no exception or numpy warning (`warnings.simplefilter("error")`), and the step is still in `steps`.
  - `test_all_zero_rpm_uses_percent`: all `rpm=0`, 15 dB bump at 55 %; `bad` has one range containing 55, with `low_rpm is None`.
  - `test_quiet_fan_is_at_background`: a step equal to the reference gives `at_background is True`.
  - `test_few_steps_are_not_judged`: four steps give `bad == []` and the note.
  - `test_unsteady_background_is_never_chosen`: a quieter unsteady candidate loses; only unsteady ones raise.
  - `test_profile_round_trip`: `load_profile` equals what was saved; no samples in either file (npz keys end in `/freqs` or `/level_db`).
  - `test_newer_profile_is_refused`: version 2 raises `ValueError` matching "2".
- [ ] **Step 2:** Run; expect import errors. **Step 3: Implement.** **Step 4:** Run; expect all passed. Commit "Analyse a fan and save its profile".

### Task 6: Analyse command, checked on the real recordings

**Files:** Create `recordings.py`, `cli.py`, `tests/make_owner_fixture.py`, `tests/data/owner-2026-11-11.npz`, `tests/test_cli.py`, `tests/test_owner_recordings.py`. Modify `pyproject.toml` (`acousticurve = "acousticurve.cli:main"`), `__init__.py` (drop `main`), `README.md`.

**Produces:**
- `read_wav(path) -> tuple[NDArray, int]`: first channel, floats in -1..1, for 16, 24 and 32-bit integer and float WAVs (`scipy.io.wavfile`).
- CSV columns `fan,role,percent,rpm,wav`; `role` is `room`, `reference`, `step` or `repeat`; `rpm` may be blank. A fan with no `reference` uses the room. Read with `utf-8-sig`, skip blank lines.
- `acousticurve analyse CSV --out PROFILE.json`: WAV paths are relative to the CSV. Prints a line per fan ("Exhaust: hums at 45-55 %" or "Exhaust: no humming speeds found") plus notes. User errors print one line to stderr and exit 2. With no arguments, `main` opens the window (Task 8).

- [ ] **Step 1: Make the fixture.** `make_owner_fixture.py FOLDER OUT` reads `steps_robust.csv` (columns `group, level, rpm, wav`) and stores per recording: group, level, rpm (nan if blank), loudness level and spread, and `level_db` up to 8 kHz as float16. Run it on `the folder of the recordings`; expect 31 recordings and under 1 MB.
- [ ] **Step 2: Write the failing tests.**

```python
def test_only_the_spoiled_baselines_are_unsteady(owner):
    assert [not is_steady(r.loudness, TH) for r in owner.baselines] == [True, False, False, False, True, False]
@pytest.mark.parametrize("group,level,hz", [("bottom_intakes", 75, 243), ("bottom_intakes", 100, 306), ("cpu", 100, 221), ("cpu", 100, 231)])
def test_known_fan_tones_are_found(owner, group, level, hz):
    assert any(abs(t.freq_hz - hz) <= 3 for t in owner.tones(group, level))   # background tones removed
@pytest.mark.parametrize("group", ["cpu", "bottom_intakes", "exhaust", "gpu"])
def test_microphone_tones_are_not_the_fans(owner, group):
    for step_tones in owner.series_tones(group):    # tones that belong to a found series
        assert not any(abs(t.freq_hz - 1000 * round(t.freq_hz / 1000)) <= 3 for t in step_tones if t.freq_hz > 900)
def test_baselines_posing_as_a_sweep(owner):
    result = owner.analyse_baselines_as_sweep(rpms=[375, 600, 825, 1050, 1275, 1500])
    assert result.bad == [] and all(not t.confirmed for t in result.unconfirmed)
```

  In `test_cli.py`, with synthetic WAVs in `tmp_path`: a full run writes a profile and prints "hums at 50-55 %"; a CSV with BOM and blank lines works; a missing WAV, a 1-second WAV, a rate different from its reference, and no `room` row each exit 2 with stderr naming the row or file and no traceback.
- [ ] **Step 3:** Run; expect failures. **Step 4: Implement**, and document the command and CSV in the README.
- [ ] **Step 5:** Run `uv run pytest`; expect all passed. Check `git status` shows no WAV. Commit "Add analyse command and check it on real recordings".

### Task 7: Microphones and calibration

**Files:** Create `audio/{__init__,calibration,devices,capture}.py`, `tests/test_calibration.py`, `tests/test_audio.py`.

**Produces:**
- `Calibration(freqs, gain_db, sensitivity_db: float | None)` with `correction_db(freqs)` (interpolated, held flat outside the table); `load_calibration(path)` for miniDSP text: optional header containing `Sens Factor =X.XXXdB`, then `frequency gain` rows; `ValueError` naming the file if there are none.
- `estimated_dba_offset(mic_name, calibration, volume_confirmed) -> float | None`: `94 + 18 + 3.01 - sensitivity_db` when the name contains "umik-1" (any case), sensitivity is known and volume is confirmed; else `None`. The formula is the owner's `noise.py`.
- `InputDevice(index, name, channels, default_rate)`; `list_inputs() -> list[InputDevice]` (host API "Windows WASAPI", input channels > 0); `refresh_inputs()` (`sd._terminate()`, `sd._initialize()`, then list; only with no stream open).
- `LiveInput(device, on_block)` with `start()`, `stop()`, `rate`, `mode` ("exclusive" or "shared") and `error: str | None`. Tries exclusive then shared; within each, 48000 then the default rate, and 1 channel then the device's count. `on_block(samples_1d, clipped: bool)` runs on the audio thread. If nothing opens: `MicrophoneError("Could not open NAME. Another program may be using it.")`. A stream that ends by itself sets `error` to "NAME stopped. Was it unplugged?".

- [ ] **Step 1: Write the failing tests** against a fake `sd` patched over the module's lazy `_sd()`: only WASAPI inputs listed; exclusive refused falls back to shared; 48000 refused falls back to the default rate; everything refused raises `MicrophoneError` with the name; `finished_callback` without `stop()` sets `error`; samples at 1.0 report `clipped`. For calibration: a made-up file parses, 3 dB at 1 kHz lowers a 1 kHz tone by 3 dB, offsets are `None` for another microphone and for unconfirmed volume.
- [ ] **Step 2:** Run; expect failures. **Step 3: Implement.** **Step 4:** Run `uv run pytest`; expect all passed.
- [ ] **Step 5: Check on Windows.** Check E: has 5 GB free, copy the tree without `.venv` and `.git` to `/mnt/e/Build/acousticurve`, run `uv.exe sync` and `uv.exe run pytest` there; expect all passed. List inputs; expect the owner's microphone once. Do not open it here: exclusive mode can cut the microphone off from a call. Commit "Open microphones without Windows noise suppression".

### Task 8: Live window

**Files:** Create `ui/{__init__,live,app}.py`, `tests/test_live.py`. Modify `cli.py`, `README.md`.

**Produces:**
- `LiveView(rate, correction_db=None)` with thread-safe `add(samples, clipped)`, `snapshot() -> LiveSnapshot | None` (`None` until 2 s have arrived) and `reset_peaks()`. Keeps the last 2 s. `LiveSnapshot(spectrum, peak_hold_db, level_db, silent, clipped, tones)`; tones at 8 dB; clipped stays true for 1 s.
- `run_window() -> int`.

- [ ] **Step 1: Write the failing tests:** `None` before 2 s; a 440 Hz tone appears in `tones`; peak hold keeps a tone after it stops and `reset_peaks` clears it; silence sets `silent`; `add` from a second thread while calling `snapshot` raises nothing.
- [ ] **Step 2:** Run; expect failures. **Step 3: Implement `LiveView`**; run; expect passed.
- [ ] **Step 4: Implement the window.** Top row: microphone picker, Refresh, Start/Stop, optional calibration file, level. Below: spectrum on a log axis, 20 Hz to 20 kHz, with the live line, the peak-hold line and up to five strongest tones marked "tone 243 Hz". Snapshots at 10 Hz, off the render path. The microphone is opened only by Start, with this line beside it: "While this runs, other programs may lose the microphone." Fixed texts: shared mode "Windows may be filtering this microphone, so steady noise can read too low."; silence "No signal. Is the microphone muted?"; clipping "Too loud: lower the microphone's input level.". `MicrophoneError` and `LiveInput.error` show in the same status line and return the button to Start. For a UMIK-1 with its file, a checkbox "Input volume is at 100 %" turns on "dB(A), estimated"; otherwise the level is labelled "relative dB".
- [ ] **Step 5: Check on Windows with the owner,** after asking that no call is using the microphone: the spectrum moves; Refresh finds a microphone plugged in afterwards; unplugging it shows the message and the window survives. Save a screenshot for the owner. Commit "Show the microphone live".

### Task 9: Portable zip

**Files:** Create `packaging/acousticurve.spec`, `packaging/build.ps1`, `packaging/entry.py`. Modify `cli.py`, `README.md`, `tests/test_cli.py`.

**Produces:** `dist/AcoustiCurve-<version>-win64.zip`, one folder holding `AcoustiCurve.exe` (no console, opens the window) and `acousticurve-cli.exe` (console). `acousticurve self-check` imports every dependency, lists inputs, analyses a short generated sweep, prints "OK" and exits 0; on Linux it skips the Windows parts.

- [ ] **Step 1: Write the failing test** for `self-check` on Linux (exit 0, "OK"); run; expect failure; implement; run; expect passed.
- [ ] **Step 2: Write the PyInstaller spec** (one-folder, both programs sharing files, no UPX) and `build.ps1`: `uv sync`, `uv run pytest`, build, zip. It stops at the first failure.
- [ ] **Step 3: Build** in `E:\Build\acousticurve`. Expect the zip.
- [ ] **Step 4: Check the zip.** Unzip into a new folder whose path contains a space. With `PATH` set to only `C:\Windows\System32`, run `acousticurve-cli.exe self-check`; expect "OK" and exit code 0. Run its `analyse` on a synthetic sweep; expect the same bad ranges as Linux. Start `AcoustiCurve.exe`; expect the window. Record the zip's size.
- [ ] **Step 5:** Add to the README: unzip and run, the possible SmartScreen warning because the program is unsigned, and delete the folder to remove it. Commit "Package as a portable zip". Copy the zip to the owner's Downloads, then delete the build tree.
