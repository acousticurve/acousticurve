# AcoustiCurve design

Date: 2026-12-28. Status: approved by the owner on 2026-12-28.

Source: the owner's `AcoustiCurve idea.md` (2026-12-28). Where this document differs from it, this document wins;
the differences are listed under "Changes from the idea document".

Tags: **[owner]** decided by the owner, **[call]** decided by the author and open to correction, **[measured]**
checked on the owner's PC on 2026-12-28 or taken from their recordings.

## 1. Intent

PC fans hum or whine at some speeds and are merely breezy at others. Which speeds are bad depends on the fan, the case
and the mounting, so nobody can look it up. AcoustiCurve measures it: it steps each fan through its speeds, listens
with an ordinary microphone, measures how much each fan cools, and writes FanControl curves that are as quiet as
possible while staying within temperature limits the user sets.

It is run occasionally, for example after a hardware change. FanControl does the daily work.

It is for the owner and, as open source, for other FanControl users **[call: read from the project's location and the
"standard desktop microphone" wording; the owner was told and did not object]**.

## 2. Goals, non-goals, anti-goals

**Goals**

- Find each fan's bad speeds and show them.
- Measure each fan's effect on every temperature under load. **[owner]**
- Produce the quietest curves that keep each component under its limit, skipping bad speeds. **[owner]**
- Work without administrator rights.

**Non-goals**

- Controlling fans day to day, or running in the background.
- Working without FanControl installed.
- Laboratory-grade dB(A). Without a calibrated microphone, levels are relative to one another.
- Machine-learning noise classification.

**Anti-goals: it has failed, even if it works, when**

- a crash or a closed window leaves a PC under load with slow fans;
- it changes or overwrites the user's own FanControl config;
- it flags bad speeds that are really the microphone, the room or another fan;
- it presents an uncalibrated number as true dB(A).

## 3. Approaches considered

How the app moves fans was the main choice.

| | A. Drive a running FanControl (chosen) | B. LibreHardwareMonitor directly | C. A FanControl plugin |
| --- | --- | --- | --- |
| Admin rights | No | Yes | To install |
| Fans not under test | Stay on the user's curves | Unmanaged unless we do it | Stay on the user's curves |
| Heat protection if we crash | FanControl's guard curve keeps working | None from FanControl | Depends on the plugin |
| Main risk | FanControl's connection can change | We alone are responsible for cooling | The official interface can only add sensors and fans, so moving existing ones means private internals; a plugin that fails to load can take out every fan |

**Picked: A [owner]**, after a live test (section 5). FanControl's author points outside tools to this connection
(FanControl.Releases issues #4322 and #4305). It has no formal documentation, and V287 changed how it serves values,
which broke another developer's plugins (#4290).

## 4. The app as the user meets it

1. **Setup.** Pick the microphone, the fans to test and a maximum temperature per component. Save any unsaved
   FanControl changes first: loading a config is expected to discard them (not tested), and the app cannot detect them,
   so it says so.
2. **Sound test.** PC idle, room quiet. A countdown, then every fan is stopped and the room is recorded for 10 seconds
   **[owner]**, then each fan in 5 % steps. Roughly 6 to 13 minutes a fan.
3. **Cooling test.** PC under load, about three speeds per fan, waiting for temperatures to settle. Five to seven hours for four to six fans (corrected 2026-12-28; see 9.6);
   can run unattended.
4. **Results.** For each fan: loudness against speed with bad speeds shaded, the current curve and the suggested one,
   which can be adjusted by dragging points.
5. **Save** as a new FanControl config.

Rules **[call; shown to the owner, no objection]**:

- The user's config is never written to. Results go to a new file.
- Without a microphone calibration file, loudness is shown as a difference in dB, never labelled dB(A) SPL.
- Pump headers are excluded unless the user adds them. Fans are stopped only for the short background
  recordings; 0 % is not one of the tested speeds unless the user allows it.

## 5. What has been verified

**Fan control [measured]**, FanControl 289 in app mode, from an unprivileged PowerShell process:

- `FanControl.IPC.dll` (gRPC over the named pipe `FanControl`) lists sensors, reads values and loads a config by
  absolute path.
- A File custom sensor driving a 0-100 → 0-100 % curve moves a fan. The command took effect 1.3-1.5 s after the file
  was written; the fan's speed settled about 6.5 s after it.
- With the process that writes the file killed, the fan held its speed. A guard curve in the same config, combined with
  "Max", then raised it from 45 % to 60 % within 2 s of a **simulated** hot reading. A second guard on the real CPU
  temperature loaded but was never triggered.
- Loading the original config again restored it; its file was unchanged. Loading a config resets the hysteresis of
  every curve, so other fans can shift (CPU fans went from 71 % to 62 %).
- The pipe gives every local user full access. That is FanControl's own choice and exists without AcoustiCurve.

**Not verified:** calling the connection from Python; the FanControl service mode; the .NET Framework edition of
FanControl; how FanControl reacts to a missing or malformed sensor file.

**Sound [measured]**, on 31 recordings of 8 s at 48 kHz made on 2026-11-11 with a UMIK-1:

- A plain "peak more than 6-8 dB above its surroundings" rule finds peaks in all 31, the baselines included.
- Many share steady tones at exact multiples of 1 kHz (2, 3, 6, 7 kHz), present in the baselines too. Probably the
  microphone's USB electronics.
- Real fan tones scale with fan speed. The floor intakes show 243 Hz at 1640 rpm and 306 Hz at 2024 rpm, both 9 per
  revolution. The CPU cooler at 100 % shows 221 and 231 Hz: at 9 per revolution, 1473 and 1540 rpm, against 1474 and
  1531 rpm in FanControl's own calibration of its two fans.
- Two of the six baselines were spoiled by room noise (42-43 dB(A) against 28). Spoiled recordings are normal and
  must be detected.

**Cooling [measured]**, the owner's full-load test of 2026-12-01: 16 measured steps took 2.5 hours; six ran to their
10-minute limit still drifting. Fans affect parts they do not obviously belong to (slowing the CPU cooler's fans warmed
the memory by 6 °C). One header reported 0 rpm at every speed, so a fan may have no usable speed signal.

## 6. Architecture

```
src/acousticurve/
  audio/      microphones and recording
  dsp/        weighting, spectrum, fan tones, bad speeds     (pure functions, no I/O)
  profile/    the saved measurement file: models, load, save
  fancontrol/ connection, test configs, watchdog, export
  tests_run/  sound sweep and cooling test sequences
  curves/     choosing curves                                 (pure functions, no I/O)
  ui/         Dear PyGui window
```

- `dsp` and `curves` know nothing about FanControl, audio devices or the window, so they are tested on any platform.
- Test sequences use FanControl through one small interface (list fans and sensors, read values, set a fan, restore),
  with a fake implementation for tests. If the connection changes, one module changes.
- **Stack:** Python 3.14, `uv`, `numpy`, `scipy`, `sounddevice`, `dearpygui`, `pythonnet` (piece 2 onward).
  Python 3.14 because Dear PyGui 2.3.1 has no Windows wheel for 3.15.
- `FanControl.IPC.dll` and what it needs are loaded from the user's FanControl folder, never bundled.

**Test safety (pieces 2 and 3)**

- Each test config is a copy of the user's current config, saved in the app's own folder, in which only the tested
  fan's curve is replaced: the maximum of the commanded speed and a guard curve on the temperatures the user limited.
- **All-fans-off baseline [owner].** One config sets every fan to 0 %, each still with its guard curve. The 10 seconds
  start once every speed signal reads 0 rpm, so the fans are off for somewhat longer than 10 seconds. **[call]** for
  the rest: liquid-cooling pumps keep running; a fan on a pump header counts as a fan once the user says so in setup; it
  starts only when the PC is idle and temperatures are well below the limits, and ends early if a guard acts. Fans that
  do not stop at 0 %, and fans FanControl does not control (often the graphics card's and the power supply's), are
  listed in the results as part of the baseline.
- **Second reference [call].** While one fan is swept the others run at a fixed quiet speed, so each fan's sweep also
  starts with a recording of the others alone, the tested fan stopped. The all-off recording gives the true room
  level; this one is what gets subtracted from that fan's steps.
- A separate watchdog process restores the user's config if the app disappears, and after a fixed deadline.
- Before each test the app checks the connection, the sensor list and that a command moves the fan. If anything is
  off it does not start.
- After any config load, wait for other fans to steady before measuring.

**Packaging [owner]: a portable zip built with PyInstaller.** No installer; unzip, run, delete when done.

- **[call]** for the rest. PyInstaller's one-folder mode, zipped, not one-file: one-file unpacks itself to a temporary
  folder on every start, which is slower and more often flagged by antivirus.
- Everything the app writes (profiles, settings, test configs, logs) goes in a `data` folder beside the program, so
  deleting the folder removes it all. If that folder is not writable, the app says so and asks for another place.
- **The exported FanControl config must not live there.** FanControl goes on using it after the app is deleted, so
  export defaults to FanControl's current config folder and warns if the app's own folder is chosen. If the default is
  not writable (it needs admin rights under Program Files), the user picks a folder.
- There is no Python interpreter in the package, so the watchdog is a program of its own in it, "AcoustiCurve safety
  helper.exe". Task Manager groups a program with those it has started and ends them together (seen on a real PC on
  2026-12-28), so a launcher that ends at once starts the watchdog. If that fails, it is the app itself, started with
  a `--watchdog` argument.
- .NET is not bundled. FanControl's .NET 10 edition already needs it installed.
- The program is unsigned, so Windows may show a SmartScreen warning on first run; the README says so.
- PyInstaller only builds for the system it runs on, so the zip is built on Windows, by one script.

## 7. Build order

Each piece gets its own design and plan. Only piece 1 is specified in this document.

1. **Sound analysis** and a live microphone view (section 8), already packaged as a zip so packaging problems show early.
2. **Fan control and the sound sweep.** Starts by proving the connection from Python.
3. **Cooling test.** Load generation, temperature cut-offs, waiting for temperatures to settle.
4. **Curve building and export.** Quietest speeds within the limits, the curve editor, writing the new config.
   FanControl's own "avoid" regions (V267) are an alternative to bending curves; how they are stored is still to be
   checked.

## 8. Piece 1: sound analysis

**Delivers:** given recordings of one fan at known speeds, one with every fan off (the room) and one with only the
other fans running (the reference), say how loud each speed is and which speeds are bad. Plus a window showing the
chosen microphone live. No fan is moved.

### 8.1 Recording

- List only WASAPI input devices, with a Refresh button (PortAudio must be restarted to see new devices). Windows tells when
  a device comes or goes (audio-hotplug), but not which. The app therefore compares Windows' active capture devices by
  their identifiers (pycaw), without PortAudio.
  - No microphone open: PortAudio is restarted, and only the list changes.
  - Listening, and the Microphone page is open: PortAudio is restarted only if the set of microphones changed. The same
    microphone is then opened again with its settings, and the page keeps its text and level meanwhile.
  - Listening on another page, a sound test or a position check: later, when one of the two above is true.
  - The comparison is not possible: nothing is interrupted, and the page asks for a press on Refresh.
  - Recording the sensors does not matter, as it needs no microphone.
- Open in exclusive mode, because Windows' noise suppression removes exactly the steady noise being measured. If that
  fails, use shared mode with a visible warning. The profile records which was used. (Windows' RAW shared mode would be
  better than plain shared, but the released `sounddevice` 0.5.6 cannot request it.)
- Mono, 48 kHz where supported, otherwise the device's own rate. Stereo microphones use the first channel.
- Report clipping. A device held by another program gives a plain message, not a traceback.
- An optional miniDSP-format calibration file corrects the frequency response. Levels stay relative, because true dB(A)
  also needs the microphone's reference level and the Windows input volume. The one exception is a UMIK-1 with its own
  file and the input volume confirmed at 100 %: its levels are labelled "dB(A), estimated".

### 8.2 Loudness

- Welch spectrum (Hann window, 50 % overlap), A-weighted per IEC 61672, 20 Hz to 20 kHz or half the sample rate.
- Loudness is the median over 100 ms blocks, so a click or a cough does not count.
- If the 90th and 10th percentiles of the blocks differ by more than 5 dB, the recording is marked **unsteady**; the
  sweep will retake it. The exception is a spread explained by two fans pulsing against each other (8.3). On the owner's six baselines this flags exactly the two spoiled ones (19 dB against 2).
- The reference is subtracted as power. When a fan is less than 3 dB above it, the result is "at or below the
  background" with an upper bound, never a made-up low number.
- An unsteady room or reference recording is retaken, never used. For older recordings with several baselines, use the
  quietest steady one for both, and warn that a fan running during it hides part of its own sound.

### 8.3 Tones

A tone is a narrow peak at least 8 dB above the local noise floor (a running median across frequency) that is not in
the room or reference recording at the same frequency. There are two kinds:

- **Speed-following.** The frequency moves in proportion to fan speed (3 % tolerance) over at least three neighbouring
  steps. This establishes the fan's series; its multiples are then measured at **every** step, including where they are
  under 8 dB, so a harmonic that is loud at a single speed is not lost. Several fans on one header give several series.
  For a fan with no speed signal, the frequency must rise steadily with the commanded percentage instead, over at least
  five neighbouring steps. Constant tones and other series are masked while a harmonic is measured.
  A multiple can be louder than the tone itself and be followed first. The series is then moved down to a half or a third
  of it if a tone is found there at most of its steps, or at three different speeds. On a real fan (29 December) three
  times the blade tone was heard at six steps and the blade tone at four, of which too few were the same. The blade tone
  then counted as a rattle at four speeds.
- **Fixed.** The frequency stays put but the tone appears only at some speeds: a rattle, a panel or a motor whine. It
  could also be something else in the room, so it counts only if a second recording of the same step shows it again.
  Without a second recording it is listed as **unconfirmed** and never makes a speed bad.

**Pulsing.** Two fans within about 3 % of each other sound like one tone that swells and fades. It is measured from the
audio itself, around each tone, because the averaged spectrum cannot show it and the audio is not kept. At least four
regular swells in a recording count, up to 10 a second. The result keeps their rate and depth.

### 8.4 Bad speeds

- Every fan has some blade tone that grows with speed, so a tone alone is not bad. For each series, fit a robust trend
  (repeated medians) of tone level against the logarithm of fan speed, or of percent without a speed signal, then refit it
  without the steps that stand out. A step is **bad** when a tone is at least 6 dB above that trend and at least 8 dB
  above the noise floor. At least one of the two speeds beside it must have been measurable for that tone: where the
  background hides both, nobody can tell a hum from a tone that is just as loud at the next speeds. On a real fan (30
  December) this made 100 % a hum, although the tone was as clear at 85 to 95 %, hidden by background tones.
- A confirmed fixed tone makes its steps bad when it appears in fewer than half of them. If it is there at most speeds,
  avoiding it is impossible, so it is reported instead.
- Neighbouring bad steps merge into one range, stored in percent (what FanControl uses) and in rpm when known.
- On simulated sweeps (steps of 5 %) this finds 10 and 15 dB hums one to eight steps wide, up to 40 % of the range, with
  no false alarms. The first choice, Theil-Sen, began to miss hums from four or five steps.
- The thresholds are named settings in one place. They are starting values: the recordings have only five speeds a fan,
  too few to test this rule on real data, so piece 2's first real sweep must check them.
- **Open:** hums found by the trend are not recorded again, only fixed tones are, and the spectra of the second recordings
  are not saved. On two nights with the same PC, four fans differed at 15 speeds before the two rules of 30 December (the
  lower series in 8.3 and the measurable neighbour above) and at 12 with them. Some of what is left lies within 2 dB of
  the 6 dB limit. Another limit does not help: with 4, 5, 7 or 8 dB, 13 to 16 speeds differed instead of 15. The next step
  is to record these speeds again too, and to save the second spectra so that the rule can be checked. It makes the test
  longer.

### 8.5 Saved profile

One JSON file with a format version: microphone and mode, calibration used, per fan its FanControl identifier, name and
steps (percent, rpm or none, loudness, steadiness, tones, pulsing), the series followed, fixed tones, and the bad
ranges. It also keeps what kind of microphone the user said it was. Averaged spectra are kept alongside so
thresholds can be changed without measuring again. Raw audio is **not** saved by default, since it may contain speech.

### 8.6 Window

Microphone picker and Refresh, live level, live spectrum with a peak-hold line, and markers on narrow peaks labelled
"tone", not "fan tone", because one moment cannot tell them apart. An "Analyse recordings" command-line entry reads a
folder of WAV files plus a CSV of speeds and writes a profile.

### 8.7 Done when

- On the owner's recordings, with the reference chosen as in 8.2: the 243 and 306 Hz floor-intake tones and the 221 and
  231 Hz CPU-cooler tones are found, each within 3 Hz, and no 1 kHz-multiple tone is attributed to a fan. With five
  coarse steps this tests single-recording tone finding and background removal, not the three-step or trend rules.
- The six baselines, analysed as if they were a sweep with made-up rising speeds, give no speed-following series and no
  bad speeds. Leftover tones may appear only as unconfirmed.
- On synthetic sweeps in 5 % steps:
  - a planted 15 dB resonance one to eight steps wide is found to within one step at each end;
  - a harmonic over 8 dB at only one speed is found;
  - a fixed tone at a few speeds is bad when repeated and unconfirmed when not;
  - a constant tone, a steadily growing blade tone and random clicks give no bad speeds;
  - two fans at slightly different speeds are both followed.
- A-weighting matches the IEC 61672 table within 0.1 dB at the **exact** base-10 band frequencies (158.49 Hz for
  "160"). At the rounded nominal ones a correct formula is up to 0.16 dB out.
- The window shows the owner's microphone live on Windows, and Refresh finds a microphone plugged in afterwards.
- One script builds the zip. Unzipped into a new folder and started without Python on the PATH, it does the same.

The recordings and the UMIK-1's calibration file stay out of this repository: the recordings were made in the owner's
room, and the file carries the microphone's serial number. The recordings come with their speeds in a CSV file (none for
the front intake). Tests use averaged spectra derived from the recordings, which contain no intelligible sound.

### 8.8 Development setup

The repository is in WSL, where Windows microphones are not visible. Tests for `dsp` and `profile` run on Linux.
The window and recording run on Windows with its own virtual environment, separate from the Linux `.venv`.
The Windows checkout and builds go in a folder of their own on a Windows drive.

Lint and type checks are as strict as the owner's LedFx repositories: ruff with their rule set, pyrefly's strict preset.

## 9. Additions of 2026-12-28

### 9.1 First usable version

The owner asked for a minimum version soon. It is piece 1 plus the fan control and sound test of piece 2, in one window:
set up, live view, sound test, results. The cooling test and the curve export follow. Until then the app reports the
humming speeds and the user sets the curves by hand.

### 9.2 Ordinary microphones

Most people will use a webcam or a headset. Setup asks which (webcam, headset, Bluetooth headset, built in, on the desk,
measurement, not sure) and gives placement advice to match. Such microphones may level the volume or remove steady noise
in their own electronics, which Windows cannot switch off. So the sound test first compares the fans at the holding speed
with the fans at full speed. It stops if it hears nothing or no difference, and otherwise notes fading noise, a narrow
frequency range and clipping.

### 9.3 Temperature unit

A setting: same as FanControl (the default, since its config says which unit the user chose), Celsius or Fahrenheit.
Everything inside is Celsius.

### 9.4 Questions that lead to hardware advice (proposed, not yet approved)

From [the research](../research/fan-questions-2026-12-28.md). Asked at the start:

1. What does this header run? Case fans, CPU cooler, radiator, pump, hub, nothing, don't know. "Don't know" means the
   app never stops it and never advises moving it.
2. What are you willing to change? Settings only, move plugs, buy small parts, replace fans.

Asked only when a measurement makes it matter:

| Question | When | Advice it allows |
| --- | --- | --- |
| We hear two fans on this header. Is that right? | Two series, or pulsing | Give one its own header and run them 50-100 rpm apart |
| Are they the same model? | More than one confirmed | Same: set them apart. Different: separate headers |
| Is an unused header free? | Before "move a fan" | Move the plug, or use an in-line slow-down adaptor |
| What is right in front of the air-inlet side? | Strong multiples of the blade tone | A spacer, or a more open grille |
| How many holes has the plug, 3 or 4? | Speed hardly follows percent | Change the header's DC or PWM setting |
| Amps on the fan labels, and the header's limit? | Before adding a fan to a header | Whether it is safe; unknown means 1 A |

**Fan size is left out:** it changes no measurement, limit or advice, except when buying a replacement.
The first version asks none of these questions. It does one part, at the owner's request: it lists headers that look
unused, and when fans on one header pulse against each other it suggests moving one there.

**Unused headers.** Checked on FanControl 289: its connection lists every header it knows, including those hidden in its
window, and the config says which are hidden and which have a curve. On the owner's PC that gives System Fan #2 and #3.
A header counts as unused when it reads 0 rpm and has no active curve. 0 rpm alone is not enough: the owner's front
intakes read 0 rpm while running, because they send no speed signal. Headers FanControl does not know stay invisible,
and a fan may be plugged in but stopped, so the user is asked to check.

### 9.5 Lessons from the owner's profiling (approved 2026-12-28, for pieces 3 and 4)

From [the lessons](../research/fan-profiling-lessons-2026-12-28.md):

- **Cooling test:** measure every fan against every temperature, with separate CPU, graphics and RAM loads. Rank changes
  by decibels saved per degree.
- **Curve builder:** one helper curve per fan and per temperature that the fan affects, joined by a Max curve; averaged
  sensors where measurement calls for them (below); a hottest-of sensor for like parts; quick up and slow down; a flat quiet speed for a fan that
  affects nothing. Max only: if every helper skips a humming range, their Max does too, but an average may not.
- **Already in the first version:** the test stops when FanControl's readings freeze, since its guard is then frozen too.

**Averaging is measured, not assumed.** An averaged sensor stops fans from following every spike, but it lags. For the CPU
and the GPU, the app looks at the rise when a load starts. RAM and drives are never averaged.

- The CPU and the GPU are averaged over the longest window that is safe, up to 60 s, and not at all if even
  2 s is not. That they jump with their load shows in the recording of a starting load, so nobody has to record everyday
  use (since 2026-12-31; before, there was no average at all without that recording, which is optional and off by
  default).
- No average for a part whose own load the test had to lower or leave out: under a full one it has less room than the
  test shows.
- No average for a CPU whose temperature falls by 2 °C or more soon after the load started. It draws more power for a
  while then, as many do, and warms its cooler faster than what comes after shows. A sensor whose readings scatter with
  a standard deviation of about 1.25 °C or more, or a pause in the load of a few seconds, can look the same. That part
  then goes without an average too, which is the safe side.
- Lag: a sudden load first heats the chip at once, which no fan can prevent, then the cooler slowly, which fans can. A
  window is safe if its delay times that slow rate stays under 2 °C. A longer one is safe too if the part stays 5 °C
  under its limit until the average has caught up, for a load that starts 10 °C warmer than in the test. A small
  cooler is nearly warm by the time that the chip has settled, so its rate is worked out from what is left.
- Room left: what the lag costs must also fit below the limit under full load with every fan at full speed, in a room
  that is 5 °C warmer than in the test. A part with less room than that gets no average. The more the fans help, the
  faster it is taken to warm while they are still quiet.
- An averaged sensor that is already in the user's config and fits is used as it is.
- FanControl averages the last readings, about one a second, and starts again with the current one after loading a config
  or waking up. Without readings it keeps the old average until as many are missing as it covers, and then gives the fan
  back to the board. So a lost sensor is noticed as late as the average is long. (Measured on FanControl 291.)

On the owner's logs (8 and 11 hours) the turns per hour fell from 138 and 268 without averaging to 61 and 110 at 10 s, 37
and 66 at 20 s, 28 and 48 at 30 s and 19 and 32 at 60 s. After a sudden load a 20 s average ran up to 28 °C behind. So 20 s
was a fair choice there, and says nothing about another PC.

**What the longer average costs (calculated on 2026-12-31).** On the CPU power that the owner's PC logged in November,
with its fans of today, a limit of 85 °C and no recording of everyday use, the fans were 0.3 dBA quieter and turned 15
instead of 26 times per hour. The CPU was over its limit for longer, though: 143 instead of 122 seconds per hour, and its
highest temperature in each half hour was 0.4 °C higher on average. Before the rule about the room left, it was 11 turns
and 171 seconds. With an average of 60 s, a second curve on the plain temperature near the limit prevented most of the
extra time, but made the fans nearly as restless as before. Slower response times, more hysteresis and smaller steps in
FanControl gained nothing on top of the average.

Simulated PCs that the rules were not made with, 1000 in each row. The numbers are the PCs in which a part passed a limit
that full speed keeps, without and with the average. Sudden loads ran in a room 5 °C warmer than in the test; repeated
ones were 40 s of full load and 20 s of rest, in the same room and in the warmer one:

| PCs | Sudden | Repeated | Repeated, warmer room | Turns per hour in everyday use |
| --- | --- | --- | --- | --- |
| Normal cooler, full load in the test | 89, 89 | 0, 0 | 0, 0 | 9.2, 7.4 |
| Normal cooler, load lowered in the test | 996, 996 | 61, 61 | 481, 482 | 15.5, 14.3 |
| Small cooler, full load in the test | 111, 110 | 9, 9 | 74, 73 | 17.0, 16.3 |
| Small cooler, load lowered in the test | 998, 998 | 758, 758 | 997, 997 | 33.6, 33.0 |
| CPU with 1.15 to 2 times the power at first | 253, 250 | 204, 202 | 359, 358 | 7.7, 7.6 |

With 1000 PCs, no difference can still mean up to 0.4% of them, and one PC up to 0.6%. Turns were counted on about 250
PCs of each row.

**Sensors can be renumbered.** Going from FanControl 289 to 291 on the owner's PC, `/amdcpu/0/temperature/15` changed from
"CCD1 (Tdie)" to "Core #5". Saved results keep each sensor's name, and nothing is exported for a sensor whose name no
longer matches. FanControl also lists fixed values as temperatures ("CPU Temperature Limit" 95, "Warning Temperature" 82):
they are never treated as readings, but they are good default limits.

FanControl 291 is the version to test on: it is what users are offered, and it fixes a memory-sensor fault that could
crash Windows.

### 9.6 How long the tests take, and stopping and resuming **[owner, 2026-12-28]**

| Test | Time | Why |
| --- | --- | --- |
| Sound | about 8 to 15 minutes for one fan, 25 to 55 for four, 40 to 85 for six | sound changes as soon as the fan does: a few seconds to settle, 8 to record. The cooling breaks make the difference |
| Cooling | 5 to 7 hours for four to six fans | heat is slow: the owner's 16 full-load steps took 2.5 hours, 9 minutes each |

**The sound test's range (30 December).** The first estimate, 40 minutes for six fans, counted one cooling break and
three speeds recorded again for each fan. Two tests of one real PC:

| | Four fans, 29 December | Six fans, 30 December |
| --- | --- | --- |
| Planned at first | 26.9 minutes | 39.6 minutes |
| Took | 31.4 minutes | 77.3 minutes |
| Cooling breaks after the first | 6 | 19 |
| Length of a break | 39 s on average | 79 s on average |

Each break also costs a new background recording (28 s) and about 10 s more for the fan to start from standstill. On 30
December the RAM came within 5 °C of its overheat protection after a few speeds each time. How many breaks a PC needs
shows only during the test, so the pages before it give a range. Its lower end is the first estimate. Its upper end has
three breaks of 90 s for each fan, each with those extra costs, and six speeds recorded again. It rests on one PC so far.
Fans without an RPM reading take 31 s instead of 15 s at the slow speeds. That is not in the estimate, as it has not been
measured on another PC. The warning for a slow test and its end stay at two and three times the lower end.

The first design said 2 to 3 hours for cooling. That was for one load; there are three, with (2 x fans + 2) steps each.
A fan whose slowest speed changes no temperature by 1 degree needs no middle speed, which saves a step.

One go is slightly better, because the room and the microphone stay the same. It is not required:

- **Everything finished is saved at once**: each fan of the sound test, each step of the cooling test. A crash, a restart
  or Stop loses only the fan or step that was running.
- **Sound test, resumed:** the microphone check and the room are recorded again (about 2 minutes), then the remaining
  fans. If the check sounds different from before, the microphone or the room has changed: say so, since loudness then
  does not compare between the fans of the two parts. Humming speeds still hold.
- **Cooling test, resumed:** warm up under the same load, measure all fans at 100 % again, then go on with the steps that
  are missing. Each part's steps are compared with their own 100 % step, so a warmer room does not count as a warmer fan.
- Everyday use is not recorded again.

### 9.7 Noticing when something else disturbs a test **[owner, 2026-12-28]**

FanControl's list has the processor's total usage and power, and every fan's rpm. The graphics card's power comes from
FanControl or, if its sources are off, from nvidia-smi.

**Sound test.** Another program matters when it changes the sound: fans the test does not control (graphics card, power
supply, pump) speed up, or the graphics card starts to whine. So each recording also keeps processor usage and power,
graphics power, and the rpm of every fan that is not being swept.

- A recording is spoiled if one of those fans moved by over 5 % (and over 30 rpm) during it or since the fan's own
  background recording, or if usage or power rose clearly above the level at that background. It is made again, like after
  a noise, and after three tries it is kept with a note that says what moved. If the new level stays, the background is
  recorded again instead.
- Before the start: "The PC is busy: CPU at 98 %. Close heavy programs for a better result." It informs and does not block;
  only warmth blocks.

**Cooling test.** Heat that changes within a step is noticed already (power moves by over 25 %). A step whose heat is
steady but different from its 100 % step was not. A step whose power differs by over 10 % is repeated once. If it differs
again in the same way, that is the fan's own effect (a warm processor lowers its power): it is kept, and the result says
so, since temperatures at different power do not compare directly. Otherwise it counts as disturbed. While waiting for the
PC to cool down, a processor or card that is already busy is named before hours are spent.

Both results keep these readings, so that a strange figure can be explained later.

### 9.8 What FanControl's own settings mean for the tests **[owner, 2026-12-28]**

The config that is loaded (`Sensors`, `Controls`) says what FanControl reads and how it treats each fan. AcoustiCurve
reads it, **never changes it**, and speaks up only where a setting changes what a test can find.

| Setting | What it does | What it means here |
| --- | --- | --- |
| Sources: CPU, Motherboard, Controller, Embedded EC | processor temperature and power; the mainboard's fans | needed; without them no test |
| Sources: GPU (LibreHardwareMonitor), NvAPI, ADLX | the graphics card's temperature, load and fans; NvAPI and ADLX also control its fans | off: its fans cannot be tested or get a curve. On: on some PCs a busy card's driver stalls and FanControl stands still with it |
| Memory, Storage | temperatures of RAM and drives | off: they cannot be protected or measured |
| Storage update interval (1 minute) | how often drives are read | a drive's temperature is not "settled" just because it has not been read again |
| 0 % hardware curve override (`ZeroRPMOverride`) | at 0 %, FanControl hands an NVIDIA card's fans back to the card, which can then stop them when it is cool. By hand they cannot go below 30 % | off: no curve for such a fan may contain 0 %. On or off: never 1 to 29 % |
| Paired speed sensor | which rpm belongs to which fan. Since version 289 with a mode: 0 FanControl's own default, 1 paired by people, 2 removed by people | none: the app cannot see the fan settle or stop. Suggest pairing it if a sensor is free. Mode 0 without a sensor: a graphics card's fan has the sensor with its number, unless that shows 0 while the fan gets some speed. Mainboard fans have no default, says FanControl's author (issue 4310), and of other devices nobody knows: no rpm |
| Calibration, start and stop % | the speeds at which the fan starts and stops, measured by FanControl | speeds below the stop value are silent: no need to record them |
| Offset, minimum, maximum, step up and down | change what a curve asks for | set to neutral in the tests and in exported curves (done) |

**Built for ordinary PCs.** **[owner, 2026-12-28]** The usual case is FanControl as it installs itself: its own sensor sources,
a few mainboard fans, one graphics card or none. That case has to work without a setting, and
with one question only: whether the PC has water cooling. The app has no code
for a particular plugin, tool or mainboard. The PC it is developed on is unusual (plugins, own scripts, sources turned off) and is
an example of what must not break the app, not of what to build for.

- What FanControl does not show is left out, and said in one line if it changes a result. A missing value never stops the
  sound test.
- If the graphics sources are off, the line is: "Your graphics card's fans are not shown, because FanControl does not read the
  card." **What this means** opens a page of the documentation, which also says why some people turn them off.
- nvidia-smi is only a fallback for a value FanControl does not give, never required, and never waited for.
- **A load has to warm what it loads.** When the processor's or graphics card's load starts, that part's temperature must
  rise within a minute or two. If it does not, the reading cannot be trusted, wherever it comes from, and the cooling test
  stops. This one rule covers dead sensors, wrong sensors and values that stand still.

**Typical PCs in the tests.** Each part of the app that reads FanControl is tested with the same set of simulated PCs: AMD and
Intel processors; NVIDIA, AMD and Intel graphics, and none; mainboards whose fans report rpm, and ones that do not; one fan;
eight fans; a water cooler's pump; a laptop with no controllable fan; FanControl fresh from the installer, with no curves
and default names; °F.

### 9.9 Flush the heat, stop the others, sweep one fan **[owner, 2026-12-28]**

The first real test showed two faults of holding the other ticked fans at 25 %: they mask quiet fans, and unticked fans
that follow the temperature change speed and spoil recordings. So the sound test works like this:

1. **Flush.** The ticked fans run at 100 % until no watched temperature falls by more than 0.5 °C in 15 s; at least 20 s,
   at most 2 minutes. The recording at full speed for the microphone check is made here.
2. **Stop.** All ticked fans go to 0 %. The room is recorded; it is the background, and the other half of the microphone
   check.
3. **Sweep.** One fan runs through its speeds while the other ticked fans stand still.
4. **Flush again** whenever a watched temperature comes within 5 °C of where its guard starts to act, or after 5 minutes
   without a flush. The sweep then goes on at the speed it had reached, with a new background. Before the next fan there
   is one only if a temperature is within 10 °C of that point, or if the 5 minutes would be up after a few speeds: on a
   real idle PC, flushes between the fans cooled nothing (2026-12-29).
5. **Too warm for this.** If a flush twice buys fewer than 3 speeds, the rest of the test holds the other ticked fans at
   25 % as before, and a note says so. No question, no setting.

**Unticked fans** never run slower than their own curves make them. During a test each also gets a floor: the speed it had
at the start, raised to the highest one seen when it moved. So it stays steady when the PC cools down. A fan that could be a
pump, has no curve, or is set by hand is not touched at all, with one exception (safety review, 2026-12-28): **one that
follows a ticked fan**, by a sync, a mix or a sensor made from it, would stop with it. It gets a fixed floor at the speed it
had at the start, a possible pump too. If that speed is unknown, or the app cannot tell what the fan follows, the test does
not start.

A pump can hang on a header with any name. The Fans page asks if the PC has water cooling, and no header is ticked before
the answer. "No" ticks all but a graphics card's fans, "yes" ticks none. The answer counts for the
fans that were there when it was given; another one asks again. Until 0.1.2 the question was only about the CPU, and headers
with "pump" in their name stayed possible pumps after a "no". Many boards have such headers, with normal fans on them, so
since 0.1.3 **[owner, 2027-01-02]** it is about the whole PC, and after a "no" no name speaks of a pump, in the window and in
the link (`without_water`). The settings keep which possible pumps a "no" was about (`not_pumps`). Any other asks again, also
one whose speed FanControl only shows. So an old "no" is asked about once more where there is such a name.

With each of them, `not_pumps` keeps the name and whether it had shown an RPM, by the paired sensor or the one with its number.
Another name asks again, and so does the first RPM of one that had shown none. That it turned is never taken back, so a fan
that rests now and then is asked about once. Nothing of this is looked at during a test. After a "yes", `not_pumps` keeps what
people have selected themselves since. Curves follow the same rule (`Fans.possible_pumps`): none is made, saved or used for
a fan that could be a pump by name, or by the name of a CPU cooler, unless a "no" or such a selection counts for it.

Two connectors can also run alike without FanControl knowing. So every speed that FanControl shows is watched, by its number
where nobody paired it, rather too many than too few. If one that turned stands still for 10 s, the test ends if it could be
a pump by name, or has the name of a CPU cooler, unless people have said that there is no water cooling. For any other, the ticked
fans run at full speed: if it turns again with them, the test ends; if not, it stopped by itself, the test goes on without
watching it, and a note says so. Two cases cannot be told from a second fan on the same connector, and get a note: a sensor
that shows the same rpm as a ticked fan before the test and at full speed, as boards show one fan through two chips; and,
for a ticked fan that nobody paired, a sensor that rose with it at the start while the one with its number did not.

**Giving back** (second safety review, 2026-12-28). A fan turns at speeds at which it does not start, so the user's config
can leave a fan still that stood still in the test. On every path, the files that set the tested fans' speeds say 100 %
first, which needs no connection: a FanControl that is started again begins at full speed. After up to 3 s the user's
config is loaded, and the rpm is compared with that before the test for 10 s. A fan that should turn and does not gets one
more try, then the app names it. Without a curve, or without a calibration and below 60 %, nobody can tell if it should:
then the app only says that it may be resting. The app, the helper, the restore at sign-in and the next start take turns, by a lock that
the system frees when a process ends; one that shows no life for a minute is not waited for. The test's files go only after
FanControl has been seen off the test's config, the config first, so that nothing can load it again. When the user chose another config meanwhile, nothing is loaded, but the rpm is looked at.
For the same reason, a fan that stands still gets 3 s at full speed before a speed below 60 % is measured.

**Sleep.** Windows is told not to sleep during a test. If more than 30 s are missing between two looks, the PC slept or
stood still: the test ends and gives that as its reason, not one of the limits that are over by then as well.

The heat limits and guards are never relaxed, and there is no expert switch that does so. Before the test the page says
that the ticked fans stand still for minutes at a time, and that a water cooler's pump must not be among them.

The rate at which a PC warms up without its fans is not known yet: an estimate is 3 to 4 °C a minute at 55 W with 1 kg of
cooler. The log therefore gets every watched temperature at each flush and at each speed.

### 9.10 Getting the sound right **[owner, 2026-12-28]**

In the first real test an air conditioner ran and the microphone pointed at the owner's mouth. The microphone check could
only say that it heard almost no difference. So the start of the sound test now judges the place and guides people:

- **The fans standing out from the room count, not loudness.** The ticked fans are recorded at full speed (the flush) and
  stopped (the room). What counts is the difference between the two in the pitches where fans sound, about 100 Hz to 5 kHz,
  A-weighted, together with how many of the fans' tones can be followed.
- **Air on the microphone counts against a place**, however loud it is. Moving air makes a strong, irregular rumble at the
  lowest pitches, which comes and goes within fractions of a second; a fan's sound is steady and has tones. A place with
  such a rumble at full speed, and without it when the fans stand still, is in the airflow: "Air is blowing on the
  microphone. Move it to the side, out of the airflow." It can never be called good.
- **A noisy room is told from a poor place.** When the room alone is steady and close to the fans, the page says that
  something in the room is making a steady noise and gives examples to switch off. It does not claim to know what it is.
- **Verdicts:** good (the test goes on by itself), usable (it goes on, and says which kind of fan may come out as "Not
  clear"), not usable (the guide opens). Nobody with a good place sees an extra step.
- **The guide:** the fans run at full speed while people move the microphone. A live bar shows how far the fans stand out
  from the room just recorded, and a sentence says what to do next: closer, to the side, point it at the PC, out of the
  air. Then **Check this place** stops the fans for 10 seconds and measures again, since the room sounds different in
  another place. **Go on anyway** is offered when the fans are heard at least a little. The guide ends by itself after 10
  minutes and gives the fans back.
- **Where to begin:** about 30 cm from the case, beside it, not behind the exhaust and not in front of an intake, pointed at
  the case. A webcam that cannot be moved is judged as it is.

Thresholds come from November's recordings and simulated airflow first, and from real recordings beside and inside the
airflow before they are trusted. Until then air is only a hint, "It may be air on the microphone": it neither opens the guide
nor ends a test. The guide opens when the fans stand out by less than 6 dB, and **Go on anyway** needs 3 dB.

### 9.11 Sharing results **[owner, 2026-12-28]**

For 0.0.1 (moved up by the owner): Results offers **Copy picture**, **Save picture** and **Copy as text**, after a preview, for a finished or an
unfinished test. The picture is the square card in
[the research on sharing](../research/sharing-results-2026-12-28.md), with github.com/acousticurve as its address. It never
has a single loudness in dB, a score, the microphone's name or a date; fans can be shown as "Fan 1, Fan 2". Nothing is
uploaded or hosted by the project.

After that: before and after, from two speeds of one fan within one test, once repeated tests of the same PC have shown how
much results differ by themselves. Not planned: uploads, accounts, rankings, comparisons between PCs.

### 9.12 Quick test and check run **[owner, 2026-12-29]**

What this section says about room below a limit is history: since 9.18, parts may get as warm as their limits.

**Quick test, the default.** One load (CPU, GPU and RAM together) and one slower speed per fan, 40%. With the two steps at
full speed that is fans + 2 steps of about 9 minutes, or about 80 minutes for four fans with the check run. The full test
keeps its three loads and two slower speeds: about 6 hours with the check run. Recording everyday use is optional; without
it, only the CPU and GPU are averaged, see 9.5. Since 2026-12-30 all fans are slowed together before each is slowed
further, see 9.15.

**Check run, after either test.** Both tests slow one fan at a time, but the new curves slow several at once, and fans
that share an airflow do more together than the sum says. So the calculated speeds are tried together under load before
anything is saved:

1. Set all fans to the calculated speeds, under the same loads, until temperatures settle.
2. No part more than 0.5 °C above its limit: the speeds are confirmed. Up to the limit, the new curves stay at these
   speeds; half a degree is allowed for the measurement (9.18).
3. Otherwise subtract the error (measured minus calculated) from that part's target and search again, **with every fan
   at its current speed or faster**. A round that was ended because a part got too hot counts as 5 °C over the limit, but
   only for the next search. If nothing is found: once, speeds at which the test itself kept every part cool enough, then
   half the way to full speed. The fourth and last round is at full speed.
4. A part 1.5 °C above its limit ends the round, as in the test. All fans go to full speed for a minute first.

**Fans only ever get faster from round to round.** Feeding the check into the model as another measurement and searching
again does not work: it makes ever slower speeds look good, and went up to 52 °C over the limit in simulation.

Simulated on 400 PCs with four fans whose effects multiply, 0.25 °C of noise, and one humming range per fan:

| Test | Over a limit if only calculated | Over a limit after the check | Quieter than full speed |
| --- | --- | --- | --- |
| Full, 25 and 50% | 10%, by up to 4.8 °C | none | 24.2 dB |
| Quick at 25% | 5%, by up to 4.8 °C | none | 21.1 dB |
| Quick at 30% | 9%, by up to 3.6 °C | none | 22.8 dB |
| Quick at 40% | 19%, by up to 12.1 °C | none | 24.1 dB |
| Quick at 50% | 20%, by up to 11.0 °C | none | 24.2 dB |

The check took two rounds at most. 25% makes the curves louder, because the straight line down to it overestimates the
heat at medium speeds. 40% is as quiet as the full test. These are made-up PCs; real ones come next.

**What follows a round that was too warm (2026-12-31).** Before, full speed was next as soon as the search found nothing. A
real PC ended there, although all fans at 80%, 4.6 dB quieter, had kept its RAM at 59 and 60 °C with a limit of 65 °C.
Whole tests on made-up PCs, each with both rules:

| PCs | All fans end at 100%, before | After | Quieter than full speed, before | After | Check, before | After |
| --- | --- | --- | --- | --- | --- | --- |
| 389 | 5.9% | 1.8% | 15.6 dB | 15.7 dB | 20 min | 21 min |
| 386 with hot cores | 6.0% | 1.0% | 15.1 dB | 15.3 dB | 21 min | 21 min |
| 321 in a room that gets 3 °C warmer | 17.4% | 8.1% | 15.0 dB | 15.4 dB | 27 min | 30 min |

With the confirmed speeds, no part settled over its limit. In the warming room, 2 of the 321 PCs that were confirmed before
no longer are: they are less than 3 °C below a limit even at full speed, and the longer check gave the room more time.

**Where the steep part of a curve begins (2026-12-29; since 9.18 it begins at the limit and ends 3 °C above it).** A
curve goes from the needed speed to 100% in the last degrees below the limit. That was a straight line over 3 °C, and
fans hunted there at a constant load: a slow fan that speeds up cools the part by more than it had warmed up, so the
fan slows down again, every few minutes. Three things stop it: the steep part begins 5 °C below the limit, it rises
slowly at first and then ever faster (a fan cools about as 1/speed), and a fan slows down only after 7 °C less instead
of 3.

Simulated on 400 PCs with three fans whose effects multiply, half of them with humming ranges, after a quick test and its
check, for 90 minutes at the load of the test. A PC hunts if a fan turns around 4 times or more by at least 5% in the last
30 minutes. The overheat protection of the test was not simulated. "Louder" is the calculated level under load compared
with the first row. These PCs were not used to choose the shape or the 7 °C.

| Curve | Begins below the limit | Hunts in the test's room | 5 °C warmer | 10 °C warmer | Louder |
| --- | --- | --- | --- | --- | --- |
| Straight, 3 °C hysteresis (before) | 3 °C | 0% | 41.0% | 24.2% | 0 dB |
| | 4 °C | 0% | 33.0% | 17.0% | 0.6 dB |
| | 5 °C | 0.2% | 25.2% | 11.5% | 1.3 dB |
| | 6 °C | 0% | 20.8% | 6.0% | 2.2 dB |
| | 8 °C | 0% | 9.8% | 3.5% | 3.9 dB |
| Slow at first, 7 °C hysteresis | 3 °C | 0% | 1.8% | 1.5% | 0 dB |
| | 4 °C | 0% | 1.0% | 0.5% | 0.6 dB |
| | **5 °C (chosen)** | **0%** | **1.2%** | **0%** | **1.3 dB** |
| | 6 °C | 0% | 1.0% | 0% | 2.2 dB |
| | 8 °C | 0% | 0.2% | 0% | 3.9 dB |

3 °C would be enough against hunting. 5 °C is chosen because the check has to stay where the curves are still at the
needed speed, and that has to be below the point where the overheat protection of the test starts, 4 °C below the limit.
A hysteresis of 6 °C is too little (6.2% in a room 5 °C warmer); 8 °C is as good as 7.

**A part that no load of the test heated** (a skipped GPU load, or a drive) has other curves, as nothing is known about the
speed that it needs. A jump over humming speeds could cool it by more than 7 °C, and the fans hunted. Fans now begin to
speed up for it 15 °C below its limit instead of 10, reach two thirds of all their cooling 5 °C below it, and slow down
only after 10 °C less (since 9.23 only for a chip). They never begin at a temperature that the part had in the test or in
everyday use (up to 10 and 5 °C below the limit), so neither gets louder. Simulated on 400 other PCs whose test had no GPU load; in brackets, only
those with humming ranges:

| Load | Hunts before | Hunts now | Louder |
| --- | --- | --- | --- |
| Full load with the GPU, the test's room | 6.5% (13.0%) | 0.5% (1.0%) | 0.4 dB |
| The same, 5 °C warmer | 3.2% (6.5%) | 0.5% (1.0%) | -0.2 dB |
| The same, 10 °C warmer | 0.8% (1.5%) | 0.5% (1.0%) | -0.4 dB |
| GPU at full load, CPU at 30% | 10.2% (19.0%) | 0.2% (0.5%) | 1.1 dB |
| GPU at 50%, CPU at 30% | 0.5% (1.0%) | 0% | 0.1 dB |
| Normal use | 0% | 0% | 0 dB |

Starting at 15 °C with a hysteresis of 7 °C still left 9.5% of the PCs with humming ranges hunting while only the GPU was
busy, and 9 °C left 5.0% (400 PCs of another set).

In these simulations a part was over its limit by at most 0.01 °C, for at most 9 seconds, before all fans were at 100%.
That is the time FanControl takes to react.

**The check follows the test by itself**, so that one start is enough. `CoolingTest.run` gets a function that makes the
`SpeedCheck` from the result; an earlier, complete result without a confirmed check goes straight to it.

**Rulings after the audit of 2026-12-29 (changed in 9.18 and 9.19):** every curve reaches 100% at
the limit of every limited part, also for a fan that cooled nothing in the test, because a load that the test does not
have can still heat a part. If a part comes within 8 °C of its limit with all fans at 100%, the test lowers the load
(to 70, 50, then 35%) and starts that load again: many CPUs are made to run at 95 °C under full load, and there would
be nothing to measure. The result says how much load it was.

**After the first run on a real PC (2026-12-30, Ryzen 9 9900X, RTX 3080 Ti, six fans):** it ended without a result.

- *The GPU load did nothing beside the others*: 41 W instead of 340 W. It had the same low priority as 30 threads of the CPU
  and RAM loads on 24 logical processors, so its measured times were those of the queue, and its pieces of work never grew.
  At normal priority it reached 340 W within two seconds. It now has that; it hardly uses the CPU itself.
- *All loads were lowered together, with a cooldown before each try.* The GPU was within 8 °C of its limit at 100, 70 and
  50%, which took 31 minutes. At 35% of everything the RAM was, at 57 °C, while the CPU had 14 °C to spare. Now only the load
  that heats the hot part is lowered. RAM can go without a load of its own if there are others. The tries follow each other
  without a cooldown, and the step then begins from cold, as its rise shows how fast each part warms. A part gets time to
  cool down under each lower load: a minute, or three readings of a drive. RAM without a load of its own counts as not heated,
  so its curves are the careful ones.

**After the second run (2026-12-30, the same PC):** stopped by its owner after five of the six fans, as the PC was needed.
The GPU load reached 340 W without help. It took 16 minutes until the load was found and the PC was cool again: 35% of
the GPU load and none of the RAM.

- *Why a part may not come closer than 8 °C to its limit at 100% fan speed.* The owner asked, as the limit then seems to be
  lower than what was set. In use a part may get as warm as its limit: the curves reach 100% there. The 8 °C are only for
  the load of the test. Simulated on 400 hot PCs with four fans and the quick test, compared with all fans at 100%:

  | Room at 100% fan speed | Quieter at 60% load | Quieter at full load | Over a limit |
  | --- | --- | --- | --- |
  | 2 °C | 8.9 dB | 2.4 dB | none |
  | 5 °C | 12.2 dB | 2.7 dB | none |
  | **8 °C (chosen)** | **15.8 dB** | **3.1 dB** | **none** |
  | 10 °C | 18.8 dB | 3.4 dB | none |

  With more load in the test, the speed that it finds is higher, and the curves use that speed in light use too. Load levels
  between 100, 70, 50 and 35% had the same effect (11.5 dB with 8 °C). 10 °C was not chosen: how often fans hunt was only
  simulated for the load that 8 °C allows.
- *A fan that got a part too warm at its slow speed* had to stay at 100%, as the quick test has no other speed. It now also
  runs halfway to 100%.
- *Every step took all of its 10 minutes*, because sensors that jump by a whole degree never look steady. Looser rules were
  tried on the recorded temperatures and on simulated slow coolers. Those that saved much time ended the first step up to
  1.7 °C too early, which counts as a difference for every fan, and a strict one saved 10 minutes in all. So nothing
  changed there. The page now shows a range, such as "about 1.5 to 2.5 hours", which covers the search for a load and a
  check that takes all of its time.
- *What a fan does is told only from the temperatures with a limit.* A voltage regulator in the CPU got 3 °C warmer without
  the RAM fan, and the page said that of the CPU, which had not changed.

A fan whose every slower speed got a part too hot gets a curve as well: quiet while the PC is cool, 100% under load. Its old
curve may be just as slow as what was too hot.

**After the first complete run (2026-12-30, the same PC):** every step and the check ran, but the check confirmed nothing.

- *The GPU load was lowered to 35% (108 W instead of 345 W) although the card was only at 72 °C.* Its own fans were at 47%
  and still got faster. The 8 °C of room do not apply to a separate GPU any more; it gets less load from 2 °C under its limit.
- *The limit of an NVIDIA card comes from its driver* (`nvidia-smi -q`, "GPU Max Operating Temp", or the current
  temperature plus T.Limit on newer cards). The protection is 5 °C under it and the highest limit of the test 10 °C, as it
  already was for a CPU that says its limit (both changed for the cooling test in 9.14). That gives 88 and 83 °C for an RTX 3080 Ti with 93 °C.
- *RAM got too hot in the first round of the check, and the second one ran every fan at 100%.* RAM without a load of its own
  is not in the model, so there was nothing to calculate with. Every fan now goes halfway to 100% in such a round.
- *The check then took the GPU for too hot at 58 °C.* At the low load the card stopped its own fans now and then, and got
  5 °C warmer within a minute. That was taken for a rise that goes on. A last third with more than 1.5 times the rise of the
  one before is now only expected to rise by as much again.

**After the run with these changes (2026-12-30):** the card kept its full load of 345 W and settled at 78 °C, but the test ended
without a result.

- *The CPU was 0.2 °C over the line of 8 °C, at 77.2 °C with a limit of 85 °C.* Less load did not cool it: at 70, 50 and 35%
  it stayed between 74 and 79 °C, and without the RAM load it got to 87 °C, as a processor with less to do runs at a higher
  clock. The simulation behind the 8 °C had assumed that heat follows the load. The room is 5 °C now, which was the next best
  there (12.2 instead of 15.8 dB quieter at 60% load).
- *RAM keeps 8 °C only while it has a load of its own.* Without one, its heat comes from the others, which are what a game
  does too. They get less load only from 2 °C under its limit.

**A lower CPU load, and a stricter check (2026-12-31, from recordings of the same PC).** This replaces the load levels of the
CPU and "nothing changed there" above.

- *The CPU load always uses all of its threads, and a lower one pauses.* On about half of the threads the CPU drew as much as
  on all (159 and 156 W) and got 82 instead of 71 °C. With all threads and pauses it was at 70.5 °C under a full load, 73.9 at
  70% and 67.8 at 50%, and at 35% it had peaks of 84.5 °C. So the test only tries half the load, and then none.
- *Which load heats another part is measured.* The RAM was at 57 °C with the CPU load and at 39 °C without it, while the GPU
  drew 270 W. When RAM or a drive is too hot, the other loads get lower one at a time, and one that made less than 3 °C of
  difference gets back what it had.
- *A saved step says that its load paused.* A test with half the load on half of the threads cannot be continued, as the same
  share means more heat there.
- *Steps still end when every temperature stands still.* Ending them earlier, from how slow each part is, looked like half the
  time in a simulation with little noise. With 1 °C of noise and a slow water loop it confirmed speeds up to 12 °C above a
  limit. With limits on the error that hold for every slowness the noise allows, it saved no time (80 simulated PCs, quick
  test: 92 minutes or more, as before), so it was dropped.
- *The check needs six steady minutes instead of two.* Noise can hide a slow rise for two minutes. In 1080 simulated quick
  tests with one part of 60 to 1500 s, noise up to 2 °C, 1 °C steps, or a reading once a minute, 7 confirmed results were
  above a limit instead of 48, all with 1500 s. The quick test took 95 instead of 92 minutes on 120 other PCs, and the full
  test 327 instead of 320 on 30.

**CPU power.** On the same PC FanControl listed no power sensor at all, so nothing showed whether another program changed the
CPU load. Windows has the RAPL registers as performance counters there (`\Energy Meter(*)\Power`, in milliwatts, one
instance per core and `..._PKG` for the whole processor). They need no administrator rights, and one query took about 1 ms.
`measure/processor_power.py` reads them once a second when FanControl has no value. Only the cooling test uses them, to
compare steps, never to protect anything.

**After the safety review of 2026-12-29 (9.18 has the temperatures that count now):**

- In the cooling test the overheat protection of the test config starts 4 °C below a limit, not 10 °C as in the sound test,
  and still reaches 100% at the limit. With 10 °C it sped the fans up in most steps under load. The test itself acts at 2 °C,
  and still starts only 10 °C below every limit.
- The check confirms the speeds that the fans really ran at, also when that protection raised them by only a few percent.
- A step of the check lasts up to 30 minutes, as a big water loop takes that long to get warm. If a part still gets warmer
  then, an estimate of its final temperature counts, and a note says so.
- One reading alone never counts as too warm, and a number that no part can have counts as missing.
- A CPU under load can hold itself at one temperature near its limit. Within 15 °C of its usual limit, and only in the cooling
  test, a stuck reading therefore counts only once the CPU usage has risen too.

**A curve that was not checked is not offered as finished.** The page says "not checked yet" and offers the check run.

**Fans outside the test cooled in the check too.** Each step has their speeds. If the user's config now runs one of them
more than 5% slower at the temperatures of the last round, the plan is not checked any more, and a note names the fan. The
new speeds stay as they were confirmed. This works for a speed set by hand and for the curves that the page can draw; for
others, such as Sync or Trigger curves, nothing can be said.

### 9.13 No curves for a PC that was not fully seen **[owner, 2026-12-29]**

A note is not enough where the result is a config that people then play games with. What has to be true before a cooling
test starts, and before curves can be saved:

| Missing | What happens |
| --- | --- |
| CPU temperature | No test, as before. |
| Temperature of a separate GPU | **No cooling test and no curves.** The page says which source to turn on in FanControl. The sound test still works. |
| GPU load, although the PC has a separate GPU | The same: the new speeds would never have been tried with the heat of a game. The page says to update the GPU driver. |
| GPU temperature lost or asleep during the test | The app wakes the GPU first. If it still shows nothing, the test does not go on. |
| GPU or CPU power draw | No stop. The temperature protects the PC, and the load is checked by it. A note says that other programs are harder to notice. |
| RAM or drive temperature | No stop: many PCs have no such sensor. If the source is only turned off in FanControl, the page recommends turning it on. The Curves page names what the curves cannot take into account. |

**There is no button to go on anyway.** Without the GPU's temperature nobody can say which fans it needs.

**Whether there is a separate GPU** comes from Windows, not from FanControl: wgpu lists the adapters, and one of the type
DiscreteGPU counts. An integrated GPU heats the CPU, whose temperature is watched. If the list cannot be read, the page
asks "Does your PC have a separate GPU?". The answer is kept in the result as `has_gpu`.

**A GPU that people read another way (2026-12-30).** Some turn FanControl's GPU sources off on purpose, as the GPU driver can
answer so slowly under load that FanControl's fans stand still, and read the GPU with another program or a plugin.
Nothing in FanControl then says which sensor that is. So where no source shows a separate GPU, the page lists the
temperatures of unknown parts and lets people name one. It then counts as the GPU's everywhere: it is guarded, gets the
GPU's limit, and the curves follow it. It is not taken on trust, because another program writes it:

- The short GPU load before the test has to warm it by 3 °C. The air in the case and the board are too slow for that.
- During the test it must not be 15 °C away from what an NVIDIA driver says for 45 s. Without that second opinion, it must
  not stay at exactly the same value for 5 minutes under load.
- Sensors that FanControl reads from a file cannot be named.
- The Curves page says that the program behind it has to keep running, since FanControl can go on showing the last value.

**Later.** If someone turns the source off after switching to the new config, FanControl no longer sees the GPU, and the
fans may not react to it. The Curves page and the docs say so. What FanControl does with a curve whose sensor is gone is not
known yet and has to be tried with the owner.

### 9.14 How warm the PC may get **[owner, 2026-12-30]**

Before a cooling test, the page asks "How warm may your PC get?", with three suggestions for the CPU and GPU. They are
measured from the maximum of the person's own parts: 15, 10 (the default) or 5 °C below it. For a real PC (Ryzen 9
9900X, RTX 3080 Ti, six fans) with 95 and 93 °C, that is 80 and 78, 85 and 83, or 90 and 88 °C. RAM and drives have
the same limits in all three.

**Names.** The idea was Cooler, Balanced and Quietest. The choice is named after what it sets: **Low, Medium and High
limits**. The Curves page had Quietest, Balanced and Coolest for how far below the limits the new curves stay, until
9.18 removed them.

**What is kept.** The choice, the limits that were changed besides, and entered maximums are in the settings. Until people
choose for the first time, the limits of an earlier result still count, shown as changed. A new choice clears what was
changed for the CPU and GPU, not for RAM and drives. After a test, "Change the limits" is always there and keeps every step.

**The protection of the cooling test is above the limit (9.18).** Its curve in the test config starts 1 °C above the
person's limit and has every fan at 100% at 3 °C above it. `guards.full_speed_at` says how high it may end, whatever
limit a test is given:

| | At most | Highest limit on the page |
| --- | --- | --- |
| Sound test | 5 °C below the maximum, or the usual value if that is lower | |
| Cooling test, maximum known | the same; for a limit closer than 10 °C to the maximum, 2 °C below it | 5 °C below the maximum |
| Cooling test, maximum not known | the usual value | 5 °C below the usual value, as before |

- The test itself acts 1.5 °C above the limit. With the highest limit, that is 3.5 °C below the maximum, and the
  protection has every fan at 100% at 2 °C below it.
- In the sound test, fans stand still. Its protection only ever gets lower through a maximum from the list or from people.
  Only the NVIDIA driver can raise it above the usual value, as before.
- A GPU's hot spot and the GPU in a CPU never get a higher limit than before, whatever the choice.
- New curves reach 100% at 3 °C above the limit, so at most 2 °C below the maximum.
- A saved result whose limit is less than 5 °C below the maximum known now gives no curves until the new speeds were
  tried again with a lower limit. The same goes for a limit that only a known maximum allows, once nobody knows it any
  more. For that, a result keeps the maximums of its time.
- If FanControl already uses such curves, the Curves page says so and names the config to go back to. After a restart of the
  app it can only say that the config in use is one of ours, not from which test.
- An AI assistant can only lower limits, for the test that it asked for. No request can change the choice or enter a maximum.
- A saved test goes on with its own limits where they are lower than those that people chose, also after a restart of the app.
  The page names them before that, and people can raise them there with "Change the limits". A new test starts from what people
  chose.

**Where the maximum comes from**, in this order:

1. *The hardware.* The limit that some CPUs report, the NVIDIA driver, and for Intel each core's temperature plus its
   "Distance to TjMax". The sums of all cores have to agree and to be from 50 to 115 °C, and at most 105 °C counts. If the
   table has the part as well, the lower number counts.
   - The driver is asked for all its cards (`nvidia-smi -q`; an exit code other than 0 is no answer), and each number goes to
     the card of the same name in FanControl. Two cards of one name get the lower one. An empty name matches nothing. A number
     without a matching name counts only if there is one NVIDIA card, both for the driver and in FanControl.
   - For a sensor that people named, there must be one NVIDIA card, no other separate GPU in FanControl, and none in Windows:
     people name a sensor because a source is off, so FanControl may not list the GPU that it shows. wgpu lists the adapters,
     as for the question whether there is a separate GPU. If Windows does not answer, the card is not certain.
   - If the card is not certain, or one of two cards of one name has no number, the lowest number of all cards that it can be
     only lowers: the overheat protection, the highest limit, and a maximum that people entered. Up to 85 °C it counts as the
     maximum, as the usual limits are not lower than with that.
2. *`fancontrol/maximums.json`*, with the manufacturer's page for each number, read on 2026-12-30. The whole name has to
   match, apart from the maker's name and what describes the cooler or the graphics part. Everything else counts as unknown.
   - 216 desktop Ryzen processors, from AMD's table of specifications. Those without a page of their own there were left out,
     and so were laptop processors, whose maker can set another limit.
   - 32 GeForce cards from NVIDIA's comparison page. Where it gives two numbers, the lower one counts. These are NVIDIA's own
     numbers; a card of another maker may differ.
   - GeForce GTX 1650, GTX 1660 Ti, RTX 2060, RTX 2070 (also SUPER) and RTX 2080 (also SUPER) were left out: NVIDIA's list of
     supported chips for the Linux driver has a laptop chip of exactly the same name for each. From the RTX 30 series on, those
     are called "Laptop GPU".
   - Left out: Radeon, as the 110 °C that are quoted for them are for the hot spot, and the GTX 10 series, for which no page
     of NVIDIA with the number was found.
3. *People.* The page opens the manufacturer's site in the browser, one address for everybody, so it tells nothing about the
   PC. A CPU can be 50 to 100 °C, as AMD lists 61 °C for the FX-8350, and a GPU 70 to 95 °C, which keeps out the 110 °C of a
   hot spot. No limit goes below 40 °C, so for a CPU under 55 °C the low limit is 40 °C. The number is kept for the name of the
   part and its place in FanControl, so another CPU or GPU does not get it.
   - A sensor of another program does not tell which GPU it shows. There the number is also kept for the GPUs that FanControl
     and the NVIDIA driver list: if one is added or replaced, the page asks again. A GPU that neither lists can be replaced
     without the app noticing, such as a Radeon whose source is off. The docs say so. Removing or changing the number removes
     every one for this sensor, so an old one does not come back with an earlier GPU.

Some older Ryzen processors show a "Tctl" that is 10, 20 or 27 °C higher than the real temperature. The offset counts only
where both values are shown.

**Not known yet:** whether the names of all listed parts are the same in FanControl, as only one PC was looked at. A name
that differs counts as unknown.

### 9.15 All fans slower together first **[owner, 2026-12-30]**

**Why.** With all others at 100%, a fan that runs slower hardly shows: the others make up for it. On a real PC (Ryzen 9
9900X, RTX 3080 Ti, six fans), a single fan at 40% made the CPU 0 to 2.8 °C warmer, which is close to the 0.7 to 1.1 °C
by which two steps at 100% differed. With all fans at 30 to 55% in the check, the CPU was on its way to about 13 °C
more, 1.4 to 1.8 times the sum of the single steps.

**What the test does now**, under each load:

1. All fans at 100%, as before. This finds the load that the PC can cool.
2. All fans at 80%, then at 60%. 80% is only passed through if the temperatures show within 90 s to 4 minutes that there
   is room at 60%. Otherwise it is measured.
3. One fan at a time slower than the others: 40% beside 80%, 30% beside 60%. In the full test 25 and 50%, or 25 and 38%.
4. All fans at the shared speed again, to see the drift.

- *Room* means: if one fan does 30% of what all do together, no part gets above its limit with that fan at its slow
  speed. In the full test the faster of the two speeds counts. 15 or 0% in place of 30 made no clear difference.
  Without room at 80% the others stay at 100%, and each fan is slowed as before. It is still not quite the test from
  before: the try at 80% takes some minutes, and if all fans were measured at 80%, the model below uses that step too.
- *With a part less than 1 °C below its limit at 100%* (4 °C before 9.18), 80% is not tried. This is mostly a graphics
  card, as the load on other parts is lowered until they have more room. On 334 simulated PCs with a card 2.5 to 4 °C
  below its limit, slowing all fans gained 0.5 dB, and 6 more tests ended for heat. With this rule none more did. From
  4 °C on, it gained about 1 dB and ended no more tests.
- *Heat while all fans are slowed together* sends them back to 100%, and the others stay there. If that does not cool the
  part down in time, the test ends, as in any other step. A second try under load was built and taken out again: a part
  that reacts late got 2.4 °C above its limit in the simulation.
- *The rules for heat are the same as in every step.* A step ends 1.5 °C above a limit, all fans then go to 100%, and
  no fan runs below 25% or slower than it was found spinning. A speed that got a part too warm is tried again halfway
  to the shared speed. If the test goes on later and the others then run faster, the speed itself is tried again
  first.
- *A sensor that is read once a minute*, such as that of a drive, counts from its first high reading while a fan is
  slower. Others need two in a row. A jump by 10 °C or more needs a second one here too.
- *A part that is always close to its limit*, such as a GPU with its own fans, would need all fans at 100% before each
  step. It is now cool enough within 1 °C of what it had at the shared speed.
- *A fan that cannot run much slower than the shared speed* is measured at 100% instead, beside the others at theirs.
  That step tells enough for speeds down to 50% beside 60%, and down to 73% beside 80%, so the shared speed does not
  limit the curve of a fan without an RPM. On 80 simulated PCs with such a fan that spins from 55%, this made the curves
  1.3 ± 0.1 dB quieter. One more step at its own slowest speed gave the same and took 4 minutes more.
- *If the power changed between the first step and the shared speed*, only 100% once more tells why. So that is measured
  at the end. If the first step was disturbed by another program, it no longer counts. Before, a program with 25 to 60 W
  that ran only during that step made the rise from 100% to slow fans 3 to 11 °C too small.
- *A test that goes on another day* looks for the shared speed again. Each part of the test has its own room
  temperature.

**The model.** One number per fan, never below 0: what it adds is in proportion to 1/speed. On 300 simulated PCs this
was as good as forms in which effects multiply or airflows add up, and one more number for how the fans add up made the
error at most 8% smaller. Where a combination was measured, the measurement counts. A speed that was left out for heat
counts as "at least that warm". A load without a shared step is calculated as before.

**Simulated** with `tests/cooling_designs.py`: the real test, search, check and curves on random PCs like the typical
ones of the tests, with two to eight fans that share airflow in four ways, 0.4 °C of noise, a room that changes, and
little room below a limit on six of ten. These PCs were not used to choose the numbers above. "Error" is that of the
estimated temperatures at random quiet speeds.

| Test | | Others at 100% | Together first |
| --- | --- | --- | --- |
| Quick, 600 PCs | Error: median, worst 1% | 1.5 °C, -6.6 °C | 0.9 °C, -4.3 °C |
| | First round of the check confirmed | 77% | 80% |
| | Rounds, of which too hot | 1.24, 0.06 | 1.21, 0.04 |
| | Quieter than 100% at full load, at 60% load | 14.0 dB, 20.6 dB | 14.8 dB, 20.8 dB |
| | Minutes, 95% of PCs | 82, 134 | 92, 147 |
| | Closest to a limit | 1.8 °C below | 1.8 °C below |
| | Tests ended for heat | 14 | 15 |
| Full, 300 PCs | Error: median, worst 1% | 1.7 °C, -5.8 °C | 1.0 °C, -4.4 °C |
| | First round of the check confirmed | 77% | 74% |
| | Rounds, of which too hot | 1.23, 0.05 | 1.28, 0.05 |
| | Quieter than 100% at full load, at 60% load | 13.6 dB, 20.4 dB | 14.5 dB, 20.8 dB |
| | Minutes, 95% of PCs | 301, 520 | 320, 585 |
| | Closest to a limit | 1.6 °C below | 1.5 °C below |
| | Tests ended for heat | 7 | 6 |

On the same PC, the curves of the quick test got 0.78 ± 0.10 dB quieter under full load and 0.26 ± 0.07 dB at 60%, and
those of the full test 0.90 ± 0.15 and 0.44 ± 0.12 dB. What the numbers also say:

- The others ran at 60% on half of the PCs in the quick test, at 80% on 14%, and stayed at 100% on 36%.
- With less than 8 °C of room, almost four of five PCs had no room to slow all fans down. The curves still got 0.65 ±
  0.16 dB quieter, but the test took 13 minutes longer and the first round confirmed less often (72 instead of 75%; full
  test 66 instead of 85%).
- If the airflows simply add up, nothing got quieter (0.00 ± 0.13 dB). In the other three kinds it was about 1 dB.
- In a comparison during the design, one step with all fans slow at the end of the old test gained less (0.81 instead of
  1.00 dB) and took 3 minutes more.

**Starting hot was tried and not chosen.** The idea: all fans slow from the start, under as much load as the limits
allow, then one fan at a time faster. No step gets too hot then. Temperatures under different loads can be compared by
the rise per watt: on an RTX 5090 in an open frame, [196 settled
points](https://gruency.com/research/gpu-cooling-method) showed a rise almost in proportion to the power (elasticity
0.96). A model with two paths, one for the card's fans and one for the case fans, fitted them within 0.48 °C, and the
case fans only mattered while the card's own were slow.

In the simulation less load did not always mean less heat, as on the real PC, the card sped up its own fans, and RAM was
cooled by other fans for the GPU's heat than for its own. As RAM has no power reading, the loads were compared by one
step at 100% fan speed under each. Steady temperatures only, 600 PCs. "Error" is the root mean square within 8 °C of a
limit:

| | Error | First round confirmed | Louder than the chosen test at full load | Steps |
| --- | --- | --- | --- | --- |
| Others at 100% | 2.8 °C | 66% | 1.36 ± 0.12 dB | 7.4 |
| **Together first (chosen)** | **2.4 °C** | **69%** | | **8.6** |
| Hot start at 50% | 2.0 °C | 64% | 0.21 ± 0.07 dB | 9.1 |
| Hot start at 40% | 1.8 °C | 56% | 0.39 ± 0.09 dB | 9.5 |
| Hot start at 30% | 1.9 °C | 49% | 0.56 ± 0.10 dB | 10.0 |
| Chosen, and all fans at 40% under less load | 1.7 °C | 70% | 0.09 ± 0.06 dB | 11.0 |
| The same, only where the others stay at 100% | 1.9 °C | 68% | 0.07 ± 0.03 dB | 9.7 |
| Chosen, with less load where there is no room | 2.0 °C | 68% | 0.17 ± 0.05 dB | 9.6 |

A hot start estimates better near a limit, but its curves are not quieter, and the check has to correct them more often.
The mixtures estimate best and gain nothing for one to two and a half steps more, as the check already finds what is
left of the error. If real PCs show that the check needs many rounds, the mixtures are the next thing to try.

**Not known yet:** all of this is simulated. How real fans add up decides which of the four kinds counts, and a PC with
little room, as the real one, may get 80% at most.

### 9.16 Fans that pulse together **[owner, 2026-12-31]**

Two fans whose tones are a few Hz apart sound like one tone that swells and fades. The sound test sweeps one fan at a
time, so it only heard that when both were on one header. The owner asked for all pairs before 0.1.0.

**Measured on the owner's PC (31 December, no load, all other fans off).** The two cooler fans have 9 blades each. The
swells came as often as the difference of their blade tones says:

| Speeds | Blade tones apart | Swells heard a second |
| --- | --- | --- |
| 1222 and 1227 rpm | 0.9 Hz | 1.0 |
| 1088 and 1075 rpm | 1.9 Hz | 2.0 |
| 930 and 921 rpm | 1.3 Hz | 1.3 |
| 1181 and 1228 rpm (both at 80%) | 7.1 Hz | 7.0 |

The detector of 8.3 reported only the first of these, so it misses real ones. At equal percent the two differ by about
4%, so equal percent and equal rpm are different things, and equal rpm is the worse one.

1. **Predict.** Each fan's tones, their frequency and level at each measured speed are already in the result. Two of them
   that are both audible and at most 10 Hz apart pulse; their levels tell how deep: tones of equal strength fade out
   completely, one 15 dB below the other changes the level by about 3 dB. This also works for results that are already
   saved, and for fans without an RPM signal whose tone could be followed.
2. **Listen.** After the last sweep, with every other tested fan stopped and no load, the sound test plays each pair where
   it should pulse most, less than a minute each, and at most as many pairs as fit into three minutes, the clearest first.
   A pair that is not heard there does not pulse near those speeds. The step can be skipped or stopped without losing
   the sweeps, and "Test in parts" and continuing work as before.
   **As built.** A tone counts if it is audible in the noise of its critical band (100 Hz, above 500 Hz a fifth of the
   frequency), by the threshold of ISO 1996-2:2007, Annex C. In the app's spectrum that is about 15 dB above the noise
   for one Hz at 186 Hz. A swell counts from 3 dB in that band. Checked with 15 recordings of the owner's PC: the pairs
   at 80%, at 100% and at about 1230 and 1080 rpm are found, the one at about 930 rpm only just; the empty room, single fans and both at 50% are not.
   In the sweeps the two cooler fans are up to 10 dB quieter than together, so by the strict rule only one of three
   saved results predicts them. A sound test of the two alone, with the other fans of the PC running, chose no pair at
   all, as a tone of one of them was only found at a few speeds. Listening therefore has no limit for how loud a tone
   must be: every pair whose tones can come within 5 Hz of each other is a candidate, with a blade count guessed from as
   few as two speeds, and a fan's own tone counts at 3 dB above the noise where it was not found. How far the fainter
   tone stands out only gives the order, and the speeds: full speed only if it is 3 dB better there. Only the result is
   strict, see below.
   Pairs that did not fit into the time are named on Results, where "Check fans together" records the background and
   listens to them, without a new sweep. A pair that was heard counts as audible while both fans are within 10 percentage points
   of the speeds at which it was listened to. Everywhere else its tones count as loud as in the sweeps. So two fans that
   are only that loud together, and were heard at 95%, are not reported at 80%, although the owner's do pulse there.
   A pair that was not heard counts as silent within the same 10 points and for the same tone, not elsewhere. A swell
   only counts if it ends when either of the two fans changes its speed, since music could swell as often, and one of
   the fans could do it with a machine or a third fan in the room. If a fan stands still, or if nothing is heard and one of them has no RPM reading, the pair stays undecided.
   In ten simulated PCs with random speeds, 16 of 869 reported pairs did not pulse, and 173 of 1026 that did were
   missed, leaving out 732 cases that were too close to call.
   On the owner's PC, the first run of the listening step found three of four pairs, with swells of 2.0 to 2.7 dB, and
   took 53 to 106 seconds a pair. Two waits followed each other there that can go on together. Now a pair follows on
   another with the same fan at the same speed where that is about as good, a recording of one fan without the other
   serves for the next pair as well, and one take is enough for a plain swell. In a simulated PC, a pair that pulses takes
   30 to 36 seconds instead of 54 to 56, and one that does not about 33. Two takes without a swell clear
   a pair, and only if nothing swells at another rate either: an RPM reading can be 1% off while a fan takes up its
   speed, which cleared 5 of 105 simulated pairs before, and none of 103 since. Pairs that gave no answer are kept in
   Profile.undecided_pairs and come last the next time.
   A swell under 3 dB is only a remark on Results: the curves leave it alone, and nobody is told to do something about
   it. The depth includes swells at up to 0.6 Hz from the rate, as fans stray: in the recordings at about 1080 rpm it is
   3.9 instead of 2.9 dB, at 930 rpm 2.4 instead of 1.7.
3. **Avoid.** Curves rest at two sets of speeds: all fans at their quiet speeds, and all at those needed under load. No
   pair should pulse in either; between them it only passes through. A fan is only ever made faster for this, never
   slower, so the cooling stays safe. Of all ways out the one that adds the least loudness wins. If each costs more than
   the pulsing is worth, the speeds stay and the app says so.

**How speeds are chosen (`curves/avoid.py`) [owner, 2026-12-31].** A louder PC needs a clear gain, so:

- All fans together get at most 3 dB(A) louder at one of the two sets to end a pair that was heard, and at most 1 dB(A)
  to end one that is only predicted. This is a choice; no study was found that gives a number for fans.
- A fan that gets faster must not pulse with any other fan afterwards. Fans that pulse with each other count as one
  sound, so leaving a group in which others go on pulsing is no gain.
- A fan is never moved to a speed at which it hums, that the user skips or that was not measured, also not to 100%.
- Speeds at which the model says that any part gets more than 0.1 °C warmer do not count, so a confirmed check stays
  confirmed. If only those would help, the app says so.
- First come the quiet speeds, then those under load, which are never below the quiet ones. A quiet speed that would
  make a fan pulse under load is refused. A fan without a new curve counts if the user's own curve keeps it at one speed,
  and is never changed.

Only pairs that people can hear count, by the rule in `dsp/audible.py`.

**Measured on 729 made-up PCs** with two to eight fans, often of one model with speeds that differ by about 2%. In
the first half of the table nothing was listened to. In the second, the most extreme case, every pair that the sound test
has time to play was heard, with swells of 10 dB; that counts within 10 percentage points of the speeds it was played at.

| Pairs | Speeds | Plans with a pulsing pair, before | After | Louder, all plans | Louder, changed plans | At most |
| --- | --- | --- | --- | --- | --- | --- |
| Predicted | Quiet | 2.1% | 1.1% | 0.01 dB | 0.7 dB | 1.0 dB |
| Predicted | Under load, Quietest | 1.0% | 0.1% | 0.01 dB | 0.6 dB | 1.0 dB |
| Predicted | Under load, Balanced | 1.0% | 0.3% | 0.00 dB | 0.5 dB | 0.9 dB |
| Predicted | Under load, Coolest | 1.2% | 0.3% | 0.00 dB | 0.3 dB | 0.4 dB |
| All heard | Quiet | 22% | 3.0% | 0.2 dB | 1.1 dB | 2.9 dB |
| All heard | Under load, Quietest | 21% | 1.4% | 0.2 dB | 0.7 dB | 3.0 dB |
| All heard | Under load, Balanced | 20% | 1.8% | 0.1 dB | 0.7 dB | 2.4 dB |
| All heard | Under load, Coolest | 19% | 2.7% | 0.1 dB | 0.5 dB | 2.2 dB |

These numbers are from before the last change to the listening step (which pairs it plays, and that silence only counts
near the speeds listened to), and were not measured again since.

No plan put a part over its limit or lost its confirmed check. Followed second by second on 182 of these PCs under
changing CPU loads, all fans were at one of the two sets for only about 40% of the time. Some pair pulsed for 2.0% of
the time before and 1.4% after if only predicted, and for 21% and 11% if all were heard. The speeds in between are not
avoided.

Interface between the two halves, in `src/acousticurve/pairs.py`:

```python
@dataclass(frozen=True)
class ListenedPair:            # Profile.pairs, a list
    fans: tuple[str, str]      # identifiers
    percents: tuple[float, float]
    freq_hz: float             # of the louder tone
    rate_hz: float | None      # swells a second; None: not heard
    depth_db: float | None

@dataclass(frozen=True)
class Pulsing:
    fans: tuple[str, str]
    percents: tuple[float, float]
    freq_hz: float
    rate_hz: float
    depth_db: float
    heard: bool                # False: only predicted

def pulsing(profile: Profile, percents: Mapping[str, float]) -> list[Pulsing]:
    """The pairs that pulse with the fans at these speeds, the deepest first. Without those that were listened to and
    not heard."""
```

### 9.17 A few busy cores **[owner, 2026-12-31]**

The CPU load of the cooling test runs on every core. The owner doubted that this shows the hottest case, and was right.
Measured on a Ryzen 9 9900X (two chiplets with 6 cores each) on 31 December, no GPU load, each step 110 s:

| CPU load | Power | Fans 100% | 60% | 40% |
| --- | --- | --- | --- | --- |
| 22 threads, all cores | 154 W | 60.6 °C | 63.7 °C | 68.0 °C |
| 4 threads | 102 W | (80%: 71.2 °C) | 72.2 °C | 75.2 °C |
| 6 threads | 126 to 134 W | over 83 °C after 24 and 40 s | | |
| 1 thread | 69 to 77 W | | 67.4 °C | 67.4 °C |

A core that works alone takes 17 W instead of 8, so its own spot gets hotter, and no fan reaches that. What fans can
change grows with the watts: from 60 to 40% they cost 4.3 °C at 154 W and 3.0 °C at 102 W, 4.3 × 102 / 154 = 2.8.

1. **Find it.** Once the load is found, with all fans still at 100% and the other loads running, the test tries the CPU
   load on half and on a quarter of the cores for a short time, on whole threads without pauses. If neither is at least
   2 °C hotter than all cores, nothing changes for this PC. Otherwise the hotter of them is the *few-core load*.
2. **Measure it** at two common speeds of all fans, 100% and the slower one of 9.15. That gives its extra degrees, and
   how much of the fans' effect it has.
3. **Use it.** The curves keep the CPU at or below its limit under both loads. The effect of each single fan under the
   few-core load is its effect under the full one times the share measured in 2.
4. **Check it.** The check run ends with a round of the few-core load at the new speeds.
5. **Be honest.** If it passes the limit even with all fans at 100%, no curve can prevent that. The test goes on without
   it, and results and curves say so: "With only a few busy cores, your CPU reaches 84 °C even with all fans at 100%.
   Faster fans can't prevent that." Its limit is one that the user chose below the CPU's own maximum, at which the CPU
   slows itself down. The curves are then made for the full load, and must not run every fan at 100% all the time for a
   few degrees that they cannot bring.

**Built like this (31 December), and where it differs:**

- *The RAM load rests meanwhile.* It keeps a third of the threads busy, so the cores would not be few. The GPU load runs on.
- *Each try takes 90 s*: 20 s without a CPU load, as a few cores leave the cooler less warm than all of them, then 70 s of
  load. Where the temperature ends up is worked out from how slowly this cooler warmed up in the first step (off by -2.1
  to +2.2 °C on 90% of simulated PCs). Two tries with all fans at 100%, and only if one is hotter, one at the shared speed
  and one in the check. With the minute below that is 4 or 7 minutes, and more if a try has to be repeated.
- *Limits.* All rules of the other steps apply. In the first 10 s one reading 3 °C above the limit ends the load, as a
  core is hot within seconds. Such a stop can also come from a cooler that is still hot from all cores: that gave 7 of
  97 simulated PCs fans that were 5 to 14 dB too loud. So only a second try counts. It waits until the CPU gets no
  cooler, and then runs for 4 minutes, as a cooler that starts cold is too far from its end for a shorter one.
- *Afterwards* the load on all cores runs with all fans at 100% for at least a minute before a fan slows down. Many CPUs
  draw more power for about a minute after they had less to do. A CPU that did so in the first step (its temperature fell
  by 2 °C or more while the load went on) also gets a minute in each try before that counts.
- *A stop during the last round* keeps the speeds that the load on all cores has confirmed. The pages then say that
  they are only confirmed for all cores.
- *Windows chooses the cores.* The load asks for full speed (HighQoS) and has a normal priority, or a hybrid CPU could
  move it to its slow cores.
- *The share* of the fans' effect is what was measured at the two speeds, blended with the ratio of the watts, or 0.85
  if there is no power reading.
- *The needed speeds* let the CPU get as warm as its limit under this load too (9.18).
- *No room.* If the CPU gets to its limit with all fans at 100%, the curves are made for the full load only.
- *A higher limit after such a stop.* The check doesn't repeat this load, as nothing was measured that could correct the
  speeds for it. The pages say that the new limit was not tried with it, and that the speeds are only confirmed for all
  cores. A new test tries it.
- *The check* only makes fans faster for this load, at most twice. If that is not enough, the speeds that the full load
  confirmed stay.

**What the curve does in a game** with 4 to 6 busy cores: it does not know the load, only the temperature. From the
limit to 3 °C above it, it rises steeply to 100%, so the fans settle where the CPU stops getting hotter. If fans can
help, that is a little above the speed under full load. If they cannot, they run at or near 100% for as long as the
game keeps the CPU there. A flatter end would be quieter, but then the curve would no longer reach full speed just
above the limit. Only a higher limit helps, so the pages say that.

Simulated with 300 PCs of 2 to 64 cores, on seeds that neither the design nor the tests used. On about half of them a few
cores were at least 2 °C hotter, and three in ten had no power reading. "Game" is 50 minutes with a few busy cores and the
GPU load, "game after full load" is 20 minutes of it after 40 minutes with everything under load. 294 PCs finished both
tests with confirmed speeds:

| CPU over its limit | Before | Now |
| --- | --- | --- |
| Game, 120 PCs where a few cores are hotter and fans have at least 5 °C of room | 0 | 0 |
| The same in a room that is 5 °C warmer | 13 | 4 |
| Game after full load, the same PCs | 31, 23 of them by more than 1 °C | 17, 13 of them |
| Game, 22 PCs with 0 to 5 °C of room | 5, all by less than 1 °C | 4 |
| Game, 9 PCs that are over it even at 100% | 9 | 9 |
| Full load, all PCs | 0 | 0 |

On the 120 PCs the loudness in the game did not change (-0.02 ± 0.26 dB), and under full load the curves got louder by
0.82 ± 0.30 dB. On the 143 without the effect nothing changed (-0.17 ± 0.25 and -0.26 ± 0.27 dB). During the tests no part
passed a limit; the closest came 1.0 °C below it, instead of 1.9. The same test ended for heat on 5 PCs before and now. On
one more, the new speeds were not confirmed any more, because of its GPU.

The Quick test got longer by 2.5 minutes (median; 4.6 on average) if a few cores are not hotter, and by 9.4 (11.3) if they
are. That is more than the goal of 6 minutes, because of the second try and the minute afterwards.

**On the real PC (Ryzen 9 9900X, 31 December, limit 85 °C):** Windows' number of cores was right, so the test took 6. With
all fans at 100% that load was stopped after 23 seconds, and in the second try, from a cooled PC, once more. The highest
reading was 85.6 °C. The load ended and the fans were given back each time.

**Fewer cores if half of them were too hot?** The search ends then, so a quarter was never tried on that PC, although many
games use only 2 to 4 cores. Simulated and not built: of 5317 PCs, 121 were too hot with half of their cores, and only on
4 of those would trying a quarter have changed the speeds. With a hot spot twice as strong, that was 26 of 202. Their needed
speeds got 4 dB louder (median), and in a game after full load all 26 passed their limit as before. It would take 5 to 11
minutes more.

**Not known yet:** how long real coolers lag, and whether Windows keeps the threads on a hybrid CPU's fast cores.

SSDs were tried the same night. Reading 6 GB/s from two of them warmed them by 16 °C in 9 minutes, and four minutes with
all case fans at 100% did not cool them, while the RAM got 10 °C cooler. A load for drives would lengthen the test and
change no curve on that PC, so there is none. The curves still follow the drives' temperatures.

### 9.18 A limit is a limit **[owner, 2026-12-31]**

The owner: "When you set a limit, that's the limit, and if they want a lower limit or a safer curve, they just set that."
Until then a limit of 65 °C was planned as 60, and with the choice Balanced as 55, while the page said "Parts may get as hot
as your limits".

**The rule.** Under full load a part may settle at its limit. There is no hidden margin below it. Everything that protects is
above the limit, and below the part's maximum. The page says: "Under full load, parts can get as warm as their limits. Above a
limit, the fans speed up to 100%."

| Above the limit | What happens | Highest limit, 5 °C below the maximum |
| --- | --- | --- |
| 0 °C | The new curves are at the speed that the part needs | 5 °C below the maximum |
| up to 0.5 °C | A round of the check is confirmed | |
| 1 °C | FanControl's protection in the test config begins | |
| 1.5 °C, average of 10 s | The test leaves out a speed or ends a round. While it looks for a load, it lowers it from 0 °C | 3.5 °C below it |
| 3 °C | The protection has every fan at 100%, and the new curves every fan that cools the part (9.19) | 2 °C below it |
| 4 °C, two readings | The same as at 1.5 °C, without waiting for the average | 1 °C below it |

- *Between 1 and 1.5 °C* the protection asks for less than 25%, which is less than any speed that the test tries. So it does
  not make the fans faster while a part sits at its limit.
- *FanControl's curves end at 100 °C*, so no limit is above 97 °C.
- *If the maximum is not known*, the highest limits stay as they were, 5 °C below the usual protection of the sound test, and
  every fan is at 100% before that protection's value. So nothing gets hotter there than in the sound test.
- *At 4 °C it takes two readings*, not one. A CPU that sits at its limit and whose reading jumps by 2 °C (standard
  deviation) shows 4 °C more in one of 44 readings, which would end every good round. The protection has every fan at 100%
  before that, and the second reading comes a second later. In the first 10 s of a load on a few cores, where a core heats
  up within seconds, one reading at 3 °C is enough. So is one of a sensor that is seldom read, while a fan is slower.
- *Hard disks* have a maximum of 60 °C: a usual limit of 50 °C, at most 55, and in the sound test every fan at 100% at 55.
  Before, they had the 70 and 75 °C of an SSD, and 80 in the sound test. Read on 2026-12-31: Seagate BarraCuda 3.5 (DS2131-3, 2025), "drive case, max
  60 °C", and BarraCuda 2.5 (DS1907-3), Western Digital's product briefs for WD Blue PC and WD Blue Mobile hard drives, and
  Toshiba's data sheet for the P300 (2025), all "0 to 60 °C". WD Red Plus allows 65.
- *Hard disk or SSD?* Older versions of LibreHardwareMonitor list an SSD of a maker they know as `/ssd/`, and every other
  SATA drive as `/hdd/`, also some SSDs. Newer ones only say how it is connected, such as `/ata/` or `/usb/`. So
  `/nvme/`, `/ssd/` and a model name with "SSD" or "NVMe" count as an SSD, unless the name also has "HDD". Every other drive
  has the limits of a hard disk. The pages call it "Drive", never a hard disk, as it may be a SATA SSD. The name that people
  gave it in FanControl does not count.
- *A saved result* with more than 55 °C for such a drive needs a new check, which starts from 50 °C.
- *Finding a load.* With all fans at 100% a part may come up to its limit. A room of 3 or 5 °C, as before, only made the
  curves louder: on 13 simulated PCs where it mattered, 3.7 dB quieter than full speed without room, 2.7 with 3 °C and 2.2 with
  5 °C. No curves were lost without it.
- *The start* has not changed: every part 10 °C below its limit.
- *The choices are gone.* The Curves page shows the limits with the expected temperatures, and **Change the limits**. Low,
  Medium and High limits stay as suggestions. An assistant saves "the curves", without an option, and cannot raise a limit.
- *Older results* do not load from version 0.1.5 on, unless they have every value that is saved today (those of 0.1.2 and
  later do). The pages say how many cannot be read, and the files stay.

Simulated on 300 PCs that were not used for any choice, half of them with limits that were lowered by 1 to 12 °C, and a quick
test each. The curves then ran on the 84 PCs of the first 96 that both versions confirmed:

| | Before, Quietest | Before, Balanced | Now |
| --- | --- | --- | --- |
| Load of the test: compared with 100% | -14.1 dB | -11.6 dB | -16.9 dB |
| Where the warmest part settles, median, from its limit | -5.7 °C | -8.1 °C | -2.7 °C |
| Highest reading, all PCs | -1.7 °C | -1.7 °C | +2.0 °C |
| The same load, room 5 °C warmer: highest, 95% of PCs | +1.7 °C | +1.7 °C | +3.9 °C |
| Game on a few cores after full load: highest, 95% of PCs | +7.9 °C | +7.6 °C | +11.8 °C |
| PCs whose fans hunt with the load of the test | 1 | 1 | 5 |
| PCs whose fans hunt in any of the five situations | 7 | 6 | 7 |

In these tests and 150 more, no part got more than 4.5 °C above its limit, so none passed its maximum. Of the 300, 277
instead of 270 finished, and 276 instead of 269 were confirmed. The load was lowered on 22 PCs instead of 64, and a
test took 100 instead of 104 minutes. With a CPU reading that jumps by 2 °C, 7 of 134 PCs had a round end although the
part would have settled at its limit, instead of 1. All were confirmed in the next round, and the tests took no
longer.

**What no fan prevents.** A few busy cores right after a full load heat a small spot on a cooler that is still hot. On
18 of the 84 PCs the CPU then got more than 5 °C above its limit (12 before). With all fans at 100% from the first
second it would still be 15. On 10 PCs that was above the CPU's maximum (7 before, 7 with all fans at 100%), by less
than 1 °C on the three that faster fans would have saved. The simulation has no CPU that slows itself down at its
maximum, as real ones do. Who wants more distance there sets a lower limit. In the steady situations, such as the
warmer room, a part got more than 5 °C above its limit only where all fans at 100% all the time gave the same
temperature.

### 9.19 Each part gets only the fans that help it **[owner, 2026-12-31]**

Until now every curve of a fan rose to the speed that this fan needs with everything hot at once. On the real PC the CPU
then ran the floor intake at 90%, which changes the CPU by 0.4 °C. Now a fan speeds up for a part only if it cools this
part, and only as far as the part needs it by itself.

- **What a part needs by itself** is the least noise that keeps this part at its limit while the fans that do not cool it
  are at their quiet speed. No fan gets faster for it than with everything hot. With everything hot, the curves together
  give exactly the speeds that were calculated or confirmed for that.
- **Which fans cool a part** depends on the test itself: a fan has to change the part by more than chance does between two
  steps. That comes from the steps that the test repeats with the same speeds, and until it has repeated many, 1 °C counts
  as well. On simulated PCs, 1.5 or 2 times that made the fans 0.3 to 0.7 dB louder and kept parts over a limit for longer.
- **What chance may hide.** The fans that stay quiet for a part may each cool it a bit more than was measured, and that
  adds up. So the fans that cool it are calculated for a target that is lower by the chance of one fan times the root of
  their number, but never go above the speeds for everything hot.
- **Fans that only help together** are added if the others are not enough, the best one first.
- **Too hot:** every fan that did at least 0.4 times what counts as cooling goes to 100%, 3 °C above the limit. If fans cool
  a part only together, none of them may count by itself. Then all of them do that, so no part is without a fan.
- **Safety net.** A fan can break, and a load can be new. So every other fan goes from its quiet speed to 100% between 4 and
  5 °C above the limit, which is no more than the maximum of a part. For a CPU or GPU that counts for the average of a
  minute (or the usual one, from 45 s up), so that a core that jumps for seconds does not call every fan.
- **A fan that cools nothing** keeps its quiet speed until then. The check speeds it up only if all others at 100% are not
  enough, and if that is so by the calculation, it counts like any other from the start.
- **A part that only the heat of others warmed** gets each fan that cools it at the speed for everything hot, as nobody
  knows what it needs with a load of its own. Else its fans began at the limit, went to 100% and stayed there.
- **Hard disks** have a limit of 50 °C and are at 35 to 45 without any work. If the test did not warm one, fans begin 5 °C below
  the limit instead of 15, and slow down after 7 °C less instead of 10. On 55 simulated PCs, with a disk that is at 36 °C while
  idle, the fans were 0.8 instead of 5.3 dB louder than at their quiet speed, and at 40 °C 3.3 instead of 7.4. One of these PCs
  hunted, and its disk was up to 2.4 °C over its limit for half a minute an hour. SSDs stay as they were: more PCs hunted.
- **The check knows more.** If a round was warmer than calculated, the needs of that part are calculated with that.

**Loudness by chance.** The floor intake got 90% because it was 2 dB quieter there than at 85%. That was no difference of the
fan: where the room hides a fan, the level is that of the room, and where it does not, the room is taken out. Such a level
now counts as no louder than the slowest speed that was heard allows (50 dB for ten times the speed). A faster speed counts as
quieter only by more than the level varied during the recording. Otherwise the slower one is taken.

**Time.** A CPU core jumps within seconds and no fan prevents that, so averaging and response times stay as they were.
Twice or half the average changed the time over the limit by about 5 s an hour. RAM and drives need 10 to 20 minutes, so their fans
still begin 10 to 20 °C below the limit (since 9.23, 10 °C). Beginning later was quieter on simulated PCs and worse on the
recording below.

**On the real PC**, 5.7 hours of recorded temperatures, corrected for the other fan speeds with what the cooling test had
measured (so calculated, not heard), "before" is 9.18:

| | Before | Now |
| --- | --- | --- |
| Average loudness | 41.5 dB | 41.2 dB |
| A fan speeds up by 3% or more | 229 times an hour | 72 |
| Of these for a part that it does not cool noticeably | 4.6 | 0.2 |
| CPU more than 1 °C over its limit | 8 s an hour, by up to 6.3 °C | 25 s, 8.4 °C |
| GPU, RAM and SSDs over their limit | never | never |
| The safety net speeds a fan up | | never |

**Simulated on 93 PCs** after a quick test and a confirmed check. "Over" is more than 1 °C over a limit where all fans at
100% would have kept it:

| Load | Loudness, before | Now | Fans speed up an hour, before | Now | Over, s an hour, before | Now |
| --- | --- | --- | --- | --- | --- | --- |
| Everyday use | 37.0 dB | 36.9 | 46 | 39 | 0 | 0 |
| Game | 44.0 | 43.4 | 8 | 11 | 0 | 53, by up to 2.8 °C |
| All cores | 42.7 | 41.6 | 8 | 6 | 0 | 8, up to 2.8 °C |
| Few and all cores in turn | 42.0 | 41.1 | 47 | 39 | 19, up to 7.4 °C | 40, up to 7.4 °C |
| Memory | 37.0 | 36.8 | 6 | 5 | 0 | 0 |
| Everything | 45.4 | 45.3 | 8 | 8 | 0 | 3, up to 2.7 °C |

- *It is not better on every PC.* In a game, 23 of them got more than 1 dB quieter and 5 more than 1 dB louder, by up to
  5.6 dB. There, fans that looked useless in the test matter once the others are slow. The fans that are left then run at
  100%. The check tries only everything hot at once. A round with only the GPU hot would find these PCs, but the test
  must not get longer.
- *Fans still speed up for parts that they really cool by less than 1 °C*, 10 instead of 16 times an hour with few and all
  cores in turn. The simulated test measures with chance too and takes some of them for more.
- *Loads that the test did not have, and a broken fan.* 105 other simulated PCs, whole tests with their check. "First" is this
  section without the 0.4 times, without the safety net and with parts that no fan followed:

  | | Before | First | Now |
  | --- | --- | --- | --- |
  | A drive with a load of its own (91 PCs): highest above its limit | 2.9 °C | 10.2 °C | 4.1 °C |
  | The same: loudness, compared with before | | +0.8 dB | +0.8 dB |
  | RAM with a load of its own (61): highest | 3.1 °C | 3.1 °C | 3.1 °C |
  | The most important fan stops: PCs that end more than 1 °C hotter than before | | 12 | 3 |
  | Load of the test: loudness, average and worst PC | | -0.2, +9.5 dB | -0.2, +9.5 dB |
  | Game (76): loudness, average and worst PC | | -1.5, +6.0 dB | -1.3, +6.0 dB |
  | PCs that hunt with the load of the test | 3 | 4 | 3 |

  With a drive that needs nearly all the cooling there is, 27 of the 91 PCs are more than 1 dB louder than before, by up to
  16 dB: fewer fans follow the drive, so it gets above its limit, and all of those then stay at 100%.
- *From all cores to a few*, the busy ones get hotter within seconds. That lasts 10 to 60 s and no fan speed prevents it.

### 9.20 What the motherboard measures **[owner, 2026-12-31]**

"We have temperatures for the mobo - we should be using them and profiling what affects them, not complaining about them
changing." Until 0.1.0 the test recorded these sensors and only noted that they were warmer at the end.

**Which part a sensor stands for** is what its own name in FanControl says, also where people gave it another one
(`fancontrol/board.py`). The names come from LibreHardwareMonitor, which has a table for each board that it knows
(`SuperIOHardware.cs`, `EmbeddedController.cs`):

| Name | Part |
| --- | --- |
| VRM, MOS, VRM MOS, VSoC MOS, VREG, also as in "VRM1" and "CPU_VRM" | VRM |
| PCH, Chipset, Southbridge, Northbridge | Chipset |
| CPU, CPU Socket, PECI, CPUTIN, "PCH CPU" | The CPU as the board sees it. Not shown and without a limit: the CPU says it better |
| PCIe x16, M2 #1, System #1, Motherboard | Its own name |
| Temperature #3, Auxiliary, External #2, T Sensor, and all others | Its own name and "board sensor". Nobody guesses |

**Limits.** Only what a maker publishes counts:

| Part | Source | Maximum, first and highest limit |
| --- | --- | --- |
| VRM | Power stages: Infineon TDA21472, data sheet 2.0: recommended up to 125 °C at the chip, shuts down at 140 °C. Alpha and Omega AOZ5311NQI: warns at 150 °C. The capacitors beside them: 105 °C (Gigabyte, Ultra Durable boards). Its BIOS warns at 60 to 90 °C, as people choose | 105, 90 and 97 °C |
| Chipset of a PC with an Intel CPU | Thermal design guides of the 7 and 8 Series: 108 °C at the chip, 104 °C at the case. The 800 Series data sheet says that the PCH turns the PC off at 110 to 125 °C, and gives no accuracy above 110 °C | 105, 90 and 97 °C |
| Chipset of a PC with an AMD CPU | None found, neither from AMD nor from board makers | No limit |
| All others | Nobody knows what they measure | No limit |

97 °C is the highest limit of any part. People can set one of up to 97 °C for every board sensor, and remove those from
the start. A limit makes the sensor a part like any other: the test protects it, and the curves follow it by 9.18 and 9.19.
The sound test does not use these limits.

**What cannot be right is left out:** no value, or 105 °C and more before the test (no limit); values that never change by
0.25 °C, or that jump by more than 10 °C within a second (not in the results or curves).

**A wrong sensor of the board never ends a test**, as there was none in 0.1.0 (`BoardSensor` in
`measure/board_sensors.py`). Sensors of the CPU, GPU, RAM and drives are never doubted, nor is one of the board that the
user's own curves follow.

- A jump of more than 10 °C does not count for its first 10 seconds. A regulator that really gets hot is then protected 10
  seconds later at most, and at once if it rises by 10 °C a second or less.
- The test goes on without the limit, and says so in one sentence, if the sensor jumped and came back 3 times, went up and
  down by 5 °C while neither the load nor a fan changed, or showed nothing for more than 10 seconds.
- The test first looks at these sensors for 30 seconds. One that stays at exactly the same value, 80 °C or more and at
  most 10 °C below its limit, loses it. The page only waits for such a sensor if people chose the limit, and then says
  how to remove it.
- If a limit goes during the check, the check begins again without it.
- FanControl has no guard for these sensors during the test: one wrong value would have every fan at 100%, and no speeds
  could be confirmed. Only the test itself watches them, once a second. If the app hangs or crashes meanwhile, FanControl
  still protects all other parts, and the watchdog gives the fans back.
- No step waits until such a sensor has settled, unless it is less than 15 °C below its limit. A slow one had made each
  step longer.

**Results.** What a fan does to these sensors counts from 2 °C on, and not from 1 °C as elsewhere: most only show whole
degrees, and there are several. A fan that only cools such a part makes a difference. If the part has no limit, the text of
the fan on the Curves page says so.

**Warmer at the end** is one sentence without a cause, from 1.5 °C on: "Your PC was about 3 °C warmer at the end of the
test than at the start, with the same fan speeds. The results allow for that." The number is the median of the parts, as a
CPU can have 20 sensors. The notes of 0.1.0, one for each sensor, are no longer shown. That the results allow for it is
the work of the correction for drift, so both belong into the same version.

**Tried on 120 simulated PCs**, whole quick tests with their check, each with several kinds of boards:

| Board | Tests that ended early | Loudness of the new curves |
| --- | --- | --- |
| No sensors, tested twice | 0 | -0.5 dB by chance, 5 to 95%: -4.6 to +2.8 |
| Sensors without a limit, compared with no sensors | 0 | +0.1 dB, which is chance |
| VRM with 90 °C, compared with no limit | 0 | +0.1 dB, the same on 99 of 120 PCs |
| VRM with a limit that needs faster fans | 0 | +6.8 dB, and it stays within 1.3 °C of the limit |
| VRM that always shows 45 °C | 0 | +0.2 dB, no curve follows it |

**A wrong sensor**, on 140 other simulated PCs whose VRM has a limit of 90 °C. It showed 110 °C for 1 to 3 seconds now and
then, nothing for 20 seconds, any number from 15 to 105 °C, a number that wanders slowly or quickly, or always 82 °C. In
each of these six cases, 11 tests ended early, all of them because of RAM or a drive. With a right sensor the same 11
did, and without any sensor 13. The other tests lost the limit, unless they were over before the sensor failed, and 128
of 140 had their speeds confirmed. The new curves were as loud as without a sensor, within 0.3 dB.

On the owner's PC, the VRM is at 42 °C with all fans at 100% and at most 6 °C warmer with a slow one. A limit of 90 °C
changes none of the six speeds. A limit of 50 °C would make five of them faster.

### 9.21 A PC that warms during the test **[owner, 2026-12-31]**

On the real PC, the last step with all fans at 100% was 1 to 5 °C warmer than the first one. Until now a step was only
compared with the average of the 100% steps of its part of the test. So a fan that was tested late looked different from one
that was tested early, and the change counted as chance.

**Most of that was not the room.** The first step began with a cool PC and ended after its 10 minutes, when drives, RAM and
VRM were still about 2 to 4 °C below where they were going. The first step after a pause was short of about as much. The
steps at 80%, which never came first, differed by only 0.3 to 2 °C.

**The rule** (`measure/drift.py`), for each temperature and each set of loads: a step shows what the fans do, how warm the
room was, and in the first step of a load what was still missing. Of all explanations, the one with the smallest and most
even changes counts:

- The room changes by about as much from each step to the next. After a stop, it can be any other one.
- What was missing in the first step is about 0.7 times what the readings of that step say, the less sure the more it is.
- What all fans do together beyond the sum of each is no change of the room.
- Without repeated speeds, nothing is corrected.
- Two repeated speeds say nothing about chance, as a line through two points always fits. So what is noticeable does not
  get smaller by them, and what the room did unevenly counts as chance.

All temperatures are then for the warmest room of the test. That is also so for a check, if the room was at least 1 °C
cooler after the last step. Saved results are corrected when they are read, as they have all that is needed.

**Slower speeds than in the test** are now calculated with what all fans at 80 or 60% did beyond the sum of each. The
error of the first step had hidden that this was missing. On the real PC, the CPU got 3.7 °C warmer with all fans at 80%, and
the sum of each said about 1.

**960 simulated PCs**, whole quick tests with their check, whose room or case got up to 6 °C warmer or cooler, evenly, early
or late, or not at all. 772 of them had room to slow a fan down:

| | Before | Now |
| --- | --- | --- |
| Error of what a fan does, root mean square | 1.28 °C | 0.86 °C |
| The same on PCs that did not change | 0.96 °C | 0.74 °C |
| The same on PCs that got 2 °C warmer or more | 1.68 °C | 0.93 °C |
| Error of the temperatures with all fans at 100% | 2.4 °C | 1.2 °C |
| Fans that do less than 0.5 °C and count as cooling | 27% | 16% |
| Fans that do more than 1.5 °C and do not count | 15% | 18% |
| Loudness under the load of the test, compared with 100% | -16.9 dB | -16.9 dB |
| More than 1 °C over a limit, under that load, in an hour | 37 s | 23 s |
| The same in a game | 13 s | 30 s |
| Checks that needed a second round | 80 | 80 |

- *More fans that help do not count now.* The error of the first step made every fan look better, also the useful ones. In a
  game, a few PCs are therefore up to 2.5 °C over a limit for longer.
- *All temperatures together* tell no more about the room than each by itself: the error did not get smaller.
- *One more step with all fans at 100% at the end* would help more than anything else. In a calculation with these PCs, the
  error of what a fan does went from 0.89 to 0.68 °C, and that of the temperatures at 100% from 1.1 to 0.5 °C. It takes 10
  minutes. More repeats in the middle changed nothing. This is not built.

**Why no step of the real test counted as settled.** Not because of the room: that was at most 0.04 °C a minute, and 0.1 is
allowed. All 40 temperatures have to be steady within the same two minutes. Single CPU cores jump by 1 °C, and sensors with
whole degrees change by one at a time. In the first step, each was steady 0 to 70% of the time after five minutes, and all
together never. Drives, RAM and VRM were really still warming. That was 0.1.0. Since then no step waits for a sensor of the
motherboard, unless it is close to its limit (9.20), but the CPU cores and drives still count. 9.22 changes that for cores.

### 9.22 What a round of the check waits for, and what counts after it (2027-01-01)

The first confirmed check on a real PC took two rounds of 32 and 34 minutes, and the second one ran every fan at 60% or more.

**After a round that was not enough, only the speeds that the fans really had count.** RAM was 0.8 °C over its limit and
expected to get 2.4 °C over it. There the protection would hold every fan at 70%, and the next round started from that,
although it had never run. Without that, the calculated speeds would have been about 4 dB quieter. Speeds that are
*confirmed* still count as fast as the protection holds them at the expected temperatures.

**Only what decides has to be steady.** The cores of a CPU jump by 1 °C, so 20 of them are never steady at once.

- The average of all sensors of a chip counts. In the steps of the test, it has to be steady for four minutes. All other
  sensors need two, as before.
- A round ends once every part that may get within 2 °C of its limit is steady for six minutes, now below 0.05 °C a minute
  instead of 0.1. For how warm a part may get, its cooler counts as one that takes 25 minutes, as big water loops do. Parts
  that stay further below decide nothing.
- A slow part can look steady and still get warmer. So a round also goes on if a part got at least 0.3 °C warmer since the
  middle of the round, and 1.5 times as much again would bring it within 2 °C of its limit.
- A sensor with whole degrees, as most of a motherboard and all drives have, hides up to a degree of a rise. What that can
  still mean, 25 °C divided by the minutes of the round, has to fit below its limit. So one that is 2.5 °C below needs 10
  minutes, and one at its limit all 30.

The last two rules came from a review. Without them, a VRM that got 5 °C warmer later was taken for steady at 88 °C, and
the first of them alone was not enough.

| Simulated PCs, quick test with its check | 0.1.1 | Without the last two rules | Now |
| --- | --- | --- | --- |
| *307 PCs: room steady, warmer or cooler, a stop, slow parts* | | | |
| Whole test | 117 min | 95 min | 96 min |
| Its steps, and its check | 85 and 32 min | 76 and 19 min | 76 and 20 min |
| Loudness of the checked speeds, compared with 100% | -13.8 dB | -13.9 dB | -13.9 dB |
| Error of what a fan does | 1.22 °C | 1.25 °C | 1.25 °C |
| More than 1 °C over a limit with these speeds | 5 | 7 | 5 |
| *117 PCs with a very slow VRM, RAM and drives* | | | |
| Whole test | 116 min | 91 min | 100 min |
| Loudness | -11.6 dB | -12.2 dB | -11.5 dB |
| More than 1 °C over a limit | 7 | 13 | 1 |
| *552 PCs with a CPU cooler of 1 to 25 minutes* | | | |
| Whole test | 92 min | 90 min | 94 min |
| More than 1 °C over a limit | 14 | 4 | 1 |

On the real PC, the steps will still take their 10 minutes, as its drives and RAM are warming until then. How long its
rounds take now is not measured.

**The note about a round that ran out of time** names at most three parts, not every sensor.

### 9.23 Quiet again after a load (2027-01-01)

The first curves of a confirmed test that ran in FanControl on a real PC kept every limit through 18 minutes of full load.
After it, all fans stayed at 60 to 82% for the three minutes of idle that followed. Two rules were wrong for slow parts:

- *The start.* Without a recording of everyday use, a curve began 20 °C below the limit. One SSD of that PC is warmer
  than that without any work. RAM, drives and sensors of the motherboard now begin 10 °C below it, as hard disks did. If
  the test did not warm them, they still begin 15 °C below it, and hard disks 5 °C.
- *The hysteresis.* A part without a load of its own had to get 10 °C cooler before a fan slowed down. These parts cool
  down for many minutes, and to a temperature that may be only 5 °C below the start. For all but chips it is now 5 °C.

The curves of the CPU and GPU, and the speeds at the limits, have not changed. A temperature from before the load would add
nothing, as the start is never closer to the limit than these 10 °C.

FanControl's own speeds in that run were calculated again from its temperatures. The simulated FanControl held 65, 82, 69,
68, 75 and 60%, the real one 64, 82, 69, 67, 75 and 60%. It also showed that a rise of exactly the upward hysteresis is
enough, which the simulation in the tests now does as well.

154 simulated PCs, most with drives that idle 13 to 24 °C below their limit. "Quiet" is within 1 dB of the slowest
speeds, watched for 40 minutes after 40 minutes of load. All columns but the first have the new start:

| Hysteresis of slow parts | Before | 7 °C | 6 °C | **5 °C** | 4 °C |
| --- | --- | --- | --- | --- | --- |
| Quiet after a full load, average | 13.8 min | 9.9 min | 8.6 min | **7.0 min** | 5.5 min |
| Not quiet after 40 minutes | 42 PCs | 24 | 18 | **10** | 5 |
| Quiet after a game, average | 6.0 min | 3.2 min | 2.9 min | **2.7 min** | 2.4 min |
| Seconds more than 1 °C over a limit, 40 minutes of full load | 12 | 14 | 14 | **14** | 14 |
| The same for an hour in a room 5 °C warmer | 998 | 996 | 996 | **996** | 996 |
| The same in a room 8 °C warmer | 1420 | 1438 | 1438 | **1438** | 1438 |
| Hunts while RAM or a drive has its own load, of 402 runs | 0 | 0 | 1 | **3** | 5 |

The averages of the limits hide differences in both directions: in the room that is 5 °C warmer, 10 PCs were over a limit
for longer and 2 for less. The highest temperature of all PCs was the same. The three runs that hunted at 5 °C were RAM
that the fans cool by 12 to 28 °C, and the fans turned four times in an hour. No drive did (81 PCs). 7 °C hunted
nowhere, but in the recording of the real PC it kept the fans at up to 75% while idle. Starting 15 instead of 10 °C below
the limit gained nothing at the limits.

**On the real PC** (2027-01-01, the same confirmed speeds, FanControl ran the curves with the overheat protection of the
test on top):

| | Before | Now |
| --- | --- | --- |
| Speeds at idle | 32, 37, 33, 50, 33, 29% | 20, 20, 20, 50, 20, 20% |
| After full load | 60 to 82% for the 3 minutes watched | within 1 dB of quiet after 5.1 minutes |
| Full load | 18 min: CPU 80, GPU 80, RAM 62, SSD 68 °C | 25 min: CPU 79, GPU 80, RAM 63, SSD 67 °C |
| 30 s of CPU load, 30 s of rest, five times | one steady speed | one fan goes between 20 and 65% |

Before the rest in the first column, the fans ran at 100% for 12 minutes, so its parts were cooler. The fan that moves in
the bursts jumps over its humming speeds. By calculation, that changes the loudness of all fans by 0.5 dB at most, as the
front intakes are louder. The CPU gets to 80 instead of 70 °C in the bursts, since the fans start slower.

A load on a few cores was only tried with the curves of before: 4 cores (139 W) held the CPU at its limit of 90 °C, with
peaks of 95 °C for 2 to 3 seconds, and of 98 °C at one sensor. 6 cores (159 W) got it to 91.5 °C within 26 seconds.

**Sensors of the motherboard slow a fan down after 10 °C (review of 2027-01-01).** With 5 °C, they caused most of the new
hunting on 234 other simulated PCs that had a limit for one: 129 PCs if the VRM got hotter than in the test, 77 before, and
17 with 10 °C. In a room 8 °C warmer it was 12, 6 and 1. It took 1.99 instead of 1.95 minutes until the fans were quiet.
In the same review, 7 of 205 PCs hunted while their RAM had its own load (1 before), and 4 of 212 with a drive (0 before).

### 9.24 Which config FanControl starts with (2027-01-01)

On the real PC, FanControl once started on an empty config after its restart, with every control off: its file
`Configurations\CACHE` still named the config of the last test, which was deleted. FanControl writes that file whenever it
loads another config. But while another program has the file open, it goes without, answers that all is well, and does not
make up for it. Loading the same config again changes nothing, as FanControl only writes when the name is a new one.

Measured with FanControl 291: 17 of 17 switches were noted while nothing else used the file. With the file held open for
0.3 to 5 s by another program, 0 of 6 were. Loading the user's config again did not help (0 of 6), loading a copy of it and
then the original did (6 of 6).

So after each test, when the app loads curves, and when it connects, it reads the file. If that names another config than
the one in use, or one that doesn't exist, FanControl loads a copy of the config in use under the name of the test's, and
then the config itself, up to three times. An interruption in between is like one during a test, and is made up for in the
same way. When connecting, this happens only if the file names the config of a test, as people may have their reasons for
any other. If there is no such file, nothing is done. If it can't be read at the moment, the app looks again, as the program
that has it open may be the one that kept FanControl from writing. If people chose another config during the test, that one
counts. In a review, the simulated app was ended at every line of this code, about 19,000 times with and without a restart
of the PC: the user's config was never changed or lost.

### 9.25 Saved results (2027-01-01)

**Why.** People change fans, cases and seasons. The app opened only the newest sound test and the newest cooling test, and a
check of the speeds overwrote the cooling result that it began with. People want to look at each one again, and use it.

**What people get.** A page "Saved results", beside the path like the settings. One list, newest first, of every sound test,
cooling test and set of curves. Each entry shows its date, the name that people gave it, its fans, and for the last two the
limits and whether the speeds were confirmed together under load. Marks: "Open now", "In use" for the config that
FanControl has, and "Matches your fans". People can name an entry, open it, use curves, and go back to their own config.

**Opening** an entry makes it the result that the window works with, as the newest one is after a start: the pages Results,
Cooling test and Curves show it. A line on them says from when it is, and leads back to the newest. A cooling test opens
together with its sound test. The app opens it again at the next start. A new test takes its place.

**Nothing is overwritten.** A test that goes on where it was stopped stays in its file. A check of the speeds, also with other
limits, begins a new file once it has measured something, and the one before stays as it is. Curves already get a config of
their own each time. A test that was stopped during its check, before any speeds were confirmed, goes on in its file as well.

**What belongs together.** A cooling result keeps the file name of its sound test, and a saved config those of both tests, in
the app's own folder. If the sound test is gone, the entry says so and can only be looked at. Nobody guesses another one.

**The list** never keeps the spectra (20 MB each) and reads a file again only when it has changed: 100 results took 1.1 s the
first time and 3 ms after that. The names and what was opened last are in `saved-results.json`. The name that people gave a
deleted file is forgotten.

**A file name is used once.** A new test does not get the file name of a deleted one that any JSON file in the app's folder
still mentions. Else the curves of the old test would count as made from the new one.

**A config that people changed after it was saved** stays usable, but does not say any more that its speeds were confirmed.
`own-configs.json` has a checksum of what the fans do with it: each fan that FanControl controls, its settings, and its curve
and temperatures in place of their names. So another order of the entries, 20 or 20.0, other names, hidden entries, and curves
that no fan uses change nothing, and neither do keys that are empty, zero or off, or a maximum of 100%, which version 285 of
FanControl does not have. A number before the checksum says how it was calculated. Nobody knows the answer for older entries,
and then neither "changed" nor "confirmed" is shown.

**If `own-configs.json` is damaged**, the next save keeps it as `own-configs (damaged).json` and begins a new one with what can
still be understood. If another program holds it, it is not written. It is read, and what is new is added, as soon as it is
free.

**Do the fans still match?** FanControl knows headers, not fans. Compared are the tested fans and the temperatures with a
limit, by identifier and name, fans in use that were not tested, and the RPM now against the RPM measured at the same
percentage: in the cooling test, or else in its sound test, which also has the slow speeds of an idle PC. Between two
measured percentages a straight line counts. Nothing is compared beyond the slowest and the fastest one, or next to a speed
at which the fan stood still. Four answers:

| Answer | When | What is offered |
|---|---|---|
| fits | every fan does, or people said that it is the same | what the pages offer anyway |
| cannot tell | a fan is not steady yet, shows no RPM, stands still, or runs at a percentage for which the tests have no RPM | nothing that saves, uses or continues, until people have answered. Going back to one's own config never waits |
| check | the RPM of a fan differs by more than it does from day to day, or people said that they changed it | only to look, and "Check the new speeds" |
| test | a tested fan or a temperature with a limit is missing, or a fan is new | only to look, and the way to a new test |

A new temperature, such as of a portable SSD, only gets a note: no curve watches it yet.

**Each fan keeps its answer** (`FansSeen`) until the connection to FanControl is new, as fans are seldom steady all at the
same time. A difference stays longer: until the window closes. After 60 s, or at once for a fan of which the tests have no
RPM, the page names the fans that could not be compared and asks "Are these still the same fans?". An RPM that differs counts
more than a Yes, and a No is the same as "check". Only people can answer this, no assistant. After a pause in the readings,
such as a sleep, everything but a difference is found out anew.

**A Yes is kept** in `saved-results.json` with the fan's identifier, its name, the time of the result at which people were
asked, and the time of the answer. It counts for the results between these two times: nobody asked about older ones, which
may be from other fans. A fan can be changed after any Yes. So after each start it only counts where the question would come
again, and that is after the 60 s in which a steady fan would have shown a difference. The page then says on which day people
said it. A No deletes it, and so does a difference from a result for which it counts. A No itself is not kept: the next start
compares and asks again.

**After "Check the new speeds"** the RPM of the part of the test in which the speeds were confirmed counts first. Older steps
and the sound test only count for a fan if they agree with it wherever both have a percentage. Else the warning came back at
each speed that the check did not have. If the older ones agree there but not with the fan of now at another speed, it may
have been changed before the check or after it, so the answer is "cannot tell".

**The two tests are compared as well**, without waiting for a fan. If the sound test has other RPM than the cooling test:

- It is the older one, and the speeds were confirmed: the curves can be used. A note says that the sound test seems to be from
  other fans, that other speeds can hum now, and to run it again.
- It is the newer one, nobody can tell, or the speeds are not confirmed: "check". If it is newer, the note says that the
  cooling test seems to be from before the fans were changed, and if nobody can tell, only that the two differ.

They differ if two percentages do, or the only one by more than 15%: one step of a real sound test was off by 11%. Which one
is newer (`sound_is_newer`): a cooling test is newer than the sound test that it names. Then the times inside both files
count, then the days in their names, and the times of the files only if both are from that day and a minute apart. People copy
their data folder, and then all files have the same time. So a cooling test has its own time since 0.1.2.

For a result that was measured in this window, nobody has to wait or to answer. But a fan or an RPM that differs counts there
too: people can change a fan while the PC sleeps and the window stays open. The same rule holds for the newest result, for a saved config,
and for what an assistant asks for.

**The tolerance is 10% of the RPM, and at least 70 RPM.** It comes from one PC: five fans that report their RPM, in 14
recordings (4 hours on three days), four cooling tests, five sound tests, and averages of five minutes from a month
before. So much was the same fan off at the same percentage, idle and under load:

| Compared with | Most |
|---|---|
| The cooling test, same percentage | 3.1% |
| The cooling test, between two percentages | 4.0% |
| The sound test, in which the other fans stand still | 5.2% above 600 RPM |
| The sound test, slow fans | 45 RPM: 430 instead of 380, which is 12% |
| Any of them, 12 to 20 s after the percentage changed | 11% |
| The same after 20 s | 3.2% |

One step of a sound test of the first versions was 11% off, so the cooling test counts first. No slower fan than 295 RPM was
measured. With this tolerance, none of the 140 000 comparisons in those recordings said "check", also with made-up dropouts
of 1 to 8 s to 0, 450 or 30 000 RPM. The recordings themselves had no dropouts. Of seven cooling tests and four sound tests
of these fans, no pair counts as two sets of fans.

**What it notices.** If the same fan is off by no more than here, one that differs by 17% at the percentage of now, or by
115 RPM if it is slow, is always noticed, and one that differs by less than 4% never. Of these fans, two pairs differ by
only 2 and 4%: nobody can tell them apart by their RPM. Another pair is within 3% at 80 and 100%, and 16% apart at 40%, so
it depends on the speed. A swap does not show either behind a splitter, where one fan reports for all, or if a fan reports
no RPM.

**Never from a short look** (`SteadyReadings`). A fan is compared once its percentage has stayed within 2 points for 30 s,
and all but two RPM of the last 20 s agree within 5%. One that stands still has to do so for all 30 s, and is only "check"
from 60% on: a fan that has stopped may not start by itself at slower speeds.

In 33 hours of normal use in November (one reading every 2 s, compared with what the same fans ran at in the same log), fans
that follow the CPU changed their speed 1 to 4 times a minute. From any moment on, they had an answer within 60 s in 80% of the
cases, and the other fans in 95%. No comparison said "check". With 20 s, and the RPM of the last 10 s, it would be 95% and 99%.
Then a wrong RPM of 6 s is enough for a false "check", so 20 s could only be used for "fits".

**Names.** Another name for the same identifier is "test", as a test cannot go on from such a result either. The sentence
says what to do if people only renamed it. A new temperature is worth a note if it would get a limit: of a CPU, GPU, RAM or
drive.

**A stopped check.** If a check is stopped before it has measured anything, the earlier result stays, with its confirmed
speeds, in the window and in its file. The same holds if the new speeds cannot be calculated. A round in which a part got too
hot counts as measured. Whenever the earlier result gives curves, confirmed or not, the page says that they are still there,
and its main button leads back to them. For unconfirmed ones it says what is missing. It promises none if the speeds of an
unconfirmed result could not be calculated, as the curves could then be missing too.

**A GPU that came after the test.** Curves wait until Windows has told whether there is a separate GPU, and cannot be saved
or used before that. Each of the two steps of this look ends after about 20 seconds at most, also if a graphics driver hangs.
Going back to one's own config does not wait.

**Interfaces.**

```python
# ui/library.py
type Kind = Literal["sound", "cooling", "curves"]

@dataclass(frozen=True)
class SavedEntry:
    key: str                          # the file's name; for curves, the path of the config
    kind: Kind
    made: datetime
    name: str                         # what people called it; empty if nothing
    fans: tuple[tuple[str, str], ...]  # identifier and name
    limits: Mapping[str, float]       # by temperature; empty for a sound test
    finished: bool
    checked: bool                     # the speeds were confirmed together
    sound: str = ""                   # keys of what it belongs to; empty if nobody knows
    cooling: str = ""
    changed: bool = False             # somebody has changed a config since it was saved

class Library(Protocol):              # any thread; raises OSError or ValueError
    def entries(self) -> Sequence[SavedEntry]: ...      # skips what cannot be read
    def open_sound(self, key: str) -> SavedResult: ...
    def open_cooling(self, key: str) -> SavedCooling: ...
    def rename(self, key: str, name: str) -> None: ...  # empty: no name
    # Sound, cooling. Both empty: the newest. One empty: there is none, or nobody knows it.
    def opened(self) -> tuple[str, str]: ...            # both empty too if a file is gone
    def remember_opened(self, sound: str, cooling: str) -> None: ...
    def same_fans(self) -> Mapping[FanKey, SameFan]: ...     # of which people said so
    def remember_same_fans(self, fans: Collection[FanKey], result: datetime) -> None: ...
    def forget_same_fans(self, fans: Collection[FanKey]) -> None: ...

def sound_is_newer(cooling: SavedCooling, sound: SavedResult) -> bool | None: ...  # None: nobody can tell

# ui/fit.py
type FanKey = tuple[str, str]         # identifier and name

@dataclass(frozen=True)
class SameFan:                        # a Yes
    result: datetime                  # when the result was made at which people were asked
    said: datetime

@dataclass(frozen=True)
class FanFit:
    identifier: str
    name: str
    answer: Literal["fits", "cannot-tell", "check"]
    why: str = ""
    waits: bool = True                # False: no use in waiting, as the tests have no RPM of it
    said: datetime | None = None      # it only fits because people said so then

@dataclass(frozen=True)
class Fit:
    answer: Literal["fits", "cannot-tell", "check", "test"]
    why: tuple[str, ...] = ()         # sentences for people
    fans: tuple[FanFit, ...] = ()
    notes: tuple[str, ...] = ()       # sentences, also with "fits"

def fit_of(result: CoolingResult, fans: Sequence[Fan],
           temperatures: Sequence[Temperature], readings: Readings,
           sound: Profile | None = None, sound_is_newer: bool | None = None) -> Fit: ...

class FansSeen:                       # one for each result
    def add(self, fit: Fit, now: float, began: float | None) -> None: ...  # SteadyReadings.began
    def connected_anew(self) -> None: ...
    def say_changed(self, fans: Collection[FanKey]) -> None: ...
    def fit(self, same: Mapping[FanKey, datetime] | None = None) -> Fit: ...  # same: from said_the_same
    def to_ask(self, same: Mapping[FanKey, datetime] | None = None) -> tuple[FanFit, ...]: ...

def said_the_same(answers: Mapping[FanKey, SameFan],  # those that count for a result from then
                  made: datetime | None) -> Mapping[FanKey, datetime]: ...
def disproved(answers: Mapping[FanKey, SameFan],      # those that are wrong by this fit
              made: datetime | None, fit: Fit) -> frozenset[FanKey]: ...

class SteadyReadings:                 # one for each connection
    def add(self, readings: Readings, now: float) -> None: ...  # every one, once a second
    def latest(self) -> Readings: ...  # for fit_of; percent is None until a fan is steady
    began: float | None               # since when they have come without a pause

# CoolingResult gets sound_file: str = "" and measured: str = "", when it was saved last
# SavedCooling gets saved: datetime | None = None
# OwnConfigs.remember(saved, own, sound="", cooling=""), and made_from(saved) -> tuple[str, str]
# OwnConfigs.is_changed(saved) -> bool | None: None if nobody knows
```

Not part of this: deleting entries, separate setups of a PC, and comparing two results.

### 9.26 Fewer cards in FanControl **[owner, 2027-01-01]**

**Why.** FanControl shows a card for every curve and every custom sensor, and has no folders. A config with new curves for six
fans had 117 curves and 27 sensors, and 14 of the curves drove nothing any more.

**Hidden** (`IsHidden`) are all new sensors, and all new curves that no fan has itself. What is hidden is not compared
(`checksum.py`), and it does not count as a change of the config while curves are on the page.

**Left out** are curves of the earlier config that nothing uses after the change (`curves/unused.py`). Used is what any fan
has, also one that is off, hidden or set by hand, what anything else in the config names, such as a tray icon, and every
curve that these are made of. If a curve has an unknown kind, or a reference an unknown form, all of them stay: a fan whose
curve is missing would be worse than a card too many.

**Sensors** of the earlier config stay, as people may have made them for other uses. Only those go that nothing uses and
that the app has added for sure: `own-configs.json` has a list of them since 0.1.3. Without it, as in configs of 0.1.2,
nobody can tell them from the user's.

**Names** only have to differ from what stays, so new curves for a config of the app get the same names again.

**Shared curves** (`curves/fewer.py`, only in the export, so the app goes on naming each part). Parts of a fan with the same
points, response times and hysteresis get one curve on the hottest of them, and fans with the same curve share it. Points on
a line are left out first, as they make equal curves look different. A "hottest" sensor is a card too, so the groups are
chosen for the fewest cards in all, and a sensor that saves no more than itself is not made. An exact solver found nothing
better for the real result. There, 102 curves and 28 sensors become 65 and 32.

**Joined curves.** Of each fan, the curves for one part (`GraphCurve.part` and the same device, such as all cores of a CPU)
become one on the hottest of its sensors, with the speed of the fastest at each temperature. So at the same temperatures no
fan is slower than before. They are joined only if
- their sensors are of one device. These get warm together. Two drives don't: one can be warm while the other is cool, and
  would get the faster curve of it. With joined drives, one of 93 simulated PCs was 4.3 dB louder in a game to save 2 cards;
- they have the same end, response times and hysteresis. So a part with another limit stays apart, and so do averaged and raw
  sensors;
- they reach 100% within 0.5 °C of each other. That differs where a fan jumps over a humming range just below full speed.
  At steady temperatures, 100% then comes up to 0.5 °C sooner, never later;
- the fan gets no faster at the temperatures that the plan expects under full load, nor up to 5 °C above them. Else a hot
  sensor gets the faster curve of a cool one, and the speeds are not those of the check any more. A sensor whose
  expected temperature isn't known joins none. `GraphCurve.measures` names the sensors, also behind an average that the
  config already has;
- it saves cards.

The real result then needs 49 curves and 26 sensors, 75 cards instead of 130. The two checks ask for the same speeds as
before, so a confirmed result stays confirmed.

A limit for how much faster a joined curve may be at any temperature was counted too, instead of the rule about devices. With
10 points the real result needs 83 cards and with 30 points 78, and it still joined two drives from 7 points on.

One average of the hottest sensor instead of an average for each would save about 20 more. That is not done: it is louder
when single cores jump, and FanControl had a fault with such chains after a restart
(Rem0o/FanControl.Releases issue 1023, closed).

What differs is the hysteresis. Without it, all speeds are the same. With it, the group waits as one part does: it may run
at the speed for up to 2 °C less than its hottest part has, where another part's own curve could have been further. Once the
hottest part has cooled down far enough, the speed goes to what the group needs now. In tests
with random moving temperatures, 100% never came later. In 5.7 hours of
recorded temperatures, 0.65% of the speeds differed by more than one point, three times in all, for at most 150 s, and
then the fans ran slower.

In a closed loop, 93 random simulated PCs went through 8 situations each, with the export of 0.1.2 and with this one: 42.9
cards became 30.1 on average. No part got more than 0.07 °C hotter at its peak. On average the fans were at most 0.02 dB
louder in any situation, and the worst PC was 0.95 dB louder, under full load with all parts 5 °C warmer than in the test.

**Not done.** Curves that are the same after a shift, as for RAM with a limit of 65 and an SSD with 70 °C: FanControl has a
sensor that adds an offset, but its documentation does not say what it does when its source is missing, and it would save
about 4 more cards.

**Checked** with the 11 simulated PCs with fans, each with its own config, with unused curves in it, and with a config of 0.1.2:
all 32 295 speeds were the same as with the export of 0.1.2, with all temperatures alike and with each one alone warmer. None
of these PCs has curves that join. The tests therefore also have one of the 93 random PCs, with a sensor for each core
(`tests/data/many-cores.json`): 52 cards become 32.

### 9.27 What the check hears, live **[owner, 2027-01-02]**

**Why.** The check of the microphone's position took a minute or two with nothing to see but a title.

**Shown** on the Microphone page and at the start of the sound test, until the first speed is recorded: the phases, the time
left, the live spectrum with both recordings in it, and a line each for fans, airflow, background and recording.

**Honest.** Before the background is recorded, the fans are only "audible" if they are louder than in the two seconds before
the test began, as the background is no louder than those. A low rumble "may be air on the microphone, or a sound of the
room". Once `judge_place` has spoken, the lines are its findings and nothing else (`measure/so_far.py`).

**Names of tones** (`dsp/lasting.py`). The five strongest of each look changed 24 to 50 times in 10 seconds beside a real PC,
as noise decides which weak peaks are found. Now a tone needs most looks over about 4 seconds of sound, and keeps its name
until it is gone for 2. The lines count only such tones.

**Out of the way.** The test only adds to its progress what it has recorded anyway (`SoFar`). Listening along happens once a
second on the thread of the live spectrum (`ui/checking.py`). A screen reader gets changes every 8 seconds at most, and the
result at once.

### 9.28 Position first, then record **[owner, 2027-01-02]**

**Why.** The owner had a measurement microphone in the air of a fan, started the check, read what it heard, and moved the
microphone while the check was running. It judged the recording from before: "not good enough". Now people position the
microphone while the fans run, and only then the app records and judges.

**The order stays: full speed, then stopped.** Full speed comes first as it also cools the PC, which takes longer than people
need to position a microphone. Nothing is added, and no fan changes its speed once more than before.

| Step | Typical time | The page |
| --- | --- | --- |
| Countdown, fans as usual | 5 s, **listens now** | "Starting in 5 seconds. Please stay quiet." |
| Fans speed up | 7.5 s | "Position the microphone. Move it now if you like." |
| **Live:** the microphone is positioned, the first 2.5 s only "Listening to the fans." | 3 s if good, 20 s if not, from when it is still | What it hears, a bar, one sentence, "Recording starts in 12 s", **Check this position** |
| Fans are recorded | 8 s | "Recording the fans. Leave the microphone where it is now." |
| The rest of the cooling, **still listening** | until 45 s after the start of full speed, 90 s on a warm PC | "Cooling your PC. Leave the microphone where it is now." |
| Fans stop | 20 s | "Selected fans stopped. Leave the microphone where it is now." |
| Background is recorded | 10 s | the same |
| **In all** | **80 s, and 125 s on a warm PC, as before** | |

**What the bar compares with before the fans have stopped.** The sound of the countdown, when the fans ran as the user's own
curves set them. The background is no louder than that, so the fans stand out from it by **at least** what the bar shows. The
real recordings of November say how much that is worth: where the fans are 23 dB above the background, the bar shows at least
19 if they ran at 25 to 40% before, 13 at 55%, and 6 at 75%. So a good place is often known at once, and "too quiet" never is:
the page then says that it is known once the fans have stopped. A rumble in gusts that the countdown did not have is air.
Stopping the fans first would show the real value, but costs every PC one more change of the fans (about 35 s and the noise).

**It goes on by itself.** A place is good if the fans stand out by 15 dB, nothing is too loud, and no air is heard. Then 3 s
without a change are enough. Otherwise it is 20 s: people read what it hears, get up and go to the PC **[owner]**, and a webcam
may have to stay where it is. The page counts them down, and a change starts them again. With 7.5 s before and 8 s after, this
fits into the 45 s that a PC typically cools anyway. The fans stop by the same rule as before, once no temperature has fallen in the last 15 s, and not sooner than without
this section. So the readings of the last 15 s are kept while people position the microphone and while the fans are recorded, as a
program may have warmed the PC meanwhile. A PC that cools at once takes up to 5 s more in a place that isn't good. If the sound
never keeps still, as often in strong air, it goes on after 45 s.

The first sentence about the position comes after 2.5 s of sound, as gusts come and go. After only 1 s, 6 to 14 of 20 simulated
places in moving air were called good for a moment. Now it is 1 to 9. In strong air the recording never started as in a good place,
in medium air in 1 and 2 of 20 cases, and in weak air in 4 and 9. The air is judged again once the fans have stopped, and that
found it in all of them.

**Weak air after all.** If the recording began as in a good place and the guide says "Air is blowing" while the PC cools, the live
part comes back once, with 20 s to move the microphone and its own sentence: "The microphone picked up moving air, so the fans are
recorded again." The 20 s also hold if the place looks good meanwhile, as a lull is enough for that. Only after the microphone
was moved are 3 s enough again, and the button records at once. Going back for air doesn't count as a move. The second recording
counts, with or without air. It matters most in a sound test, where air is only a note afterwards. Of 48 simulated places in
weak air (-65 dB per Hz, gusts of 5 dB) 29 were recorded as good. All 29 were sent back if the PC took its time to cool, and 20
if it was cool at once. None of 98 and 122 such recordings without air was.

**No sound at all** is said from the beginning if the countdown was silent, and not "Closer to the PC is better". The microphone
can still be switched on until the recording.

**Moved** means: in most of six octaves from 100 Hz to 6.4 kHz the quieter moments of 2 s differ by 4 dB or more from those
before, or the lowest pitches by 10 dB, as when the microphone leaves the air. The quieter moments, because a voice, a door or
a knock only adds sound and leaves gaps. At least 75% of that has to come within 2 s, as noise suppression and a PC that gets
warmer take longer. Where air blows before and after, it takes three times as much. A change in the recording has to be there
for 3 more seconds. It is no move if another fan changed its speed meanwhile. While one runs otherwise than in the recording,
nothing counts, and the comparison begins again once it is back. The page never claims a move: "The sound changed, as if the
microphone was moved."

`tests/placement_rates.py 16 moves` measures it with simulated places, a desk microphone and a headset (2027-01-02, moved in
the recording or within 12 s after it):

| What happens | Called a move |
| --- | --- |
| 3 dB nearer | 0% |
| 4.5 dB, 6 dB or 10 dB nearer, 6 dB further away | 100%, and 88% at 6 dB without the sounds of a hand |
| Into air, out of air | 100%, 81 to 100% |
| Nothing, a door, knocks, somebody talks, a PC that gets 3 dB louder | 0% |
| Somebody speaks for 10 s without a gap beside a microphone far from the PC | 25 to 31% |
| Air that blows all the time: a rumble of -65, -55 or -45 dB per Hz, with gusts of 5 to 6 dB (standard deviation) | 0% |
| Noise suppression that takes 12 or 20 dB in 1 to 8 s | 0% |

The move, the air, the voice and the noise suppression are simulated. No real microphone was moved for this.

**After a move** the live part comes back, with that sentence, and then it records again. This also goes for the rest of the
cooling. After the third time it keeps the last complete recording and says: "The sound kept changing, so the last recording
counts. If you have moved the microphone since, check the position again." Once the fans stop, a move can't be heard any
more, as everything gets quieter. What was recorded while the sound kept changing is not offered to the next sound test, which
then checks the position itself.

**If the place is not usable** the guide of 9.10 comes, with the real background. It also goes on by itself now, once the place is
good and the microphone has been still for 3 s. Then the fans and the background are recorded as before. If the sound changes in
that recording, a press before it still counts: it records again after 3 s without a change, in any place, and "Continue anyway"
stays said.

| Meanwhile | What happens |
| --- | --- |
| Stop, or the app closes | The fans are restored at once, as in any other step. |
| A part gets too hot | As at full speed everywhere else: FanControl's connection ends the test and restores the fans. |
| The PC is warm at the start | Nothing new: the fans only stop once no temperature falls any more, or after 2 minutes. |
| Microphone unplugged | The test ends, restores the fans and says so. In the countdown already, before any fan changes. |
| PC sleeps, FanControl hangs | As before. |
| The sound never keeps still | At most 3 times 45 s of live listening, then the guide for 10 minutes less that time. |
| The position is the same as in the last check | No live part: the background alone, as before. If the sound shows a move, all of it. |
| Nobody can press anything (no window) | No live part. |

**What stays:** `judge_place` and its limits, the cooling rule, the heat limits, and what a sound test measures. "The
microphone fades out steady sounds" is also found if it fades during the live part, before the recording. Such a fade is fastest as
it begins. If the level holds first and falls later, somebody moved the microphone away.

## 10. Changes from the idea document

| Idea document | Here | Why |
| --- | --- | --- |
| LibreHardwareMonitor through pythonnet, admin rights, FanControl closed | FanControl stays running and is driven | Section 3 |
| Any narrow peak over 6-8 dB is a resonance | A fan tone must follow fan speed, and stand out from neighbouring speeds | The simple rule fired on every recording |
| No temperature recorded | A cooling test | Needed to know what speed a temperature needs |
| Maximise airflow per dBA | Quietest within temperature limits | Owner's choice |
| Python 3.12+ (repository set to 3.15) | 3.14 | Dear PyGui |
| Restore through `atexit` and signals | A guard inside FanControl plus a watchdog process | `atexit` does not run when a process is killed |
| No packaging described | Portable PyInstaller zip | Owner's choice |

## 11. Left to the builder

Function and file names inside the modules, block sizes and buffering, the steadiness measure, colours and layout of
the window, and test tooling. Before publishing, the owner needs to choose a licence.
