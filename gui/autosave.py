"""Crash-safe autosave and recovery.

While a window has unsaved changes, its sketch is written every
``autosave_seconds`` to ``<app data>/autosave/autosave-<pid>.json`` (atomic
replace). The file is deleted when the sketch is saved, discarded or the
window closes normally. At the next start, files of processes that are no
longer running are offered for recovery.
"""

import json
import os
import sys
import tempfile
import time

from ..platform_util import app_data_dir


def autosave_dir():
    path = os.path.join(app_data_dir(), "autosave")
    os.makedirs(path, exist_ok=True)
    return path


def autosave_path(pid=None):
    return os.path.join(autosave_dir(), f"autosave-{pid or os.getpid()}.json")


def write(document, pid=None):
    """Write the document's state; returns the file path (or None on failure)."""
    data = {"autosave_of": document.path, "name": document.name,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": pid or os.getpid(),
            "sketch": document.to_sketch()}
    path = autosave_path(pid)
    try:
        fd, tmp = tempfile.mkstemp(prefix=".autosave-", suffix=".tmp", dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
        return path
    except (OSError, TypeError, ValueError):
        return None


def remove(pid=None):
    try:
        os.unlink(autosave_path(pid))
    except OSError:
        pass


def _alive(pid):
    if pid == os.getpid():
        return True
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
    if not handle:
        return False
    try:
        return kernel32.WaitForSingleObject(handle, 0) == 0x102   # WAIT_TIMEOUT: running
    finally:
        kernel32.CloseHandle(handle)


def orphans():
    """Autosave files of editors that are not running: ``[(path, data)]``."""
    out = []
    for fn in sorted(os.listdir(autosave_dir())):
        if not (fn.startswith("autosave-") and fn.endswith(".json")):
            continue
        path = os.path.join(autosave_dir(), fn)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            pid = int(data.get("pid", 0))
        except (OSError, ValueError, TypeError):
            continue
        if not _alive(pid):
            out.append((path, data))
    return out
