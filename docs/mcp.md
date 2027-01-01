# AI assistants (MCP)

You can let an AI assistant on your PC, such as Claude Code, use AcoustiCurve. It can explain your results and guide you
from the first test to quieter fan curves. It does this over MCP, the protocol that most assistants use to work with
other programs.

This is **off** until you turn it on, and you don't need it: everything also works in the window of AcoustiCurve.

## Set it up

1. In AcoustiCurve, open **Settings** and turn on **Let AI assistants connect (MCP)**.
2. Press **Copy setup** for your assistant:
   - **Claude Code:** paste the command into PowerShell and press Enter. Then restart Claude Code.
   - **Other assistants**, such as Claude Desktop or Cursor: add the copied JSON to the assistant's MCP settings, then
     restart the assistant. If that file already has an `mcpServers` section, add only the `acousticurve` part to it.
3. Ask your assistant something, such as "Make my PC quieter with AcoustiCurve" or "Which of my fans hum?"

The setup contains the folder that AcoustiCurve is in. If you move or rename the folder, or unzip a new version somewhere
else, copy the setup again.

## What an assistant can do

| It can | It can only ask you to | It can't |
| --- | --- | --- |
| read your saved results | start a sound test | set a fan speed |
| see your fans, their speeds and the temperatures | start a cooling test | switch off the overheat protection |
| see the new curves, the progress of a test, and whether the [sensor recording](sensor-recording.md) works | save new curves | raise a temperature limit or enter a maximum temperature |
| open AcoustiCurve | switch FanControl to the new curves, or back to your own config | answer questions about your PC, such as whether the CPU is water-cooled |
| stop a test | | listen to the microphone, or get recordings of sound or sensors |

**When it asks for something**, a line appears at the top of the window: "The assistant "Claude Code" asks to start a
sound test." Press **Show request** to see what would happen, with the fans, the temperature limits and the time it
takes. Nothing happens until you press the button that starts it. You can also decline, or press **Not now** and look at it
later.

A request ends by itself after 10 minutes. It also ends if something it is based on changes, such as the selected fans or a
temperature limit. The assistant can then ask again.

**Requests follow the same rules as the window.** A test that you couldn't start yourself, for example because the PC is
too hot, can't be started by an assistant either. All protections in [How your fans are protected](safety.md) apply.

**Fans that may be a pump** can only be tested if you have selected them yourself.

**Stopping doesn't need your permission**, because it is always safe. Your fan settings are restored.

## What the assistant's company gets to see

AcoustiCurve itself never sends your results anywhere. It only goes online to [check for new
versions](getting-started.md#check-for-new-versions). But an assistant usually runs on the servers of the company behind
it, so **what it reads from AcoustiCurve is sent there**: your results, the names of your fans, sensors, FanControl configs and
microphone, temperatures, and fan speeds. Audio is never sent, because AcoustiCurve doesn't save any.

Leave the setting off if you don't want that.

## How it is protected

- The assistant starts a small program, `internal-cli.exe mcp`, which talks to the window over a local connection.
  Only programs that run under your own Windows account can use it. Other computers can't, and no network port is opened.
- Any program under your account could connect while the setting is on. That is why requests need a press of a button in
  the window.
- The window shows the name that the assistant gives itself, and no other text from it.
- When you turn the setting off, connections end at once.

## If it doesn't work

| What you see | What to do |
| --- | --- |
| The assistant says that AcoustiCurve doesn't let assistants connect | Turn on **Let AI assistants connect (MCP)** in Settings. |
| The assistant doesn't list AcoustiCurve | Copy the setup again, and restart the assistant. |
| The assistant can't start the program | The AcoustiCurve folder was moved or deleted. Copy the setup again. |
| Claude Code runs in WSL and can't start the program | WSL needs its own form of the path. Remove the entry with `claude mcp remove --scope user acousticurve`, then run `claude mcp add --scope user acousticurve -- "$(wslpath 'C:\path\to\AcoustiCurve\internal-cli.exe')" mcp` with your own folder. |
| The assistant can only read saved results | Open AcoustiCurve, or let the assistant open it. |
| It says that a request is already open | Accept or decline that one in the window first. |

To check the program itself, run `.\internal-cli self-check` in the AcoustiCurve folder. One of its lines should say
"MCP server: acousticurve answers".

## Remove it

Turn the setting off. To also remove it from your assistant, run `claude mcp remove --scope user acousticurve` for Claude
Code, or delete the `acousticurve` part from the JSON of other assistants.

## For developers of assistants

The server uses the official Python SDK over stdin and stdout, and works with the protocol revision 2026-07-28 and older
ones. Its three guides are served as skills through the `io.modelcontextprotocol/skills` extension, as resources under
`skill://acousticurve/`, and through the tool `read_guide` for assistants that support neither.
