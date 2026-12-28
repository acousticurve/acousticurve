# Analyse recordings

The command line tool looks for hums in recordings you already have. It doesn't need FanControl and doesn't control any
fans.

## Record

Record a fan at a series of speeds, at least 2 seconds each, ideally 8. Also make one recording with all fans stopped.
Save the recordings as WAV files with the same sample rate, and don't move the microphone until you are finished.

You need at least five speeds. Steps of 5% work best, because a hum can cover a narrow range.

## Describe

Create a CSV file next to the recordings that describes each one:

| fan | role | percent | rpm | wav |
| --- | --- | --- | --- | --- |
| | room | | | silence.wav |
| Exhaust | reference | | | others.wav |
| Exhaust | step | 50 | 750 | exhaust-50.wav |
| Exhaust | repeat | 50 | 750 | exhaust-50-again.wav |

- **room**: all fans stopped. At least one is required. If there are several, the quietest steady one is used.
- **reference**: only the other fans running. If there is none, the room recording is used.
- **step**: the fan at one speed.
- **repeat**: the same speed again. A rattle only counts if it is detected twice.
- **rpm** can be left empty if the fan doesn't report its RPM.

One file can cover several fans.

## Analyse

In a terminal, in the AcoustiCurve folder:

```powershell
.\acousticurve-cli analyse sweep.csv --out result.json
```

If you run it from the source code, use `uv run acousticurve analyse` instead. The output looks like this:

```text
Exhaust: hums at 45-55%
```

`result.json` contains all values, and `result.spectra.npz` next to it contains the average frequency spectra. Your
recordings aren't copied.

If there is a problem with the CSV file or a recording, the error message shows the row.

## Check your copy of the app

```powershell
.\acousticurve-cli self-check
```

This loads the required libraries, lists your microphones and analyses a simulated fan. If everything works, the last
line is `OK`.
