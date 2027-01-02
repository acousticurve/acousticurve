# AcoustiCurve

AcoustiCurve finds the fan speeds that make your PC hum, and measures how loud each fan is at every speed. It can then
measure how much each fan cools, and create quieter fan curves for
[FanControl](https://github.com/Rem0o/FanControl.Releases) from both results.

It is a portable Windows app: unzip it and start it. It listens with a microphone you already have, such as a webcam or
a headset.

**[Download](https://github.com/acousticurve/acousticurve/releases)** ·
**[Docs](https://acousticurve.github.io/acousticurve/)** · **[Get started](docs/getting-started.md)** ·
**[Troubleshooting](docs/problems.md)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/results-page-dark.webp">
  <img src="docs/pictures/results-page-light.webp" alt="The Results page. The title says: 1 of your 4 fans hums, and 1 pulses. Each fan has a bar chart of its loudness from 20 to 100%, and the bars at which the rear exhaust fan hums are striped.">
</picture>

> [!NOTE]
> **This is an early version.** So far it has been tested with simulated PCs and on one real one. On that PC, the cooling
> test has confirmed quieter fan speeds, and the new curves held the temperature limits through 25 minutes of full load.
> Nobody has used them every day yet. Expect rough edges and stay at the PC during a test. [Try an early
> version](docs/testing-0.0.1.md) walks you through it.

## What it tells you

- **Which speeds hum, and what to use instead:** "Rear exhaust hums at 45 to 55%. Run it at 40% or below, or at 60% or
  above (5 dB louder)."
- **How loud each fan is at each speed,** in dB above background noise: "At full speed: 18 dB above background noise."
- **Which fans pulse together,** because they run at almost the same speed.
- **Which part each fan cools,** if you also run the cooling test: "CPU 7 °C warmer at 40% than at 80%."

Which speeds hum depends on the fan, the case and how the fan is mounted. You can't look it up, so it has to be measured
on your PC. [Understand the results](docs/results.md) explains more.

## What you need

- Windows 10 or 11, 64-bit.
- A current version of [FanControl](https://github.com/Rem0o/FanControl.Releases) (.NET 10 edition). It must be running
  and already controlling your fans. AcoustiCurve controls the fans through it.
- A microphone. A webcam or a wired headset is fine. See [Choose and position a microphone](docs/microphone.md).
- A quiet room and a cool, idle PC.

You don't need administrator rights.

## Get started

1. Download `AcoustiCurve-<version>-win64.zip` from the
   [releases](https://github.com/acousticurve/acousticurve/releases).
2. Unzip it into a folder of your own that you can write to, such as Documents.
3. Start FanControl, then `AcoustiCurve.exe`.

Windows may show "Windows protected your PC" because the app is not code-signed. Choose **More info**, then **Run
anyway**.

The app then guides you through selecting fans, choosing a microphone and running the test. [Getting
started](docs/getting-started.md) describes each step.

## What happens to your fans

In the sound test, each selected fan runs from 20 to 100%, one at a time. The other selected fans **are stopped, for
minutes at a time**. When the PC needs cooling, all selected fans run at full speed again. Four fans take about 25 to 55
minutes. [Sound test](docs/sound-test.md) describes each step.

- **Your FanControl config is never changed.** The tests use a copy, and new curves are saved as a separate config.
- **A test doesn't start if the PC is too hot** or if there is no valid CPU temperature. During the test, FanControl
  speeds the fans up if a part gets too hot, even if AcoustiCurve has crashed.
- **You can stop at any time.** Your fan settings are restored when you stop, when the test ends and when you close the
  app. If the app crashes, a small helper program restores them. If Windows restarts, they are restored after you sign in.
- **A water-cooling pump must keep running,** and AcoustiCurve can only recognise one if "pump" is in its name. That's
  why no fans are selected until you say whether your PC has water cooling. If it does, you select the fans yourself.

[How your fans are protected](docs/safety.md) covers each case, including the cooling test and what to do after a power
cut.

## Quieter fan curves

After the sound test, you can go on with the cooling test. It puts the PC under load and slows your fans down,
together and one at a time, to measure which part gets warmer. You set how warm each part may get. The app then
calculates the quietest speeds with which no part gets warmer than its limit, skips the speeds that hum, and tries the
new speeds together under load.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/curves-charts-dark.webp">
  <img src="docs/pictures/curves-charts-light.webp" alt="The charts of four fans, each with the new curve and the current one. The new curve of the rear exhaust fan jumps from 40 to 60%, so that it skips the speeds at which the fan hums.">
</picture>

The curves are saved as a new FanControl config. You can switch to it from the app, and go back by loading your own
config in FanControl. The cooling test takes longer than an hour, and the app shows how long before you start.
[Cooling test and new curves](docs/cooling-and-curves.md) describes each step.

## More it can do

- **[Record your sensors](docs/sensor-recording.md):** temperatures, fan speeds, power, load and more, once a second while
  the app is open. You can export them as a CSV file. It is off until you turn it on.
- **[Work with an AI assistant](docs/mcp.md)** such as Claude Code, over MCP. It can read results and stop a test, but
  starting one, saving curves and switching to them always need your OK in the window. It is off by default.

## Privacy

- **Audio is never saved or sent.** The app calculates loudness and tones from it, and only saves these measurements.
- **Your results and sensor recordings stay on your PC.** To [share a result](docs/results.md#share-a-result), you copy or
  save a picture of it yourself.
- **It only goes online to [check for new versions](docs/getting-started.md#check-for-new-versions):** once a day if you
  allow it, or when you press **Check now**. It then asks GitHub for the list of releases.
- If you let an AI assistant connect, [what it reads goes to the company behind
  it](docs/mcp.md#what-the-assistants-company-gets-to-see).

## Limitations

- It needs FanControl, and only works with fans that FanControl can control.
- It can't measure a fan that is quieter than the background noise. The results show at which speeds that happened.
- It doesn't measure absolute loudness in dB(A), only how far each fan is above the background noise at the microphone.
  With a UMIK-1 and its calibration file, it also shows [estimated dB(A)](docs/microphone.md#measurement-microphones).
- If two fans share a fan header, it can't tell which one hums, because they always change speed together.
- You can't edit curves in AcoustiCurve. It creates new ones from its measurements, and FanControl is where you change
  them.
- New curves are based on the load of the cooling test and the temperature of the room at that time. Under a heavier
  load or in a warmer room, the fans run faster than planned.

## Documentation

All pages are also [on a website](https://acousticurve.github.io/acousticurve/), with a search. The app comes with a copy
that works without the internet.

| | |
| --- | --- |
| [Getting started](docs/getting-started.md) | From download to first result |
| [Choose and position a microphone](docs/microphone.md) | Which one to use, where to put it, common problems |
| [Sound test](docs/sound-test.md) | What your fans do, and how long it takes |
| [Understand the results](docs/results.md) | Hums, pulsing and how to fix them |
| [Cooling test and new curves](docs/cooling-and-curves.md) | Measure what each fan cools, then create, use and undo new curves |
| [FanControl settings](docs/fancontrol-settings.md) | Missing fans and temperatures, GPUs and RPM |
| [How your fans are protected](docs/safety.md) | Stopping, crashes, power cuts and closing FanControl |
| [Troubleshooting](docs/problems.md) | Messages in the app and how to fix them |
| [Record your sensors](docs/sensor-recording.md) | What is recorded, how much space it takes, export and delete |
| [AI assistants](docs/mcp.md) | Let an assistant explain results and guide you, over MCP |
| [How it works](docs/how-it-works.md) | How a hum is separated from normal fan noise |
| [Analyse recordings](docs/recordings.md) | The command line tool for existing recordings |
| [Developing](docs/developing.md) | Set up, test and build the project |

## How to help

- **Test it on your PC.** [Try an early version](docs/testing-0.0.1.md) says what to try and what to send back.
- **Report what goes wrong.** [Report a problem](docs/problems.md#report-a-problem) says what to attach.
- **Change the code or the docs.** Start with [Contributing](https://github.com/acousticurve/.github/blob/main/CONTRIBUTING.md)
  and [Developing](docs/developing.md).

AcoustiCurve is an independent project and is not affiliated with FanControl or its author.

## Licence

Copyright (C) 2026 the AcoustiCurve contributors

AcoustiCurve is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version. It comes without any warranty. The full text is in [LICENSE](LICENSE).

Additional permission under GNU GPL version 3 section 7: If you modify this Program, or any covered work, by linking or
combining it with the libraries of FanControl (or a modified version of those libraries), containing parts covered by
the terms of the Fan Control License Agreement, the licensors of this Program grant you additional permission to convey
the resulting work.

The logo is licensed under [CC BY-ND 4.0](https://creativecommons.org/licenses/by-nd/4.0/): you may share it with
credit, but not a changed version. The files are in the
[branding repository](https://github.com/acousticurve/branding).

FanControl's libraries are not part of AcoustiCurve and do not come with it. It loads them from your own installation of
FanControl.
