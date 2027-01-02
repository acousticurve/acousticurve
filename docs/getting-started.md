# Getting started

This page takes you from the download to your first result. Allow 25 to 55 minutes for four fans. Most of that is
waiting.

## Before you start

1. **Install FanControl** if you don't have it, from [its GitHub page](https://github.com/Rem0o/FanControl.Releases).
   Choose the .NET 10 edition, V273 or newer. AcoustiCurve doesn't support the .NET Framework edition.
2. **Set up FanControl.** It should list your fans and control them. Give the fans names you recognise, because
   AcoustiCurve shows the same names.
3. **Save your config in FanControl.** Unsaved changes are lost when a test starts.
4. **Let the PC cool down.** Close games and other demanding programs.

## Unzip and start

Download `AcoustiCurve-<version>-win64.zip` from the [list of
releases](https://github.com/acousticurve/acousticurve/releases). You don't need administrator rights.

Unzip AcoustiCurve into a folder of your own that you can write to, such as Documents. It won't run from a protected
folder such as Program Files. Don't use a new folder directly on `C:\`, such as `C:\AcoustiCurve`: by default, every user
of the PC can change the files in it. Start FanControl, then `AcoustiCurve.exe`. Don't run it as administrator.

Windows may show "Windows protected your PC" because the app is not code-signed. Choose **More info**, then **Run
anyway**.

The Start page shows whether everything is ready: FanControl, a microphone and a cool PC. The bottom left corner of
every page shows whether your fans are using your own settings.

## Select the fans

**Does your PC have water cooling?** The page asks this because a water-cooling pump must keep running, and it can be
connected to any fan header under any name. The question is about the whole PC: an all-in-one (AIO) cooler counts, and so
does water cooling for the GPU. No fans are selected until you answer.

- **No:** all fans are selected for you, except GPU fans ([why](fancontrol-settings.md#gpus)). This includes fans on a
  header with "pump" in its name. Many motherboards have such headers, and without water cooling, a normal fan is
  connected there.

  ![The list on the Fans page after the answer No. All six fans are selected, each with its speed in percent and RPM.](pictures/fans-light.webp)

- **Yes:** nothing is selected, and anything with "pump" in its name is listed under **Possible pumps**. Find out which
  header the pump is connected to, and only select fans you are sure about. Pumps often run above 2,000 RPM at an almost
  constant speed, but that isn't proof.

If you aren't sure, choose **Yes**.

Most names stand for one fan header on the motherboard. If a splitter or hub connects several fans to it, they are
tested together.

**The selected fans stop for minutes at a time.** Deselect any fan that must not stop. Fans you leave out keep running
and add to the background noise. For the clearest result, test all case fans together.

## Choose the microphone

Pick your microphone and its type. The app then suggests where to put it. Press **Start listening** and tap the desk.
The level bar should jump. Other programs may not be able to use the microphone while AcoustiCurve is listening. The app
stops listening once all selected fans are tested.

![The level bar on the Microphone page, with the text: The microphone works. The level jumped when you tapped the desk.](pictures/microphone-level-light.webp)

**Placement guide** opens [Choose and position a microphone](microphone.md). If you want to know how good the position is
before the sound test, press [**Check position**](microphone.md#check-the-position). The selected fans then run at full
speed and stop, for about 1 to 2 minutes. While they run, you can move the microphone and see whether it gets better. You can
skip this, as the sound test does the same at its start.

## Run the sound test

Press **Start the sound test**, then stay quiet and leave the PC alone. The selected fans run at full speed, then stop.
After that, each one runs from 20 to 100%, one at a time, while the page shows the time left. At the end, your own
settings are restored.

![The Sound test page while the second of four fans is measured at 50%. It shows the time left, the temperatures, and a bar for each speed that was measured.](pictures/sound-test-page-light.webp)

**Stop the test** ends it at any time and restores your fan settings. Results of finished fans are kept. [Sound
test](sound-test.md) describes each step and how long it takes.

## Read the result

The Results page opens at the end, even if the test stopped early. The title sums up the result, such as "1 of your 4
fans hums". Below it you see which fan is the loudest, if there is
a clear difference. Each fan then has a row with the speeds to avoid and how loud it is. [Understand the
results](results.md) explains the details and how to avoid a humming speed.

Results are saved in the `data` folder next to the program.

## Create quieter curves

**Continue to the cooling test** measures how much each fan cools. The app then calculates new fan curves that skip the
humming speeds, and saves them as a new FanControl config. This takes much longer than the sound test. The app has
confirmed quieter speeds on one real PC so far, and nobody has used the new curves every day yet. If your PC has a
separate GPU, FanControl has to [show its temperature](fancontrol-settings.md#gpus). See [Cooling test and new
curves](cooling-and-curves.md).

## Test again

Run the test again after you replace a fan, move it or change how it is mounted. Any of these can change which speeds
hum.

## Check for new versions

The Start page asks you once whether AcoustiCurve may check for new versions. **Without a yes, it never goes online by
itself.** You can change your answer in **Settings**, where **Check now** looks at once, whatever you answered.

- **What it does:** once a day while the app is open, it asks GitHub, where AcoustiCurve is published, for the list of
  releases. It never does that during a test. If you start a test while the app is checking, the check ends.
- **What GitHub gets to see:** the IP address of your PC, as with every website, and that the request comes from
  AcoustiCurve. Your results, sensor data and the version you use are not sent.
- **If there is a new version,** the Start page and the left side of the window say so. **See what's new** opens its page on
  GitHub in your browser. Nothing is downloaded or installed by itself.

## Uninstall

Make sure no test is running and your fans are using your own settings. Then delete the AcoustiCurve folder. It contains
all of the app's files.

During a test, Windows also has a startup entry that restores your fans after a restart. It is removed when your fan
settings are restored. If a test ended badly and the entry is still there, see [how to remove
it](safety.md#the-windows-startup-entry).
