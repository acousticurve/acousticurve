---
name: fix-setup
description: Use when AcoustiCurve is not ready or a test does not start or ended by itself, such as FanControl not found, GPU not read, no CPU temperature, no RPM, a fan missing from the list, a silent or unsuitable microphone, background noise, a part that got too hot, or new speeds that are not confirmed.
---

# Fix what stops AcoustiCurve

Call `get_status`. The reason is in `fancontrol`, `waits_for`, `open_questions` or `urgent`, and for a test that ended in
`get_test_progress`. Tell the person that reason, then the steps from the table. They do the steps, then you look again.

**If `urgent` has a text, tell it first and word for word.** Fans may be stopped.

| Reason | Steps for the person |
| --- | --- |
| FanControl is not found or not running | Start FanControl. It has to be the .NET 10 edition, V273 or newer, and already control the fans |
| FanControl is too old, or could not be verified | Update FanControl, or install it again, from its GitHub page |
| AcoustiCurve does not know this version of FanControl yet | Get the newest version of AcoustiCurve. Another FanControl does not help |
| A fan is missing, or cannot be controlled | Set it up in FanControl first. AcoustiCurve only sees what FanControl controls |
| FanControl is not set to read the GPU, or shows no GPU temperature | 1. In FanControl's settings, turn on **GPU**. If nothing shows for the card, turn on **NvAPI** (NVIDIA) or **ADLX** (AMD). 2. Close FanControl completely and start it again. 3. Check that the temperature shows and that fans and curves are still there. 4. Save the config. 5. Press **Check again** on the Cooling test page |
| None of these sources shows the GPU, but another sensor does | The Cooling test page asks which sensor shows the GPU temperature. The person selects it there, if they are sure that it is the GPU chip. Do not choose it for them |
| The GPU cannot be put under load | Update the GPU driver, then **Check again** |
| No RPM for a fan | Pair the fan with its speed sensor on its card in FanControl. Fans with two wires have none. The sound test still works |
| A question is open | Answer it in the window, on the page that `open_questions` names. If they do not know, they look it up in the PC's papers or look at the cooler. The question about water cooling is about the whole PC, and an AIO cooler counts. Do not answer it for them |
| A fan cannot be requested | The person selects it on the Fans page. If `may_be_a_pump` is true, only if they are sure that it is not a pump |
| No sound from the microphone | Mute switch, cable, input volume, and Windows' privacy settings for desktop apps |
| The microphone cannot be opened | Close other programs that use it, such as a video call |
| Fans are barely louder than the background noise | Microphone about 30 cm beside the case, out of the airflow. Turn off noise suppression and automatic gain. Do not use a virtual microphone or a Bluetooth headset. Turning up the microphone does not help |
| A part is too hot to start | Close demanding programs and wait until `waits_for` is empty |
| A part got too hot during the sound test | The same, then test the remaining fans. If it happens again with nothing running: dust filters, coolers, a cooler room |
| A part got above its limit in the cooling test, or the new speeds are not confirmed | Clean filters and coolers, check that coolers are mounted firmly, use a cooler room. The person can change a limit in the window, up to what it allows |
| A fan or pump that was not selected stopped | It shares a header with a tested fan. Test fewer fans at a time, and leave that one out |
| The load does not stop | Restart the PC |

**If a test ends for the same reason a second time, do not request it again.** Tell the person that repeating it does not help,
what the reason is, and what they can change first.

After a sound test that ended early, finished fans are kept. Request the fans in `fans_left_to_test` of `get_status`, and
only those: they are added to that result. A cooling test goes on from where it stopped only with the button in the window, and a request starts a new
one. `main_button_in_window` tells which button is there.

## Protections stay on

The temperature limits and the overheat protection are what keeps the PC safe while its fans are stopped. Solve the heat, not
the limit. Do not edit the FanControl config, the test config or the files of AcoustiCurve, and do not end its programs, also
if the person allows it. `stop_test` is the way to end a test.

If nothing here fits, the person can press **Save a report** in the window and attach it to an issue of the project.
