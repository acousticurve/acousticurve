# AcoustiCurve

AcoustiCurve finds the speeds at which your PC's fans hum, and measures how loud each fan is at each speed.

It runs each fan from slow to fast, listens with a microphone you already have, such as a webcam or a headset, and
tells you what it heard: "Rear exhaust hums at 45 to 55 %. Keep it at 40 % or below, or at 60 % or above, which is 5 dB
louder. At full speed 18 dB above your room." Which speeds hum, and how loud a fan is, depends on the fan, the case and
how the fan is mounted. That is why nobody can look it up, and why it has to be measured on your PC.

<!-- Screenshot: Results page, one of four fans hums, light theme. -->

**Status:** 0.0.1 is the first version. So far it has been tested with simulated fans and on a single real PC, so expect
rough edges and stay at the PC while it tests. [Try the first version](docs/testing-0.0.1.md) takes you through it step by step.

## What you need

- Windows 10 or 11, 64-bit.
- [FanControl](https://github.com/Rem0o/FanControl.Releases), a current version in its .NET 10 edition. It has to be
  running and already control your fans. AcoustiCurve moves the fans through it.
- A microphone. A webcam or a headset with a cable will do. See [Choose and place a microphone](docs/microphone.md).
- A quiet room, and a PC that is cool and has nothing to do.

You need no administrator rights.

## Start

1. Download `AcoustiCurve-<version>-win64.zip` from this repository's releases.
2. Unzip it into a folder of your own, such as Documents.
3. Start FanControl, then `AcoustiCurve.exe`.

Windows may say that it protected your PC, because the program is not signed. Choose **More info**, then **Run
anyway**.

The app then takes you through the microphone, the fans and the test, one question at a time. [Getting
started](docs/getting-started.md) describes each step.

## What happens in a test

1. The fans you chose run at full speed for up to 2 minutes. This cools the PC and checks that the microphone hears them.
2. They stop, to record your room without them.
3. One after the other runs from 20 to 100 % in steps of 5 %, while the others you chose **stand still, for minutes at a
   time**. In between, all of them run at full speed to cool the PC.
4. Your own fan settings come back.

| Fans | Time |
| --- | --- |
| 1 | about 8 minutes |
| 4 | about 30 minutes |
| 6 | about 40 minutes |

It takes longer if there are noises in the room, since a spoiled recording is made again, and if the PC has to be cooled
more often.

## How it keeps your PC safe

- Your own FanControl config is never changed. The test uses a copy.
- The test does not start while the PC is warm, or without a believable processor temperature. During the test,
  FanControl itself speeds the fans up when a part gets too warm, even if AcoustiCurve has crashed.
- You can stop at any time. When you stop, when the test ends and when the app closes, your own settings come back. If
  the app crashes, a small second program brings them back. If Windows restarts, that happens after you sign in.
- A water cooler's pump has to keep running, and AcoustiCurve can recognise one only by "pump" in its name. So no fan is
  ticked before you have said if water cools your CPU. If it does, you tick the fans yourself.

[How your fans stay safe](docs/safety.md) says what happens in each case, and what to do after a power cut.

Sound is never saved or sent. AcoustiCurve does not use the internet. To [show a result to
others](docs/results.md#share-a-result), you copy or save a picture of it yourself.

## What it cannot do

- It does not work without FanControl, or for fans that FanControl cannot control.
- It cannot hear a fan that is quieter than your room. It says at which speeds that was so.
- It does not measure true loudness in dB(A), but how far each fan is above your quiet room, at the microphone. Only with a
  UMIK-1 and its calibration file does it add an [estimate in dB(A)](docs/microphone.md#measurement-microphones).
- It cannot tell which of two fans on one connector hums, because they always change speed together.
- It does not change your fan curves for you. For now it tells you the speeds, and you [set the curves in
  FanControl](docs/results.md#keep-a-fan-away-from-a-hum).

Planned: a second test that measures how much each fan cools, and fan curves made from both tests, saved as a new
FanControl config.

## More

| | |
| --- | --- |
| [Getting started](docs/getting-started.md) | From the download to the first result |
| [Choose and place a microphone](docs/microphone.md) | Which one to use, where to put it, what goes wrong |
| [Understand the results](docs/results.md) | Hums, pulses, and what to do about them |
| [How your fans stay safe](docs/safety.md) | Stop, crash, power cut, and FanControl closing |
| [Try the first version](docs/testing-0.0.1.md) | For testers: what to try, and what to send back |
| [Problems and answers](docs/problems.md) | Messages the app shows, and what helps |
| [How it works](docs/how-it-works.md) | How a hum is told from ordinary fan noise |
| [Analyse recordings](docs/recordings.md) | The command line, for recordings you already have |
| [Developing](docs/developing.md) | Set up, test and build it |

AcoustiCurve is a separate project from FanControl and not made by its author.

## Licence

Copyright (C) 2026 the AcoustiCurve contributors

AcoustiCurve is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version. It comes without any warranty. The full text is in [LICENSE](LICENSE).

Additional permission under GNU GPL version 3 section 7: If you modify this Program, or any covered work, by linking or
combining it with the libraries of FanControl (or a modified version of those libraries), containing parts covered by
the terms of the Fan Control License Agreement, the licensors of this Program grant you additional permission to convey
the resulting work.

FanControl's libraries are not part of AcoustiCurve and do not come with it. It loads them from your own installation of
FanControl.
