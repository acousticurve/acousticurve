# AcoustiCurve

PC fans hum at some speeds and not at others, and which ones depends on the fan, the case
and how it is mounted. AcoustiCurve finds those speeds with a microphone, so that your fan
curves can skip them.

It is being built in four pieces. The first one, here, analyses recordings. It does not
move any fan yet.

## Install

Download `AcoustiCurve-<version>-win64.zip`, unzip it into a folder of your own, such as Documents, and start
`AcoustiCurve.exe`. There is nothing to install.

Windows may say it protected your PC, because the program is not signed. Choose **More info**, then **Run anyway**.

Everything AcoustiCurve saves is in the `data` folder beside it. To remove it, delete the AcoustiCurve folder.

## Analyse recordings

Record your fan at a series of speeds, at least 2 seconds each (8 is better), and once with
every fan off. Then describe the recordings in a CSV file beside them:

| fan | role | percent | rpm | wav |
| --- | --- | --- | --- | --- |
| | room | | | silence.wav |
| Exhaust | reference | | | others.wav |
| Exhaust | step | 50 | 750 | exhaust-50.wav |
| Exhaust | repeat | 50 | 750 | exhaust-50-again.wav |

- **room**: every fan off. With several, the quietest steady one is used.
- **reference**: only the other fans running. Without one, the room is used.
- **step**: the fan at one speed. At least five speeds are needed; 5 % apart is best.
- **repeat**: the same speed again. A rattle counts only if it is heard twice.
- **rpm** may be empty if the fan does not report its speed.

```sh
acousticurve analyse sweep.csv --out result.json
```

```text
Exhaust: hums at 45-55 %
```

The result and the averaged spectra are saved; your recordings are not copied.

## Development

```sh
uv sync
uv run pytest
uv run prek run --all-files
```

The design is in `docs/superpowers/specs/`.
