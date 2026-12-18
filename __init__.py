# MechanicsSketches package
# Provides tools for creating engineering mechanics sketches

# Single source of the version: pyproject.toml, the installer and the MCP server read it from here.
__version__ = "1.1.0"

import os
import sys

# =============================================================================
# Automatic Headless Mode Setup
# =============================================================================
# Set offscreen Qt platform BEFORE importing any Qt modules.
# This allows headless rendering to work automatically when importing the package.
# 
# When user runs editor directly (python editor.py), this code doesn't run,
# so the editor uses normal display. Only script/library usage triggers offscreen.
#
# User can override by setting QT_QPA_PLATFORM before importing.

def _setup_headless_qt():
    """Configure Qt for headless rendering if not already configured."""
    # Don't override user's explicit setting
    if 'QT_QPA_PLATFORM' in os.environ:
        return
    
    # Check if a QApplication already exists (e.g., running inside editor)
    # Can't import Qt to check this, but we can check if Qt modules are loaded
    if 'PyQt5.QtWidgets' in sys.modules:
        return  # Qt already loaded, don't change platform
    
    # Set offscreen platform for headless use
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'

_setup_headless_qt()


def _setup_editor_start():
    """When this process IS the editor (``-m MechanicsSketches.app`` or the gui
    script), keep matplotlib's font cache in the editor's data folder (which the
    uninstaller removes) instead of ``~/.matplotlib``. Must run before the
    import of matplotlib below; library use is not affected."""
    argv = list(getattr(sys, "orig_argv", None) or [])
    editor = any(a == "-m" and argv[i + 1] == "MechanicsSketches.app"
                 for i, a in enumerate(argv[:-1]))
    exe = os.path.basename(sys.argv[0]).lower() if sys.argv and sys.argv[0] else ""
    editor = editor or (exe.startswith("mechanicssketches") and "mcp" not in exe)
    if editor and "MPLCONFIGDIR" not in os.environ:
        from .platform_util import app_data_dir
        os.environ["MPLCONFIGDIR"] = os.path.join(app_data_dir(), "matplotlib")


_setup_editor_start()

# =============================================================================
# Package Exports
# =============================================================================
from .base import *
from .elements import *

# Editing layer (pure Python, used by the editor, the code panel and the MCP server)
from . import registry                     # element/parameter catalogue
from .document import SketchDocument       # ids, operations, undo/redo, file I/O
from .codegen import to_python, from_python, run_script

# The renderers are loaded on first use: importing them pulls in matplotlib
# (renderer) and PyQt5 with a QApplication (qt_renderer). Processes that never
# draw - the MCP server above all, which must not load Qt - stay light.
# ``MechanicsSketches.render``, ``from MechanicsSketches import render`` and
# ``from MechanicsSketches import *`` work as before (see __all__ below).
_LAZY = {
    "mpl_render": ("renderer", "mpl_render"),       # matplotlib renderer (original)
    "render": ("qt_renderer", "render"),            # Qt renderer (new)
    "RenderError": ("qt_renderer", "RenderError"),  # Error type for catching render failures
    "renderer": ("renderer", None),
    "qt_renderer": ("qt_renderer", None),
}


def __getattr__(name):
    """Load a renderer name on first access (PEP 562)."""
    try:
        module_name, attr = _LAZY[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    import importlib
    module = importlib.import_module(f".{module_name}", __name__)
    value = module if attr is None else getattr(module, attr)
    globals()[name] = value
    return value


# Everything a star import gave before the renderers became lazy, plus the lazy names.
__all__ = sorted({n for n in globals() if not n.startswith("_")} | set(_LAZY))
