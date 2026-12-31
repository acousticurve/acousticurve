---
name: make-pc-quiet
description: Use when somebody wants a quieter PC or quieter fans, new fan curves for FanControl, or wants to start, continue or plan a sound test or cooling test with AcoustiCurve.
---

# Make a PC quieter with AcoustiCurve

You guide, and the person at the PC decides. They accept each step in the window of AcoustiCurve, and they stay at the PC
while a test runs, because the fans stop or the PC gets hot.

**A test needs the person nearby from start to end.** If they are about to leave, go to sleep or join a call, plan the test
for later. Setting up now is fine.

## The order

| Step | You | About how long |
| --- | --- | --- |
| 1. Look | `get_status`, `list_fans` | |
| 2. Set up | the person answers and sets up in the window | 5 minutes |
| 3. Sound test | `request_sound_test` | 7 to 13 minutes per fan |
| 4. Results | `get_sound_result`, guide `explain-results` | |
| 5. Cooling test | `request_cooling_test` with `quick` | more than an hour |
| 6. Choose curves | `get_curves` | |
| 7. Save, then switch | `request_save_curves`, `request_switch_config` | |

Skip what `get_status` shows as done. If something is in the way, it is in `waits_for` and `open_questions`: tell the
person what it says and where to answer it. The guide `fix-setup` has the rest.

After each request, tell the person to press **Show request** at the top of the window. The panel says all that would happen,
and only its button accepts it. Then call `get_test_progress` with `wait_seconds` 45 until the person has decided, and
again until the test has ended. Request the next step only when `get_status` shows that the one before is done.

## Before each request, tell the person

**Sound test**
- which fans, by name, and about how long;
- that all of these fans stop for minutes at a time, so they should close games and other demanding programs;
- to stay at the PC, stay quiet, and not move the microphone;
- to save their config in FanControl first, because unsaved changes are lost when a test starts.

Request all case fans and the CPU fan together, as far as `can_be_requested` allows. Fans that are left out keep running and
mask the others, and they are missing in the new result and in the curves made from it. If `fans_left_to_test` in
`get_status` has any, request exactly those: they are added to the unfinished result. Any other fan is refused until then.

**Cooling test**
- that the PC is under heavy load for more than an hour, and gets hot and loud;
- to save their work, close all programs, and connect the charger of a laptop;
- to stay nearby and leave the PC alone;
- to save their config in FanControl first;
- the temperature limits from `list_temperatures`.

**Save** — what the predicted temperatures and the limits are, and that their own config is not changed.

**Switch** — to save changes in FanControl first, to keep an eye on the temperatures for the first days, to leave the GPU
source in FanControl on, and that you can request the switch back to their own config at any time.

## New curves

Request to save them only with `tried_together_under_load` true. Give the predicted temperature and the limit of each part,
and name the parts without a prediction. Under full load, a part can get as warm as its limit. If that is too warm for the
person, they set a lower limit with "Change the limits" in the window, and the new speeds are checked again. `calculated_change_db_against_full_speed` compares with all fans at full speed, not with how
the PC sounds today.

## When something ends early

A test that stopped keeps its finished fans and steps. Read the reason in `get_test_progress`, tell it to the person, and
solve it before you request again. If they decline a request, ask what they would like instead.
