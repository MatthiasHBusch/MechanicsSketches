"""Small platform helpers shared by the editor, the MCP server and the installer.

Nothing here imports Qt or matplotlib, so the MCP server can use it without
loading the GUI stack.

Contract (the Inno Setup script and both processes rely on these names):

* ``APP_NAME``            folder name under the per-user data directory
* ``EDITOR_MUTEX``        named mutex held while an editor window is open
* ``MCP_MUTEX``           named mutex held while an MCP server process runs
* ``SKETCH_EXTENSION``    file extension of a saved sketch (JSON inside)
* ``ENV_HOME``            environment variable that overrides the data directory
"""

import os
import sys

APP_NAME = "MechanicsSketches"
EDITOR_MUTEX = "MechanicsSketchesEditor"
MCP_MUTEX = "MechanicsSketchesMCP"
SKETCH_EXTENSION = ".msketch"
ENV_HOME = "MECHANICSSKETCHES_HOME"

_held_mutexes = []  # keeps the handles alive for the lifetime of the process


def app_data_dir(create=True):
    """Return the per-user directory for settings, the discovery files and logs.

    Order: the environment variable ``MECHANICSSKETCHES_HOME`` (used by the
    tests so that they never touch the real profile), then
    ``%LOCALAPPDATA%\\MechanicsSketches`` on Windows,
    ``~/Library/Application Support/MechanicsSketches`` on macOS and
    ``$XDG_DATA_HOME/MechanicsSketches`` (default ``~/.local/share``) elsewhere.

    Args:
        create: Create the directory if it does not exist (default True).

    Returns:
        The absolute path as a string.
    """
    override = os.environ.get(ENV_HOME)
    if override:
        path = os.path.abspath(override)
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        path = os.path.join(base, APP_NAME)
    elif sys.platform == "darwin":
        path = os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, APP_NAME)
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def hold_named_mutex(name):
    """Create a Windows named mutex and keep it until the process ends.

    The installer lists ``EDITOR_MUTEX`` and ``MCP_MUTEX`` in ``AppMutex``, so
    Setup and the uninstaller wait until the editor and the MCP server have
    ended instead of replacing files that are in use.

    Args:
        name: Name of the mutex, e.g. ``EDITOR_MUTEX``.

    Returns:
        True if this process created the mutex, False if another process
        already holds one of that name. Always True on platforms other than
        Windows, where nothing is created.
    """
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, name)
    already_exists = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    if handle:
        _held_mutexes.append(handle)
    return not already_exists
