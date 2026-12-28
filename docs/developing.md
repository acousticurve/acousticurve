# Developing

You need [uv](https://docs.astral.sh/uv/). It fetches the right Python, 3.14, by itself.

```sh
uv sync
uv run pytest
uv run prek run --all-files
```

The last line runs ruff and pyrefly, both with strict settings. `uv run prek install` runs them before each commit.

## What runs where

The tests run on Linux and Windows, with stand-ins for FanControl, the microphone and .NET. The window with real
microphones and the real FanControl, and the packaged program, need Windows.

```sh
# On Windows: the window, and the window with simulated fans, one of which hums
uv run acousticurve
uv run python -m acousticurve.ui.demo

# Anywhere
uv run acousticurve analyse sweep.csv --out result.json
```

If you use one checkout from both Windows and WSL, give each its own virtual environment. They cannot share `.venv`.

## Where things are

```text
src/acousticurve/
  audio/        microphones, recording, calibration files
  dsp/          loudness, tones, hums, pulses; numbers in, numbers out
  fancontrol/   connection, test config, guards, giving the fans back, safety helper
  measure/      the sound test, and the cooling test that is not in the window yet
  curves/       building fan curves; not in the window yet
  profile/      saving and loading results
  ui/           the window, its state, and the demo
packaging/      builds the zip
typings/        types of libraries that have none
```

- `dsp/` and `curves/` know nothing about FanControl, sound devices or the window. Keep it that way.
- The rest of the app uses FanControl only through `FanLink` in `fancontrol/model.py`. If FanControl's connection
  changes, the change stays inside `fancontrol/`.
- Every limit of the analysis is in `dsp/thresholds.py`.
- The approved design of the window is in [ui-design.md](superpowers/specs/2026-12-28-ui-design.md), with the words to
  use. The reasons behind everything else are in the [design](superpowers/specs/2026-12-28-acousticurve-design.md).

## Fans need care

A mistake here can leave somebody's PC with slow fans. For a change in `fancontrol/` or `measure/`, say in the pull
request what happens to the fans if the app, FanControl or Windows stops at that very moment, and add a test for it.
Try it on a real PC only while you sit beside it.

Tests must not contain recordings. Use made-up sound, as in `tests/synth.py`, or averaged spectra.

## Build the zip

On Windows:

```powershell
packaging\build.ps1
```

This runs the tests and writes `dist\AcoustiCurve-<version>-win64.zip`. To check it, unzip it into a new folder and
run `.\acousticurve-cli self-check` there.

FanControl's libraries must never be in the zip. The app loads them from the user's own installation, because
[FanControl's licence](https://github.com/Rem0o/FanControl.Releases/blob/master/LICENSE) does not allow others to
distribute them.
