# Try an early version

Thank you for trying AcoustiCurve. This early version has been tested with simulated fans and on one real PC, so
yours may be the second. Results can be wrong and some things may not work. Either way, it helps to know.

Allow about 30 minutes for three case fans, plus 15 minutes for the last step. The selected fans **stop for minutes at a
time** and run at full speed for up to 2 minutes in between, so **stay at the PC** the whole time.

You need Windows 10 or 11, [FanControl](https://github.com/Rem0o/FanControl.Releases) (.NET 10 edition) already
controlling your fans, and a webcam, headset or other microphone.

## Before you start

1. Save your config in FanControl and **write down its name**. You need it if you have to restore your fans manually.
2. Check that FanControl shows a realistic CPU temperature.
3. Close games, other demanding programs and any other fan control software.
4. If you have water cooling, find out which header the **pump** is connected to. Never select it, whatever its name is:
   selected fans stop for minutes, and a pump must keep running. If you aren't sure about a header, don't select it. The
   Fans page asks whether your PC has water cooling. No fans are selected until you answer, and with water cooling you
   select them yourself.
5. Unzip AcoustiCurve into a folder you can write to, such as Documents. Start FanControl, then `AcoustiCurve.exe`.
   Windows may warn you because the app is not code-signed. Choose **More info**, then **Run anyway**.

## What to try

1. **Set up the microphone.** Follow the app and tap the desk to see the level bar jump.
2. **Test one case fan, about 8 minutes.** It is loud for the first half minute, then quiet. On the Fans page, select
   only one case fan, ideally one that shows its RPM. Write down the RPM of all your fans, start the sound test and let
   it finish. Then check in FanControl: is your own config loaded again, and are all fans running as before?
3. **Stop a test halfway.** Select two or three case fans and start again. When the first is finished and the second is
   being tested, press **Stop the test**. Your fans run at full speed briefly, and your settings are restored within 15
   seconds. Check their RPM in FanControl again.
4. **Continue the test.** On the Results page, press the button that tests the remaining fans.
5. **Run a full test, if you have time.** Select all your fans except pumps and GPU fans, and let the test finish.

Then compare. In FanControl, set a fan to a speed that should hum, then to one that shouldn't. Can you hear the
difference?

## If something goes wrong

**To restore your fans manually, open FanControl and load your own config**, the one you wrote down. Don't choose a
config whose name starts with `acousticurve-test`; that is the test config.

- If FanControl doesn't respond, end it in Task Manager, start it again and load your config.
- If that doesn't help, save your work and shut down the PC.
- If the PC restarted during a test, sign in and start FanControl. AcoustiCurve restores your fan settings within a few
  minutes, or as soon as you open it.

Don't delete the AcoustiCurve folder until your fan settings are restored. See [How your fans are protected](safety.md)
for more.

## What to send back

Send it to whoever gave you the app, or [open an issue on
GitHub](https://github.com/acousticurve/acousticurve/issues). Issues are public.

- Your motherboard, CPU and GPU, and whether you have water cooling.
- Which microphone you used and where it was.
- **A report of every test**, even if everything worked. On the Results page, press **Share**, then **Save a report**,
  and choose where to save it. This creates one zip file. AcoustiCurve never sends it itself.
- If you never got as far as a result, use **Save a report** in **Settings**. That report contains the logs, which often
  show the cause.
- If the app couldn't connect to FanControl, the version of FanControl.

If AcoustiCurve doesn't open at all, send the files that start with `acousticurve` from the `data` folder next to the
program.

| File in the zip | Contents |
| --- | --- |
| `About this report.txt` | Versions of AcoustiCurve, Windows and FanControl, the type of microphone, and how the test ended. |
| `Results <day>.json` | When you tested. The names of your fans, microphone and calibration file. For each speed: RPM, loudness, tones and hums. CPU and GPU load and power, and the speeds of other fans. Temperatures during the test. |
| `Results <day>.spectra.npz` | The average frequency spectrum of each recording. It can't be played back as sound. |
| `acousticurve.log` | Versions of AcoustiCurve, Windows and FanControl. The names of your fans, temperature sensors, microphone and FanControl config. The stages of each test, the temperature at each speed, the results, and any warnings or errors. |
| `acousticurve-helper.log` | What the safety helper did. It restores your fan settings if the app can't. This file exists after your first test. |

A log can have an older part whose name ends in `.1`. The report contains no recordings. All files except the `.npz`
open in Notepad, so please look through them before you send the zip.

In the logs, file paths are shortened to the file name, and your Windows user name is replaced with `<user>`. User names
of one or two letters are only removed from paths. **Other names are not removed**, in the logs or in the results. If
your microphone, a fan or your config is named after you, your name may be in there.

## Questions

1. Did you always know what to do next? Where did you hesitate?
2. Did a result seem wrong, such as a hum you can't hear or one that the app missed?
3. Did anything worry you, such as a noise, a temperature or a message?
4. Was your own config restored every time, and were all fans running?
5. Did the PC get hot while the fans were stopped? The log has the temperatures, but tell us if something seemed wrong.
