# How your fans stay safe

A test runs fans slowly on purpose, and stops them for about 10 seconds. This page says what keeps the PC cool
meanwhile, and what happens when something goes wrong.

These protections are tested with a simulated FanControl. One was also tried on a real PC, before the app was built:
after the program that set a fan's speed had been ended, FanControl still sped the fan up on a simulated hot reading.
A whole sound test has not yet been run on real fans, so stay near the PC for your first one.

## Before the test

- The test works on a **copy** of your FanControl config. Your own is never written to.
- The app looks at the temperature sensors that your own curves use, and at the processor's. If it finds none, or one
  shows no value, the test does not start.
- If one of them is within 10 °C of its limit, the test does not start either.
- A second small program, the safety helper, has to be running and connected to FanControl. If it does not start,
  neither does the test.
- Anything with "pump" in its name is not ticked.

## During the test

The copy gives each tested fan two rules, and the higher speed wins:

1. the speed that the test asks for;
2. a guard, which starts 10 °C below the limit and has the fan at full speed at the limit.

| Sensor | Limit |
| --- | --- |
| Processor | 90 °C |
| Graphics card | 85 °C |
| Memory | 70 °C |
| Anything else | 80 °C |

If a device reports a limit of its own, and 5 °C below that is lower, the lower one counts.

**FanControl itself applies the guard.** It goes on working if AcoustiCurve hangs, crashes or is closed. If the guard
speeds up a fan that is being measured, the app leaves that speed out, and it ends the test if this goes on.

The app also watches FanControl. If FanControl's readings have not changed for 10 seconds, its guard may be standing
still too, so the test stops.

Fans that you did not tick stay on your own curves the whole time.

## When something ends the test

| What happens | What your fans do |
| --- | --- |
| The test is finished | Your own config comes back. |
| You press **Stop** | The same. It takes a few seconds and never asks "Are you sure?". |
| You close the window | The same. The window stays until your fans are back. |
| The microphone is unplugged | The test ends and your own config comes back. |
| You choose another config in FanControl | The test ends. FanControl stays on the config you chose. |
| AcoustiCurve crashes, or is ended in Task Manager | The safety helper notices and loads your own config. |
| AcoustiCurve hangs | After a minute without a sign of life, the safety helper loads your own config. |
| FanControl hangs | The app tries for 2 minutes to give the fans back, and the safety helper for 10. |
| FanControl is closed | The test ends. Without FanControl, nothing here can move your fans. Start it again: see below. |
| Windows restarts, or the power goes | Nobody is left to give the fans back. See below. |

## After a power cut, or if FanControl was closed

FanControl may start again with the test's config. The tested fans then stay at the last speed the test asked for. The
guard is in that config, so FanControl still speeds them up when a part gets too warm.

Do one of these:

- **Start AcoustiCurve.** As soon as it has connected to FanControl, it gives the fans back from the test that did not
  end.
- **Or choose your own config in FanControl.** Test configs have names that begin with `acousticurve-test`.

Do not delete the AcoustiCurve folder before that, because the test's config is in it.

## What it does not protect against

- **Unsaved changes in FanControl** are lost when the test starts. Save them first.
- **A pump that you tick.** The app then treats it as a fan and stops it.
- **Parts without a sensor.** The guards know only the sensors that FanControl shows and your curves use, and the
  processor's.
- **Other programs that control the same fans.** Close the mainboard maker's fan program before you test.
