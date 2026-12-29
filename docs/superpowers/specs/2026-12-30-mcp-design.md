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
