# How it works

For the curious. You need none of this to use the app.

## Why fans hum

A fan's blades push past the air many times a second, and that makes a tone. A fan with 9 blades at 1200 turns per
minute makes one at 180 Hz: 1200 / 60 × 9. The tone rises with the speed and gets louder as the fan does, along with
the rush of air.

At some speeds the tone can meet something that likes to vibrate at the same pitch, such as a side panel, a grille or
the fan's frame. Then it gets much louder at that speed than a little below or above it. This is the hum that
AcoustiCurve looks for.

## Moving the fans

AcoustiCurve does not control fans itself. FanControl accepts requests from other programs on the same PC. The app
asks it for its sensors and their values, for the config in use, and to load another one.

For a test it copies your config and changes the copy so that each tested fan takes its speed from a small file.
FanControl reads the file, and the app writes the next speed into it. The same copy has the guards against heat, so
FanControl applies them without the app. The fans you did not tick keep your curves in it, and get a slowest speed: a
fan that follows the temperature would otherwise change its sound during the recordings. A fan or pump that follows a
ticked fan in FanControl gets one too, or it would stop with that fan. It still speeds up with it, so its sound is in
that fan's result, and the result says so. [How your fans stay safe](safety.md) has the details.

FanControl's own files are neither changed nor included in AcoustiCurve. The app loads the parts it needs from your
installation.

## Recording

A fan can turn at speeds at which it does not start. Your own curve reaches those from above, so a fan that stands still
runs at full speed until it turns, for at least 3 seconds, before a slow speed is measured. Without a speed signal, that happens at every speed
below 60 %.

At each speed the app waits until the fan's speed is steady, then records for 8 seconds. It cuts these into pieces of
a tenth of a second and takes the middle value of their loudness, so a click does not count. If the pieces differ too
much, something else was heard, and the speed is recorded again.

Loudness is weighted by pitch in the way the ear hears it. This is the A in dB(A).

Two recordings tell a fan's sound from everything else:

- **the room**, with all tested fans stopped;
- **the background**, with that fan stopped and everything else as it is while the fan is measured.

The other tested fans stand still while one is measured, so that they do not hide a quiet one. For the first fan the
room is the background too. A new background is recorded for each further fan, each time the PC was cooled in between,
and when something else in the PC changed.

On a PC that gets warm too quickly for that, the other tested fans run at 25 % instead. A graphics card that does not let
its fans stop holds them at that speed as well, or at the slowest that it allows. If 25 % does not help either, the test
ends and keeps the fans that are finished.

The background is taken away from each of the fan's recordings. Where the fan is less than 3 dB above it, the result
says "at most", because the fan can no longer be told apart.

What is left is the fan's own loudness at the microphone. Results gives it at full speed as a distance from the room, and
compares speeds and fans by it. Differences below 3 dB count as none: the app allows the same fans that much between two
recordings with nothing moved.

## Finding the fan's own tones

A tone is a narrow peak, at least 8 dB above the sound around it. Any room has some: a power supply, a screen, the
microphone's own electronics. Counting peaks would call every fan bad.

So the app looks for tones that move with the fan. If the speed rises by a tenth, a tone made by the fan rises by a
tenth too. A tone that does so over several speeds belongs to the fan. Tones that stay where they are at most speeds do
not.

If the fan reports no speed, the app follows its tones from one step to the next by their pitch alone. They have to rise
smoothly, but may stay level where the fan does. A second fan on the same connector is followed in the same way, since
it can turn differently from the one that reports its speed.

Many fans do not get faster with every step. Some turn no slower below 30 %, others no faster above 80 %. Steps at the
same speed count as one.

## Telling a hum from ordinary noise

Every fan has tones, and they get louder with speed. That alone is not a fault. For each tone the app draws the trend:
how loud it normally is at each speed. A speed hums if a tone is at least 6 dB above its trend there and at least 8 dB
above the sound around it. Neighbouring speeds that hum become one range.

A rattle keeps its pitch and comes at a few speeds only. It could also be something in the room, so the app records
those speeds again. It counts only if it is there both times.

## When it is not clear

The app gives no answer rather than a guess. It says that it is not clear whether a fan hums if:

- the room was louder than the fan at most speeds;
- the fan reports no speed, and its tones cannot be followed;
- a tone was heard twice, but may as well be the fan's usual sound.

If the fan ran at fewer than five different speeds, the app says that there were too few to tell.

## How this is checked

With simulated fans, a few recordings, and full tests on one real PC with four fans. There, both of two tests found the
same hum of the loudest fan, and the one in the quieter room found more. The simulated fans come in 16 kinds: some keep
one speed over part of the range, some rise faster or slower than the percent, some start late, and some are two fans on
one connector. Each is tried with and without a reported speed. With simulated fans, a hum of 15 dB at one speed is found
every time, and none is found where there is none.

Real fans and rooms are less tidy. Doubt a hum that you cannot hear yourself. The limits may still change.

## Pulsing

Two fans at nearly the same speed make two tones so close together that they are heard as one, which swells and fades.
The app follows the loudness of each tone through the recording. At least four regular swells count as pulsing.

## What is saved

For each fan: the speeds, their loudness, the tones and the ranges that hum. Beside that, for each speed, the average
loudness at each pitch, so that a result can be worked out again if the rules get better. The recordings themselves
are not kept.

Also the temperatures during the test, at most one a second and about 600 of them, the times at which the fans ran at full
speed, stood still or were listened to, and those at which a guard sped them up.

Two logs, one of the app and one of its safety helper, note the versions, your fans, the stages of each test, the
temperatures at each speed, how it ended,
and the warnings in the window. [Report a problem](problems.md#report-a-problem) says which names they leave out. All of
this is in the `data` folder beside the program.

## Where to read more

The [design](superpowers/specs/2026-12-28-acousticurve-design.md) has the reasons, the measurements and what was tried
and dropped.
