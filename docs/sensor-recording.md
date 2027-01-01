# Record your sensors

AcoustiCurve can record what your PC's sensors show, so that you can look up later how hot it was, how fast the fans were
running and how much power it used. It is off until you turn on **Record all sensors** on the **Record sensors** page. The
app remembers your choice, and you can turn it off at any time.

## What is recorded

- Every sensor that FanControl shows and that has a value: temperatures, fan speeds in RPM and percent, power, load,
  clock speeds, voltages and the rest. A sensor that is turned off in FanControl isn't recorded.
- The power of each CPU core and the load of each thread, if Windows shows them. Not every PC has the power of each
  core. The load can be above 100% while a core runs faster than its base clock.

**One reading per second is as fine as it gets.** FanControl reads the sensors once a second, so more readings would only
repeat the same values. Drives are read less often by default, about once a minute.

The app only records while it is open and connected to FanControl. You can minimise the window. If FanControl is closed or
the PC sleeps, there is a gap. It doesn't matter which of the two you start first.

## How much space it takes

| | Kept for | 100 sensors |
| --- | --- | --- |
| Every reading | 10 days | about 4 to 8 MB in 24 hours |
| Average, lowest and highest value of every 5 minutes | until you delete them | about 0.2 MB in 24 hours |

That was measured with logs of one real PC and with simulated sensors. With more sensors, or values that change a lot, it
takes more. If the file ever reaches 2 GB, the oldest part makes room. Readings can stay a little
longer than 10 days if the app wasn't open in between, because a wrong clock must not make them go early. Recording stops while the disk has less than 500 MB free.

## Privacy

The recording is never sent anywhere. It is one file, `sensors.sqlite3` in the `data` folder of AcoustiCurve. It contains the
names of your sensors and devices, also those you gave them in FanControl, but no serial numbers as far as the app can
recognise them. A report that you save doesn't contain the recording. An AI assistant that you let connect can see
whether it is on and works, but nothing that was recorded.

A recording does show when your PC was on and when it was busy. Keep that in mind before you give the file to somebody.

## Export it

Choose what you need and select **Export**. The CSV file opens in Excel, LibreOffice and most other programs. It has one
column per sensor and one row per reading, in your local time. An empty cell means that there was no value.

| | One row per |
| --- | --- |
| Last hour, Last 24 hours | second |
| Every reading | second, for up to 10 days |
| 5-minute averages | 5 minutes, for everything there is, with the average, lowest and highest value of each sensor |

Excel opens about a million rows, which is 12 days. The file with every reading can be hundreds of MB, so start with a
shorter period. Exporting isn't possible during a test, and a test that starts stops it.

The file is written the way Windows writes numbers on your PC (**Settings**, **Time & language**, **Language & region**), so
that Excel opens it correctly with a double click. If Windows uses a decimal comma, for example, a temperature is
`45,3` and there is a semicolon between the columns. In that case the page also offers **Point and comma**, for programs
that expect `45.3` and commas. Don't open that file in Excel with a double click: with such a Windows, Excel can read 45.3
as 453 or as a date.

**Hours from UTC** says how far your local time was from UTC. When the clocks go back in autumn, one hour comes twice, and
this column tells the two apart.

## Delete it

**Delete** asks first, and then removes everything that was recorded. Your results and settings are kept. If recording is
on, it starts again from zero. If another program has an older, damaged file open, the page tells you that it is still
there.

## Does it disturb anything?

It never changes a fan speed or anything in FanControl. The app reads the sensors anyway while it is open, and the
recording uses those readings. This includes the tests.

If the file can't be written, for example because the disk is full, the rest of the app isn't affected. **Recording
stopped** then appears on the left, on every page. Select it to see why. The app tries again every minute. Until then, up to about 16 hours of readings
wait in memory. A damaged file is renamed to `sensors-damaged.sqlite3`, and a new one is started. Only one copy of the
app can record into the same file.

## The file itself

It is an SQLite database, laid out much like the recorder of Home Assistant: `samples` has every reading, `statistics` the
5-minute values, `statistics_meta` the names of the sensors and `recorder_runs` the times in which the app recorded. The
readings are packed to save space, so other programs can't read them directly. Use the export instead.
