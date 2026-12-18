"""Helpers of the agent/MCP tests: a FakeHost, raw clients for the bridge and for MCP over stdio, environments.

Every test points MECHANICSSKETCHES_HOME at a temporary folder (also for the
processes it starts), so the real application data folder is never touched,
and gives test MCP servers a mutex name of their own (MECHANICSSKETCHES_MCP_MUTEX),
so that a parallel installer run never sees one of them as "an MCP server is running".

This module imports no pytest: test_mcp_protocol.py and test_mcp_stdio.py also
run without pytest (``main_without_pytest``), e.g. under the Python of the
Windows installer's build, which has mcp 2.x but no pytest.
"""
import base64
import contextlib
import json
import os
import pathlib
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zlib

TESTS = os.path.dirname(os.path.abspath(__file__))
PKG_PARENT = os.path.dirname(os.path.dirname(TESTS))

from MechanicsSketches.agent_api import EditorHost  # noqa: E402
from MechanicsSketches.document import SketchDocument  # noqa: E402


# ----------------------------------------------------------------------------------------- pictures
def tiny_png(width, height, rgb=(255, 255, 255)):
    """A valid PNG of the given size in one colour."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    row = b"\x00" + bytes(rgb) * width
    raw = zlib.compress(row * height, 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def png_size(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    return struct.unpack(">II", data[16:24])


# ----------------------------------------------------------------------------------------- FakeHost
class FakeHost(EditorHost):
    """A pure-Python editor window: a real SketchDocument, selection, view, marks, notes; no Qt.

    ``calls`` records ``(method, thread ident)`` of every call; ``delay`` makes
    every call sleep (to test slow requests).
    """

    def __init__(self, doc=None):
        self._doc = doc or SketchDocument(name="Test")
        self.selection = []
        self.view = {"x0": -100.0, "y0": -100.0, "x1": 300.0, "y1": 200.0, "pixels_per_unit": 2.0}
        self.marks = []
        self.notes = []
        self.tool = "select"
        self.calls = []
        self.delay = 0.0
        self.exports = []
        self._mark_ids = 0

    def _call(self, name):
        self.calls.append((name, threading.get_ident()))
        if self.delay:
            time.sleep(self.delay)

    @property
    def document(self):
        return self._doc

    def state(self):
        self._call("state")
        doc = self._doc
        undo, redo = doc.undo_stack_labels(), doc.redo_stack_labels()
        return {"file": doc.path, "name": doc.name, "dirty": doc.dirty, "revision": doc.revision,
                "n_objects": len(doc.objects()), "selection": list(self.selection), "view": dict(self.view),
                "tool": self.tool, "marks": [dict(m) for m in self.marks],
                "undo": undo[-1]["label"] if undo else None, "redo": redo[0]["label"] if redo else None}

    def open_file(self, path):
        self._call("open_file")
        if self._doc.dirty:
            raise ValueError("the sketch has unsaved changes")
        self._doc = SketchDocument.load(path)
        self.selection, self.marks = [], []

    def new_sketch(self, name="Sketch"):
        self._call("new_sketch")
        if self._doc.dirty:
            raise ValueError("the sketch has unsaved changes")
        self._doc = SketchDocument(name=name)
        self.selection, self.marks = [], []

    def save(self, path=None):
        self._call("save")
        if path is None and not self._doc.path:
            raise ValueError("the sketch was never saved: give a path")
        return self._doc.save(path)

    def export(self, path, dpi=300):
        self._call("export")
        with open(path, "wb") as f:
            f.write(b"%PDF-1.4 fake export\n" if path.lower().endswith(".pdf") else tiny_png(10, 10))
        self.exports.append((path, dpi))
        return os.path.abspath(path)

    def set_selection(self, ids):
        self._call("set_selection")
        for i in ids:
            if not self._doc.has(i):
                raise ValueError(f"no object with id {i!r}")
        self.selection = list(ids)

    def set_view(self, rect=None, ids=None, margin=0.15):
        self._call("set_view")
        if rect is None:
            b = self._doc.bounds(ids) if ids else self._doc.bounds()
            rect = b or (0, 0, 100, 100)
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        self.view = {"x0": rect[0] - margin * w, "y0": rect[1] - margin * h, "x1": rect[2] + margin * w,
                     "y1": rect[3] + margin * h, "pixels_per_unit": 2.0}
        return dict(self.view)

    def set_marks(self, marks):
        self._call("set_marks")
        stored = []
        for m in marks:
            m = dict(m)
            if not m.get("id"):
                self._mark_ids += 1
                m["id"] = f"m{self._mark_ids}"
            stored.append(m)
        self.marks = stored
        return [dict(m) for m in stored]

    def show_note(self, text):
        self._call("show_note")
        self.notes.append(text)

    def picture(self, what="view", rect=None, width=1200, show_ids=False, show_grid=False, show_selection=True,
                show_marks=True):
        self._call("picture")
        if what == "view":
            r = (self.view["x0"], self.view["y0"], self.view["x1"], self.view["y1"])
        elif what == "sketch":
            r = self._doc.bounds() or (0, 0, 100, 100)
        elif what == "rect":
            r = rect
        else:
            raise ValueError(f"what must be view, sketch or rect, got {what!r}")
        width = max(200, min(3000, int(width)))
        w, h = max(r[2] - r[0], 1e-9), max(r[3] - r[1], 1e-9)
        height = max(1, int(round(width * h / w)))
        return {"png": tiny_png(width, height), "width": width, "height": height,
                "rect": {"x0": r[0], "y0": r[1], "x1": r[2], "y1": r[3]}}

    def mutating_calls(self):
        return [c for c, _ in self.calls if c not in ("state", "picture")]


def beam_doc():
    """A document with one beam e1 (by the user) and nothing to undo."""
    doc = SketchDocument(name="Balken")
    doc.add("beam", {"ax": 0, "ay": 0, "bx": 180, "by": 0, "scale_factor": 30})
    doc._undo.clear()
    return doc


# ----------------------------------------------------------------------------------------- environment
class Home:
    """MECHANICSSKETCHES_HOME and the test mutex name in os.environ, restored by ``close()``."""

    def __init__(self, folder):
        self.folder = str(folder)
        os.makedirs(self.folder, exist_ok=True)
        self._old = {k: os.environ.get(k) for k in ("MECHANICSSKETCHES_HOME", "MECHANICSSKETCHES_MCP_MUTEX")}
        os.environ["MECHANICSSKETCHES_HOME"] = self.folder
        os.environ["MECHANICSSKETCHES_MCP_MUTEX"] = f"MechanicsSketchesMCP-test-{os.getpid()}-{id(self)}"

    def close(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def child_env(extra=None):
    """Environment for a child process: this copy of the package first, our test home, no pyc files written."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([PKG_PARENT, TESTS])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("QT_QPA_PLATFORM", None)
    assert env.get("MECHANICSSKETCHES_HOME"), "tests must set MECHANICSSKETCHES_HOME"
    env.update(extra or {})
    return env


def wait_for(predicate, timeout=10.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(f"timed out after {timeout} s waiting for {what}")


def dead_pid():
    """The pid of a process that has ended."""
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait(30)
    return p.pid


# ----------------------------------------------------------------------------------------- bridge client
class BridgeClient:
    """A raw client of a bridge over the real transport (what mcp_server.Link does, without retries)."""

    def __init__(self, record=None, token=None, agent="pytest", hello=True):
        from MechanicsSketches import agent_common as common
        self.common = common
        if record is None:
            editors = common.list_editors()
            assert len(editors) == 1, editors
            record = editors[0]
        self.record = record
        self.conn = common.connect(record["address"])
        self.n = 0
        common.handshake_client(self.conn, token or record["token"], 5.0)
        self.hello = self.request("hello", {"agent": agent, "pid": os.getpid()}) if hello else None

    def request(self, cmd, args=None, timeout=30.0):
        self.n += 1
        self.common.send(self.conn, {"id": self.n, "cmd": cmd, "args": args or {}})
        msg = self.common.recv(self.conn, timeout)
        assert msg.get("id") == self.n, msg
        return msg["answer"]

    def close(self):
        with contextlib.suppress(Exception):
            self.conn.close()


@contextlib.contextmanager
def running_bridge(host=None, level=None, invoke=None):
    """A started bridge on a FakeHost (calls run on the connection threads); stopped afterwards."""
    from MechanicsSketches.agent_bridge import create_bridge
    host = host or FakeHost(beam_doc())
    bridge = create_bridge(host, invoke or (lambda fn: fn()))
    if level:
        bridge.set_level(level)
    bridge.start()
    assert bridge.error is None, bridge.error
    try:
        yield bridge, host
    finally:
        bridge.stop()


class HelperEditor:
    """A second editor process: a bridge on a FakeHost in its own Python (tests/agent_helper_editor.py)."""

    def __init__(self, name="Zweites Fenster"):
        self.proc = subprocess.Popen([sys.executable, os.path.join(TESTS, "agent_helper_editor.py"), name],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=child_env(), text=True)
        line = self.proc.stdout.readline()
        assert line.startswith("READY"), line + self.proc.stderr.read()
        self.pid = int(line.split()[1])

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(15)
        except Exception:  # noqa: BLE001
            self.proc.kill()
            self.proc.wait(15)


# ----------------------------------------------------------------------------------------- MCP over stdio
class StdioMcp:
    """A raw JSON-RPC client of ``python -m MechanicsSketches.mcp_server`` over the child's stdin/stdout.

    Independent of the MCP SDK version on either side; every wait has a timeout.
    """

    def __init__(self, extra_args=(), env=None, python=None):
        self.proc = subprocess.Popen([python or sys.executable, "-m", "MechanicsSketches.mcp_server", *extra_args],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env or child_env(), cwd=tempfile.gettempdir())
        self.lines = queue.Queue()
        self.stdout_raw = []
        self.stderr = []
        self.n = 0
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.stdout_raw.append(line)
            self.lines.put(line)
        self.lines.put(None)

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr.append(line.decode("utf-8", "replace"))

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def request(self, method, params=None, timeout=60.0):
        self.n += 1
        n = self.n
        msg = {"jsonrpc": "2.0", "id": n, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError(f"no answer to {method} within {timeout} s; stderr: {''.join(self.stderr)[-2000:]}")
            try:
                line = self.lines.get(timeout=left)
            except queue.Empty:
                continue
            if line is None:
                raise AssertionError(f"the server ended; stderr: {''.join(self.stderr)[-3000:]}")
            obj = json.loads(line)
            if obj.get("id") == n:
                if "error" in obj:
                    raise AssertionError(f"{method}: {obj['error']}")
                return obj["result"]

    def initialize(self):
        result = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "pytest-stdio", "version": "1.0"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def call(self, name, arguments=None, timeout=120.0):
        return self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)

    def close(self, timeout=20.0):
        """Close stdin and wait for the server to end; returns its exit code (kills it after the timeout)."""
        with contextlib.suppress(Exception):
            self.proc.stdin.close()
        try:
            return self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(15)
            raise AssertionError(f"the MCP server did not end within {timeout} s after stdin closed")


def answer_json(result):
    """The JSON object of the first text block of a tools/call result (wire dict)."""
    return json.loads(result["content"][0]["text"])


def images(result):
    return [base64.b64decode(c["data"]) for c in result["content"] if c.get("type") == "image"]


# ----------------------------------------------------------------------------------------- MCP in memory
def _wire(model):
    return model.model_dump(by_alias=True, exclude_none=True, mode="json")


class _Session:
    """The same few calls on a 1.x ClientSession and a 2.x Client, answering wire-shaped dicts."""

    def __init__(self, s, instructions, server_info):
        self.s = s
        self.instructions = instructions
        self.server_info = _wire(server_info) if server_info is not None else {}

    async def tools(self):
        return [_wire(t) for t in (await self.s.list_tools()).tools]

    async def call(self, name, arguments=None):
        return _wire(await self.s.call_tool(name, arguments or {}))

    async def resources(self):
        return [_wire(r) for r in (await self.s.list_resources()).resources]

    async def read(self, uri):
        return _wire(await self.s.read_resource(uri))


@contextlib.asynccontextmanager
async def mcp_memory_session(server):
    """An initialized in-memory MCP client session on ``server`` (SDK 1.x or 2.x)."""
    try:
        from mcp import Client                       # SDK 2.x
    except ImportError:
        Client = None
    if Client is not None:
        async with Client(server, mode="legacy") as c:
            yield _Session(c, c.instructions, c.server_info)
        return
    import anyio
    import mcp.types as types
    from mcp.client.session import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams
    async with create_client_server_memory_streams() as (client_streams, server_streams):
        async with anyio.create_task_group() as tg:
            async def run_server():
                await server.run(server_streams[0], server_streams[1], server.create_initialization_options(),
                                 raise_exceptions=True)
            tg.start_soon(run_server)
            async with ClientSession(client_streams[0], client_streams[1],
                                     client_info=types.Implementation(name="pytest-memory", version="1.0")) as s:
                init = await s.initialize()
                yield _Session(s, init.instructions, init.serverInfo)
            tg.cancel_scope.cancel()


def run_async(fn, *args):
    import anyio
    return anyio.run(fn, *args)


# ----------------------------------------------------------------------------------------- without pytest
class _MonkeyPatch:
    def __init__(self):
        self._undo = []

    def setenv(self, name, value):
        old = os.environ.get(name)
        os.environ[name] = str(value)
        self._undo.append(lambda: os.environ.pop(name, None) if old is None else os.environ.__setitem__(name, old))

    def delenv(self, name, raising=True):
        old = os.environ.pop(name, None)
        if old is not None:
            self._undo.append(lambda: os.environ.__setitem__(name, old))

    def setattr(self, target, name, value):
        old = getattr(target, name)
        setattr(target, name, value)
        self._undo.append(lambda: setattr(target, name, old))

    def undo(self):
        for fn in reversed(self._undo):
            fn()
        self._undo.clear()


def main_without_pytest(namespace, only=None):
    """Run the test_* functions of a module (arguments tmp_path and monkeypatch only). Returns an exit code."""
    import inspect
    failed = 0
    names = [n for n in namespace if n.startswith("test_") and callable(namespace[n])]
    for name in names:
        if only and name not in only:
            continue
        fn = namespace[name]
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="mstest-"))
        mp = _MonkeyPatch()
        kwargs = {}
        params = inspect.signature(fn).parameters
        if "tmp_path" in params:
            kwargs["tmp_path"] = tmp
        if "monkeypatch" in params:
            kwargs["monkeypatch"] = mp
        t0 = time.monotonic()
        try:
            fn(**kwargs)
            print(f"PASSED {name} ({time.monotonic() - t0:.1f} s)", flush=True)
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAILED {name}\n{traceback.format_exc()}", flush=True)
        finally:
            mp.undo()
            shutil.rmtree(tmp, ignore_errors=True)
    print(f"{len(names) - failed} passed, {failed} failed", flush=True)
    return 1 if failed else 0
