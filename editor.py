"""Compatibility module: the editor now lives in the subpackage ``gui``.

Library 1.1 had the whole editor in this file. Scripts and tests keep
working with the old imports::

    from MechanicsSketches.editor import SketchScene, MainWindow
    from MechanicsSketches.editor import GLine, GText, GGroup, apply_pen_linestyle
    from MechanicsSketches.editor import COMPONENT_FACTORIES, COMPONENT_ADD_FUNCTIONS

New code should import from ``MechanicsSketches.gui`` (see its docstring for
the module map) and start the editor with ``python -m MechanicsSketches.app``.
"""

from enum import Enum, auto

from . import registry as _registry
from .codegen import to_python as _to_python
from .document import _union, object_bounds
from .gui.items import (FONTSIZE_SCALE, GEOMETRY_SCALE, LINEWIDTH_SCALE, GArc, GCircle,  # noqa: F401
                        GEllipse, GGroup, GLine, GPolygon, GPolyline, GText, SketchItemMixin,
                        apply_pen_linestyle)
from .gui.mainwindow import MainWindow  # noqa: F401
from .gui.scene import SketchScene  # noqa: F401
from .gui.textrender import MATH_FONTS, get_math_font, render_mpl_svg, render_typst  # noqa: F401

__all__ = ["SketchScene", "MainWindow", "GLine", "GCircle", "GPolygon", "GArc", "GPolyline",
           "GEllipse", "GText", "GGroup", "apply_pen_linestyle", "render_mpl_svg", "render_typst",
           "get_math_font", "COMPONENT_FACTORIES", "COMPONENT_ADD_FUNCTIONS",
           "regenerate_component", "generate_python_script", "calculate_sketch_bounds",
           "calculate_auto_zoom", "EditorMode"]


class EditorMode(Enum):
    """Tools of the 1.1 editor (kept for old imports; the editor uses gui.tools)."""
    SELECT = auto()
    DRAW_LINE = auto()
    DRAW_CIRCLE = auto()
    DRAW_RECT = auto()
    DRAW_TEXT = auto()
    PLACE_COMPONENT = auto()


#: c_type -> make_* function, for every registered element (from the registry).
COMPONENT_FACTORIES = {n: _registry.get_spec(n).make for n in _registry.element_names("component")}
#: c_type -> name of the add_* function (for code generation).
COMPONENT_ADD_FUNCTIONS = {n: _registry.get_spec(n).add_name
                           for n in _registry.element_names("component")}


def regenerate_component(obj):
    """Rebuild a component's primitives from its c_params (in place); False if not possible."""
    if _registry.object_kind(obj) != "component":
        return False
    try:
        _registry.regenerate(obj)
        return True
    except (ValueError, TypeError):
        return False


def generate_python_script(sketch, output_pdf_name=None):
    """A Python script that rebuilds the sketch (now ``codegen.to_python``)."""
    return _to_python(sketch, output=output_pdf_name)


def calculate_sketch_bounds(sketch):
    """(min_x, min_y, max_x, max_y) of all objects, or None if empty (document.object_bounds)."""
    return _union(object_bounds(o) for o in sketch.get("objects", []) if isinstance(o, dict))


def calculate_auto_zoom(sketch, view_width, view_height, margin_factor=0.1):
    """Zoom factor that fits the sketch into a view of the given pixel size."""
    bounds = calculate_sketch_bounds(sketch)
    if bounds is None:
        return 5.0
    w = max(bounds[2] - bounds[0], 0.01)
    h = max(bounds[3] - bounds[1], 0.01)
    zoom = min(view_width * (1 - 2 * margin_factor) / w, view_height * (1 - 2 * margin_factor) / h)
    return max(0.1, min(50.0, zoom))


if __name__ == "__main__":
    import sys
    from .app import main
    sys.exit(main())
