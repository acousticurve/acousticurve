# Try the first version

Thank you for trying AcoustiCurve 0.0.1. This is a first version: it has been tested almost only with simulated fans, and
yours may be among the first real ones. It can give wrong answers, and something may not work at all. Both are worth
knowing.

Plan about 30 minutes for three case fans, and 15 more for the last step. The ticked fans **stand still for minutes at a
time**, and in between they run at full speed for up to 2 minutes, so **stay at the PC** the whole time.

You need Windows 10 or 11, [FanControl](https://github.com/Rem0o/FanControl.Releases) in its .NET 10 edition, already
controlling your fans, and a webcam, a headset or another microphone.

## Before you start

1. In FanControl, save your config and **write down its name**. You need it if you have to get your fans back by hand.
2. Check that FanControl shows a processor temperature that can be right.
3. Close games, other heavy programs and any other fan program.
4. If you have a water cooler, find out which connector its **pump** is on. It must stay unticked, whatever its name is,
   because a ticked one stands still for minutes, and a pump has to keep running. If you are not sure about a connector,
   leave it unticked. The Fans page asks if your CPU is cooled with water. Until you answer, fans that could be the pump
   are not ticked. With names like "Fan #3", that is all of them.
5. Unzip AcoustiCurve into a folder of your own, such as Documents. Start FanControl, then `AcoustiCurve.exe`. Windows
   may warn you, because the program is not signed: choose **More info**, then **Run anyway**.

## What to try

1. **Set up the microphone.** Follow the app, and tap the desk to see the bar jump.
2. **One case fan, about 5 minutes.** It is loud for the first half minute, then quiet. On the Fans page, leave only one
   case fan ticked, best one that shows its rpm. Write down the rpm of all your fans, start the sound test and let it finish.
   Then look in FanControl: is it using your own config again, and do all fans turn as before?
3. **Stop halfway.** Tick two or three case fans and start again. When the first is finished and the second is being
   tested, press **Stop the test**. Your fans run at full speed for a moment and are back within 15 seconds. Look at their
   rpm in FanControl again.
4. **Go on.** On the Results page, press the button that tests the remaining fans.
5. **A full test, if you have time.** Tick all your fans, but no pump, and leave the graphics card's fans out. Let it run
   from start to end.

Then compare. Set a fan in FanControl to a speed that should hum, then to one that should not. Do you hear it too?

## If anything goes wrong

**To get your fans back by hand, open FanControl and load your own config**, the one you wrote down. The test's config has
a name that begins with `acousticurve-test`; leave that one.

- If FanControl does not react, end it in Task Manager, start it again and load your config.
- If that does not help either, save your work and shut the PC down.
- If the PC restarted during a test, sign in and start FanControl. AcoustiCurve gives the fans back within a few minutes,
  or as soon as you open it.

Do not delete the AcoustiCurve folder until your fans are back. [How your fans stay safe](safety.md) has the rest.

## What to send back

Send it to whoever gave you the app, or open an issue in the repository, which everybody can read.

- Mainboard, processor and graphics card, and whether you have a water cooler.
- Which microphone, and where it was.
- **A report of each test, always**, also when all went well. On the Results page, press **Share**, then **Save a report**,
  and choose where to save it. That makes one zip file. AcoustiCurve sends nothing by itself.
- If no test got that far, use **Save a report** in **Settings**. The report then has the logs, which often show why.
- If the app never reached FanControl, FanControl's version.

If AcoustiCurve does not open at all, send the files whose names begin with `acousticurve` from the `data` folder beside
the program.

| File in the zip | What is in it |
| --- | --- |
| `About this report.txt` | Versions of AcoustiCurve, Windows and FanControl, the kind of microphone, and how the test ended. |
| `Results <day>.json` | When you tested. The names of your fans, of the microphone and of its calibration file, if it has one. For each speed: rpm, loudness, tones and hums. How busy the processor and graphics card were, their power, and the speeds of other fans. |
| `Results <day>.spectra.npz` | The average loudness at each pitch, for each recording. No sound can be played from it. |
| `acousticurve.log` | Versions of AcoustiCurve, Windows and FanControl. The names of your fans, temperatures, microphone and FanControl config. The stages of each test, the temperatures at each speed, what was found and how it ended, the warnings you saw, and faults of the program. |
| `acousticurve-helper.log` | What the small helper did that gives your fans back if the app cannot. It is there after your first test. |

A log can have an older part, whose name ends in `.1`. There are no recordings in the report. All but the `.npz` open in
Notepad, so please look through them before you send the zip.

The logs show only the file name of a path, without its folders, and `<user>` in place of your Windows user name. A user
name of one or two letters is taken out of paths only. **Other names stay as they are**, in the logs and in the results. If
your microphone, a fan or your config is called after you, your name can be in them.

## Questions

1. Did you know at each step what to do? Where did you hesitate?
2. Was a result wrong to your ear: a hum that you do not hear, or one that the app missed?
3. Did anything worry you, such as a noise, a temperature or a message?
4. Were your fans back on your own config every time, and did all of them turn?
5. Did the PC get warm while the fans stood still? The log has the temperatures, but tell us if something felt wrong.
