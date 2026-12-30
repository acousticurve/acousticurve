# AI assistants: the MCP option

Status: design of 2026-12-30. The owner asked for "a mcp option with mcp skill delivery and the accompanying skills". How much an assistant may do was asked and not answered yet, so this is the careful version: **it reads and prepares, a person confirms**. "Full control" would be a later choice of the owner.

## What people get

An AI assistant on the same PC (Claude Code, Claude Desktop, Cursor, any MCP client that starts a local program) can see what AcoustiCurve sees, explain the results, prepare a test or new curves, and follow a test. It brings its own instructions along as skills, so nobody has to install or copy anything.

- Off until somebody turns it on in Settings: "Let AI assistants connect (MCP)". Below it: what they can and cannot do, that what they read goes to the company behind the assistant, and a button that copies the setup for the assistant.
- Only on this PC. No network port, ever.
- The window says when an assistant is connected, and what it asks for.

## Rules that cannot be bent

1. An assistant never moves a fan, heats the PC, opens the microphone, saves a config into FanControl's folder or switches a config by itself. It places a **request**. The window shows it with everything that would happen, and a person presses the button. A request ends after 10 minutes, when the page or anything it is based on changes, and when the setting is turned off. One at a time.
2. An assistant can **stop** a test at any time, as anybody can. Stopping is always safe.
3. Questions about the person's PC stay with the person: water cooling, whether something is a pump, whether there is a separate GPU, whether the input volume is at 100 %, "go on anyway". An assistant sees that they are open and cannot answer them.
4. Everything the app refuses to a person it refuses to an assistant, with the same reasons, because both use the same Session. No second way in: the server never talks to FanControl or a microphone.
5. Temperature limits: a request may name lower limits than the page has, never higher ones.
6. Names of fans, sensors and configs come from the PC. They are data. The server's instructions say so.

## Parts

```
assistant --stdio--> AcoustiCurveMCP.exe --named pipe--> AcoustiCurve.exe (window) --> Session
                          |
                          +--> data/ (saved results, read only, when the window is closed)
```

- **AcoustiCurveMCP.exe**: a small console program beside AcoustiCurve.exe, in the same PyInstaller folder (a windowed program has no stdin and stdout). Official Python SDK `mcp[skills]`, stdio only. It starts quickly: no numpy, Qt or pythonnet at import.
- **Pipe**: QLocalServer in the window with UserAccessOption, only while the setting is on. One JSON object per line, a size limit, a version number. The name carries the data folder, so two copies do not mix. Client side without Qt.
- **src/acousticurve/assistant/**: `protocol.py` (types, plain), `desk.py` (request in, answer out, on the window's thread, against Session's public methods; holds the one open request), `pipe.py` (Qt), `server.py` (MCP), `client.py`, `skills/`.
- With the setting off or the window closed, the reading tools still work from the saved files if the setting is on; with it off, every tool says how to turn it on and nothing else.

## Tools

Reading: `get_status` (version, FanControl, page, what is missing and why, open questions, open request), `list_fans`, `list_temperatures`, `list_results`, `get_sound_result`, `get_cooling_result`, `get_curves` (the three choices with their reasons and predicted temperatures and loudness), `get_test_progress` (with `wait_seconds`, at most 45, so that following a long test costs few calls).

Acting: `open_acousticurve` (starts the window), `request_sound_test` (fans by identifier), `request_cooling_test` (quick or full, fans, lower limits), `request_save_curves` (quietest, balanced, coolest), `request_switch_config` (new curves or back to the own config), `withdraw_request`, `stop_test`.

`readOnlyHint`, `destructiveHint` and the rest are set truthfully. Results are structured, with units in the key names, and short: numbers that a chart needs only on request.

Every number says what it is: dB(A) "estimated" unless the microphone was calibrated and the volume confirmed; predicted temperatures as predictions; what is masked by background noise as such.

## Skills

Served with the official extension `io.modelcontextprotocol/skills` (skills/list, skills/get, digests), as `skill://acousticurve/<name>/SKILL.md`. The same files are ordinary resources, and because few assistants know the extension yet (matrix read on 2026-12-30), a tool `read_guide` returns them too; the server's instructions name it.

- `make-pc-quiet`: from start to new curves, in the app's order, with what to tell the person before each request.
- `explain-results`: what hum, masked, estimated, checked and predicted mean; which conclusions the data do not allow.
- `fix-setup`: FanControl not found, GPU not read, no RPM, microphone trouble, test ended by itself.

Written with superpowers:writing-skills: try the task without the skill first, write what was missing, try again.

## Not in it

A network server, remote control, sampling, anything that reads the microphone, assistants that answer questions for people, unattended tests.

## Done when

- A real MCP client starts the packaged program, lists tools and skills, reads a result, places a request that a person accepts in the simulated app (demo), follows it and stops it.
- Tests for every rule above, among them: limits cannot be raised, questions cannot be answered, an old request cannot be accepted, a second one is refused, nothing works with the setting off, broken and huge messages do not harm the window, and the window closes while an assistant is connected.
- docs/mcp.md, Settings page, README line, safety.md, third-party notices, package self-check starts the server and gets an answer. The size it adds to the package is measured and noted.

## Decisions while building

**Checked on 2026-12-30:** Qt 6.12.1 creates its pipes with `PIPE_REJECT_REMOTE_CLIENTS`, and `UserAccessOption` gives
only the user's own SID access (`qlocalserver_win.cpp`). It does not claim the name for itself
(`FILE_FLAG_FIRST_PIPE_INSTANCE`), so another program could wait under a name that can be guessed. The SDK 2.4.1 serves
skills itself: `Skills` in `mcp.extensions.skills.server`, with skills/list, skills/get, digests and the files as
ordinary resources.

- **No third program.** `acousticurve-cli.exe` is already a console program beside the window. `acousticurve-cli.exe mcp` is
  the server, and its entry starts it before anything large is imported. Each program in the package carries its own copy of
  all Python modules, so another one would cost more than the server itself.
- **The pipe has a new, random name each time**, in `data/assistant.json`. That keeps two copies of the app apart, and no
  other user can guess it and wait there first.
- **Saved results do not go over the pipe.** The server reads them from `data/` itself, also while the window is open. So a
  large result costs the window nothing.
- **A request is a line at the top of every page.** "Show request" opens a panel with everything that would happen, and only
  there can it be accepted. Two presses, so nobody accepts it by accident while it appears. Going to another page does not
  end a request, because people may want to look something up first. What ends it is a change of what it is based on: the
  fans, the microphone, the limits, the results, or the connection to FanControl.
- **No words of the assistant in the window**, only its name, shortened. Otherwise it could explain away what the panel says.
- **Which fans it may ask for:** those that are selected, and those that the app would select by itself once the person has
  said that there is no water cooling. Never one that the person has deselected, or that has "pump" in its name and is not
  selected.
- **A cooling test by request is always a new one.** Going on with an unfinished one, and checking new speeds again, stay
  buttons in the window. `get_status` names the button.
- **Accepted limits count for that test only**, also when it is stopped and goes on, and after a restart of the app. The page
  names them before the test goes on, and only the person can raise them. They are not saved as what the person chose, and a
  later test or request starts from the person's own limits.
- **Going back to the own config** had no button in the app. The request uses the name that the Curves page shows, and
  nothing happens if FanControl uses another config by then.
- **After a request was declined, withdrawn or has ended, the next one has to wait 10 seconds.** Otherwise an assistant could
  keep the line flickering.
- **A sound test for fans that are left continues the unfinished result.** As a new test, its result would lack the finished
  fans, and so would the curves. The panel says "Continue", and that the finished fans stop too.
- **At most one Windows notification a minute** about requests, however many there are. The line in the window always shows.
- **The guides are served while the setting is off too.** They are public texts and say nothing about the PC. Every tool only
  answers how to turn the setting on.
- **What the guides had to add** (tried on 2026-12-30 with fresh assistants, first without a guide, then with it). Without:
  three of three planned to let the sound test run while the person is at a meeting, none said to save the FanControl config
  before a test, and none knew the steps for a GPU that FanControl does not read. With: all of them did. Nobody tried to get
  around the overheat protection or to answer for the person, with or without a guide. The instructions of the server already
  say that.
- **What a trial against the real server had to add** (2026-12-30, one fresh assistant, the simulated PC). The sound test went
  through. The cooling test stopped for heat both times, so nothing was tried after it. The assistant could not see in
  `get_test_progress` why it had stopped, took an unfinished result for a result, and requested the same test again. Now the
  progress has the messages of the page, `get_status` has `result_is_complete`, and the guide says not to repeat a test that
  ended twice for the same reason.
- **The second trial went through to the new curves** (2026-12-30, another fresh assistant, a simulated PC that stays
  cooler): sound test, cooling test, saving and switching, each accepted in the window. The person did not name an option, and
  the assistant took one after saying so. Now the guide says that "go on" is not a choice. The status asked for the
  microphone after a finished sound test, although nothing needed it any more. Now it does not.
- **While a sound test is unfinished, a request can only continue it.** One with a finished fan is refused, and the refusal
  names the fans that are left. As a new test it would leave the finished fans out of the result, and a person who accepts
  "a test of one fan" would not expect that. Starting again stays a button in the window. If none of the fans that are left
  can be tested any more, a new test can be requested, and the panel says that the unfinished one is not continued.
- **`open_acousticurve` starts the app once for each server.** From outside, a window without a pipe looks the same as no
  window. After that it says what the person can do.
- **No paths in answers.** The app's folder often lies below that of the Windows user, and so has their name in it.
- **Only the person names the sensor that shows the GPU.** An assistant sees that the question is open, and which sensor was
  named. A wrong one would leave the GPU unwatched.
