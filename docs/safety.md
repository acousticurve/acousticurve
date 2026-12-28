# How your fans stay safe

A test makes the ticked fans **stand still for minutes at a time**, while one after the other runs from slow to fast.
This page says what keeps the PC cool meanwhile, and what happens when something goes wrong.

These protections are tested with a simulated FanControl. Some were also tried on one real PC: the fans came back within
seconds after **Stop**, after closing the window, after ending the app in Task Manager, and after ending the app and its
helper and opening the app again. FanControl also still sped a fan up on a simulated hot reading after the program that
set its speed had been ended. What happens if FanControl itself closes during a test was not tried on real fans. Whole
sound tests have run on that one PC only, so stay at yours while one runs.

## Before the test

- The test works on a **copy** of your FanControl config. Your own is never written to.
- The app looks at the temperatures of the processor, the graphics card, the memory and the drives, and at those that
  your own curves use.
- If FanControl shows no temperature of a drive, the page asks you to close programs that copy or download.
- Without a believable processor temperature, the test does not start. It has to be between 0 and 120 °C.
- Another part may show no temperature, as a graphics card does while it sleeps. If it wakes up too warm during the test,
  the test ends.
- If one of these temperatures is within 10 °C of its limit, the test does not start either.
- A second small program, the [safety helper](#the-safety-helper), has to be running and connected to FanControl. If it
  does not start, neither does the test.
- Anything with "pump" in its name is not ticked. The app cannot recognise a pump by anything else.
- A water cooler's pump can be on a connector with any name. So the Fans page asks: "Is your CPU cooled with water?" No fan
  is ticked before you answer. With air, all are ticked but possible pumps and a graphics card's fans. With water, none is,
  and you tick those that you are sure of. The app remembers your answer, and you can change it on that page. It asks again
  when FanControl shows a fan that was not there before. Going on with the remaining fans of an earlier test obeys the
  answer too: with water, only those are tested that you have ticked again.

## During the test

The copy gives each tested fan two rules, and the higher speed wins:

1. the speed that the test asks for;
2. a guard, which starts 10 °C below the limit and has the fan at full speed at the limit.

| Sensor | Limit |
| --- | --- |
| Processor | 90 °C |
| Graphics card | 85 °C |
| Hot spot and memory of the graphics card, if a curve of yours uses them | 100 °C |
| Memory | 70 °C |
| Drives, and anything else that a curve of yours uses | 80 °C |

If a device reports a limit of its own, and 5 °C below that is lower, the lower one counts.

**FanControl itself applies the guard.** It goes on working if AcoustiCurve hangs, crashes or is closed. If the guard
moves a fan during a recording, the app cools the PC and records that speed again. If that does not help, it ends the
test.

**Before it gets that far, the app cools the PC.** All ticked fans run at full speed until it gets no cooler, for up to 2
minutes:

- when the test starts;
- before a further fan, if the PC is warm or the 5 minutes would soon be over;
- when one of the guarded temperatures comes within 5 °C of where its guard starts, and is warmer than after the last
  time;
- after 5 minutes at the latest.

Then the test goes on at the speed it had reached. If the PC still warms up too fast, the other ticked fans run at 25 %
for the rest of the test instead of standing still, and the result says so. If that does not help either, so that two
coolings in a row buy fewer than 3 speeds each, the test ends and keeps the fans that are finished.

The whole test has a limit too. When it takes more than twice as long as planned, the page says so. At three times, it
ends and keeps the fans that are finished. With a single ticked fan there are no others to run at 25 %, so only this limit
ends a test that has to cool the PC again and again.

**If the microphone hears the fans too little**, the test waits while you look for a better place for it. All ticked fans
run at full speed meanwhile, for up to 10 minutes, and stop for about half a minute each time you check a place. All
protections on this page go on, and so do **Stop the test** and closing the window. Without a better place, the test ends
after the 10 minutes and your own config comes back. This time does not count towards the limit of the whole test.

Windows does not go to sleep by itself while a test runs. If the PC slept all the same, for example because somebody
closed a laptop, the test ends when it wakes up and says so.
The app also watches FanControl. If FanControl's readings have not changed for 10 seconds, its guard may be standing
still too, so the test stops. It also stops if a guarded temperature is lost for 10 seconds, because FanControl then
leaves its guard out. Only a graphics card may lose it: one that was cool and idle, which Windows can switch off.

A processor's temperature can also get stuck. Standing still is no fault by itself, since many sensors report whole degrees
and an idle PC can keep one of them for minutes. So the test stops if the temperature has been exactly the same for a
minute although the processor has had more to do for 10 seconds: its power rose by 15 W, its usage by 25 points, or
another of its temperatures by 5 °C. A temperature that is stuck while nothing else changes is not noticed.

Fans that you did not tick stay on your own curves the whole time and never run slower than these ask for. So that they
do not change speed all the time, each also keeps the fastest speed that its curve gave it since the test began. That is
done in the copy of your config too. These are not touched at all: a fan with "pump" in its name, without a curve, set
by hand, or with a curve in rpm.

**A fan or pump can follow another fan** in FanControl, for example with a Sync curve. One that follows a ticked fan would
stop with it. So it never runs slower than it did when the test began, also if "pump" is in its name. It still speeds up
with the ticked fan, and the result says so. If FanControl does not show how fast it runs, or if the app cannot tell what
it follows, the test does not start and says what to change.

**Two fans can also run alike without FanControl knowing it**, for example when they share a connector. So the app watches
every speed that FanControl shows, also one that is not paired with a fan. If one that you did not tick turned before the
test and stands still for 10 seconds, it depends on its name:

- **It could be a pump**, because "pump" is in its name: the test ends. If you have not said that air cools your CPU, the
  same goes for "CPU", "AIO", "water", "liquid" and "cooler".
- **Any other** may have stopped by itself, as some mainboards do with a cool fan. All ticked fans then run at full speed.
  If it turns again with them, the test ends. If not, the test goes on without watching it, and the result says so.

**In two cases the app cannot tell a second fan from a ticked one**, so the test goes on, and the result says so. One is a
speed that is always the same as a ticked fan's: some mainboards show one fan twice. The other is a ticked fan that is not
paired with its speed in FanControl: the app then takes a speed that rises with it at the start for its own. If your CPU is
cooled with water, pair all fans in FanControl first.

A fan that its own curve stops is left alone, but not a pump. Without a speed signal, nothing of this can be noticed. A
graphics card's fans are left out, because the card stops them by itself.

## How your fans come back

Many fans can turn at a speed at which they do not start. Loading your config while a fan stands still could therefore
leave it still. So your fans come back in three steps, however the test ends, and whether AcoustiCurve or its safety
helper does it:

1. All ticked fans get full speed for up to 3 seconds. This is prepared at once, also when FanControl does not answer: if
   you start FanControl again, it begins with the fans at full speed.
2. Your own config is loaded.
3. The app looks at the rpm for 10 seconds. If a fan that turned before the test stands still, although FanControl asks it
   to turn, it gets full speed and your config once more. If it still does not turn, the app names it. Then set it to
   100 % for a moment in FanControl. If FanControl's settings do not tell whether the fan should turn, because it has no
   curve or was never calibrated there, the app only says that it may be resting.

A fan that your own curve lets stand still is back. If FanControl shows no speed for a fan, the app cannot see whether it
turns. It says so, and asks you to look.

## When something ends the test

| What happens | What your fans do |
| --- | --- |
| The test is finished | Full speed for a moment, then your own config comes back. |
| You press **Stop the test** | The same. It takes about 15 seconds and never asks "Are you sure?". |
| You close the window | The same. The window closes once your fans are back. If one does not turn, the window says which before it closes. If FanControl does not take them back at once, it stays open and says what to do. Close it a second time to leave the rest to the safety helper. |
| The microphone is unplugged, or hears no difference | The test ends and your own config comes back. |
| You choose another config in FanControl | The test ends. FanControl stays on the config you chose. The app looks if your fans turn, and names one that does not. |
| AcoustiCurve crashes | The safety helper notices within a few seconds and does the same. If a fan does not turn then, AcoustiCurve tries again and tells you when you next open it. |
| You end AcoustiCurve in Task Manager | Windows first asks the window to close, and the app gives your fans full speed before it does anything else. If it is ended before your own config is loaded, the safety helper does the rest. |
| Only the safety helper is ended | AcoustiCurve starts it again, and the test goes on. If it does not start, the test ends and your own config comes back. |
| Both are ended | Your fans stay on the test's settings, with the guard. Most of them are then **standing still**. Open AcoustiCurve again: see below. |
| AcoustiCurve hangs | After a minute without a sign of life, the safety helper gives your fans back in the same way. |
| FanControl hangs | The app says at once that your fans may be standing still. It goes on trying to give them back as long as its window is open, and the safety helper for 10 minutes. |
| FanControl is closed or crashes | The same. Without FanControl, nothing here can move your fans, and most of them may be **standing still**. Start FanControl at once: the fans begin at full speed, and within seconds the app gives them back and says so. |
| Windows restarts, or the power goes | After you sign in, AcoustiCurve gives the fans back by itself. See below. |

## The safety helper

While a test runs, Task Manager shows a second program under **Background processes**: **AcoustiCurve safety helper**. It
has no window. All it does is wait. If AcoustiCurve disappears or hangs, it loads your own config in FanControl, and then
it ends. It also ends by itself when a test is over.

Only one of the two gives the fans back at a time. The other waits, and takes over if the first one ends or hangs. The
test's config is deleted only once FanControl is not using it any more.

Leave it alone during a test. It is a separate program, so that **End task** on AcoustiCurve does not end it too.

If it cannot start separately, it starts as a part of AcoustiCurve, and **End task** may then end both. The log
`acousticurve.log` says so: "The safety helper runs as a part of the app".

**If both are gone**, most of the tested fans are standing still. Open AcoustiCurve again at once. As soon as it has connected to FanControl, it
gives the fans back. You can also choose your own config in FanControl, or sign out of Windows and in again. Until then
the guard in the test's config still speeds the fans up when a part gets too warm.

## After a restart, or if FanControl was closed

FanControl may start again with the test's config. If AcoustiCurve or its helper is still running, the tested fans then
run at full speed until your own config is loaded. If both are gone, the fans stay at the last speed the test asked for,
which means standing still for most of them. The guard is in that config, so FanControl still speeds them up when a part
gets too warm.

After a restart of Windows, AcoustiCurve starts by itself when you sign in, without a window. It sets the tested fans to
full speed at once. Half a minute later it begins to look for FanControl, for 10 minutes, and loads your own config. This works only if FanControl is started too.

If only FanControl was closed and the window of AcoustiCurve is still open, just start FanControl. If your fans are not
back after that, do one of these:

- **Start AcoustiCurve.** As soon as it has connected to FanControl, it gives the fans back from the test that did not
  end.
- **Or choose your own config in FanControl.** Test configs have names that begin with `acousticurve-test`.

Do not delete the AcoustiCurve folder before that, because the test's config is in it.

## The entry in Windows' sign-in list

To be started after a restart, AcoustiCurve adds one entry to the list of programs that Windows starts when you sign in.
The entry is called **AcoustiCurve restore**. It is added just before a test takes over your fans, and removed as soon as
they are back. It is only in your own user account and needs no administrator rights.

Normally you never see it. It stays behind if a test could not give the fans back, and goes once they are back. If you
deleted the AcoustiCurve folder before that, the entry points to nothing and does no harm. To remove it by hand, first
make sure that your fans are on your own config, then run this in Windows' Terminal or Command Prompt:

```text
reg delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v "AcoustiCurve restore" /f
```

Windows allows such an entry only a limited length. If the path of your AcoustiCurve folder is too long, there is no entry,
and the results page tells you to open AcoustiCurve yourself after a restart.

## What it does not protect against

- **Unsaved changes in FanControl** are lost when the test starts. Save them first.
- **A pump that you tick.** The app then treats it as a fan and stops it for minutes at a time.
- **Parts without a guard.** The guards know the processor, the graphics card, the memory, the drives, and the sensors
  that your own curves use. FanControl has to show them. It reads drives only once a minute. A mainboard's own sensors
  do not count, because nobody can tell what they measure.
- **Other programs that control the same fans.** Close the mainboard maker's fan program before you test.
