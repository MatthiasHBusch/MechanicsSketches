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
"""

import copy
import json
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
    "new_scale_factor": 13.5,      # scale_factor of newly placed elements
    "new_fontsize": 20.0,          # font size of new text objects
    "new_linewidth": 1.0,          # line width of new primitives
    "autosave_seconds": 60,        # 0 = off
    "last_dir": "",
    "code_font_size": 10,
    "script_timeout_seconds": 30,  # code panel and Python import: stop a script after this
}


class Settings:
    """Load, query and store the editor settings.

    Args:
        path: File to use (default ``<app data>/editor_settings.json``).
    """

    def __init__(self, path=None):
        self.path = path or os.path.join(app_data_dir(), FILE_NAME)
        self.data = copy.deepcopy(DEFAULTS)
        self._changed = set()        # keys set here and not yet written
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
        return stored

    def load(self):
        stored = self._read()
        for k, v in (stored or {}).items():
            self.data[k] = v

    def save(self):
        """Write the keys changed here atomically, keeping what other windows stored meanwhile.

        Failures are ignored (settings are not precious).
        """
        stored = self._read() or {}
        for k, v in stored.items():
            if k not in self._changed:
                self.data[k] = v
        try:
            folder = os.path.dirname(self.path)
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=folder)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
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
