"""The agent bridge: the editor's side of the connection to MCP server processes.

The editor creates one bridge per process (``agent_api.AgentBridge`` is the
contract)::

    from MechanicsSketches.agent_bridge import create_bridge
    bridge = create_bridge(host)      # host: the window, an agent_api.EditorHost
    bridge.start()                    # after the window exists
    ...
    bridge.stop()                     # in closeEvent

What it does:

* listens on a local named pipe (Unix socket elsewhere) and writes the
  discovery file ``<app data>/editors/<pid>.json`` (``agent_common``); an MCP
  server process (``mcp_server.py``) connects, proves that it knows the token
  from that file and sends commands as JSON messages;
* checks every command against the level the user set (:data:`COMMANDS` lists
  the level each one needs) - before it is queued and again on the GUI thread
  right before it runs - and refuses it otherwise, changing nothing; no
  command can change the level, only :meth:`Bridge.set_level` (the Agent panel);
* runs every command on the GUI thread (Qt queued call; ``invoke`` replaces
  that in tests and headless use); a command that the GUI thread has not taken
  within :data:`START_WAIT` seconds is dropped, never run late;
* makes every change of the sketch ONE undo step with author ``"agent"`` and
  the label ``"Agent: <the agent's label>"``; undo/redo through the bridge
  only take back steps of the agent;
* keeps the activity list (newest :data:`ACTIVITY_MAX`) and the list of
  connected agents, and calls the panel's subscribers on the GUI thread;
* persists the level in ``<app data>/agent_settings.json``.

Nothing here may take the editor down: errors of a command become its
answer, errors of a connection end that connection, and ``start()`` logs a
failure (see :attr:`Bridge.error`) instead of raising. Nothing in this module
imports Qt at import time.

Activity entries: ``{"time", "agent", "tool", "summary", "level", "outcome",
"revision"}`` - ``tool`` is the bridge command (``edit``, ``picture``, ...),
``level`` the level the command needs, ``outcome`` ``"done"``, ``"refused"``
(the level did not allow it) or ``"error"``, ``revision`` the document
revision an edit or a script produced (None otherwise).
"""

import base64
import contextlib
import io
import itertools
import logging
import math
import os
import shutil
import threading
import time
from collections import deque, namedtuple

from . import __version__
from . import agent_common as common
from .agent_api import AgentBridge, LEVELS, level_allows

log = logging.getLogger("MechanicsSketches.agent")

LABEL_PREFIX = "Agent: "
ACTIVITY_MAX = 200
#: Seconds a command waits for the GUI thread to take it; then it is dropped (never run late).
START_WAIT = 20.0
#: Seconds a command that has started on the GUI thread may run before the agent is told to check later.
RUN_WAIT = 600.0
#: Seconds between checks of a connection for requests (and for stop()).
POLL = 0.2
#: Seconds an agent's script may run on the GUI thread before it is stopped (the window is frozen meanwhile).
SCRIPT_TIMEOUT = 30.0
MAX_LABEL = 80
MAX_NOTE = 500
MAX_MARK_TEXT = 200
MAX_MARKS = 50
MAX_OUTPUT = 20_000
MAX_DESCRIBED = 30
MAX_OUTLINE = 100
SKETCH_EXTS = (".msketch", ".json")
EXPORT_EXTS = (".pdf", ".svg", ".png", ".jpg", ".jpeg")

ASK_USER = ("Only the user can change the level, in the editor's Agent panel; no request can change it. "
            "Ask the user whether this step is wanted.")

Command = namedtuple("Command", "level what method")

#: Bridge commands: the level each needs, what it does in words (for refusals) and its handler.
COMMANDS = {
    "status": Command("look", "reading the editor's state", "_c_status"),
    "describe": Command("look", "reading the sketch's objects", "_c_describe"),
    "picture": Command("look", "a picture of the sketch", "_c_picture"),
    "show": Command("steer", "changing what the user sees (selection, view, marks, note)", "_c_show"),
    "edit": Command("edit", "changing the sketch", "_c_edit"),
    "script": Command("edit", "running a Python script against the sketch", "_c_script"),
    "undo": Command("edit", "undoing or redoing a step of the sketch", "_c_undo"),
    "save": Command("edit", "saving the sketch", "_c_save"),
    "export": Command("edit", "exporting the sketch to a file", "_c_export"),
    "open": Command("edit", "opening a file or starting a new sketch in the editor", "_c_open"),
}

_ACTIVE = None              # the started bridge of this process (one per process: the discovery file is per pid)
_ACTIVE_LOCK = threading.Lock()


def create_bridge(host, invoke=None):
    """Create the agent bridge of an editor window (not started yet).

    Args:
        host: The window as an ``agent_api.EditorHost``.
        invoke: ``f(callable) -> result`` that runs a call where the host lives
            and returns its result (raising its exception). Default: a queued
            call to the Qt GUI thread - then ``create_bridge`` must be called
            on the GUI thread (PyQt5 is imported here, not at module import).

    Returns:
        A :class:`Bridge` (an ``agent_api.AgentBridge``).
    """
    return Bridge(host, invoke)


class GuiBusy(Exception):
    """The GUI thread did not take a command in time (it was dropped, nothing happened)."""


class _Job:
    """A call posted to the GUI thread; it runs only if the waiter has not given up yet."""

    def __init__(self, fn):
        self.fn = fn
        self.state = "waiting"          # waiting -> running -> finished, or waiting -> abandoned
        self.started = None
        self.result = None
        self.error = None
        self.done = threading.Event()
        self._lock = threading.Lock()

    def __call__(self):
        with self._lock:
            if self.state != "waiting":
                return
            self.state = "running"
            self.started = time.monotonic()
        try:
            self.result = self.fn()
        except BaseException as exc:  # noqa: BLE001 - handed to the waiting thread
            self.error = exc
        finally:
            self.state = "finished"
            self.done.set()

    def abandon(self):
        with self._lock:
            if self.state == "waiting":
                self.state = "abandoned"
                return True
            return False


class _QtInvoker:
    """Runs calls on the GUI thread by a queued Qt signal (created on the GUI thread)."""

    def __init__(self):
        from PyQt5.QtCore import QCoreApplication, QObject, Qt, pyqtSignal, pyqtSlot

        class _Poster(QObject):
            posted = pyqtSignal(object)

            @pyqtSlot(object)
            def run(self, job):
                job()

        self._poster = _Poster()
        app = QCoreApplication.instance()
        if app is not None and self._poster.thread() is not app.thread():
            self._poster.moveToThread(app.thread())
        self._poster.posted.connect(self._poster.run, Qt.QueuedConnection)
        self.gui_ident = threading.get_ident()

    def on_gui_thread(self):
        return threading.get_ident() == self.gui_ident

    def post(self, job):
        self._poster.posted.emit(job)


class Bridge(AgentBridge):
    """Implementation of ``agent_api.AgentBridge``; create it with :func:`create_bridge`."""

    def __init__(self, host, invoke=None):
        self._host = host
        self._invoke = invoke
        self._qt = _QtInvoker() if invoke is None else None
        self._lock = threading.RLock()
        self._host_lock = threading.Lock()
        try:
            self._level = common.load_level()
        except Exception as exc:  # noqa: BLE001 - an unreadable settings file must not stop the editor
            log.warning("agent level not readable (%s); using the default", exc)
            self._level = "edit"
        self._activity = deque(maxlen=ACTIVITY_MAX)
        self._agents = {}
        self._conns = {}
        self._subscribers = []
        self._conn_ids = itertools.count(1)
        self._started = False
        self._stopping = threading.Event()
        self._listener = None
        self._address = None
        self._token = None
        self._file = None
        self._accept_thread = None
        self._conn_threads = []
        #: Why the bridge is not listening (``start()`` failed), or None.
        self.error = None

    # ------------------------------------------------------------------------------ contract
    @property
    def level(self):
        """The level the user allows, one of ``agent_api.LEVELS``."""
        return self._level

    def set_level(self, level):
        """Set and persist the level (only the editor's UI calls this)."""
        if level not in LEVELS:
            raise ValueError(f"unknown agent level {level!r}; the levels are {', '.join(LEVELS)}")
        with self._lock:
            changed = level != self._level
            self._level = level
        try:
            common.save_level(level)
        except OSError as exc:
            log.warning("agent level not saved: %s", exc)
        if changed:
            self._refresh_discovery(force=True)
            self._notify("level")

    def connected_agents(self):
        """``[{"name", "since", "calls", "pid"}]`` of the MCP servers connected now."""
        with self._lock:
            return [dict(a) for a in self._agents.values() if a.get("name")]

    def activity(self):
        """The newest agent actions, newest last (see the module docstring)."""
        with self._lock:
            return [dict(e) for e in self._activity]

    def clear_activity(self):
        with self._lock:
            self._activity.clear()
        self._notify("activity")

    def subscribe(self, callback):
        """Call ``callback(kind)`` on the GUI thread when the activity, the agents or the level changed."""
        with self._lock:
            self._subscribers.append(callback)

    def mcp_command(self):
        """How to connect an agent to this copy (``agent_common.mcp_command``)."""
        return common.mcp_command()

    def start(self):
        """Start listening and write the discovery file. Errors are logged and kept in :attr:`error`."""
        global _ACTIVE
        with self._lock:
            if self._started:
                return
            try:
                with _ACTIVE_LOCK:
                    if _ACTIVE is not None and _ACTIVE is not self:
                        raise RuntimeError("another agent bridge is running in this process (there is one per "
                                           "editor process)")
                    self._stopping = threading.Event()
                    self._token = common.new_token()
                    self._listener, self._address = common.listen()
                    _ACTIVE = self
                common.list_editors(clean=True)
                self._file = self._current_file()
                self._write_discovery()
            except Exception as exc:  # noqa: BLE001 - the editor runs on without agents
                log.exception("agent bridge not started")
                self.error = f"{type(exc).__name__}: {exc}"
                self._close_listener()
                with _ACTIVE_LOCK:
                    if _ACTIVE is self:
                        _ACTIVE = None
                return
            self.error = None
            self._started = True
            self._accept_thread = threading.Thread(target=self._accept_loop,
                                                   args=(self._listener, self._stopping),
                                                   name="MechanicsSketches agent bridge", daemon=True)
            self._accept_thread.start()
        log.info("agent bridge listening on %s (level %s)", self._address, self._level)

    def stop(self):
        """Stop listening, end the connections and remove the discovery file."""
        global _ACTIVE
        with self._lock:
            if not self._started:
                return
            self._started = False
            self._stopping.set()
            address, accept_thread = self._address, self._accept_thread
            threads = list(self._conn_threads)
        common.remove_discovery(os.getpid())
        common.wake(address)
        if accept_thread is not None:
            accept_thread.join(timeout=2.0)
        self._close_listener()
        deadline = time.monotonic() + 3 * POLL + 0.2
        for t in threads:
            t.join(timeout=max(0.0, deadline - time.monotonic()))
        with self._lock:
            leftover = list(self._conns.values())
            self._conns.clear()
            had_agents = bool(self._agents)
            self._agents.clear()
            self._conn_threads = [t for t in self._conn_threads if t.is_alive()]
        for conn in leftover:                       # threads blocked in a send to a peer that does not read
            with contextlib.suppress(Exception):
                conn.close()
        with _ACTIVE_LOCK:
            if _ACTIVE is self:
                _ACTIVE = None
        if had_agents:
            self._notify("agents")
        log.info("agent bridge stopped")

    # ------------------------------------------------------------------------------ files
    def _current_file(self):
        try:
            path = getattr(self._host.document, "path", None)
        except Exception:  # noqa: BLE001
            return None
        return os.path.abspath(path) if path else None

    def _write_discovery(self):
        record = common.discovery_record(self._address, self._token,
                                         None if self._level == "off" else self._file)
        common.write_json_atomic(common.discovery_path(), record, private=True)

    def refresh_discovery(self):
        """Rewrite the discovery file if the window's open file changed (after open, save as, new).

        The editor calls it on the GUI thread; without it the file named in
        ``editors/<pid>.json`` stayed the old one until the next agent request.
        """
        self._refresh_discovery()

    def _refresh_discovery(self, force=False):
        """Rewrite the discovery file when the open file changed (called on the GUI thread)."""
        if not self._started:
            return
        current = self._current_file()
        if force or current != self._file:
            self._file = current
            try:
                self._write_discovery()
            except OSError as exc:
                log.warning("discovery file not updated: %s", exc)

    def _close_listener(self):
        listener, address = self._listener, self._address
        self._listener = None
        if listener is not None:
            with contextlib.suppress(Exception):
                listener.close()
        if address and not address.startswith("\\\\"):
            with contextlib.suppress(OSError):
                shutil.rmtree(os.path.dirname(address))

    # ------------------------------------------------------------------------------ threads
    def _accept_loop(self, listener, stopping):
        while not stopping.is_set():
            try:
                conn = listener.accept()
            except Exception as exc:  # noqa: BLE001
                if stopping.is_set():
                    break
                log.warning("agent bridge: accept failed: %s", exc)
                time.sleep(0.2)
                continue
            if stopping.is_set():
                with contextlib.suppress(Exception):
                    conn.close()
                break
            t = threading.Thread(target=self._serve, args=(conn, stopping), daemon=True,
                                 name="MechanicsSketches agent connection")
            with self._lock:
                self._conn_threads = [x for x in self._conn_threads if x.is_alive()] + [t]
            t.start()

    def _serve(self, conn, stopping):
        cid = next(self._conn_ids)
        try:
            common.handshake_server(conn, self._token, common.HANDSHAKE_TIMEOUT)
            hello = common.recv(conn, common.HANDSHAKE_TIMEOUT)
            if hello.get("cmd") != "hello":
                raise common.ProtocolError("the first message must be hello")
            args = hello.get("args") if isinstance(hello.get("args"), dict) else {}
            name = str(args.get("agent") or "MCP client")[:80]
            pid = args.get("pid") if isinstance(args.get("pid"), int) else None
            with self._lock:
                self._conns[cid] = conn
                self._agents[cid] = {"name": name, "since": common.now_text(), "calls": 0, "pid": pid}
            common.send(conn, {"id": hello.get("id"), "answer": self._hello_answer()})
        except Exception as exc:  # noqa: BLE001 - wrong token, too slow, gone, or not our protocol
            log.info("agent connection refused: %s: %s", type(exc).__name__, exc)
            with contextlib.suppress(Exception):
                conn.close()
            return
        self._notify("agents")
        try:
            while not stopping.is_set():
                try:
                    data = common.recv_raw(conn, POLL, common.MAX_MESSAGE)
                except TimeoutError:
                    continue
                try:
                    msg = common.decode(data)
                except common.ProtocolError as exc:
                    common.send(conn, {"id": None, "answer": {
                        "done": False, "error": str(exc),
                        "message": f"{exc}. Send one JSON object per message: {{\"id\", \"cmd\", \"args\"}}."}})
                    continue
                answer = self._handle(cid, msg)
                common.send(conn, {"id": msg.get("id"), "answer": answer})
        except Exception as exc:  # noqa: BLE001 - peer gone (EOF, broken pipe), oversized message, ...
            log.info("agent connection %d ended: %s: %s", cid, type(exc).__name__, exc)
        finally:
            with contextlib.suppress(Exception):
                conn.close()
            with self._lock:
                self._conns.pop(cid, None)
                gone = self._agents.pop(cid, None)
            if gone is not None and not stopping.is_set():
                self._notify("agents")

    # ------------------------------------------------------------------------------ the GUI thread
    def _call_gui(self, fn):
        """Run fn() where the host lives; return its result or raise its exception."""
        if self._invoke is not None:
            with self._host_lock:
                return self._invoke(fn)
        if self._qt.on_gui_thread():
            return fn()
        job = _Job(fn)
        self._qt.post(job)
        posted = time.monotonic()
        while not job.done.wait(0.05):
            if job.state == "waiting":
                if self._stopping.is_set() and job.abandon():
                    raise GuiBusy("the editor is closing; nothing was done")
                if time.monotonic() - posted > START_WAIT and job.abandon():
                    raise GuiBusy(f"the editor did not take the request within {START_WAIT:g} s (it is busy, or "
                                  "a dialog that blocks it is open); nothing was done. Try again in a moment, or "
                                  "ask the user to close the dialog.")
            elif job.state == "running" and time.monotonic() - job.started > RUN_WAIT:
                raise GuiBusy(f"the request is still running after {RUN_WAIT:g} s; check the editor's state "
                              "(ms_status) later")
        if job.error is not None:
            raise job.error
        return job.result

    def _notify(self, kind):
        with self._lock:
            subscribers = list(self._subscribers)
        for cb in subscribers:
            def call(cb=cb):
                try:
                    cb(kind)
                except Exception:  # noqa: BLE001 - a panel error must not reach the bridge
                    log.exception("agent bridge subscriber failed")
            try:
                if self._invoke is not None:
                    self._invoke(call)
                elif self._qt.on_gui_thread():
                    call()
                else:
                    self._qt.post(_Job(call))
            except Exception:  # noqa: BLE001
                log.exception("agent bridge: notification not delivered")

    # ------------------------------------------------------------------------------ commands
    def _hello_answer(self):
        level = self._level
        out = {"done": True, "editor": os.getpid(), "version": __version__, "protocol": common.PROTOCOL,
               "level": level, "commands": {k: c.level for k, c in COMMANDS.items()}}
        out["message"] = (self._off_message() if level == "off" else
                          f"Connected to the MechanicsSketches editor (pid {os.getpid()}), agent level {level}.")
        return out

    @staticmethod
    def _off_message():
        return ("The user has switched agents off in this editor (Agent panel: level off). Nothing is shown or "
                "changed. " + ASK_USER)

    def _refusal(self, cmd, level):
        spec = COMMANDS[cmd]
        if level == "off":
            message = self._off_message()
        else:
            message = (f"Refused: {spec.what} needs the agent level \"{spec.level}\"; the user set \"{level}\" in "
                       f"this editor. Nothing was changed. {ASK_USER}")
        return {"done": False, "refused": True, "needs": spec.level, "level": level, "message": message,
                "_summary": f"refused: {spec.what} (needs {spec.level}, level {level})"}

    def _handle(self, cid, msg):
        """Answer one request; never raises."""
        cmd = msg.get("cmd")
        args = msg.get("args", {})
        if args is None:
            args = {}
        with self._lock:
            agent = (self._agents.get(cid) or {}).get("name", "MCP client")
            if cid in self._agents:
                self._agents[cid]["calls"] += 1
        spec = COMMANDS.get(cmd)
        if spec is None or not isinstance(args, dict):
            what = (f"unknown command {cmd!r}; the commands are {', '.join(COMMANDS)}" if spec is None
                    else "args must be a JSON object")
            return {"done": False, "error": what, "message": what}
        answer = None
        level = self._level
        if not level_allows(level, spec.level):
            answer = self._refusal(cmd, level)
        else:
            try:
                answer = self._call_gui(lambda: self._run(cmd, args))
            except GuiBusy as exc:
                answer = {"done": False, "error": str(exc), "message": str(exc)}
            except Exception as exc:  # noqa: BLE001
                log.exception("agent command %s failed", cmd)
                answer = {"done": False, "error": f"internal error in the editor: {type(exc).__name__}: {exc}",
                          "message": "The editor failed to carry out the request (an internal error, logged in "
                                     "the editor). Nothing should have changed; check with ms_status."}
        summary = answer.pop("_summary", None) or spec.what
        revision = answer.pop("_revision", None)
        outcome = "refused" if answer.get("refused") and "needs" in answer else (
            "done" if answer.get("done") else "error")
        if outcome == "error" and answer.get("error"):
            summary = f"{summary}: {str(answer['error'])[:160]}"
        self._record(agent, cmd, summary, spec.level, outcome, revision)
        return answer

    def _record(self, agent, cmd, summary, level, outcome, revision):
        entry = {"time": common.now_text(), "agent": agent, "tool": cmd, "summary": summary, "level": level,
                 "outcome": outcome, "revision": revision}
        with self._lock:
            self._activity.append(entry)
        self._notify("activity")

    def _run(self, cmd, args):
        """Run a command on the GUI thread: the level again (it may have changed while queued), then the handler."""
        level = self._level
        spec = COMMANDS[cmd]
        if not level_allows(level, spec.level):
            return self._refusal(cmd, level)
        try:
            answer = getattr(self, spec.method)(args)
        except ValueError as exc:      # bad arguments; DocumentError, UnknownIdError and the host's errors are ValueErrors
            text = str(exc)
            answer = {"done": False, "error": text, "message": text}
        self._refresh_discovery()
        return answer

    # -- helpers ---------------------------------------------------------------------------
    @property
    def _doc(self):
        return self._host.document

    @staticmethod
    def _ids(value, what="ids"):
        if value is None:
            return None
        if not isinstance(value, list) or not all(isinstance(i, str) and i for i in value):
            raise ValueError(f"{what} must be a list of object ids such as [\"e3\", \"e7\"]; ms_describe lists them")
        return list(dict.fromkeys(value))

    def _check_ids(self, ids):
        doc = self._doc
        missing = [i for i in ids if not doc.has(i)]
        if missing:
            top = doc.ids()
            shown = ", ".join(top[:40]) + (" ..." if len(top) > 40 else "")
            raise ValueError(f"unknown object id(s): {', '.join(missing)}. The sketch's top-level ids are: "
                             f"{shown or 'none (the sketch is empty)'}. ms_describe lists every object with its "
                             "id, type and parameters.")

    @staticmethod
    def _rect(value, what="rect"):
        if (not isinstance(value, (list, tuple)) or len(value) != 4
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                           for v in value)):
            raise ValueError(f"{what} must be [x0, y0, x1, y1] in sketch units (four numbers)")
        x0, y0, x1, y1 = (float(v) for v in value)
        if x1 <= x0 or y1 <= y0:
            raise ValueError(f"{what} must have x1 > x0 and y1 > y0, got {list(value)}")
        return (x0, y0, x1, y1)

    @staticmethod
    def _int(value, what, lo, hi, default):
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
            raise ValueError(f"{what} must be a whole number from {lo} to {hi}")
        value = int(value)
        if not lo <= value <= hi:
            raise ValueError(f"{what} must be from {lo} to {hi}, got {value}")
        return value

    @staticmethod
    def _text(value, what, maxlen, required=False):
        if value is None:
            if required:
                raise ValueError(f"{what} is required")
            return None
        if not isinstance(value, str):
            raise ValueError(f"{what} must be a string")
        value = value.strip()
        if required and not value:
            raise ValueError(f"{what} must not be empty")
        if len(value) > maxlen:
            raise ValueError(f"{what} has {len(value)} characters; at most {maxlen}")
        return value

    @staticmethod
    def _revision(value, required=True):
        if value is None:
            if required:
                raise ValueError("revision is required: the revision you last read (ms_status or ms_describe "
                                 "give it)")
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("revision must be a whole number >= 0 (the revision you last read)")
        return value

    @staticmethod
    def _path(value, what, exts, must_exist=False):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{what} must be an absolute file path")
        path = os.path.expanduser(value.strip())
        if not os.path.isabs(path):
            raise ValueError(f"{what} must be an absolute path (e.g. C:\\Users\\<name>\\Documents\\beam"
                             f"{exts[0]}), got {value!r}")
        ext = os.path.splitext(path)[1].lower()
        if exts and ext and ext not in exts:
            raise ValueError(f"{what} must end in {', '.join(exts)}, got {ext!r}")
        if must_exist and not os.path.isfile(path):
            raise ValueError(f"{what}: no such file: {path}")
        folder = os.path.dirname(path)
        if not must_exist and not os.path.isdir(folder):
            raise ValueError(f"{what}: the folder {folder} does not exist")
        return os.path.normpath(path)

    def _label(self, args):
        label = self._text(args.get("label"), "label", MAX_LABEL, required=True)
        return LABEL_PREFIX + label

    def _outline(self, limit=MAX_OUTLINE):
        objs = self._doc.objects()
        rows = [[o.get("id"), o.get("c_type") or o.get("type"), o.get("name", "")] for o in objs[:limit]]
        return rows, len(objs)

    def _described(self, ids, limit=MAX_DESCRIBED):
        doc = self._doc
        ids = [i for i in ids if doc.has(i)]
        if not ids:
            return [], 0
        return doc.describe(ids[:limit])["objects"], len(ids)

    def _since(self, revision):
        steps = [s for s in self._doc.undo_stack_labels() if s["revision"] > revision]
        return [f"{s['label']} (by {s['author']}, revision {s['revision']})" for s in steps[-10:]]

    def _conflict(self, expected):
        doc = self._doc
        since = self._since(expected)
        what = ("; ".join(since) if since else "undo/redo or another change")
        return {"done": False, "conflict": True, "revision": doc.revision, "your_revision": expected,
                "changes_since": since,
                "message": (f"The sketch changed since you read it: you gave revision {expected}, it is now at "
                            f"revision {doc.revision} ({what}). Nothing was applied. Read it again (ms_describe) "
                            f"and send your change with revision {doc.revision}."),
                "_summary": f"refused a stale change (revision {expected}, now {doc.revision})"}

    # -- look --------------------------------------------------------------------------------
    def _c_status(self, args):
        doc = self._doc
        state = dict(self._host.state())
        undo, redo = doc.undo_stack_labels(), doc.redo_stack_labels()
        state["undo_by"] = undo[-1]["author"] if undo else None
        state["redo_by"] = redo[0]["author"] if redo else None
        outline, n = self._outline()
        state["objects"] = outline
        if n > len(outline):
            state["objects_note"] = f"first {len(outline)} of {n} top-level objects; ms_describe lists all"
        info = self._hello_answer()
        info.pop("message", None)
        info.pop("commands", None)
        info.update(state)
        info["agents"] = [a["name"] for a in self.connected_agents()]
        info["message"] = (f"Editor pid {os.getpid()}: sketch {state.get('name')!r}, revision "
                           f"{state.get('revision')}, {n} objects"
                           + (", unsaved changes" if state.get("dirty") else "") + f"; agent level {self._level}.")
        info["_summary"] = "read the editor's state"
        return info

    def _c_describe(self, args):
        from .codegen import to_python
        doc = self._doc
        ids = self._ids(args.get("ids"))
        if ids:
            self._check_ids(ids)
        fmt = args.get("format", "json")
        if fmt not in ("json", "python"):
            raise ValueError("format must be \"json\" or \"python\"")
        if fmt == "python":
            sketch = doc.to_sketch()
            if ids:
                sketch["objects"] = [doc.get(i) for i in ids]
            code = to_python(sketch)
            return {"done": True, "revision": doc.revision, "python": code,
                    "message": f"The sketch{' (' + str(len(ids)) + ' objects)' if ids else ''} as a Python script "
                               "(library API; ids are not part of it).",
                    "_summary": "read the sketch as Python"}
        d = doc.describe(ids, verbose=bool(args.get("verbose")))
        out = {"done": True, "revision": d.pop("revision")}
        out.update(d)
        out["selection"] = list(self._host.state().get("selection") or [])
        out["message"] = (f"{len(d['objects'])} object(s) at revision {out['revision']}; bounds "
                          f"[x0, y0, x1, y1] = {d.get('bounds')} in sketch units (y up).")
        out["_summary"] = f"read {len(ids)} object(s)" if ids else "read the sketch's objects"
        return out

    def _c_picture(self, args):
        doc = self._doc
        what = args.get("what", "view")
        if what not in ("view", "sketch", "rect"):
            raise ValueError("what must be \"view\" (what the user sees), \"sketch\" (everything) or \"rect\"")
        rect = self._rect(args["rect"]) if args.get("rect") is not None else None
        ids = self._ids(args.get("ids"))
        if ids:
            self._check_ids(ids)
            b = doc.bounds(ids)
            if b is None:
                raise ValueError("the objects have no extent to show")
            w, h = b[2] - b[0], b[3] - b[1]
            m = 0.15 * max(w, h) if max(w, h) > 0 else 10.0
            rect, what = (b[0] - m, b[1] - m, b[2] + m, b[3] + m), "rect"
        if what == "rect" and rect is None:
            raise ValueError("what=\"rect\" needs rect [x0, y0, x1, y1] (or give ids)")
        width = self._int(args.get("width"), "width", 200, 3000, 1000)
        pic = self._host.picture(what=what, rect=rect, width=width,
                                 show_ids=bool(args.get("show_ids", False)),
                                 show_grid=bool(args.get("show_grid", False)),
                                 show_selection=bool(args.get("show_selection", True)),
                                 show_marks=bool(args.get("show_marks", True)))
        png = pic["png"]
        where = {"view": "the view", "sketch": "the whole sketch", "rect": "a rectangle"}[what]
        r = pic.get("rect") or {}
        try:
            covers = (f"x {r['x0']:.6g} to {r['x1']:.6g}, y {r['y0']:.6g} to {r['y1']:.6g}")
        except (KeyError, TypeError, ValueError):
            covers = str(r)
        visible, total = self._visible_objects(r)
        message = (f"Picture of {where}: {pic.get('width')} x {pic.get('height')} px covering {covers} in "
                   f"sketch units (y up); it shows {visible} of the {total} top-level objects (fully or partly).")
        if visible < total and what != "sketch" and not ids:
            b = doc.bounds()
            message += (" The user's view does not show the whole sketch" if what == "view" else "")
            if b is not None:
                message += (f"{'; ' if what == 'view' else ' '}the sketch spans x {b[0]:.6g} to {b[2]:.6g}, "
                            f"y {b[1]:.6g} to {b[3]:.6g}")
            message += "; what=\"sketch\" shows everything."
        return {"done": True, "png_base64": base64.b64encode(bytes(png)).decode("ascii"),
                "width": pic.get("width"), "height": pic.get("height"), "rect": pic.get("rect"),
                "objects_shown": visible, "objects_total": total,
                "revision": doc.revision, "message": message,
                "_summary": f"picture of {where}" + (f" ({len(ids)} objects)" if ids else "")}

    def _visible_objects(self, rect):
        """(top-level objects whose bounding box meets ``rect``, top-level objects)."""
        from .document import object_bounds
        objs = self._doc.objects()
        try:
            x0, y0, x1, y1 = (float(rect[k]) for k in ("x0", "y0", "x1", "y1"))
        except (KeyError, TypeError, ValueError):
            return len(objs), len(objs)
        n = 0
        for o in objs:
            try:
                b = object_bounds(o)
            except Exception:  # noqa: BLE001 - an odd object of an old file
                b = None
            if b is not None and b[0] <= x1 and b[2] >= x0 and b[1] <= y1 and b[3] >= y0:
                n += 1
        return n, len(objs)

    # -- steer -------------------------------------------------------------------------------
    def _marks(self, marks):
        if not isinstance(marks, list):
            raise ValueError("marks must be a list of marks (an empty list clears them)")
        if len(marks) > MAX_MARKS:
            raise ValueError(f"at most {MAX_MARKS} marks")
        out, targets = [], []
        for i, m in enumerate(marks):
            if not isinstance(m, dict):
                raise ValueError(f"marks[{i}] must be an object such as {{\"target\": \"e3\", \"text\": \"...\"}}")
            extra = set(m) - {"id", "target", "point", "rect", "text", "color"}
            if extra:
                raise ValueError(f"marks[{i}]: unknown key(s) {', '.join(sorted(extra))}; allowed: id, target, "
                                 "point, rect, text, color")
            places = [k for k in ("target", "point", "rect") if m.get(k) is not None]
            if len(places) != 1:
                raise ValueError(f"marks[{i}] needs exactly one of target (an object id), point [x, y] or rect "
                                 "[x0, y0, x1, y1]")
            mark = {}
            if m.get("id") is not None:
                mark["id"] = self._text(m["id"], f"marks[{i}].id", 40)
            if "target" in places:
                if not isinstance(m["target"], str):
                    raise ValueError(f"marks[{i}].target must be an object id such as \"e3\"")
                mark["target"] = m["target"]
                targets.append(m["target"])
            elif "point" in places:
                p = m["point"]
                if (not isinstance(p, (list, tuple)) or len(p) != 2
                        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                                   for v in p)):
                    raise ValueError(f"marks[{i}].point must be [x, y] in sketch units")
                mark["point"] = [float(p[0]), float(p[1])]
            else:
                mark["rect"] = list(self._rect(m["rect"], f"marks[{i}].rect"))
            if m.get("text") is not None:
                mark["text"] = self._text(m["text"], f"marks[{i}].text", MAX_MARK_TEXT)
            if m.get("color") is not None:
                mark["color"] = self._text(m["color"], f"marks[{i}].color", 30)
            out.append(mark)
        return out, targets

    def _c_show(self, args):
        host, doc = self._host, self._doc
        parts = [k for k in ("select", "view", "marks", "note") if args.get(k) is not None]
        if not parts:
            raise ValueError("give at least one of select, view, marks or note")
        # check everything first, so that a mistake changes nothing
        select = self._ids(args.get("select"), "select") if "select" in parts else None
        view = args.get("view")
        view_rect = view_ids = None
        margin = 0.15
        if view is not None:
            if not isinstance(view, dict):
                raise ValueError("view must be {\"fit\": true}, {\"rect\": [x0, y0, x1, y1]} or {\"ids\": [...]}")
            extra = set(view) - {"fit", "rect", "ids", "margin"}
            if extra:
                raise ValueError(f"view: unknown key(s) {', '.join(sorted(extra))}; allowed: fit, rect, ids, margin")
            if view.get("rect") is not None:
                view_rect = self._rect(view["rect"], "view.rect")
            elif view.get("ids"):
                view_ids = self._ids(view["ids"], "view.ids")
            if view.get("margin") is not None:
                margin = view["margin"]
                if isinstance(margin, bool) or not isinstance(margin, (int, float)) or not 0 <= margin <= 2:
                    raise ValueError("view.margin must be a number from 0 to 2 (fraction of the target's size)")
        marks = targets = None
        if args.get("marks") is not None:
            marks, targets = self._marks(args["marks"])
        note = self._text(args.get("note"), "note", MAX_NOTE) if args.get("note") is not None else None
        self._check_ids((select or []) + (view_ids or []) + (targets or []))
        done = []
        if select is not None:
            host.set_selection(select)
            done.append(f"selected {len(select)} object(s)" if select else "cleared the selection")
        visible = None
        if view is not None:
            visible = host.set_view(rect=view_rect, ids=view_ids, margin=float(margin))
            done.append("zoomed to " + ("a rectangle" if view_rect else f"{len(view_ids)} object(s)" if view_ids
                                        else "the whole sketch"))
        stored = None
        if marks is not None:
            if args.get("add_marks"):
                current = [dict(m) for m in (host.state().get("marks") or [])]
                marks = current + marks
            stored = host.set_marks(marks)
            done.append(f"{len(stored)} mark(s) shown" if stored else "cleared the marks")
        if note:
            host.show_note(note)
            done.append("showed a note")
        out = {"done": True, "applied": done, "message": "Done: " + "; ".join(done) + "."}
        if visible is not None:
            out["view"] = visible
        if stored is not None:
            out["marks"] = stored
        if select is not None:
            out["selection"] = select
        out["_summary"] = "; ".join(done)
        return out

    # -- edit --------------------------------------------------------------------------------
    def _c_edit(self, args):
        from .document import ConflictError, OperationError
        doc = self._doc
        revision = self._revision(args.get("revision"))
        label = self._label(args)
        ops = args.get("operations")
        if not isinstance(ops, list) or not ops:
            raise ValueError("operations must be a non-empty list of operation objects such as "
                             "{\"op\": \"add\", \"type\": \"force\", \"params\": {...}}; ms_help('operations') "
                             "lists them")
        try:
            r = doc.apply(ops, label=label, author="agent", expect_revision=revision)
        except ConflictError:
            return self._conflict(revision)
        except OperationError as exc:
            problems = []
            for i, text in exc.problems:
                op = ops[i] if 0 <= i < len(ops) else None
                problems.append({"index": i, "op": op.get("op") if isinstance(op, dict) else None,
                                 "message": text})
            return {"done": False, "problems": problems, "revision": doc.revision,
                    "message": (f"{len(problems)} of {len(ops)} operation(s) failed, so nothing was changed "
                                "(a batch is all or nothing). Fix the operations listed (index counts from 0) and "
                                f"send the whole batch again with revision {doc.revision}."),
                    "_summary": f"{label}: {len(problems)} of {len(ops)} operation(s) failed, nothing changed"}
        return self._changed_answer(r, label, f"{len(ops)} operation(s)")

    def _changed_answer(self, result, label, what):
        doc = self._doc
        ev = result.event
        if ev is None:
            return {"done": True, "changed": False, "revision": doc.revision,
                    "message": f"Applied, but nothing changed (the sketch already was like that); revision "
                               f"{doc.revision}, no undo step.",
                    "_summary": f"{label}: nothing changed"}
        touched = list(dict.fromkeys(ev.added + ev.changed))
        described, n = self._described(touched)
        out = {"done": True, "changed": True, "revision": result.revision, "undo_label": label,
               "created": result.created, "added": ev.added, "removed": ev.removed, "changed_ids": ev.changed,
               "objects": described}
        if n > len(described):
            out["objects_note"] = f"{len(described)} of {n} added or changed objects described; ms_describe for more"
        out["message"] = (f"Done ({what}): revision {result.revision}; added {len(ev.added)}, changed "
                          f"{len(ev.changed)}, removed {len(ev.removed)} object(s). One undo step "
                          f"\"{label}\" (the user sees it and can undo it).")
        out["_summary"] = f"{label} ({what})"
        out["_revision"] = result.revision
        return out

    def _c_script(self, args):
        from .codegen import ScriptError, run_script
        from .document import ConflictError
        doc = self._doc
        revision = self._revision(args.get("revision"))
        label = self._label(args)
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("code must be Python source (a non-empty string)")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                r = run_script(doc, code, author="agent", label=label, filename="<agent script>",
                               expect_revision=revision, timeout=SCRIPT_TIMEOUT)
        except ConflictError:
            out = self._conflict(revision)
            out["output"] = _clip(buf.getvalue())
            return out
        except ScriptError as exc:
            return {"done": False, "error": str(exc), "line": exc.lineno, "source_line": exc.line,
                    "output": _clip(buf.getvalue()), "revision": doc.revision,
                    "message": f"The script failed, nothing was changed: {exc}",
                    "_summary": f"{label}: script failed"}
        out = self._changed_answer(r, label, "script")
        out.pop("created", None)            # one "replace" operation: its [[]] says nothing; "added" does
        out["output"] = _clip(buf.getvalue())
        return out

    def _c_undo(self, args):
        from .document import ConflictError
        doc = self._doc
        redo = bool(args.get("redo"))
        expected = self._revision(args.get("revision"), required=False)
        word = "redo" if redo else "undo"
        stack = doc.redo_stack_labels() if redo else doc.undo_stack_labels()
        if not stack:
            return {"done": False, "revision": doc.revision, "message": f"There is nothing to {word}.",
                    "_summary": f"nothing to {word}"}
        entry = stack[0] if redo else stack[-1]
        if entry["author"] != "agent":
            who = "the user" if entry["author"] == "user" else f"the author {entry['author']!r}"
            return {"done": False, "not_yours": True, "revision": doc.revision, "step": entry,
                    "message": (f"Not done: the step that {word} would take is \"{entry['label']}\" by {who}, not "
                                f"yours; {word} through this tool only takes your own steps, so that the user's work "
                                "is never taken back unasked. Ask the user, or make the change you want with "
                                "ms_edit."),
                    "_summary": f"refused to {word} the user's step \"{entry['label']}\""}
        try:
            ev = doc.redo(author="agent", expect_revision=expected) if redo else \
                doc.undo(author="agent", expect_revision=expected)
        except ConflictError:
            return self._conflict(expected)
        return {"done": True, "revision": doc.revision, "step": entry["label"],
                "added": ev.added if ev else [], "removed": ev.removed if ev else [],
                "changed_ids": ev.changed if ev else [],
                "message": f"{'Redid' if redo else 'Undid'} \"{entry['label']}\"; revision {doc.revision}.",
                "_summary": f"{word}: {entry['label']}"}

    def _c_save(self, args):
        path = args.get("path")
        if path is not None:
            path = self._path(path, "path", SKETCH_EXTS)
        written = self._host.save(path)
        return {"done": True, "path": written, "dirty": False,
                "message": f"Saved to {written}.", "_summary": f"saved {written}"}

    def _c_export(self, args):
        path = self._path(args.get("path"), "path", EXPORT_EXTS)
        if not os.path.splitext(path)[1]:
            raise ValueError("path needs an extension: .pdf, .svg, .png or .jpg")
        dpi = self._int(args.get("dpi"), "dpi", 30, 1200, 300)
        written = self._host.export(path, dpi=dpi)
        size = os.path.getsize(written) if os.path.isfile(written) else None
        return {"done": True, "path": written, "bytes": size,
                "message": f"Exported to {written}" + (f" ({size:,} bytes)." if size else "."),
                "_summary": f"exported {written}"}

    def _c_open(self, args):
        host = self._host
        if args.get("new"):
            name = self._text(args.get("name"), "name", 100) or "Sketch"
            action, target = (lambda: host.new_sketch(name)), f"a new sketch {name!r}"
        else:
            path = self._path(args.get("path"), "path", SKETCH_EXTS, must_exist=True)
            action, target = (lambda: host.open_file(path)), path
        try:
            action()
        except ValueError as exc:
            text = str(exc)
            return {"done": False, "error": text, "revision": self._doc.revision,
                    "message": (f"Not opened: {text} If the sketch has unsaved changes: save it first (ms_save) or "
                                "ask the user to save or discard them."),
                    "_summary": f"open {target}: not done"}
        doc = self._doc
        outline, n = self._outline()
        return {"done": True, "file": self._current_file(), "name": doc.name, "revision": doc.revision,
                "objects": outline, "load_report": list(getattr(doc, "load_report", None) or [])[:50],
                "message": f"Opened {target}: {n} objects, revision {doc.revision}. Old ids are not valid any more.",
                "_summary": f"opened {target}"}


def _clip(text, limit=MAX_OUTPUT):
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[... {len(text) - limit:,} more characters of output cut]"
