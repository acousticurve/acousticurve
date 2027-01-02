# Troubleshooting

**Are your fans too slow right now?** Open FanControl and load your own config. That restores your settings. [How your
fans are protected](safety.md) explains the rest.

## Starting the app

**"Windows protected your PC."** The app is not code-signed, so Windows doesn't recognise it. Choose **More info**, then
**Run anyway**.

**"AcoustiCurve cannot save files in ..."** The app stores its files next to the program. Move the whole folder
somewhere you can write to, such as Documents.

**"AcoustiCurve stopped unexpectedly. The logs in ..."** Please [report it](#report-a-problem) and include the logs from
that folder.

## FanControl

**"FanControl was not found."** Install it if you haven't already, start it, then press **Try again**.

**"FanControl is not responding."** It is closed or has frozen. Start it, wait until it shows your fans, then press
**Try again**.

**"Your version of FanControl is too old for AcoustiCurve."** Update FanControl to V273 or newer. That is the first version
in which AcoustiCurve can check that the files are the original ones.

**"AcoustiCurve could not verify that this is the original FanControl ..."** AcoustiCurve runs parts of FanControl, so it
first checks that they are the original files. Install FanControl again from
[its GitHub page](https://github.com/Rem0o/FanControl.Releases). `acousticurve.log` says which file it was. Windows may need
the internet once to check a signature.

**"AcoustiCurve does not know this version of FanControl yet."** FanControl is newer than your AcoustiCurve and has a part that
it can't check. [Get the newest AcoustiCurve](https://github.com/acousticurve/acousticurve/releases). If you have
it already, install FanControl again, as a file of it may be missing. If that doesn't help, please
[report it](#report-a-problem).

**"A test was interrupted, and your own config ... may not be loaded yet."** This comes with one of the messages above, as
AcoustiCurve can't look without a connection. Load your config in FanControl, or do what the message says: AcoustiCurve then
loads it. Until then, the fans of the test usually run at full speed. They may not if you have moved or copied the folder
of AcoustiCurve since.

**"A test was interrupted, so ... may be too slow or too loud."** AcoustiCurve can't tell for sure which config is yours, so
it loads none. Load your own config in FanControl. AcoustiCurve notices that within a few seconds, and the message goes
away. Until then, the fans of the test run at full speed. They may stay slow if you moved or copied the folder of
AcoustiCurve after the test started, so load your config soon.

The message names a config from a file in the `data` folder. Only load that one if you know it. This can happen if:

- the test ran with version 0.1.4 or older, and your config is not in FanControl's own `Configurations` folder
- your config was renamed, moved or deleted since the test started
- the `data` folder comes from another PC or another Windows account

**"This is the .NET Framework edition of FanControl ..."** There are two editions of FanControl, and AcoustiCurve only
supports the .NET 10 edition. Save a copy of your config, then install that edition instead.

**"FanControl started without your config ..."** After a test with version 0.1.1 or older, FanControl could still look for
the test config the next time it started. That config is gone by then, so FanControl controls no fan, and the motherboard
decides how fast they run. Load your own config in FanControl. Newer versions prevent this.

**A fan is missing.** AcoustiCurve lists fans that FanControl controls and that are in use. Check in FanControl that the
fan is listed and either has a curve or is spinning. If FanControl can't control it, AcoustiCurve can't either.

**A fan shows "No RPM".** Some fans, splitters and hubs don't report their RPM. The test still works, but it waits
longer at each speed, and the result is less reliable and may be inconclusive.

**"The last test did not end properly."** The app no longer knows which config is yours. Load it in FanControl, then
delete the file named in the message.

## Temperatures

**"CPU too hot to test", or another part.** Close games and other demanding programs, then wait a few minutes. If it
stays hot, check Task Manager to see what is running.

**"FanControl does not show a CPU temperature", or "an invalid CPU temperature".** The test slows your fans down, so it
has to monitor the CPU. It doesn't start without a CPU temperature between 0 and 120 °C, and it stops if the reading is
lost. In FanControl's settings, check that the **CPU** source is on, restart FanControl and check the temperature it
shows. Then press **Try again** on the Start page.

**"The test stopped because ... got too hot."** Running the fans at full speed didn't cool the PC enough to continue.
Close demanding programs, let the PC cool down and start again.

**"FanControl ran ... at the wrong speed twice in a row."** Something else is controlling this fan, such as your
motherboard's fan software or the GPU itself. Close that software, or deselect the fan and test the others.

**"... did not speed up when the test asked for it."** FanControl couldn't make this fan spin faster. Check in
FanControl that it can control the fan, or deselect it and test the others.

**"Your fan settings are not restored yet", or "still using the test config".** FanControl hasn't switched back. Open it
and load the config named in the message. If FanControl doesn't respond, end it in Task Manager, start it again and then
load your config. A background helper keeps trying for about 10 minutes, even after you close AcoustiCurve.

**"... does not spin, although FanControl is telling it to."** Your own config is loaded, but this fan didn't start.
Many fans need more power to start than to keep spinning. In FanControl, briefly set the fan to 100% manually, then back
to its curve. If it happens again, raise the lowest speed of its curve a little.

**"... is not spinning. FanControl sets it to ...%, which may be too slow for this fan."** Your own config is loaded,
but its current speed is lower than before the test, and the fan was never calibrated. Calibrate it in FanControl, which
finds the lowest speed at which it spins. If it should run all the time, raise the lowest speed of its curve.

**"... is not spinning. FanControl does not control it ..."** The fan has no curve in FanControl, so the motherboard or
the GPU decides when it runs. Many of them stop fans while the PC is cool. Check it again when the PC is warm.

**"The test stopped because ... stopped. You did not select it ..."** This fan or pump was running before the test and
stopped during it. It probably shares a header with a selected fan, or the motherboard controls both together. Test
fewer fans at a time to find out which one, then leave that one out. If the message names a sensor that belongs to a
selected fan, pair the two in FanControl.

**"The test stopped because FanControl stopped updating temperatures and fan speeds."** FanControl was running, but its
readings didn't change. This can happen when a GPU driver hangs. Try again in a few minutes.

**The results say that the other selected fans ran at 25%.** Your PC heated up quickly with its fans stopped, so they
were kept running slowly. This makes quiet fans harder to measure. Test again when the PC is under less load.

## Cooling test and curves

**"... got above its limit with every tested fan at full speed, so the test stopped."** Slowing a fan down would make
this part even hotter. If its limit can still be raised, and the part allows it, press **Change the limits**. Otherwise
clean the dust filters and coolers, check that the coolers are mounted firmly, and test in a cooler room.

**"FanControl is not set to read your GPU", "FanControl shows no GPU temperature" or "Your GPU cannot be put under
load".** Your PC has a separate GPU, and the cooling test needs both its temperature and its load. Follow the steps on
the page, then press **Check again**. [GPUs](fancontrol-settings.md#gpus) explains more. The sound test still works.

**"The new speeds are not confirmed ..."** With all speeds that were tried together, the part named there got above
its limit. The same steps help. [Read the result](cooling-and-curves.md#read-the-result) explains more.

**"The new speeds were not checked, because the ... drew less power than in the test."** Another program or a
power-saving setting changed the load, so the check wouldn't have been fair. Close other programs, then check again.

**"The test cannot continue from where it stopped."** Something in FanControl has changed, such as the name of a fan or
sensor. The page tells you what. Start a new test.

**"If the PC restarted during this long test, your fans might stay slow ..."** The path of the AcoustiCurve folder is
probably too long for Windows' startup entry. Move the folder to a shorter path, such as `C:\AcoustiCurve`.

**"Your fans do not match this test."** At the same percentage, a fan now has a different RPM than in the test, or you said
that you changed it. If you didn't, it may be dusty or blocked. Then press **Check the new speeds**. [If you have changed
your fans](cooling-and-curves.md#if-you-have-changed-your-fans) explains more.

**"Are these still the same fans?"** The app can't compare a fan with the test, for example because it shows no RPM or keeps
changing its speed. Only you know whether you have replaced it. The curves and the test wait for your answer.

**"Your fans or temperatures have changed since this test."** FanControl shows other fans or temperatures than in the test.
The page names them. You can still look at the result. For new curves, run a new test. If you only renamed a fan or a
sensor, give it its old name in FanControl.

**"AcoustiCurve could not read all of its list of saved configs ..."** The file `own-configs.json` in the `data` folder may
be damaged or from another version. Before you save new curves, load your own config in FanControl, so that they are made
for that one.

**"Use these curves" can't be pressed.** The row says why. If the tests of a config are gone or can't be read, the app
can't compare your fans with them. You can still load the config in FanControl.

**"The heat load did not stop."** Restart the PC to end it. Your fan settings are restored separately, and the page
tells you if they aren't.

**The curves could not be saved.** The message names the reason. If your FanControl config has changed, the app has
already calculated the curves again. Look at them, then save.

**Some of your curves or sensors are missing in FanControl.** The config that AcoustiCurve saves replaces your old curves,
and leaves out everything that no running fan needs any more. They are still in your own config. Other new curves and sensors are only hidden. [Hidden curves and
sensors](fancontrol-settings.md#hidden-curves-and-sensors) explains how to see them.

**FanControl's window reacts slowly with the new config.** Known issue: FanControl draws a card for every curve and every
sensor, also for hidden ones, and a PC with many fans and temperatures needs many of them. Opening its Home page can take a
second. Your fans are controlled as usual, and you can close the window.

**The fans run at 100% in a game, although the CPU isn't very busy.** On some CPUs, a few busy cores get hotter than all
of them together, and faster fans hardly change that. [Read the result](cooling-and-curves.md#read-the-result) shows how
the cooling test tells you. Choose higher limits if the page still offers them, then press **Check the new speeds**.
That doesn't repeat the load on a few cores if it was stopped at your old limit. Start a new test to see how hot it gets.

**The PC gets too hot with the new curves.** Load your own config in FanControl. Then set
lower limits with **Change the limits** on the Curves page or the Cooling test page, and check the new speeds.

## Microphone

**"Could not open ... Another program may be using it."** Close programs that use the microphone, such as a video call
or a recorder.

**"No sound from the microphone", or "No signal".** Check for a mute switch on the microphone or its cable, and check
its input volume in Windows. In Windows' privacy settings, desktop apps must be allowed to use the microphone.

**"The check is finished, but this position is not good enough yet."** The title says what the check found, such as "Air may
be blowing on the microphone", "The fans are too quiet at this position" or "The background noise is too loud". Do what
the text says. Once the position looks good and the microphone is still, the app checks it by itself, or press **Check this
position**. The selected fans run at full speed on purpose while you move the microphone, for 10 minutes at most. If you
can't move the microphone, press **Continue anyway** or stop the test. If it says that the background noise is louder than when
the position was checked, look for what has started since, such as an air conditioner.

**"The sound changed, as if the microphone was moved, so the fans are recorded again."** If you moved the microphone,
leave it where it is now, and everything else happens by itself. If you didn't, a steady noise started or ended, or the
microphone or its software changed its volume by itself. Turn off automatic gain, and what makes the noise. After the third
time, the app goes on with the last recording and says so.

**"Usable, but not ideal"** after **Check position**. The sound test works there, but quieter fans may come out as
"Inconclusive". The text says what to change.

**Check position can't be pressed.** The line beside it says why. It needs the same as a sound test: FanControl, selected
fans, a microphone that is listening and a cool PC. If FanControl or the fans are missing, the button takes you to the page
where you can fix that. If the PC is too warm, wait: the button becomes available by itself.

**"The microphone picked up almost no difference", or "The fans are barely louder than the background noise."** The test
waited 10 minutes for a better microphone position, then restored your fan settings. The Results page shows the
frequency spectrum with the fans stopped and at full speed. Where the two lines overlap, background noise masks the
fans. Wait until the room is quieter, or select a louder fan as well. Move the microphone closer to the PC. Turn off
noise suppression and automatic gain. See [Choose and position a microphone](microphone.md) for more.

**"The microphone cuts out when the sound is quiet or steady."** Something is filtering out quiet or steady sounds, and
that includes fan noise. Turn off noise suppression, or use another microphone.

**A microphone I just plugged in isn't listed.** The list on the Microphone page updates by itself after a few seconds, but
not during a test. If it doesn't, press **Refresh**. If the microphone still isn't there, check that it isn't disabled in
Windows' sound settings.

**"A microphone may have been connected."** Something was plugged in or out while AcoustiCurve was listening, and Windows
didn't say what. Press **Refresh** if it was a microphone. Otherwise you can ignore this.

**"... is not connected."** The microphone that you chose was unplugged. Plug it in again, and it is selected with the same
settings. Windows can give it another name at another USB port. Then choose it in the list.

**Other programs can't use the microphone.** AcoustiCurve opens it in exclusive mode to get the audio before Windows
processes it. Other programs can use it again when AcoustiCurve stops listening. It does so once all selected fans are
tested. If some are left, press **Stop listening** on the Microphone page.

## Results

**"2 saved results cannot be read."** The files may be damaged or from another version of AcoustiCurve. Run the tests
again. The app doesn't delete the files. They stay in the `data` folder next to the program.

**No hum was found, but I can hear one.** The usual reasons are:

- Background noise was louder than the fan. The chart shows dashed bars there. Test when it is quieter.
- The hum comes from something else, such as a power supply or a hard drive. AcoustiCurve only finds sounds that change
  with the fans it tests.
- The hum is there at every speed and isn't louder at any of them.

**A hum was found, but I can't hear it.** It may be faint. If other fans or everyday noise cover it, you can leave the
curve as it is.

**Two tests give different results.** The background noise or the microphone position may have changed. It is normal for
a range to be one step wider or narrower, because the test uses steps of 5%.

**"...: inconclusive."** There was too much background noise, or the app couldn't identify the fan's sound. Test when it
is quieter. If the fan has a speed sensor that isn't paired, pair it in FanControl first. [What the results
mean](results.md#what-the-results-mean) lists the reasons.

## Sensor recording

**"Recording stopped" on the left.** The rest of the app isn't affected, and it tries again every minute. Select it to see
the reason:

- **The disk is full or nearly full.** Recording needs 500 MB of free space.
- **The folder of AcoustiCurve cannot be written.** Move the folder to a place that you can write to, such as Documents.
- **Another copy of AcoustiCurve is recording into the same file.** Close the other one.
- **Another program is using the file.** Backup programs and database viewers can do that. Close them.

**"Waiting for FanControl."** Start FanControl. The app connects by itself within about 20 seconds.

**The CSV file has wrong numbers in Excel, such as 453 instead of 45.3.** Choose **As in Windows** under **Numbers in the
file** and export again.

**A sensor is missing in the CSV file.** Check that FanControl shows it with a value, and that its source is turned on
there. [Record your sensors](sensor-recording.md) says what is recorded.

## Check for new versions

**"GitHub could not be reached."** Check your internet connection. A firewall, a proxy or an ad blocker can also be the
reason. You can always look at the [list of releases](https://github.com/acousticurve/acousticurve/releases) in your
browser. Everything else in AcoustiCurve works without the internet.

**"GitHub got too many requests from your IP address."** GitHub answers only so many requests from one IP address in an
hour. Other people in your network, or other customers of your internet provider, can have the same address.

**"GitHub shows no release of AcoustiCurve."** The project may have moved. Look at the list of releases in your browser.

**"GitHub gave an answer that makes no sense."** Some networks, such as in a hotel, answer with their own sign-in page. Try
again later.

After a failed check, the app waits at least an hour before it tries again by itself. **Check now** in **Settings** tries at
once.

## Report a problem

[Open an issue on GitHub](https://github.com/acousticurve/acousticurve/issues). Issues are public. Tell us what you did, what the app said, and which FanControl version, microphone and
motherboard you have.

Attach a report: press **Share** on the Results page, then **Save a report**. If you have no result, use **Settings**.
This creates one zip file with the result you are viewing, your latest cooling test, the logs and version information.
AcoustiCurve never sends the report itself. If the app doesn't open at all, attach the files that start with
`acousticurve` from the `data` folder next to the program.

The report contains no audio. In the logs, file paths are shortened to the file name, and your Windows user name is
replaced with `<user>`. User names of one or two letters are only removed from paths. Other names are not removed, such
as those of your microphone, calibration file, fans and FanControl config. The `.json` files also have FanControl's
identifiers of your fans and sensors, and that of a USB device or plugin can contain its serial number. The logs and the `.json` file open in
Notepad, so look through them first. [Try an early version](testing-0.0.1.md#what-to-send-back) lists what is in each
file.
