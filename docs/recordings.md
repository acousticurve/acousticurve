# Analyse recordings

The command line looks for hums in recordings you already have. It needs no FanControl and moves no fan.

## Record

Record a fan at a series of speeds, at least 2 seconds each. 8 seconds are better. Also record once with every fan
off. Save the recordings as WAV files, all with the same sample rate, and leave the microphone where it is until you
are done.

At least five speeds are needed. Steps of 5 % are best, because a hum can be narrow.

## Describe

Write a CSV file beside the recordings that says what each one is:

| fan | role | percent | rpm | wav |
| --- | --- | --- | --- | --- |
| | room | | | silence.wav |
| Exhaust | reference | | | others.wav |
| Exhaust | step | 50 | 750 | exhaust-50.wav |
| Exhaust | repeat | 50 | 750 | exhaust-50-again.wav |

- **room**: every fan off. There has to be at least one. With several, the quietest steady one is used.
- **reference**: only the other fans running. Without one, the room is used.
- **step**: the fan at one speed.
- **repeat**: the same speed again. A rattle counts only if it is heard twice.
- **rpm** may be empty if the fan does not report its speed.

One file can describe several fans.

## Analyse

In a terminal, in the folder of AcoustiCurve:

```powershell
.\acousticurve-cli analyse sweep.csv --out result.json
```

From the source code, use `uv run acousticurve analyse` instead. The answer looks like this:

```text
Exhaust: hums at 45-55 %
```

`result.json` has all values, and `result.spectra.npz` beside it the average loudness at each pitch. Your recordings
are not copied.

If something is wrong with the CSV file or a recording, the message names the row.

## Check your copy of the app

```powershell
.\acousticurve-cli self-check
```

This loads the libraries the program needs, lists the microphones and analyses a made-up fan. If all is well, the last
line is `OK`.
