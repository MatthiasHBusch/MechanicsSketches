"""Editor settings in a JSON file in ``platform_util.app_data_dir()``.

File: ``<app data>/editor_settings.json`` (the environment variable
``MECHANICSSKETCHES_HOME`` moves the folder - tests use it so they never
touch the real profile). Not QSettings/registry, so a stripped or portable
installation keeps everything in one folder the uninstaller knows.

Unknown keys are kept; broken files are replaced by the defaults (a copy of
the broken file is kept as ``editor_settings.json.bad``).

Several editor windows (processes) share the file: saving writes only the
keys this window changed and takes the others from the file as it is now, so
one window does not undo another's changes (language, recent files, ...).

The file holds only settings that were set, never the defaults: a default
that changes in a later version then reaches everybody who had not chosen a
value. Editors before that rule wrote every default into the file; see
:func:`_without_old_defaults`.
"""

import copy
import json
import math
import os
import tempfile

from ..platform_util import app_data_dir

FILE_NAME = "editor_settings.json"
MAX_RECENT = 10

DEFAULTS = {
    "language": "en",              # "en" or "de" (applied at the next start)
    "recent_files": [],
    "window_geometry": None,       # base64 of QMainWindow.saveGeometry()
    "window_state": None,          # base64 of QMainWindow.saveState()
    "show_grid": True,
    "snap_grid": True,
    "snap_objects": True,
    "grid_step": 10.0,             # sketch units
    "keep_tool": False,            # stay in a placement tool after placing
    "new_scale_factor": 30.0,      # scale_factor of newly placed elements
    "new_fontsize": 30.0,          # font size of new text objects (labels: 1 * scale_factor)
    "new_linewidth": 1.5,          # line width of new primitives (elements: 0.05 * scale_factor)
    "autosave_seconds": 60,        # 0 = off
    "last_dir": "",
    "code_font_size": 10,
    "script_timeout_seconds": 30,  # code panel and Python import: stop a script after this
}

#: The defaults of the editors that stored all of them (until December 2026).
_OLD_DEFAULTS = {
    "language": "en", "recent_files": [], "window_geometry": None, "window_state": None,
    "show_grid": True, "snap_grid": True, "snap_objects": True, "grid_step": 10.0,
    "keep_tool": False, "new_scale_factor": 13.5, "new_fontsize": 20.0, "new_linewidth": 1.0,
    "autosave_seconds": 60, "last_dir": "", "code_font_size": 10, "script_timeout_seconds": 30,
}


def _without_old_defaults(stored):
    """The settings somebody chose, from a file with every default written out.

    Such a file is recognised by holding every key. A value equal to the default of that time
    was not chosen (as far as anyone can tell), so today's default applies.
    """
    if not all(k in stored for k in _OLD_DEFAULTS):
        return stored
    return {k: v for k, v in stored.items() if k not in _OLD_DEFAULTS or v != _OLD_DEFAULTS[k]}


def positive(settings, key):
    """The setting as a number > 0; its default if the stored value is none."""
    try:
        value = float(settings.get(key))
    except (TypeError, ValueError):
        value = 0.0
    return value if value > 0 and math.isfinite(value) else float(DEFAULTS[key])


class Settings:
    """Load, query and store the editor settings.

    Args:
        path: File to use (default ``<app data>/editor_settings.json``).
    """

    def __init__(self, path=None):
        self.path = path or os.path.join(app_data_dir(), FILE_NAME)
        self.data = copy.deepcopy(DEFAULTS)
        self._changed = set()        # keys set here and not yet written
        self._chosen = set()         # keys that belong into the file
        self.load()

    def _read(self):
        """The stored dict, or None if there is no usable file (a broken one is set aside)."""
        if not os.path.exists(self.path):
            return None
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
            if not isinstance(stored, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            try:
                os.replace(self.path, self.path + ".bad")
            except OSError:
                pass
            return None
        return _without_old_defaults(stored)

    def load(self):
        for k, v in (self._read() or {}).items():
            self.data[k] = v
            self._chosen.add(k)

    def save(self):
        """Write the settings atomically, keeping what other windows stored meanwhile.

        Failures are ignored (settings are not precious).
        """
        stored = self._read() or {}
        for k, v in stored.items():
            if k not in self._changed:
                self.data[k] = v
                self._chosen.add(k)
        try:
            folder = os.path.dirname(self.path)
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=folder)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in self.data.items() if k in self._chosen}, f, indent=1)
            os.replace(tmp, self.path)
            self._changed.clear()
        except OSError:
            pass

    def get(self, key, default=None):
        if key in self.data:
            return self.data[key]
        return DEFAULTS.get(key, default)

    def set(self, key, value, save=True):
        self.data[key] = value
        self._changed.add(key)
        self._chosen.add(key)
        if save:
            self.save()

    # ----------------------------------------------------------- recent files
    def _refresh(self, key):
        """Take ``key`` from the file (another window may have changed it), unless set here."""
        if key in self._changed:
            return
        stored = self._read() or {}
        if key in stored:
            self.data[key] = stored[key]

    def recent_files(self):
        self._refresh("recent_files")
        files = self.data.get("recent_files") or []
        return [f for f in files if isinstance(f, str)]

    def add_recent(self, path):
        path = os.path.abspath(path)
        files = [f for f in self.recent_files() if os.path.normcase(f) != os.path.normcase(path)]
        self.set("recent_files", ([path] + files)[:MAX_RECENT])

    def remove_recent(self, path):
        self.set("recent_files", [f for f in self.recent_files()
                                  if os.path.normcase(f) != os.path.normcase(path)])
