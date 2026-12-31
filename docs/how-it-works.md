# How it works

This page is background reading. You don't need it to use the app.

## Why fans hum

A fan's blades push through the air many times a second, which creates a tone. A fan with 9 blades at 1200 RPM produces
a 180 Hz tone: 1200 / 60 × 9. The frequency rises with the fan speed, and both the tone and the airflow noise get
louder.

At some speeds, the tone matches the resonant frequency of something nearby, such as a side panel, a grille or the fan's
own frame. That part starts to vibrate, and the tone becomes much louder than at slightly lower or higher speeds. This
resonance is the hum that AcoustiCurve looks for.

## Controlling the fans

AcoustiCurve doesn't control the fans directly. FanControl accepts requests from other programs on the same PC. The app
uses this to read the sensors and the current config, and to load another config.

For a test, it copies your config and changes the copy so that each tested fan gets its speed from a small file. The app
writes the next speed to that file, and FanControl reads it. The copy also contains the overheat protection, so
FanControl applies it without the app.

Fans you didn't select keep your curves, but with a minimum speed. Otherwise a fan that follows a temperature would
change speed during the recordings. A fan or pump that follows a selected fan in FanControl also gets a minimum speed,
because it would otherwise stop with that fan. It still speeds up with it, so its noise is part of that fan's result,
and the results mention it. See [How your fans are protected](safety.md) for details.

FanControl's own files are not modified or included in AcoustiCurve. The app loads the libraries it needs from your
installation.

## Recording

Many fans can run at speeds that are too low to start them. Your own curve normally reaches those speeds from above, so
a stopped fan first runs at full speed until it spins, for at least 3 seconds, before a low speed is measured. If there
is no RPM reading, this happens at every speed below 60%.

At each speed, the app waits until the RPM is stable, then records for 8 seconds. It splits the recording into segments
of a tenth of a second and uses their median loudness, so a click has no effect. If the segments differ too much, there
was another noise, and the recording is repeated.

Loudness is A-weighted, which means frequencies are weighted the way human hearing perceives them. That is the A in
dB(A).

Two extra recordings separate a fan's sound from everything else:

- **Room noise**, with all selected fans stopped.
- **Background noise**, with that fan stopped and everything else the same as while the fan is measured.

The other selected fans are stopped while one is measured, so they don't mask a quiet one. For the first fan, the room
noise is also the background noise. The background noise is recorded again for each further fan, after every cooldown,
and when something else in the PC changed.

If the PC heats up too quickly for that, the other selected fans run at 25% instead. If a GPU doesn't let its fans stop,
they also run at 25%, or at the lowest speed the card allows. If 25% isn't enough cooling, the test stops and keeps the
results of finished fans.

The background noise is subtracted from each recording of the fan. If the fan is less than 3 dB above it, the result
says "at most", because the fan can't be measured separately any more.

What remains is the fan's own loudness at the microphone. The results show it at full speed relative to the room noise,
and use it to compare speeds and fans. Differences below 3 dB are ignored, because two recordings of the same fan can
differ by that much.

## Finding the fan's tones

A tone is a narrow peak in the frequency spectrum, at least 8 dB above the frequencies around it. Every room has some,
from power supplies, monitors or the microphone's own electronics. If the app counted every peak, every fan would look
bad.

Instead, it looks for tones that change with the fan. If the fan speed rises by 10%, a tone made by the fan also rises
by 10%. A tone that does this over several speeds belongs to the fan. Tones that stay at the same frequency at most
speeds don't.

If the fan has no RPM reading, the app tracks its tones from one step to the next by frequency alone. They have to rise
smoothly, but may stay the same where the fan's speed does. A second fan on the same header is tracked in the same way,
because it can run at a different speed from the one that reports its RPM.

Many fans don't get faster with every step. Some run at the same speed below 30%, others above 80%. Steps at the same
speed count as one.

## Telling a hum from normal noise

Every fan has tones, and they get louder with speed. That alone isn't a problem. For each tone, the app calculates how
loud it normally is at each speed (the trend). A speed hums if a tone is at least 6 dB above its trend and at least 8 dB
above the frequencies around it. Neighbouring speeds that hum are combined into one range.

Background noise can mask a tone at some speeds. If it masks the tone at the speeds just below and just above, there is
nothing to compare with, and the app doesn't report a hum there.

A rattle stays at the same frequency and only appears at a few speeds. It could also be background noise, so the app
records those speeds again. It only counts if it appears both times.

## When a result is inconclusive

The app doesn't guess. A result is inconclusive if:

- background noise was louder than the fan at most speeds;
- the fan has no RPM reading and its tones can't be tracked;
- a tone was detected twice but may be the fan's normal sound.

If the fan ran at fewer than five different speeds, the result is "not enough data".

## How it was tested

It was tested with simulated fans, a few recordings, and full tests on one real PC with four fans. On that PC, two tests
both found the same hum in the loudest fan, and the test with less background noise found more hums.

The cooling test has run on one real PC too. There, version 0.1.2 confirmed quieter speeds under load after two rounds.
By calculation, they are about 11 dB quieter than all fans at 100%. The new curves held the limits through 25 minutes of
full load. Nobody has used them every day yet.

The simulated fans come in 16 variants. Some run at the same speed over part of the range, some speed up faster or
slower than the percentage, some start late, and some are two fans on one header. Each is tested with and without an RPM
reading. With simulated fans, a 15 dB hum at a single speed is always found, and no hum is reported where there is none.

Real fans and rooms are less predictable. Be sceptical of a hum you can't hear yourself. The thresholds may still
change.

## Pulsing

Two fans at almost the same speed produce two tones that are so close together that you hear them as one, which gets
louder and quieter in a regular rhythm. This is called beating. The app tracks the loudness of each tone during the
recording. At least four regular cycles count as pulsing.

Fans on two headers are measured one at a time, so the app works out from that which of them pulse: two fans whose tones,
or multiples of them, are at most 10 Hz apart. The louder tone must be audible, which means that it stands out from the
noise at similar frequencies (within about 100 Hz), as in the standard ISO 1996-2. The loudness must also change by at
least 3 dB. If both tones are equally loud and there is little noise, the sound fades out almost completely between two
peaks. If one is 15 dB quieter, the change is about 3 dB.

A fan can be louder next to another one than alone. On one real PC with two fans on the CPU cooler, it was about 10 dB.
So at the end of the sound test, the app listens to every pair of fans whose tones can come close, even if they were
faint. The pairs that are most likely to be heard come first. If there are too many for the time, Results names the
others, and **Check fans together** listens to them without testing each fan again. A pair that was heard counts as
audible within 10 percentage points of the speeds used there. At other speeds, the app goes by how loud each fan was
alone, so it can miss pulsing there.

Each of these pairs runs together, with all other selected fans stopped. The app picks speeds at which both tones stand
out well, below full speed if that is about as good, and are about 2.5 Hz apart, because that is easy to hear. It waits
until both speeds are steady, and uses their RPM to look for exactly that rhythm. If the app hears it, it changes the
speed of one fan, then of the other, and listens again: if the rhythm goes on, it came from something else. A pair that
isn't heard counts as not pulsing near these speeds. If the loudness changes by less than 3 dB, Results mentions it, but
the app doesn't count it as pulsing. If there was a noise, if a fan stood still or didn't keep its speed, or if nothing
was heard from a fan without an RPM reading, the pair stays undecided.

## What is saved

For each fan, the app saves the speeds, their loudness, the tones and the ranges that hum. For each speed, it also saves
the average frequency spectrum, so results can be recalculated if the method improves. The recordings themselves aren't
kept.

It also saves the temperatures during the test (at most one reading per second and about 600 in total), when the fans
were at full speed, stopped or being measured, and when overheat protection sped them up.

Two logs, one for the app and one for the safety helper, contain version information, your fans, the stages of each
test, the temperature at each speed, how the test ended and the warnings that were shown. [Report a
problem](problems.md#report-a-problem) explains which names are removed. Everything is stored in the `data` folder next
to the program.

## The cooling test and the new curves

Some fans matter for the CPU, some for the GPU, and some hardly at all. The cooling test finds out by putting the PC
under load and running one fan slower at a time. What gets warmer is what that fan cools. The app also compares the
power draw, because a CPU that draws less power gets cooler by itself.

**Why all fans run slower first.** Fans at 100% can make up for one that runs slower. Its step then shows almost
nothing, although the fan matters once all of them are quiet. So the test first slows all fans down together, to 60% or
80%, and slows each one further from there. If a part has no room for that below its limit, the others stay at 100%.
If the power draw changed when all fans slowed down, they run at 100% once more at the end. That tells whether another
program was running at the start.

In a simulation of 600 PCs, the estimated temperatures at quiet speeds were typically off by 0.9 °C this way, instead of
1.5 °C with the others at 100%. The new curves were 0.8 dB quieter under load on average, and the test took 10 minutes
longer. On about a third of those PCs there was no room to slow all fans down.

From these steps, it estimates every temperature for any combination of fan speeds, and looks for the quietest
combination with which no part gets warmer than its limit. The loudness comes from the sound test. Speeds that hum are
left out: the new curves jump over them.

**Each part gets only the fans that help it.** In the test, all parts are hot at once. In use that is rare, so the app also
calculates which speeds each part needs by itself, and a fan speeds up only for the parts that it cools. A fan counts for
a part if it made a bigger difference in the test than chance does. The app gets that from steps that the test repeats
with the same speeds.

**Your PC gets warmer during the test, and no fan did that.** RAM, drives and voltage regulators may need longer than the
first step to warm up, and the room can change too. The app finds both from the repeated steps and takes them out of every
temperature, so it matters less whether a fan was tested early or late. On 772 simulated PCs, the typical error of what a
fan does was 0.9 instead of 1.3 °C. The expected temperatures are for the warmest that the room was during the test.

**Why the new speeds are tried together.** The estimate is never exact, because fans that share the same airflow affect
each other. In an earlier simulation of 400 PCs, with the other fans at 100%, the calculated speeds alone would have put
a part over its limit on 19% of them after the Quick test, by up to 12 °C. So the app runs all fans at the calculated
speeds, under the same load, before you can save anything. If a part gets warmer than its limit, the app calculates
again, and from round to round fans only get faster. If it can't calculate speeds that are cool enough, it goes back to
speeds that were cool enough in the test, then halfway to 100%, and only then to 100%. After this check, none of the
simulated PCs was over a limit.

**Why a few busy cores are tried too.** If only a few cores work, each of them gets more power, and on some CPUs such a
core gets hotter than with all of them busy. Many games use a CPU like that. In a simulation of 300 PCs, half of them had
this effect. The curves that take it into account let the CPU pass its limit less often in a game after a heavy load: on
17 instead of 31 of the 120 PCs whose fans have enough room to help. In return, their fans are about 1 dB louder under
full load.

Those are simulated PCs. So far the cooling test has run on one real one, and there 6 of 12 busy cores took the CPU to its
limit of 85 °C even with all fans at 100%, while all 12 together stayed at about 70 °C. [Cooling test and new
curves](cooling-and-curves.md) explains how to use it.

## Further reading

The [design document](superpowers/specs/2026-12-28-acousticurve-design.md) has the reasoning, the measurements and the
approaches that were rejected.
