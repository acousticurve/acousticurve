# Developing

You need [uv](https://docs.astral.sh/uv/). It installs the right Python version (3.14) automatically.

```sh
uv sync
uv run pytest
uv run prek run --all-files
```

The last line runs ruff and pyrefly, both with strict settings. `uv run prek install` runs them before each commit.

## What runs where

The tests run on Linux and Windows and simulate FanControl, the microphone and .NET. You need Windows to run the app
with real microphones and the real FanControl, and to build the package.

```sh
# On Windows: the app, and a demo with simulated fans, one of which hums
uv run acousticurve
uv run python -m acousticurve.ui.demo

# The MCP server for that demo or for your own checkout, with the folder that has the results
uv run python -m acousticurve.assistant --data data

# Anywhere
uv run acousticurve analyse sweep.csv --out result.json
```

If you use the same checkout from Windows and WSL, use a separate virtual environment for each. They can't share
`.venv`.

## Where things are

```text
src/acousticurve/
  audio/        microphones, recording, calibration files
  dsp/          loudness, tones, hums, pulsing; numbers in, numbers out
  fancontrol/   connection, test config, overheat protection, restoring settings, safety helper
  measure/      the sound test, the cooling test and the loads that it runs
  curves/       creating fan curves, and checking their speeds
  profile/      saving and loading results
  sensors/      recording all sensors while the app is open, and exporting them
  assistant/    the MCP server for AI assistants, its skills, and the window's side of it
  ui/           the window, its state, and the demo
packaging/      builds the zip
typings/        type stubs for libraries that don't include any
```

- `dsp/` and `curves/` don't depend on FanControl, audio devices or the user interface. Keep it that way.
- The rest of the app only uses FanControl through `FanLink` in `fancontrol/model.py`. If FanControl's interface
  changes, only `fancontrol/` has to change.
- The MCP server in `assistant/` is a program of its own, without a way to a fan or a microphone. It asks the window
  through a local pipe, and `assistant/desk.py` has the rules for what an assistant may do. A new way to act has to be a
  request that a person accepts in the window. Never give an assistant an answer to a question about the PC.
- All thresholds of the analysis are in `dsp/thresholds.py`.
- The approved user interface design is in [ui-design.md](superpowers/specs/2026-12-28-ui-design.md). The reasons behind
  everything else are in the [design document](superpowers/specs/2026-12-28-acousticurve-design.md). Both quote older
  wording in places; the section below is what counts.

## Wording

Use the words that people know from PC building and from FanControl, in the app and in the docs. Write short sentences
that say what happened and what to do next.

| Use | Not |
| --- | --- |
| spin, run, stopped | turn, stand still, rest |
| select, deselect | tick, untick |
| restore your fan settings | give your fans back |
| CPU, GPU, RAM | processor, graphics card, memory |
| RPM, RPM reading | rpm, turns, speed signal |
| fan header | connector |
| overheat protection, temperature limit | guard |
| masked by background noise | hidden by the room |
| frequency, frequency spectrum | pitch |
| inconclusive | not clear |
| under load, demanding programs | busy, heavy programs |
| too hot | too warm |
| 45%, 45 to 55% | 45 % |

Only claim what was measured. "10 dB above background noise" is a measurement; "loud" is an opinion.

## Changes that affect fans

A mistake here can leave someone's fans stopped. If you change `fancontrol/` or `measure/`, explain in the pull request
what happens to the fans if the app, FanControl or Windows stops at that moment, and add a test for it. Only try it on a
real PC while you are sitting next to it.

Tests must not contain recordings. Use synthetic sound, as in `tests/synth.py`, or averaged spectra.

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
