# Understand the results

## The picture

Each fan has a strip of bars, one for each speed from 20 to 100 %. A taller bar is louder.

| Bar | Meaning |
| --- | --- |
| Teal | Measured. No hum at this speed. |
| Amber with stripes | The fan hums at this speed. |
| Dashed | Your room is louder than the fan here. The fan is at most this loud. |

<!-- Screenshot: Results page, a fan that hums above two that do not. -->

**What the microphone heard** shows two lines by pitch: the ticked fans at full speed, and your room with them off. The
wider the gap, the better the microphone hears your fans. Where the lines lie on each other, the room covers them. The
numbers are levels as the microphone gives them, below its loudest, so they are negative.

**Temperatures during the test** shows how warm the parts of your PC were, with one line for each: the processor, the
graphics card, the memory and the drives, as far as FanControl shows them. Where a part has several sensors, it is the
hottest one. The bands behind the lines say what the ticked fans did: all at full speed, all off, or one of them listened
to, with its name. Above the dashed line, the guard on the processor speeds the fans up, and a warning sign marks the
moment if a guard did. A line can fall while the fans are off, because what the PC does changes too. The same chart grows
on the Sound test page during a test. Older results have none.

## How loud each fan is

Loudness is shown in dB above your quiet room: 0 is as loud as the room with the tested fans off. The numbers compare
speeds and fans measured in one test. They do not compare with a sound level meter, or with a test in another room or
with another microphone.

**"At full speed 18 dB above your room. Up to 35 % your room hides it."** Each fan's row says this below its answer about
the hum. Where the room hides a fan, the app knows only how loud it is at most, so there is no number.

**"38 dB(A), estimated"** comes first if you use a UMIK-1 with its calibration file and confirmed its volume. See
[Measurement microphones](microphone.md#measurement-microphones).

**"At full speed Front intake is the loudest at the microphone, 4 dB louder than CPU cooler."** A fan nearer to the
microphone sounds louder there, so this may differ where you sit. The app names a loudest fan only if it is at least 3 dB
louder than the next one. The same fan can differ by almost as much between two recordings.

**What slowing down saves** is on the page of each fan: "At 80 % it is 4 dB quieter than at full speed, at 60 % 8 dB and at
40 % 12 dB." "At least" means that the room hides the slower speed.

**What a hum costs to avoid** is in the advice: "Keep it at 40 % or below, or at 60 % or above, which is 5 dB louder."
Differences below 3 dB are called "about as loud".

If the microphone or the room changed between two parts of a test, the rows compare fans neither with each other nor with
the room, but each fan only with its own slowest speed.
Older results that have no recording of the room do the same. If the microphone may have removed steady noise, a warning on
the page says so, and the fans may be louder than shown.

## A test that did not finish

Results opens then too, with the reason and the next step. Finished fans have their verdict. The one that was being
tested shows the speeds it got to, but no verdict, since that takes all of them. If the heat ended the test, the page
also shows how warm each part was, and its limit.

## What the app can say

**"Rear exhaust hums at 45 to 55 %."** One tone is much louder at these speeds than at those around them. Avoid them.

**"Rear exhaust hums at every speed."** The tone is there at most speeds, so no curve avoids it. See
[below](#it-hums-at-most-speeds).

**"Front intake pulses from 40 % up."** Two fans turn at almost the same speed, and their sounds swell and fade
together. See [below](#it-pulses).

**"CPU cooler does not hum."** No speed has to be avoided because of a hum. A slower speed may still be quieter; its page
says by how much.

**"Too few speeds to tell if Top exhaust hums."** At least five different speeds are needed. The fan stood still at many
of them, some had to be left out, or it hardly changed its speed.

**"Not clear if Side fan hums."** The app heard too little to be sure, and does not guess. The fan's page says why:

- The room was louder than the fan at most speeds. This is common in a PC with many fans, since the others keep turning.
  Test when it is quieter, or move the microphone closer.
- The fan reports no speed, and its sound does not tell. Pair its speed sensor in FanControl if it has one.
- A faint tone may be a hum or the fan's usual sound.

The line at the top of the page counts only fans with a clear result.

**A tone "was heard once".** It was at a few speeds only and was not heard again at all of them in a second recording.
It may be something else in the room, so it does not count.

## Keep a fan away from a hum

Say a fan hums at 45 to 55 %. It should run at 40 % or below, or at 60 % or above, and pass through the range quickly.
There are two ways to do that in FanControl.

**Change the curve.** This works with a Graph curve.

1. Open the curve that drives the fan and press **Edit**.
2. Keep it flat at 40 % up to the temperature at which the fan has to speed up.
3. Add a point one degree further on, at 60 %. The curve now jumps over the hum.
4. Continue from there to 100 % as before.

A fan that hops back and forth between 40 and 60 % is more annoying than a hum. Set the curve's **Hysteresis** to a
few degrees, so that a small change in temperature does not move the fan.

**Mark points to avoid.** FanControl can also skip speeds itself. It calls them avoid points, and they are part of a
fan's calibration. [FanControl's page](https://github.com/Rem0o/FanControl.Releases) shows them. AcoustiCurve tests
these speeds all the same, so you can check whether your avoid points still fit.

Several curves can drive one fan. If a Mix curve takes the highest of them, change each one. If it takes the average,
the result can land in the hum even when no curve does; avoid points are the better way then.

Afterwards, use the PC as you always do and look at the temperatures. If you chose the slower side of the hum, parts
may get warmer. Choose the faster side if they get too warm. The advice says how much louder that side is.

## It hums at most speeds

No speed avoids this hum. A slower fan is usually still quieter. The app cannot see the cause. It is worth checking
whether the fan is firmly mounted, whether something touches it, and whether the noise stays when you hold the panel
next to it.

Be careful around fans that turn, and switch the PC off before you reach into it.

## It pulses

Two fans at almost the same speed sound like one tone that swells and fades. It stops when their speeds differ more.

- If both are on one connector, through a splitter or a hub, they always get the same command. Move one of them to a
  free connector and give it another speed. The app names connectors that look unused. Check that nothing is plugged
  in there, and that your mainboard's manual allows the fan on it.
- If they are on two connectors, set one a little faster than the other.

## Share a result

**Share** on the Results page shows a picture of the result, also of a test that did not finish. **Copy picture** puts it on
the clipboard, to paste into a chat, a post or a mail. **Save picture** makes a PNG file. **Copy as text** gives a few lines
that say the same. The app sends nothing by itself.

| | |
| --- | --- |
| It shows | Which speeds hum or pulse and what to use instead, the bars, the names of your fans, the kind of microphone |
| It leaves out | The microphone's name, the date, temperatures, anything about you or your PC, and any loudness in dB |

- Take the tick from **Show fan names** if the names should stay with you. The fans are then called Fan 1, Fan 2 and so on.
- With more than four fans, those with a problem come first, and the others are counted.
- There is no figure in dB because it would mean nothing on another PC. The bars compare only what this one test measured.
- The file has no hidden notes in it.

**Save a report** in the same place is for somebody who helps you. It has far more in it, such as names and logs. See
[Report a problem](problems.md#report-a-problem).

## Before you trust a result

- **No hum found** means that this microphone, in this room, heard none. Where the room is louder than the fan, a quiet
  hum can be missed. If that is so at most speeds, the app says that it is not clear.
- If something seems wrong, test that fan again. A real hum comes back at the same speeds.
- The rule that decides what is a hum is new and has only been checked on simulated fans and the fans of one real PC.
  Trust your ears over the app, and [report](problems.md#report-a-problem) what it gets wrong. **Share**, then **Save a
  report**, makes one zip file with the result and the logs, for somebody who helps you.
