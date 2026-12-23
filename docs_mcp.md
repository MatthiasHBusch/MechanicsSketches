# Agents in the editor (MCP)

An AI agent - Claude Code, Claude Desktop or any other client of the Model Context Protocol (MCP) - can work
in the MechanicsSketches editor beside you: look at the sketch you have open, show you things in it (select,
zoom, mark, leave a note), and change it - every change as one undo step that says it came from the agent.
It can also draw sketches without any window (a PDF, SVG or PNG from a script or a file).

The rule behind it: **an agent is a client like you.** It changes the sketch only through the same operations
the editor uses; what it changes is shown at once, is listed in the Agent panel under the agent's name, and can
be undone with Ctrl+Z like your own steps. You decide in the Agent panel how far it may go.

- [Connect a client](#connect-a-client)
- [Levels: what an agent may do](#levels-what-an-agent-may-do)
- [What you see](#what-you-see)
- [The tools](#the-tools)
- [Security](#security)
- [Troubleshooting](#troubleshooting)
- [For agents: how to work](#for-agents-how-to-work)
- [For developers](#for-developers)

---

## Connect a client

The MCP server is a small program that your AI client starts by itself (over stdin/stdout); it finds the
editor windows that are open and talks to them. You set it up once.

**The easy way:** open the editor's **Agent panel**. It shows the exact command for this installation, with copy
buttons for Claude Code and for Claude Desktop. The rest of this section says the same by hand.

### Claude Code

Run the line from the Agent panel in a terminal. For a Windows installation it looks like

```
claude mcp add mechanics-sketches --scope user -- "C:\Users\<you>\AppData\Local\Programs\MechanicsSketches\runtime\python.exe" -I -m MechanicsSketches.mcp_server
```

`--scope user` makes the server available in all your projects; leave it out to add it to the current project
only. Check with `claude mcp list`, or ask Claude "What does the MechanicsSketches editor show?".

If PowerShell reports an unknown option `-m`: your `claude` is the npm script `claude.ps1`, and PowerShell drops
the `--` before it reaches it. Run the line in `cmd.exe`, or call `claude.cmd` instead of `claude`.

### Claude Desktop

Settings > Developer > Edit Config opens `claude_desktop_config.json`
(`%APPDATA%\Claude\claude_desktop_config.json` on Windows). Add the entry from the Agent panel's JSON to
`"mcpServers"` (keep the servers that are already there), save, and restart Claude Desktop (quit it in the
notification area, not only the window):

```json
{
  "mcpServers": {
    "mechanics-sketches": {
      "command": "C:\\Users\\<you>\\AppData\\Local\\Programs\\MechanicsSketches\\runtime\\python.exe",
      "args": ["-I", "-m", "MechanicsSketches.mcp_server"]
    }
  }
}
```

Backslashes in JSON are written twice, as above.

### Other clients and other installations

Any MCP client that starts stdio servers takes a command, its arguments and, if needed, environment variables:

| Installation | command | args | env |
|---|---|---|---|
| Windows installer | `<install>\runtime\python.exe` | `-I -m MechanicsSketches.mcp_server` | - |
| `pip install "MechanicsSketches[mcp]"` | the Python of that environment (or the console script `mechanicssketches-mcp`) | `-m MechanicsSketches.mcp_server` | - |
| a source folder found through `PYTHONPATH` | your Python | `-m MechanicsSketches.mcp_server` | `PYTHONPATH` = the folder that holds `MechanicsSketches` |

Always `python.exe`, never `pythonw.exe` (the client talks to the server over stdin/stdout). MCP clients start
servers with an environment of their own, so a `PYTHONPATH` set in your system is not seen: give it in `env`.
The Agent panel works all of this out for the copy you are running. Needed: Python 3.10 or newer and the MCP
SDK (`mcp`, versions 1.25 and 2.3 are tested; the Windows installer bundles 2.3).

A quick check without a client: `python -m MechanicsSketches.mcp_server --self-test` builds the server, lists
its tools and exits; `--version` prints the version.

---

## Levels: what an agent may do

You choose the level in the editor's **Agent panel**; the editor remembers it for the next start (in
`agent_settings.json` in the data folder). A new installation starts at **edit**, because every change is shown
and can be undone; lower it whenever you like.

| Level | The agent may | Tools |
|---|---|---|
| **off** | nothing; it only learns that you switched agents off | `ms_status` |
| **look** | read the sketch, the selection and the view; get pictures; read the catalogue and the help | + `ms_describe`, `ms_picture`, `ms_catalogue`, `ms_help`, `ms_start_editor`, `ms_render` of a file |
| **steer** | also change what you see: selection, zoom, marks, notes | + `ms_show` |
| **edit** | also change the sketch, run Python against it, undo its own steps, save, export, open files | + `ms_edit`, `ms_run_script`, `ms_undo`, `ms_save`, `ms_export`, `ms_open`, `ms_render` of a script or into a file |

- Only you change the level. No request of an agent can, and the agent is told so: a refused request changes
  nothing and answers which level it would need, which level is set, and that you change it in the Agent panel.
- The level is checked inside the editor for every single request - also for a request that was already on its
  way when you lowered the level.
- Tools that need no editor window (`ms_catalogue`, `ms_help`, `ms_start_editor`, `ms_render`) follow the level
  you chose last in any editor (the saved one). At **off** they refuse too.

---

## What you see

- **The Agent panel**: the level, the agents connected right now (the client's name, since when, how many
  requests), the copy buttons for connecting a client, and the **activity list** - every request with the time,
  the agent, what it did or why it was refused, newest last (the last 200).
- **Edits** appear in the sketch at once. Each is one step in Edit > Undo, labelled `Agent: <what it did>`, e.g.
  `Agent: Lager ergänzt`. Ctrl+Z takes it back like your own steps. An agent can undo only its own steps; if
  your step is the last one, it has to ask you.
- **Marks and notes**: an agent can frame objects, points or areas with a short text and leave a note in the
  Agent panel and the status bar. Marks are not part of the sketch, are never exported, and you can dismiss
  each one.
- **Selection and zoom** change as if you had clicked: the agent can select what it made and zoom to it.

---

## The tools

All tools start with `ms_`. Every answer is a JSON object with `done` and a `message` (at most 50,000
characters; a longer answer says what was cut and how to ask for less); pictures come as PNG image content.
Coordinates are sketch units with **y up**; angles in degrees, counter-clockwise.

| Tool | Level | What it does |
|---|---|---|
| `ms_status` | any | Which editors run; for each: file, sketch, unsaved changes, revision, objects, selection, view, marks, Undo/Redo and who made that step, level and the tools it allows. Without an editor: how to start one. |
| `ms_describe` | look | The objects with ids, types, parameters and bounding boxes - or the sketch as a Python script. |
| `ms_picture` | look | A picture of the view, the whole sketch, a rectangle or some objects; optional ids and coordinate grid. |
| `ms_catalogue` | look | The elements (beam, supports, forces, loads, dimensions, ...) and, per element, every parameter with unit and default. |
| `ms_help` | look | This page and the agent's reference pages (workflow, operations, scripting, the library manual). |
| `ms_show` | steer | Select objects, zoom, mark things with short texts, leave a note - in one call. |
| `ms_edit` | edit | A batch of operations (add, update, remove, move, rotate, scale, duplicate, group, ...) as one undo step. |
| `ms_run_script` | edit | Python code against the open sketch (loops, computed geometry), as one undo step. Runs with your rights. |
| `ms_undo` | edit | Undo (or redo) the agent's own last step. |
| `ms_save` | edit | Save, or save as. |
| `ms_export` | edit | Export as PDF, SVG, PNG or JPG. |
| `ms_open` | edit | Open a sketch file or start a new sketch; refused while there are unsaved changes. |
| `ms_start_editor` | any but off | Start an editor window (optionally with a file) and wait until it is ready. |
| `ms_render` | look / edit | Draw a sketch without any window, from a file (look) or a script (edit), as a picture and/or a file (edit). |

With several editors open, the tools that work in an editor take `editor` (the window's process id from
`ms_status`); without it they answer with the list and ask the agent to choose. With one editor nothing needs
to be named.

---

## Security

- **Local only.** The editor listens on a named pipe (Windows; remote clients are rejected) or a Unix socket in a
  private folder (elsewhere). Nothing listens on a network port, so neither another computer nor a web page in
  your browser can reach it.
- **A secret per window.** Each editor makes a random 256-bit token when it starts and writes it, with the pipe's
  address, to `editors/<pid>.json` in your data folder (`%LOCALAPPDATA%\MechanicsSketches` on Windows). A program
  must prove that it knows the token (an HMAC challenge in both directions) before the editor accepts a single
  request. The file is removed when the window closes; the token is never sent itself.
- **Messages are data.** Requests and answers are JSON; nothing received is ever unpickled or executed - except
  the code of `ms_run_script` and `ms_render` (next point).
- **Scripts are code.** `ms_run_script` runs Python inside the editor and `ms_render` runs a script in a separate
  Python process - both with your rights. This is **not a sandbox**: such code could read, change or delete your
  files. It is offered only at the level **edit**, and only to a program that knows the token. Lower the level to
  **steer** or **look** if you do not want an agent to run code through the editor.
- **What the levels bound and what they do not.** The level bounds what any agent does *through the editor*.
  It does not bound a program that runs as you: an agent with a shell (Claude Code) can read the token file,
  edit your files directly or run Python itself. That program is bounded by its own permissions (Claude Code asks
  before running commands, unless you allowed them), not by MechanicsSketches.
- **Every request is listed** in the Agent panel's activity list, refused ones included.

---

## Troubleshooting

| Symptom | Cause and remedy |
|---|---|
| The agent says no editor is running, but one is open | The editor and the MCP server look into different data folders: both must see the same `MECHANICSSKETCHES_HOME` (if you set it) and the same user account. Or the editor's agent support did not start (the Agent panel then says that agents are not available). |
| Every request is refused | The level is **off** or too low: raise it in the Agent panel. |
| `ms_open` / `ms_start_editor` with a relative path fails | Paths must be absolute (`C:\Users\...\beam.msketch`). |
| The installer says MechanicsSketches is running | An editor window or the MCP server runs. Close the windows and quit the AI client (Claude Desktop: also in the notification area), then continue. |
| The client shows no tools | Run the configured command with `--self-test` in a terminal; it prints the tools or the error (for example a missing `mcp` package). The client's log holds the server's messages (it logs to stderr). |
| "the editor did not take the request within 20 s" | The editor was busy or a dialog was open; nothing happened. Close the dialog and ask again. |

---

## For agents: how to work

The server's instructions and `ms_help` (topics `workflow`, `operations`, `scripting`) say this in full. In short:

1. **Look**: `ms_status`, then `ms_picture` (`what: "sketch"`, `show_ids: true` to match ids with the picture).
2. **Understand**: `ms_describe` (parameters of the objects), `ms_catalogue` (element types and their
   parameters).
3. **Change**: `ms_edit(revision, operations, label)` - give the revision you read and a short label in the
   user's language; or `ms_run_script` for loops. All or nothing; a stale revision changes nothing and says what
   happened meanwhile.
4. **Check**: look at the picture again (`picture: "sketch"` on the edit itself saves a call); fix what is off.
5. **Show**: `ms_show` - select and zoom to the result, mark it, leave a note.

Conventions: sketch units, y up, degrees counter-clockwise; S = 30 is a good scale (beam 6*S to 12*S long,
supports and forces with `scale_factor` S, dimensions 2.8*S below the beam). Forces and loads on a beam take
their point on the beam axis; their arrows stop just above the beam by themselves. `scale_factor` is the line width
of a truss member (0.06*S to 0.1*S), so read an element's parameters (`ms_catalogue`) before using it. Labels are
LaTeX (`$F_1$`).
A refused call: tell the user which level it needs; never try to get around it. Do not save, export or open
files unless the user asked.

---

## For developers

| File | Role |
|---|---|
| `agent_api.py` | The contract: `EditorHost` (the window), `AgentBridge`, the levels. |
| `agent_bridge.py` | `create_bridge(host, invoke=None)`: listener, level checks, GUI-thread calls, activity, settings. |
| `agent_common.py` | Shared by bridge and server: discovery files, settings, transport and handshake, `mcp_command()`. |
| `mcp_server.py` | The MCP server (stdio): tools, help pages, resources; SDK 1.x and 2.x. |
| `mcp_render.py` | Child process of `ms_render` (Qt offscreen). |

**Discovery file** `editors/<pid>.json` (written atomically, removed on `stop()`; files of ended processes are
ignored and deleted by readers): `pid`, `address`, `token`, `protocol`, `version`, `started`, `started_text`,
`file` (null at level off), `python`.

**Wire protocol** (version 1) over `multiprocessing.connection` with `send_bytes`/`recv_bytes`: a mutual
HMAC-SHA256 challenge with the token (each step at most 5 s), then JSON objects
`{"id", "cmd", "args"}` -> `{"id", "answer"}`, at most 64 MiB each; the first command is `hello` (the agent's name,
the server's pid). Commands and their levels: `status`, `describe`, `picture` (look); `show` (steer); `edit`,
`script`, `undo`, `save`, `export`, `open` (edit). The bridge never raises into the editor: a bad request is
answered with an error, a broken connection ends that connection only.

**GUI thread.** The bridge calls the host only on the GUI thread (a queued Qt call). A request the GUI thread has
not taken within 20 s is dropped and never run later; `stop()` drops waiting requests at once.

**Tests**: `tests/test_agent_bridge.py`, `tests/test_agent_qt.py`, `tests/test_mcp_protocol.py`,
`tests/test_mcp_stdio.py`, `tests/test_mcp_imports.py`. They set `MECHANICSSKETCHES_HOME` to a temporary
folder (also for the processes they start) and `MECHANICSSKETCHES_MCP_MUTEX` to a name of their own, so that
they never touch your data folder and never look like a running server to the installer.
`test_mcp_protocol.py` and `test_mcp_stdio.py` also run without pytest (`python tests/test_mcp_protocol.py`),
e.g. with the installer's Python to check the MCP SDK it bundles.
