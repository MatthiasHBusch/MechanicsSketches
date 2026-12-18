"""What the agent bridge (inside the editor) and the MCP server (its own process) share.

Pure standard library: no Qt, no MCP SDK. Three parts:

* **Files in** ``platform_util.app_data_dir()``:
  ``agent_settings.json`` holds the agent level the user chose last
  (``{"level": "edit"}``); ``editors/<pid>.json`` is the discovery file of one
  running editor (pid, pipe address, token, protocol, version, start time, open
  file). Discovery files are written atomically by the bridge, removed by
  ``stop()``; readers ignore and delete the files of processes that have ended.
* **Transport**: ``multiprocessing.connection`` - a named pipe on Windows
  (``\\\\.\\pipe\\MechanicsSketches-<pid>-<random>``, remote clients rejected),
  a Unix socket in a private folder elsewhere. Nothing a web page can reach.
  After connecting, both sides prove that they know the editor's token with an
  HMAC-SHA256 challenge in each direction (:func:`handshake_server`,
  :func:`handshake_client`); every wait has a timeout, so a peer that connects
  and stays silent cannot block anyone. Then messages are UTF-8 JSON objects
  sent with ``send_bytes`` / ``recv_bytes`` (never ``send`` / ``recv``, which
  unpickle), each at most :data:`MAX_MESSAGE` bytes.
* **How to start things**: :func:`mcp_command` (the MCP server's command line
  for the editor's Agent panel), :func:`editor_command` (the editor's command
  line for the MCP server's ``ms_start_editor``), :func:`installation_folder`.

Wire protocol (version :data:`PROTOCOL`), after the handshake::

    client -> editor  {"id": 1, "cmd": "hello", "args": {"agent": "claude-code 2.1", "pid": 4711, ...}}
    editor -> client  {"id": 1, "answer": {"done": true, "pid": ..., "level": "edit", ...}}
    client -> editor  {"id": 2, "cmd": "edit", "args": {...}}
    editor -> client  {"id": 2, "answer": {"done": true, "revision": 5, ...}}

One connection per MCP server process and editor, kept open; requests are
answered in order. The commands and their levels are listed in
``agent_bridge.COMMANDS``.
"""

import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from multiprocessing import connection as _mpc

from . import __version__
from .agent_api import DEFAULT_LEVEL, LEVELS
from .platform_util import ENV_HOME, app_data_dir

#: Version of the wire protocol between MCP server and bridge.
PROTOCOL = 1
#: Name of the MCP server in a client's configuration.
SERVER_NAME = "mechanics-sketches"
MCP_MODULE = "MechanicsSketches.mcp_server"
EDITOR_MODULE = "MechanicsSketches.app"
SETTINGS_FILE = "agent_settings.json"
EDITORS_DIR = "editors"
#: Marker file next to ``runtime\`` in a Windows installation (installer/mechanicssketches.iss).
MARKER = "mechanicssketches-installation.txt"
#: Largest message in either direction (a picture of 3000 px width fits easily).
MAX_MESSAGE = 64 * 1024 * 1024
#: Seconds each step of the handshake may take.
HANDSHAKE_TIMEOUT = 5.0
#: Environment variable that replaces the name of the MCP server's mutex; for tests only,
#: so that a test server never makes a parallel installer run believe a server is running.
ENV_MCP_MUTEX = "MECHANICSSKETCHES_MCP_MUTEX"
#: PIPE_REJECT_REMOTE_CLIENTS of CreateNamedPipe (not exported by _winapi).
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008

_MAGIC = b"MSKB1"


class ProtocolError(Exception):
    """The peer sent something that is not a message of this protocol."""


class AuthenticationError(ProtocolError):
    """The peer does not know the token (or the editor refused ours)."""


# --------------------------------------------------------------------------------------------- files
def now_text(t=None):
    """Local time as ``YYYY-MM-DD HH:MM:SS`` (activity list, discovery files)."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def editors_dir(create=True):
    """Folder of the discovery files, ``<app data>/editors``."""
    path = os.path.join(app_data_dir(create=create), EDITORS_DIR)
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def settings_path():
    """``<app data>/agent_settings.json``."""
    return os.path.join(app_data_dir(), SETTINGS_FILE)


def write_json_atomic(path, data, private=False):
    """Write JSON to ``path`` through a temporary file and ``os.replace``.

    Args:
        path: Target file.
        data: JSON-serialisable object.
        private: Make the file readable by the owner only (POSIX; on Windows
            the per-user data folder is private already).
    """
    folder = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        if private and os.name == "posix":
            os.chmod(tmp, 0o600)
        for attempt in range(20):                  # a reader may hold the target open for a moment (Windows)
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path):
    """The JSON object in ``path``, or None if it is missing, unreadable or not an object."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_level():
    """The agent level saved by the editor's Agent panel; :data:`DEFAULT_LEVEL` if none is saved."""
    data = read_json(settings_path()) or {}
    level = data.get("level")
    return level if level in LEVELS else DEFAULT_LEVEL


def save_level(level):
    """Save the agent level (keeps the other keys of the settings file)."""
    if level not in LEVELS:
        raise ValueError(f"unknown agent level {level!r}; the levels are {', '.join(LEVELS)}")
    path = settings_path()
    data = read_json(path) or {}
    data["level"] = level
    write_json_atomic(path, data)


def pid_alive(pid):
    """True if a process with this id runs (Windows: never sends a signal)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    handle = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5                # access denied: it exists
    try:
        code = wintypes.DWORD()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok) and code.value == 259              # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def discovery_path(pid=None):
    """``<app data>/editors/<pid>.json`` (default: this process)."""
    return os.path.join(editors_dir(), f"{os.getpid() if pid is None else pid}.json")


def remove_discovery(pid):
    """Delete the discovery file of ``pid`` if it exists."""
    try:
        os.unlink(discovery_path(pid))
    except OSError:
        pass


def list_editors(clean=True):
    """The running editors, oldest first, as their discovery files describe them.

    Files of processes that have ended (and unreadable files of such processes)
    are skipped and, with ``clean``, deleted.

    Returns:
        A list of dicts with at least ``pid``, ``address``, ``token``,
        ``protocol``, ``version``, ``started``.
    """
    folder = editors_dir()
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext != ".json" or not stem.isdigit():
            continue
        pid = int(stem)
        data = read_json(os.path.join(folder, name))
        alive = pid_alive(pid)
        if not alive:
            if clean:
                remove_discovery(pid)
            continue
        if not data or data.get("pid") != pid or not data.get("address") or not data.get("token"):
            continue                       # a live process whose file is being written or is not ours
        found.append(data)
    found.sort(key=lambda d: (d.get("started") or 0, d["pid"]))
    return found


# ----------------------------------------------------------------------------------- how to start
def installation_folder(prefix=None):
    """The folder of the Windows installation this Python belongs to, or None.

    An installation holds :data:`MARKER` next to its ``runtime`` folder (the
    Python), written by the installer.
    """
    folder = os.path.dirname(os.path.abspath(prefix or sys.prefix))
    return folder if os.path.isfile(os.path.join(folder, MARKER)) else None


def is_installed():
    """True if this copy of the package is the one of a Windows installation (inside its runtime folder)."""
    return installation_folder() is not None and _inside(package_parent(), sys.prefix)


def console_python(exe=None):
    """The interpreter for a console process: ``python.exe`` instead of ``pythonw.exe``."""
    exe = os.path.abspath(exe or sys.executable)
    head, tail = os.path.split(exe)
    if tail.lower() == "pythonw.exe" and os.path.isfile(os.path.join(head, "python.exe")):
        return os.path.join(head, "python.exe")
    return exe


def window_python(exe=None):
    """The interpreter for a window process: ``pythonw.exe`` next to ``python.exe`` when there is one."""
    exe = os.path.abspath(exe or sys.executable)
    head, tail = os.path.split(exe)
    if tail.lower() == "python.exe" and os.path.isfile(os.path.join(head, "pythonw.exe")):
        return os.path.join(head, "pythonw.exe")
    return exe


def package_parent():
    """The folder that holds the ``MechanicsSketches`` package folder."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _inside(path, folder):
    try:
        return os.path.commonpath([os.path.normcase(os.path.abspath(path)),
                                   os.path.normcase(os.path.abspath(folder))]) == \
            os.path.normcase(os.path.abspath(folder))
    except ValueError:                     # different drives
        return False


def _python_flags_and_env():
    """(flags, env) a child Python needs to import this very copy of the package.

    An installed copy runs isolated (``-I``: no PYTHONPATH, no user site, no
    current folder). A copy inside the interpreter's own folders (pip install)
    needs nothing. Any other copy (a source checkout found through PYTHONPATH,
    as on the author's machine) needs PYTHONPATH = the folder that holds it,
    because MCP clients start servers with a small environment of their own.
    The data folder override (MECHANICSSKETCHES_HOME) is handed on, so that
    editor and MCP server meet in the same folder.
    """
    env = {}
    parent = package_parent()
    roots = {sys.prefix, sys.base_prefix, getattr(sys, "exec_prefix", sys.prefix)}
    own = any(_inside(parent, r) for r in roots if r)          # the package lives in the interpreter's folders
    if is_installed():
        flags = ["-I"]
    else:
        flags = []
        if not own:
            env["PYTHONPATH"] = parent
    if os.environ.get(ENV_HOME):
        env[ENV_HOME] = os.environ[ENV_HOME]
    return flags, env


def _cmdline(argv):
    if sys.platform == "win32":
        return subprocess.list2cmdline(argv)
    import shlex
    return shlex.join(argv)


def mcp_command():
    """How an MCP client starts the MCP server of this copy of MechanicsSketches.

    Returns:
        ``{"command", "args", "env", "line", "claude_code", "json",
        "installed", "name"}``:

        * ``command``/``args``/``env``: the program (``python.exe`` of the
          running interpreter, never ``pythonw.exe``: the client talks over
          stdin/stdout), its arguments (``-I`` in an installed copy, then
          ``-m MechanicsSketches.mcp_server``) and the environment variables it
          needs beside them (empty for an installed copy).
        * ``line``: the command line (Windows quoting; ``env`` is not in it).
        * ``claude_code``: ``claude mcp add mechanics-sketches --scope user
          [--env K=V ...] -- <command> <args>``.
        * ``json``: ``{"mcpServers": {"mechanics-sketches": {...}}}`` for
          Claude Desktop's ``claude_desktop_config.json`` (backslashes escaped).
    """
    exe = console_python()
    flags, env = _python_flags_and_env()
    args = flags + ["-m", MCP_MODULE]
    entry = {"command": exe, "args": args}
    if env:
        entry["env"] = env
    claude = ["claude", "mcp", "add", SERVER_NAME, "--scope", "user"]
    for k, v in env.items():
        claude += ["--env", f"{k}={v}"]
    claude += ["--", exe] + args
    return {"command": exe, "args": args, "env": env, "installed": is_installed(),
            "name": SERVER_NAME, "line": _cmdline([exe] + args), "claude_code": _cmdline(claude),
            "json": json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2, ensure_ascii=False)}


def editor_command(path=None):
    """(argv, env) that start the editor with this interpreter, as a window process.

    ``pythonw.exe`` when it exists next to the interpreter (no console window),
    ``-I`` in an installed copy, ``-m MechanicsSketches.app [path]``. ``env``
    is the current environment plus what a source checkout needs.
    """
    flags, extra = _python_flags_and_env()
    argv = [window_python()] + flags + ["-m", EDITOR_MODULE]
    if path:
        argv.append(path)
    env = dict(os.environ)
    if "PYTHONPATH" in extra:
        old = env.get("PYTHONPATH")
        parts = [extra["PYTHONPATH"]] + ([old] if old else [])
        env["PYTHONPATH"] = os.pathsep.join(parts)
    env.pop("QT_QPA_PLATFORM", None)          # the editor needs the real display
    return argv, env


def python_command(module):
    """(argv, env) that run ``python -m <module>`` of this copy in a console child process."""
    flags, extra = _python_flags_and_env()
    env = dict(os.environ)
    if "PYTHONPATH" in extra:
        old = env.get("PYTHONPATH")
        env["PYTHONPATH"] = os.pathsep.join([extra["PYTHONPATH"]] + ([old] if old else []))
    return [console_python()] + flags + ["-m", module], env


# --------------------------------------------------------------------------------------- transport
if sys.platform == "win32":
    import _winapi

    class _LocalPipeListener(_mpc.PipeListener):
        """A named-pipe listener that refuses clients on other computers (PIPE_REJECT_REMOTE_CLIENTS)."""

        def _new_handle(self, first=False):
            flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
            if first:
                flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
            return _winapi.CreateNamedPipe(
                self._address, flags,
                _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE | _winapi.PIPE_WAIT
                | _PIPE_REJECT_REMOTE_CLIENTS,
                _winapi.PIPE_UNLIMITED_INSTANCES, _mpc.BUFSIZE, _mpc.BUFSIZE,
                _winapi.NMPWAIT_WAIT_FOREVER, _winapi.NULL)


def new_token():
    """A fresh secret for one editor process (256 bits, hex)."""
    return secrets.token_hex(32)


def listen():
    """Create the editor's listener.

    Returns:
        ``(listener, address)``; ``listener.accept()`` returns a connection
        with ``poll``, ``send_bytes``, ``recv_bytes`` and ``close``.
    """
    if sys.platform == "win32":
        address = rf"\\.\pipe\MechanicsSketches-{os.getpid()}-{secrets.token_hex(8)}"
        return _LocalPipeListener(address), address
    folder = tempfile.mkdtemp(prefix="mskb-")            # mode 0700
    address = os.path.join(folder, "s")
    return _mpc.Listener(address, family="AF_UNIX"), address


def connect(address):
    """Connect to an editor's listener (no handshake yet). Raises OSError if nobody listens."""
    family = "AF_PIPE" if address.startswith("\\\\") else "AF_UNIX"
    return _mpc.Client(address, family=family)


def wake(address):
    """Connect and close at once, so that a blocked ``accept()`` returns (used when stopping)."""
    try:
        connect(address).close()
    except Exception:  # noqa: BLE001 - nobody listens any more: nothing to wake
        pass


def recv_raw(conn, timeout, maxlength=MAX_MESSAGE):
    """Receive one message (bytes) or raise TimeoutError, EOFError or OSError."""
    if not conn.poll(timeout):
        raise TimeoutError(f"no message within {timeout:g} s")
    return conn.recv_bytes(maxlength)


def send(conn, obj):
    """Send one JSON object."""
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=_json_default).encode("utf-8")
    if len(data) > MAX_MESSAGE:
        raise ProtocolError(f"message of {len(data):,} bytes is larger than {MAX_MESSAGE:,}")
    conn.send_bytes(data)


def _json_default(value):
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    raise TypeError(f"not JSON-serialisable: {type(value).__name__}")


def decode(data):
    """The JSON object in ``data`` (bytes); ProtocolError if it is none."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError(f"malformed message: {exc}") from None
    if not isinstance(obj, dict):
        raise ProtocolError("malformed message: not a JSON object")
    return obj


def recv(conn, timeout, maxlength=MAX_MESSAGE):
    """Receive one JSON object (see :func:`recv_raw` and :func:`decode`)."""
    return decode(recv_raw(conn, timeout, maxlength))


def _mac(token, label, nonce):
    return hmac.new(token.encode("ascii"), label + nonce, hashlib.sha256).digest()


def handshake_server(conn, token, timeout=HANDSHAKE_TIMEOUT):
    """Editor side: check that the peer knows the token, then prove that we do.

    Raises:
        AuthenticationError: Wrong token (the peer is told FAILURE).
        TimeoutError, EOFError, OSError: The peer was too slow or went away.
    """
    nonce = os.urandom(32)
    conn.send_bytes(_MAGIC + b" CHALLENGE " + nonce)
    answer = recv_raw(conn, timeout, 256)
    if len(answer) != 64 or not hmac.compare_digest(answer[:32], _mac(token, b"client", nonce)):
        try:
            conn.send_bytes(_MAGIC + b" FAILURE")
        except OSError:
            pass
        raise AuthenticationError("the client does not know the token")
    conn.send_bytes(_MAGIC + b" WELCOME " + _mac(token, b"server", answer[32:]))


def handshake_client(conn, token, timeout=HANDSHAKE_TIMEOUT):
    """MCP server side: answer the editor's challenge and check its proof.

    Raises:
        AuthenticationError: The editor refused the token, or its proof is wrong.
        ProtocolError: The peer is not a MechanicsSketches editor.
        TimeoutError, EOFError, OSError: The editor was too slow or went away.
    """
    head = _MAGIC + b" CHALLENGE "
    challenge = recv_raw(conn, timeout, 256)
    if not challenge.startswith(head) or len(challenge) != len(head) + 32:
        raise ProtocolError("the peer is not a MechanicsSketches editor (unexpected greeting)")
    nonce = os.urandom(32)
    conn.send_bytes(_mac(token, b"client", challenge[len(head):]) + nonce)
    reply = recv_raw(conn, timeout, 256)
    welcome = _MAGIC + b" WELCOME "
    if not reply.startswith(welcome):
        raise AuthenticationError("the editor refused the token (its discovery file may be out of date)")
    if not hmac.compare_digest(reply[len(welcome):], _mac(token, b"server", nonce)):
        raise AuthenticationError("the editor's proof of the token is wrong")


def discovery_record(address, token, file=None):
    """The content of this process's discovery file."""
    return {"pid": os.getpid(), "address": address, "token": token, "protocol": PROTOCOL,
            "version": __version__, "started": time.time(), "started_text": now_text(),
            "file": file, "python": sys.executable}
