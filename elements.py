"""Mechanical elements: ``make_*`` (primitive list) and ``add_*`` (component).

Every element exists as a pair:

* ``make_<type>(...)`` returns a list of primitives (pure function);
* ``add_<type>(sketch, ..., name="")`` appends a *component* group
  ``{"type": "group", "name", "objects", "c_type": "<type>", "c_params": {...}}``
  and returns it. ``c_params`` holds every argument of ``make_<type>`` so the
  component can be regenerated (``registry.regenerate``) and edited.

Conventions shared by all elements:

* Coordinates (``cx, cy``, ``ax, ay, bx, by`` ...) and explicit lengths
  (``length``, ``radius`` ...) are sketch units; ``scale_factor`` scales the
  symbol itself (line widths, arrow heads, hatching, label size) - a beam's
  length follows its end points, its thickness follows ``scale_factor``.
* Angles are degrees, counter-clockwise positive. ``angle_deg=0`` is the
  natural orientation for a horizontal beam (see each element).
* Base line width is ``0.05 * scale_factor``; ``linewidth_scale`` multiplies
  it, ``color`` colours lines, filled heads and the label together.
* Labels: ``annotation`` (LaTeX allowed, "" = none), ``fontsize_scale``
  (relative to ``scale_factor``), ``fontsize`` (absolute text height in sketch
  units, overrides ``fontsize_scale``), ``offsetx``/``offsety`` (shift in
  sketch units), ``rotate_annotation`` (absolute text rotation in degrees).
"""
import math
from .base import (
    make_line, make_circle, make_rectangle, make_polygon, make_arc, make_text,
    make_polyline, make_ellipse,
    scale, rotate, translate,
    add_to_sketch, make_group
)
from .expressions import as_function, to_serialisable

# --- Shared helpers ---------------------------------------------------------------


def _style(primitives, color="black", linewidth_scale=1.0):
    """Apply an element colour and a line-width factor to a primitive list.

    ``color`` replaces black outlines, black fills (arrow heads, dots) and
    black text; other colours (e.g. a white fill) are kept. Returns the list
    unchanged (same objects) for the defaults, so old drawings stay identical.
    """
    if (color in (None, "black")) and linewidth_scale == 1.0:
        return primitives
    out = []
    for p in primitives:
        p = dict(p)
        if p.get("type") == "group":
            p["objects"] = _style(p["objects"], color, linewidth_scale)
        elif p.get("type") == "text":
            if color not in (None, "black") and p.get("color", "black") == "black":
                p["color"] = color
        else:
            if "lw" in p and linewidth_scale != 1.0:
                p["lw"] = p["lw"] * linewidth_scale
            if color not in (None, "black"):
                if p.get("edgecolor", "black") == "black":
                    p["edgecolor"] = color
                if p.get("facecolor") == "black":
                    p["facecolor"] = color
        out.append(p)
    return out


def _label(annotation, lx, ly, cx, cy, angle_deg, scale_factor, fontsize_scale, fontsize,
           offsetx, offsety, rotate_annotation, ha="center", va="center"):
    """Text primitive at local point (lx, ly) of an element (same pattern as make_force).

    The local point is scaled by ``scale_factor``, rotated by ``angle_deg`` and
    moved to (cx, cy) + (offsetx, offsety); the text itself is upright unless
    ``rotate_annotation`` is set (absolute rotation in degrees).
    """
    fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
    text = make_text(lx, ly, annotation, fs, 10, ha=ha, va=va)
    text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
    text = rotate(text, 0, 0, angle_deg)
    text = translate(text, cx + offsetx, cy + offsety)
    text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
    return text


def _place(primitives, cx, cy, angle_deg, scale_factor):
    """Scale (with line widths), rotate and translate a local primitive list."""
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    return translate(primitives, cx, cy)


def _mirror_x(primitives):
    """Mirror local primitives at the y axis (x -> -x)."""
    out = []
    for p in primitives:
        p = dict(p)
        t = p["type"]
        if t == "line":
            p["x"] = [-x for x in p["x"]]
        elif t in ("polygon", "polyline"):
            p["points"] = [(-x, y) for x, y in p["points"]]
        elif t in ("circle", "ellipse", "text"):
            p["x"] = -p["x"]
            if t == "ellipse":
                p["angle"] = -p.get("angle", 0.0)
        elif t == "arc":
            p["x"] = -p["x"]
            p["theta1"], p["theta2"] = 180.0 - p["theta2"], 180.0 - p["theta1"]
            p["angle"] = -p.get("angle", 0.0)
        out.append(p)
    return out


def _params(local_vars):
    """The c_params of an add_* call: its arguments without ``sketch`` and ``name``."""
    return {k: v for k, v in local_vars.items() if k not in ("sketch", "name")}


def _add_component(sketch, c_type, make_func, params, name, default_name, expr_params=()):
    """Build, name, store and append a component group; returns the group.

    ``expr_params`` lists parameters of kind "expr" whose stored value is
    converted to its JSON form (callables are sampled, see expressions.py).
    """
    objects = make_func(**params)
    stored = dict(params)
    for key in expr_params:
        stored[key] = to_serialisable(stored[key])
    group = make_group(objects, name if name != "" else default_name)
    group["c_type"] = c_type
    group["c_params"] = stored
    add_to_sketch(sketch, group)
    return group


def _hatch_strokes(x0, x1, y, depth, spacing=0.6, lw=0.025, layer=3, up=False):
    """45-degree hatching strokes below (or above) the segment x0..x1 at height y."""
    lines = []
    dy = depth if up else -depth
    x = x0 + depth
    while x <= x1 + 1e-9:
        lines.append(make_line(x, y, x - depth, y + dy, lw, layer))
        x += spacing
    return lines

# --- Festlager ----------------------------------------------------------------

def make_pinned_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, hatching=True,
                        annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                        rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a pinned support (Festlager).

    At angle_deg=0, the support sits below the beam (triangle pointing up,
    hatching below). Designed for a horizontal beam.

    Args:
        cx, cy: Application point (top of the support triangle).
        angle_deg: Rotation in degrees. 0 = supporting from below.
        scale_factor: Uniform scale.
        hatching: Draw the ground hatching strokes under the baseline. Default True.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed left of the triangle. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_pinned_support(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # 0. Geometry constants
    triangle_height = 1.5
    triangle_width = 2.0
    baseline_width = 2.5
    circle_radius = 0.4
    # hatching
    hatching_distance = 0.6
    hatching_length = 0.6
    # linewidth
    base_lw = 0.05

    # 1. Base shape
    primitives = []

    # Triangle
    primitives.append(make_line(0, 0, -triangle_width/2, -triangle_height, base_lw, 3))
    primitives.append(make_line(0, 0,  triangle_width/2, -triangle_height, base_lw, 3))

    # Circle at fix point
    primitives.append(make_circle(0, 0, circle_radius, base_lw, 7))

    # Baseline
    primitives.append(make_line(-baseline_width/2, -triangle_height, baseline_width/2, -triangle_height, base_lw, 3))

    # Hatching
    x = -baseline_width/2 + hatching_length
    while hatching and x <= baseline_width/2 + 1e-9:
        primitives.append(make_line(x, -triangle_height, x - hatching_length, -triangle_height - hatching_length, 0.5 * base_lw, 3))
        x += hatching_distance

    # 2. Transformations
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        # beside the left side of the triangle (new in 1.5, so free of old layouts)
        primitives.append(_label_out(annotation, -0.75, -0.9, -1.0, 0.0, cx, cy, angle_deg,
                                     scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                     rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_pinned_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", hatching=True,
                       annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                       rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Add a pinned support (Festlager) to ``sketch`` as an editable component.

    Draws the same primitives as make_pinned_support and stores every argument in ``c_params`` (``c_type="pinned_support"``), so the component can be regenerated and edited later. Triangle with hinge circle and hatched ground; (cx, cy) = hinge point; angle 0 = below a horizontal beam.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = support below the beam (triangle pointing up). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Festlager (0.0, 0.0, 0.0°)'.
        hatching: Draw the ground hatching strokes under the baseline. Default True.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed left of the triangle. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_pinned_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "pinned_support", make_pinned_support, params, name,
                          f"Festlager ({cx}, {cy}, {angle_deg}°)")

# --- Loslager ----------------------------------------------------------------

def make_roller_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, hatching=True,
                        annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                        rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a roller support (Loslager).

    At angle_deg=0, the support sits below the beam (triangle pointing up,
    hatching below, sliding gap between triangle and baseline).
    Designed for a horizontal beam.

    Args:
        cx, cy: Application point (top of the support triangle).
        angle_deg: Rotation in degrees. 0 = supporting from below.
        scale_factor: Uniform scale.
        hatching: Draw the ground hatching strokes under the baseline. Default True.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed left of the triangle. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_roller_support(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # 0. Geometry constants
    triangle_height = 1.5
    triangle_width = 2.0
    baseline_width = 2.5
    baseline_gap = 0.15
    circle_radius = 0.4
    # hatching
    hatching_distance = 0.6
    hatching_length = 0.6
    # linewidth
    base_lw = 0.05

    # 1. Base shape
    primitives = []

    # Triangle
    primitives.append(make_line(0, 0, -triangle_width/2, -triangle_height + baseline_gap, base_lw, 3))
    primitives.append(make_line(0, 0,  triangle_width/2, -triangle_height + baseline_gap, base_lw, 3))
    primitives.append(make_line(-triangle_width/2, -triangle_height + baseline_gap, triangle_width/2, -triangle_height + baseline_gap, base_lw, 3))

    # Circle at fix point
    primitives.append(make_circle(0, 0, circle_radius, base_lw, 7))

    # Baseline
    primitives.append(make_line(-baseline_width/2, -triangle_height, baseline_width/2, -triangle_height, base_lw, 3))

    # Hatching
    x = -baseline_width/2 + hatching_length
    while hatching and x <= baseline_width/2 + 1e-9:
        primitives.append(make_line(x, -triangle_height, x - hatching_length, -triangle_height - hatching_length, 0.5 * base_lw, 3))
        x += hatching_distance

    # 2. Transformations
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        # beside the left side of the triangle (new in 1.5, so free of old layouts)
        primitives.append(_label_out(annotation, -0.75, -0.9, -1.0, 0.0, cx, cy, angle_deg,
                                     scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                     rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_roller_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", hatching=True,
                       annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                       rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Add a roller support (Loslager) to ``sketch`` as an editable component.

    Draws the same primitives as make_roller_support and stores every argument in ``c_params`` (``c_type="roller_support"``), so the component can be regenerated and edited later. Pinned support with sliding gap above the ground; (cx, cy) = hinge point; angle 0 = below a horizontal beam.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = support below the beam (triangle pointing up). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Loslager (0.0, 0.0, 0.0°)'.
        hatching: Draw the ground hatching strokes under the baseline. Default True.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed left of the triangle. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_roller_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "roller_support", make_roller_support, params, name,
                          f"Loslager ({cx}, {cy}, {angle_deg}°)")

# --- Einspannung ----------------------------------------------------------------

def make_fixed_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, length=1.0, abs_length=None,
                       annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                       rotate_annotation=0, color="black", linewidth_scale=1.0, side="left"):
    """Creates a fixed support / clamped wall (Einspannung), or any hatched wall or ground.

    At angle_deg=0, this is a vertical wall with hatching to the left.
    Designed as the left end of a horizontal beam. With abs_length and
    angle_deg it is also a free-standing ground (90 = horizontal, hatching
    below) or wall of any length and direction.

    Args:
        cx, cy: Point where the wall meets the beam.
        angle_deg: Rotation in degrees. 0 = vertical wall, hatching left.
        scale_factor: Uniform scale.
        length: Length of the support wall as a multiplier (default 1.0).
        abs_length: Absolute length of the wall in scene units (final rendered
                    size, independent of scale_factor). When set, overrides `length`.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the wall. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        side: Side of the wall material at angle_deg=0: "left" or "right" (mirrored hatching). Default "left".

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Raises:
        ValueError: If side is neither "left" nor "right".

    Example:
        >>> prims = make_fixed_support(cx=0.0, cy=0.0, scale_factor=13.5)
        >>> ground = make_fixed_support(cx=0.0, cy=-60.0, angle_deg=90, scale_factor=13.5, abs_length=200.0)
    """
    if side not in ("left", "right"):
        raise ValueError(f"make_fixed_support: side must be 'left' or 'right', got {side!r}")
    out = -1.0 if side == "left" else 1.0        # direction from the wall into the material
    # 0. Geometry constants
    if abs_length is not None:
        baseline_width = abs_length / scale_factor
    else:
        baseline_width = 2.5 * length
    # hatching
    hatching_distance = 0.6
    hatching_length = 0.6
    # linewidth
    base_lw = 0.05
    primitives = []
    # Baseline
    primitives.append(make_line(0, -baseline_width/2, 0, baseline_width/2, base_lw, 3))

    # Hatching
    y = -baseline_width/2 + hatching_length
    while y <= baseline_width/2 + 1e-9:
        primitives.append(make_line(out * hatching_length, y, 0, y - hatching_length, 0.5 * base_lw, 3))
        y += hatching_distance

    # 2. Transformations
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        primitives.append(_label_out(annotation, out * 0.3, baseline_width / 2, 0.0, 1.0, cx, cy,
                                     angle_deg, scale_factor, fontsize_scale, fontsize, offsetx,
                                     offsety, rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_fixed_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, length=1.0, abs_length=None, name="",
                      annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                      rotate_annotation=0, color="black", linewidth_scale=1.0, side="left"):
    """Add a fixed support (Einspannung) to ``sketch`` as an editable component.

    Draws the same primitives as make_fixed_support and stores every argument in ``c_params`` (``c_type="fixed_support"``), so the component can be regenerated and edited later. Clamped wall with hatching; with length and angle also any free-standing ground or wall; (cx, cy) = where the beam meets the wall (its centre); angle 0 = vertical wall, hatching on the left, beam to the right.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = vertical wall with hatching on the left (beam to the right), 90 = horizontal wall with hatching below. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        length: Wall length as a multiple of 2.5*scale_factor (dimensionless, default 1). Default 1.0.
        abs_length: Absolute wall length in sketch units (independent of scale_factor); None = use length. Default None.
        name: Display name; "" (default) = automatic, e.g. 'Einspannung (0.0, 0.0, 0.0°)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the wall. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        side: Side of the wall material at angle_deg=0: 'left' or 'right' (mirrored hatching). Default "left".

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_fixed_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "fixed_support", make_fixed_support, params, name,
                          f"Einspannung ({cx}, {cy}, {angle_deg}°)")

# --- Verschiebehülse / sliding sleeve support ---------------------------------

def make_sleeve_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0,
                        annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                        rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a sliding sleeve support (Verschiebehülse).

    A support that transmits only a moment — it resists rotation but
    allows free translation in both directions (along the beam and
    perpendicular to it). Rendered as a π-shape with three strokes plus
    a fixed wall (Einspannung) parallel to the π's vertical stroke.

    At angle_deg=0 the convention matches fixed_support: the support sits
    on the LEFT side of (cx, cy) and the beam continues to the right.
    The π is rotated 90° mathematically positive relative to its standard
    letter orientation — the "crossbar" is vertical on the left, and the
    two "legs" point right toward the beam. The fixed wall sits parallel
    to the π crossbar, slightly further to the left, hatching pointing left.

    The reference point (cx, cy) is the END of the beam.

    Args:
        cx, cy: Beam end (reference point).
        angle_deg: Rotation in degrees. 0 = beam comes in from the right
                   (support on the left), matching fixed_support's convention.
        scale_factor: Uniform scale.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the wall. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_sleeve_support(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    base_lw = 0.05
    # Geometry constants (local / unscaled coords; scaled at the end).
    # Gaps (beam↔legs and crossbar↔wall) match roller_support's baseline_gap (0.15).
    gap = 0.15
    delta = 0.4                                        # offset of π vertical stroke from beam end
    y_horizontal = 0.4 + gap                           # horizontal strokes ±0.55 (gap above/below beam edge ±0.4)
    horizontal_stroke_length = 0.99                    # total leg length
    horizontal_stroke_x_end = horizontal_stroke_length - delta  # legs extend past beam end by this amount
    y_vertical_end = 1.2                               # fixed: vertical stroke half-length (total length 2.4)
    fixed_wall_extra_offset = gap                      # gap between vertical stroke and fixed wall

    x_vertical_stroke = -delta
    x_wall = x_vertical_stroke - fixed_wall_extra_offset
    wall_height = 2 * y_vertical_end                   # matches π vertical-stroke length (2.4)

    primitives = []

    # π vertical "crossbar" (left side, overshoots top and bottom horizontals by 50%)
    primitives.append(make_line(x_vertical_stroke, -y_vertical_end,
                                 x_vertical_stroke,  y_vertical_end, base_lw, 5))
    # π top "leg" (horizontal, pointing right toward the beam)
    primitives.append(make_line(x_vertical_stroke,  y_horizontal,
                                 horizontal_stroke_x_end,  y_horizontal, base_lw, 5))
    # π bottom "leg"
    primitives.append(make_line(x_vertical_stroke, -y_horizontal,
                                 horizontal_stroke_x_end, -y_horizontal, base_lw, 5))

    # Fixed wall parallel to the π crossbar, slightly further to the left.
    # Called with scale_factor=1.0 so it gets scaled together with the rest at the end.
    primitives.extend(make_fixed_support(
        cx=x_wall, cy=0.0, angle_deg=0.0, scale_factor=1.0, abs_length=wall_height
    ))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        primitives.append(_label_out(annotation, x_wall - 0.3, y_vertical_end, 0.0, 1.0, cx, cy,
                                     angle_deg, scale_factor, fontsize_scale, fontsize, offsetx,
                                     offsety, rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_sleeve_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="",
                       annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                       rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Add a sliding sleeve (Verschiebehülse) to ``sketch`` as an editable component.

    Draws the same primitives as make_sleeve_support and stores every argument in ``c_params`` (``c_type="sleeve_support"``), so the component can be regenerated and edited later. Moment-only support: pi-shaped sleeve plus wall; (cx, cy) = beam end; angle 0 = support on the left, beam to the right.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = support on the left of (cx, cy), beam to the right. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Verschiebehülse (0.0, 0.0, 0.0°)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the wall. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_sleeve_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "sleeve_support", make_sleeve_support, params, name,
                          f"Verschiebehülse ({cx}, {cy}, {angle_deg}°)")

# --- Gelenk ----------------------------------------------------------------

def make_hinge(cx=0.0, cy=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None,
               offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a hinge joint (Gelenk).

    A small circle at the given point, indicating an internal hinge.

    Args:
        cx, cy: Center of the hinge.
        scale_factor: Uniform scale.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the upper right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_hinge(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # 0. Geometry constants
    circle_radius = 0.4
    base_lw = 0.05
    primitives = []

    # Circle
    primitives.append(make_circle(0, 0, circle_radius, base_lw, 7))
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        primitives.append(_label_out(annotation, 0.28, 0.28, 1.0, 1.0, cx, cy, 0.0, scale_factor,
                                     fontsize_scale, fontsize, offsetx, offsety, rotate_annotation,
                                     gap=0.2))
    return _style(primitives, color, linewidth_scale)

def add_hinge(sketch, cx=0.0, cy=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1,
              fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
              linewidth_scale=1.0):
    """Add a hinge (Gelenk) to ``sketch`` as an editable component.

    Draws the same primitives as make_hinge and stores every argument in ``c_params`` (``c_type="hinge"``), so the component can be regenerated and edited later. Small white circle (radius 0.4*scale_factor) at an internal hinge; (cx, cy) = centre.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Gelenk (0.0, 0.0, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the upper right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_hinge(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "hinge", make_hinge, params, name,
                          f"Gelenk ({cx}, {cy}, {scale_factor})")

# --- Schraffuren (Boden / Wand) -------------------------------------------------

def _make_hatching(length, up=False):
    """Internal: hatching baseline along x from -length/2 to +length/2 at y=0
    with 45-degree hatching strokes, in local (unscaled) coordinates.

    Style (stroke length, spacing, linewidths) matches the hatching used by
    make_pinned_support / make_roller_support / make_fixed_support.

    Args:
        length: Baseline length in local units.
        up: False (default) = strokes below the baseline (ground below),
            True = strokes above the baseline (mirrored).
    """
    hatching_distance = 0.6
    hatching_length = 0.6
    base_lw = 0.05
    primitives = [make_line(-length/2, 0, length/2, 0, base_lw, 3)]
    dy = hatching_length if up else -hatching_length
    x = -length/2 + hatching_length
    while x <= length/2 + 1e-9:
        primitives.append(make_line(x, 0, x - hatching_length, dy, 0.5 * base_lw, 3))
        x += hatching_distance
    return primitives

def make_ground_hatching(cx, cy, length, angle_deg=0.0, scale_factor=1.0, up=False, color="black",
                         linewidth_scale=1.0):
    """Creates a free-standing ground hatching (baseline + 45-degree strokes).

    A horizontal line with hatching strokes below it, in the same style as the
    hatching under pinned/roller supports. Use it for spring foundations,
    guides, or any rigid environment that is not covered by a support symbol.

    At angle_deg=0, the baseline is horizontal with strokes pointing down-left.

    Args:
        cx, cy: Center of the baseline.
        length: Baseline length in coordinate units (divided by scale_factor internally).
        angle_deg: Rotation in degrees. 0 = horizontal ground below the line.
        scale_factor: Uniform scale (controls stroke length/spacing/linewidth).
        up: If True, the strokes point upward instead (ground above the line).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_ground_hatching(cx=0.0, cy=0.0, length=60.0, scale_factor=13.5)
    """
    primitives = _make_hatching(length / scale_factor, up=up)

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    return _style(primitives, color, linewidth_scale)

def add_ground_hatching(sketch, cx, cy, length, angle_deg=0.0, scale_factor=1.0, up=False, name="",
                        color="black", linewidth_scale=1.0):
    """Add a ground hatching (Bodenschraffur) to ``sketch`` as an editable component.

    Draws the same primitives as make_ground_hatching and stores every argument in ``c_params`` (``c_type="ground_hatching"``), so the component can be regenerated and edited later. Free-standing baseline with 45-degree hatching (ground); (cx, cy) = centre of the baseline; angle 0 = horizontal, hatching below.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Required.
        cy: y of the reference point (sketch units). Required.
        length: Baseline length in sketch units. Required.
        angle_deg: Rotation in degrees, CCW; 0 = horizontal baseline. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        up: True: hatching above the line (ceiling). Default False.
        name: Display name; "" (default) = automatic, e.g. 'Bodenschraffur (0.0, 0.0, 60.0, 0.0°)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_ground_hatching(sketch, cx=0.0, cy=0.0, length=60.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "ground_hatching", make_ground_hatching, params, name,
                          f"Bodenschraffur ({cx}, {cy}, {length}, {angle_deg}°)")

def make_wall_hatching(cx, cy, length, angle_deg=0.0, scale_factor=1.0, side="left", color="black",
                       linewidth_scale=1.0):
    """Creates a free-standing wall hatching (vertical baseline + 45-degree strokes).

    A vertical line with hatching strokes to one side, in the same style as
    make_fixed_support. Use it for walls beside a structure (guides, clamped
    edges) where the fixed-support component does not fit.

    At angle_deg=0, the baseline is vertical with strokes to the left
    (side="left", matching add_fixed_support at angle_deg=0).

    Args:
        cx, cy: Center of the baseline.
        length: Baseline length in coordinate units (divided by scale_factor internally).
        angle_deg: Additional rotation in degrees.
        scale_factor: Uniform scale (controls stroke length/spacing/linewidth).
        side: "left" (default) = wall material on the left of the line,
              "right" = mirrored.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_wall_hatching(cx=0.0, cy=0.0, length=60.0, scale_factor=13.5)
    """
    primitives = _make_hatching(length / scale_factor, up=(side == "right"))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    # -90°: baseline becomes vertical; ground-below becomes hatching-left
    primitives = rotate(primitives, 0, 0, -90.0 + angle_deg)
    primitives = translate(primitives, cx, cy)

    return _style(primitives, color, linewidth_scale)

def add_wall_hatching(sketch, cx, cy, length, angle_deg=0.0, scale_factor=1.0, side="left", name="",
                      color="black", linewidth_scale=1.0):
    """Add a wall hatching (Wandschraffur) to ``sketch`` as an editable component.

    Draws the same primitives as make_wall_hatching and stores every argument in ``c_params`` (``c_type="wall_hatching"``), so the component can be regenerated and edited later. Free-standing vertical baseline with hatching (wall); (cx, cy) = centre; angle 0 = vertical, hatching on the left.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Required.
        cy: y of the reference point (sketch units). Required.
        length: Baseline length in sketch units. Required.
        angle_deg: Additional rotation in degrees, CCW; 0 = vertical. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        side: Side of the wall material: 'left' or 'right'. Default "left".
        name: Display name; "" (default) = automatic, e.g. 'Wandschraffur (0.0, 0.0, 60.0, 0.0°)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_wall_hatching(sketch, cx=0.0, cy=0.0, length=60.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "wall_hatching", make_wall_hatching, params, name,
                          f"Wandschraffur ({cx}, {cy}, {length}, {angle_deg}°)")

# --- Beam & Truss -------------------------------------------------------------

def make_beam(ax, ay, bx, by, scale_factor=1.0, height=None, facecolor="white", linestyle="solid",
              fibre="none", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
              rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a beam (Balken) as a filled rectangle between two points.

    Args:
        ax, ay: Start point.
        bx, by: End point.
        scale_factor: Controls the beam thickness (not length).
        height: Beam height across its axis in sketch units; None (default)
            means 0.8 * scale_factor (the classic proportion).
        facecolor: Fill colour, e.g. "lightgray" or "#e8e8e8" (default "white").
        linestyle: Outline style, e.g. "dashed" for a beam shown only for context.
        fibre: Dashed reference fibre (gestrichelte Faser): "none" (default),
            "bottom" or "top" - in the beam's own frame, where A->B points to
            the right, so "bottom" is the right-hand side of the direction A->B
            (the positive-z side in the German convention, z downward).
        annotation: Label at mid-span, beside the beam on the "top" side.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_beam(ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    start_x = ax
    start_y = ay
    length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    angle_deg = math.degrees(math.atan2(by - ay, bx - ax))
    half = 0.4 * scale_factor if height is None else 0.5 * height

    x0, y0 = 0.0, -half
    x1, y1 = length, half
    primitives = [make_rectangle(x0, y0, x1, y1, 0.05 * scale_factor, 5, facecolor=facecolor,
                                 linestyle=linestyle)]
    if fibre in ("bottom", "top"):
        y_f = (-half if fibre == "bottom" else half) * 0.55
        inset = min(0.25 * length, max(half, 0.3 * scale_factor))
        # layer 5 (drawn after the rectangle): joints such as shear_hinge mask it
        primitives.append(make_line(inset, y_f, length - inset, y_f, 0.03 * scale_factor, 5,
                                    linestyle=[5, 3]))
    elif fibre not in ("none", None, ""):
        raise ValueError(f"make_beam: fibre must be 'none', 'bottom' or 'top', got {fibre!r}")

    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, start_x, start_y)

    if annotation != "":
        primitives.append(_label_out(annotation, 0.5 * length / scale_factor, half / scale_factor,
                                     0.0, 1.0, ax, ay, angle_deg, scale_factor, fontsize_scale,
                                     fontsize, offsetx, offsety, rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_beam(sketch, ax, ay, bx, by, scale_factor=1.0, name="", height=None, facecolor="white",
             linestyle="solid", fibre="none", annotation="", fontsize_scale=1, fontsize=None,
             offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Add a beam (Balken) to ``sketch`` as an editable component.

    Draws the same primitives as make_beam and stores every argument in ``c_params`` (``c_type="beam"``), so the component can be regenerated and edited later. Rectangular beam from A to B; thickness 0.8*scale_factor or 'height'.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Thickness of the member symbol (and size of its label); its length follows A and B. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Balken (0.0, 0.0, 120.0, 30.0, 1.0)'.
        height: Beam height across its axis in sketch units; None = 0.8*scale_factor. Default None.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        fibre: Dashed reference fibre (gestrichelte Faser): 'none', 'bottom' (right of the direction A->B) or 'top'. Default "none".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at mid-span on the 'top' side (left of A->B). Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_beam(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "beam", make_beam, params, name,
                          f"Balken ({ax}, {ay}, {bx}, {by}, {scale_factor})")

def make_truss(ax, ay, bx, by, scale_factor=1.0, linestyle="solid", annotation="", fontsize_scale=1,
               fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
               linewidth_scale=1.0):
    """Creates a truss member (Dehnstab) as a thick line between two points.

    Args:
        ax, ay: Start point.
        bx, by: End point.
        scale_factor: Controls the line thickness (line width = 1.0 * scale_factor).
        linestyle: e.g. "dashed" for a zero-force or removed member.
        annotation: Member label (e.g. "$S_1$") at mid-length, on the left of A->B.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_truss(ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    primitives = [make_line(ax, ay, bx, by, 1.0 * scale_factor, 5, linestyle=linestyle)]
    if annotation != "":
        length = math.hypot(bx - ax, by - ay)
        angle_deg = math.degrees(math.atan2(by - ay, bx - ax))
        # scale_factor is the line width here; size the label like a force label
        # of a symbol 10x as large (truss members are typically 0.06*S..0.1*S).
        sf = 10.0 * scale_factor
        primitives.append(_label_out(annotation, 0.5 * length / sf, 0.05, 0.0, 1.0, ax, ay,
                                     angle_deg, sf, fontsize_scale, fontsize, offsetx, offsety,
                                     rotate_annotation))
    return _style(primitives, color, linewidth_scale)

def add_truss(sketch, ax, ay, bx, by, scale_factor=1.0, name="", linestyle="solid", annotation="",
              fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
              color="black", linewidth_scale=1.0):
    """Add a truss member (Stab) to ``sketch`` as an editable component.

    Draws the same primitives as make_truss and stores every argument in ``c_params`` (``c_type="truss"``), so the component can be regenerated and edited later. Thick line from A to B (Dehnstab / Fachwerkstab); line width = scale_factor.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Line width of the member in sketch units (typical 0.06*S..0.1*S with S = 30); also sizes the label. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Dehnstab (0.0, 0.0, 120.0, 30.0, 1.0)'.
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at mid-length, left of A->B. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_truss(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "truss", make_truss, params, name,
                          f"Dehnstab ({ax}, {ay}, {bx}, {by}, {scale_factor})")

# --- Gears --------------------------------------------------------------------

def _hatch_rectangle(x0, y0, x1, y1, spacing, lw, layer):
    """Generate 45° diagonal hatching lines (slope -1) clipped to a rectangle."""
    lines = []
    # Line family: x + y = c. In the rectangle, c ∈ [x0+y0, x1+y1].
    c_min = x0 + y0
    c_max = x1 + y1
    # Use floor (not int truncation) so negative c_min doesn't skip a corner line.
    n_start = int(math.floor(c_min / spacing)) + 1
    c = n_start * spacing
    while c < c_max:
        # Find intersections with rectangle edges.
        pts = []
        y_at_left = c - x0
        if y0 <= y_at_left <= y1:
            pts.append((x0, y_at_left))
        y_at_right = c - x1
        if y0 <= y_at_right <= y1:
            pts.append((x1, y_at_right))
        x_at_bottom = c - y0
        if x0 < x_at_bottom < x1:
            pts.append((x_at_bottom, y0))
        x_at_top = c - y1
        if x0 < x_at_top < x1:
            pts.append((x_at_top, y1))
        if len(pts) >= 2:
            lines.append(make_line(pts[0][0], pts[0][1], pts[-1][0], pts[-1][1], lw, layer))
        c += spacing
    return lines

def make_gear_cut(cx=0.0, cy=0.0, r_i=12.0, r_a=45.0, b=30.0, tooth_fraction=0.15,
                  angle_deg=0.0, scale_factor=1.0, color="black", linewidth_scale=1.0):
    """Creates a cut gear (cross-section view, Schnittdarstellung).

    Three rectangles representing the cross-section of a gear with shaft:
    - Background rectangle: full radial extent including tooth tips, drawn
      at a layer below the shaft so a beam/truss passing through is visible.
    - Two foreground rectangles: gear body above and below the shaft, with
      diagonal hatching at half line width.

    At angle_deg=0, the gear axis is horizontal (along x), and the gear
    extends vertically (in y) above and below the axis.

    Args:
        cx, cy: Center of the gear.
        r_i: Inner radius (shaft bore), in scene units.
        r_a: Reference (pitch) radius, in scene units. Teeth extend
             symmetrically around r_a.
        b: Width along the axis direction (at angle_deg=0), in scene units.
        tooth_fraction: Tooth height as fraction of r_a (default 0.15).
            Tooth tip radius = r_a * (1 + tooth_fraction/2).
            Tooth root radius = r_a * (1 - tooth_fraction/2).
        angle_deg: Rotation in degrees. 0 = axis along x.
        scale_factor: Uniform scale (affects line widths and hatching density).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_gear_cut(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    base_lw = 0.05
    hatching_distance = 0.4

    # Convert scene-unit lengths to local coords (will be scaled back at the end)
    r_i = r_i / scale_factor
    r_a = r_a / scale_factor
    b = b / scale_factor

    primitives = []

    # 1. Background rectangle (full extent including tooth tips, behind shaft)
    full_height = r_a * (1 + tooth_fraction / 2)
    primitives.append(make_rectangle(-b/2, -full_height, b/2, full_height,
                                     base_lw, layer=4))

    # 2. Body rectangles (foreground, above and below shaft hole)
    body_top = r_a * (1 - tooth_fraction / 2)

    # Upper body
    primitives.append(make_rectangle(-b/2, r_i, b/2, body_top,
                                     base_lw, layer=6))
    primitives.extend(_hatch_rectangle(-b/2, r_i, b/2, body_top,
                                       hatching_distance, 0.5 * base_lw, 6))

    # Lower body (mirrored)
    primitives.append(make_rectangle(-b/2, -body_top, b/2, -r_i,
                                     base_lw, layer=6))
    primitives.extend(_hatch_rectangle(-b/2, -body_top, b/2, -r_i,
                                       hatching_distance, 0.5 * base_lw, 6))

    # Transforms
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    return _style(primitives, color, linewidth_scale)

def add_gear_cut(sketch, cx=0.0, cy=0.0, r_i=12.0, r_a=45.0, b=30.0, tooth_fraction=0.15,
                 angle_deg=0.0, scale_factor=1.0, name="", color="black", linewidth_scale=1.0):
    """Add a gear (section) (Zahnrad (Schnitt)) to ``sketch`` as an editable component.

    Draws the same primitives as make_gear_cut and stores every argument in ``c_params`` (``c_type="gear_cut"``), so the component can be regenerated and edited later. Gear cross-section: hatched body above and below the shaft; (cx, cy) = centre; angle 0 = axis horizontal.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        r_i: Bore radius in sketch units. Default 12.0.
        r_a: Pitch radius in sketch units (teeth extend around it). Default 45.0.
        b: Gear width along the axis in sketch units. Default 30.0.
        tooth_fraction: Tooth height as a fraction of r_a (0 = no teeth). Default 0.15.
        angle_deg: Rotation in degrees; 0 = axis along x. Default 0.0.
        scale_factor: Line width (0.05*scale_factor) and hatching density; the radii are absolute. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Zahnrad geschnitten (0.0, 0.0, r_i=12.0, r_a=45.0, b=30.0)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_gear_cut(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "gear_cut", make_gear_cut, params, name,
                          f"Zahnrad geschnitten ({cx}, {cy}, r_i={r_i}, r_a={r_a}, b={b})")

def make_gear_side(cx=0.0, cy=0.0, r_i=12.0, r_a=45.0, n_teeth=24, tooth_fraction=0.15,
                   angle_deg=0.0, scale_factor=1.0, color="black", linewidth_scale=1.0):
    """Creates a side-view gear (looking along the rotation axis).

    Drawn as an outer polygon for the tooth profile and an inner circle
    for the shaft bore. Teeth alternate 50/50 with gaps (rectangular
    profile with radial sides).

    Args:
        cx, cy: Center of the gear.
        r_i: Inner radius (shaft bore), in scene units.
        r_a: Reference (pitch) radius, in scene units.
        n_teeth: Number of teeth around the gear.
        tooth_fraction: Tooth height as fraction of r_a (default 0.15).
        angle_deg: Rotation in degrees (rotates the entire gear).
        scale_factor: Uniform scale (affects line widths).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_gear_side(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    base_lw = 0.05

    # Convert scene-unit lengths to local coords
    r_i = r_i / scale_factor
    r_a = r_a / scale_factor

    primitives = []

    # Outer tooth polygon
    r_root = r_a * (1 - tooth_fraction / 2)
    r_tip = r_a * (1 + tooth_fraction / 2)
    pitch = 2 * math.pi / n_teeth

    points = []
    for k in range(n_teeth):
        # Tooth k spans angles [k - 0.25, k + 0.25] * pitch (reference).
        # Each of the 4 corners is shifted by ±dphi/4 to taper the tooth:
        # wider at root, narrower at tip (more realistic gear profile).
        ang_left = (k - 0.25) * pitch
        ang_right = (k + 0.25) * pitch
        dphi = ang_right - ang_left
        phia = ang_left - dphi / 4    # root, left side (outer)
        phib = ang_left + dphi / 4    # tip, left side (inner)
        phic = ang_right - dphi / 4   # tip, right side (inner)
        phid = ang_right + dphi / 4   # root, right side (outer)
        points.append((r_root * math.cos(phia), r_root * math.sin(phia)))
        points.append((r_tip * math.cos(phib), r_tip * math.sin(phib)))
        points.append((r_tip * math.cos(phic), r_tip * math.sin(phic)))
        points.append((r_root * math.cos(phid), r_root * math.sin(phid)))

    primitives.append(make_polygon(points, base_lw, layer=6))

    # Inner circle (shaft bore) — drawn above the polygon so its white fill
    # creates the visual hole at the center.
    primitives.append(make_circle(0, 0, r_i, base_lw, layer=7))

    # Transforms
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    return _style(primitives, color, linewidth_scale)

def add_gear_side(sketch, cx=0.0, cy=0.0, r_i=12.0, r_a=45.0, n_teeth=24, tooth_fraction=0.15,
                  angle_deg=0.0, scale_factor=1.0, name="", color="black", linewidth_scale=1.0):
    """Add a gear (side view) (Zahnrad (Seitenansicht)) to ``sketch`` as an editable component.

    Draws the same primitives as make_gear_side and stores every argument in ``c_params`` (``c_type="gear_side"``), so the component can be regenerated and edited later. Gear seen along its axis: tooth polygon and bore; (cx, cy) = centre.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        r_i: Bore radius in sketch units. Default 12.0.
        r_a: Pitch radius in sketch units (teeth extend around it). Default 45.0.
        n_teeth: Number of teeth. Default 24.
        tooth_fraction: Tooth height as a fraction of r_a (0 = no teeth). Default 0.15.
        angle_deg: Rotation of the gear in degrees. Default 0.0.
        scale_factor: Line width (0.05*scale_factor) and hatching density; the radii are absolute. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Zahnrad seitlich (0.0, 0.0, r_i=12.0, r_a=45.0, n=24)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_gear_side(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "gear_side", make_gear_side, params, name,
                          f"Zahnrad seitlich ({cx}, {cy}, r_i={r_i}, r_a={r_a}, n={n_teeth})")

# --- Forces & Moments ---------------------------------------------------------

def make_arrow(cx=0.0, cy=0.0, length=1.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
               heads="end", head_scale=1.0, linestyle="solid", color="black", linewidth_scale=1.0):
    """Creates a generic arrow.

    At angle_deg=0, the arrow points to the right (+x).

    Args:
        cx, cy: Tail of the arrow.
        length: Arrow length in coordinate units (divided by scale_factor internally).
        angle_deg: Direction in degrees. 0 = right, 90 = up.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported).
        heads: "end" (default), "start", "both" or "none". Heads are attached
            beyond the shaft [0, length] (the "end" tip lies at
            length + 0.5 * head_scale * scale_factor).
        head_scale: Size factor of the arrow head(s) (default 1.0).
        linestyle: Shaft line style (default "solid").
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.0.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_arrow(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    if heads not in ("end", "start", "both", "none"):
        raise ValueError(f"make_arrow: heads must be 'end', 'start', 'both' or 'none', got {heads!r}")
    arrow_head_length = 0.5 * head_scale
    arrow_head_width = 0.35 * head_scale
    length = length/scale_factor
    base_lw = 0.05
    primitives = []

    primitives.append(make_line(0, 0, length, 0, base_lw, 5, linestyle=linestyle))
    if heads in ("end", "both"):
        primitives.append(make_polygon([[length, -arrow_head_width/2], [length + arrow_head_length, 0], [length, arrow_head_width/2]], base_lw, 5, facecolor="black"))
    if heads in ("start", "both"):
        primitives.append(make_polygon([[0, -arrow_head_width/2], [-arrow_head_length, 0], [0, arrow_head_width/2]], base_lw, 5, facecolor="black"))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)
    if annotation != "":
        # fontsize is absolute (final size after scaling), fontsize_scale is relative
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(length + 2 * arrow_head_length, -arrow_head_width, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        # rotate annotation around its center to the desired angle
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_arrow(sketch, cx=0.0, cy=0.0, length=1.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
              heads="end", head_scale=1.0, linestyle="solid", color="black", linewidth_scale=1.0):
    """Add an arrow (Pfeil) to ``sketch`` as an editable component.

    Draws the same primitives as make_arrow and stores every argument in ``c_params`` (``c_type="arrow"``), so the component can be regenerated and edited later. General straight arrow with filled head(s); (cx, cy) = tail; angle 0 = pointing right.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        length: Shaft length in sketch units (the head is added beyond it). Default 1.0.
        angle_deg: Direction in degrees, CCW; 0 = right, 90 = up. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Pfeil (0.0, 0.0, 1.0, 0.0°)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the tip. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.0.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        heads: Arrow heads: 'end', 'start', 'both' or 'none'. Default "end".
        head_scale: Size factor of the arrow head(s). Default 1.0.
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_arrow(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "arrow", make_arrow, params, name,
                          f"Pfeil ({cx}, {cy}, {length}, {angle_deg}°)")

def make_force(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, tip_at_surface=False, arrow_length=3.0,
               color="black", linewidth_scale=1.0):
    """Creates a force arrow pointing toward the application point.

    At angle_deg=0, the force points downward (arrow tip near the beam,
    shaft extending upward). Designed for a horizontal beam.

    Args:
        cx, cy: Application point (where the force acts).
        angle_deg: Rotation in degrees. 0 = downward, 90 = rightward,
                   180 = upward, -90/270 = leftward.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported).
        tip_at_surface: If True, the arrow tip is exactly at (cx, cy).
                    If False (default), there is a small gap between the
                    tip and the application point (suitable for beams).
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        arrow_length: Total arrow length in units of scale_factor Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_force(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # arrow_length: total arrow length (head + shaft) in units of scale_factor (default 3.0)
    arrow_head_length = 0.7
    arrow_head_width = 0.5
    dy_c = 0.1 if tip_at_surface else 0.5
    base_lw = 0.05
    primitives = []

    primitives.append(make_line(0, dy_c + arrow_head_length, 0, dy_c + arrow_length, base_lw, 8))
    primitives.append(make_polygon([[0, dy_c], [-arrow_head_width/2, dy_c + arrow_head_length], [arrow_head_width/2, dy_c + arrow_head_length]], base_lw, 8))
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, dy_c + arrow_length + 0.7, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_force(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, tip_at_surface=False, arrow_length=3.0,
              color="black", linewidth_scale=1.0):
    """Add a force (Kraft) to ``sketch`` as an editable component.

    Draws the same primitives as make_force and stores every argument in ``c_params`` (``c_type="force"``), so the component can be regenerated and edited later. Force arrow pointing at (cx, cy) (hollow head, tip near the point); angle 0 = pointing down.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction in degrees, CCW; 0 = pointing down, 90 = right, 180 = up, -90 = left. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Kraft (0.0, 0.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the tail end. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        tip_at_surface: True: arrow tip(s) touch the application point/line; False: small gap of 0.5*scale_factor (for beams). Default False.
        arrow_length: Total arrow length in units of scale_factor Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_force(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "force", make_force, params, name,
                          f"Kraft ({cx}, {cy}, {angle_deg}°, {scale_factor})")

def make_force_pull(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, arrow_length=3.0,
                    color="black", linewidth_scale=1.0):
    """Creates a pulling force arrow anchored at the structural contact point.

    Unlike make_force (where cx/cy is near the arrowhead), here cx/cy is
    the point on the structure where the force is applied (the far end of
    the arrow shaft).  The arrowhead points AWAY from the structure in the
    direction given by angle_deg.

    Use this for tension / pulling forces where it is natural to specify
    the attachment point on the beam rather than the arrow tip.

    At angle_deg=0, the force pulls downward (same convention as make_force).

    Args:
        cx, cy: Point on the structure where the force is applied.
        angle_deg: Direction of the pull. 0 = downward, 90 = rightward,
                   180 = upward, -90/270 = leftward.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported).
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        arrow_length: Total arrow length in units of scale_factor Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_force_pull(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # Geometry constants (must match make_force)
    dy_c = 0.5
    total_h = dy_c + arrow_length

    theta = math.radians(angle_deg)
    sin_t = math.sin(theta)
    cos_t = math.cos(theta)

    # Shift internal origin so the far end of the shaft lands at (cx, cy).
    # In make_force local coords the far end is at (0, total_h) before scaling.
    # After scale + rotate + translate to (cx_int, cy_int):
    #   far_end = (cx_int - total_h*sf*sin(θ),  cy_int + total_h*sf*cos(θ))
    # We want far_end == (cx, cy):
    shift_x =  total_h * scale_factor * sin_t
    shift_y = -total_h * scale_factor * cos_t
    cx_int = cx + shift_x
    cy_int = cy + shift_y

    # Generate force arrow without annotation (we reposition it ourselves)
    primitives = make_force(cx_int, cy_int, angle_deg, scale_factor, arrow_length=arrow_length)

    if annotation != "":
        # Place annotation near the arrowhead (tip), which is far from the
        # structure.  In local coords the tip sits at y = dy_c, the label
        # should sit a bit beyond that (negative y in pull frame).
        label_h = total_h + 0.25          # slightly past the arrowhead
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, -label_h, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_force_pull(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, arrow_length=3.0,
                   color="black", linewidth_scale=1.0):
    """Add a pulling force (Zugkraft) to ``sketch`` as an editable component.

    Draws the same primitives as make_force_pull and stores every argument in ``c_params`` (``c_type="force_pull"``), so the component can be regenerated and edited later. Force arrow starting at (cx, cy) and pointing away from it (tension); angle 0 = pulling down.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Pull direction in degrees, CCW; 0 = down, 90 = right, 180 = up. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Zugkraft (0.0, 0.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the arrow head. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        arrow_length: Total arrow length in units of scale_factor Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_force_pull(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "force_pull", make_force_pull, params, name,
                          f"Zugkraft ({cx}, {cy}, {angle_deg}°, {scale_factor})")

def make_force_normal(cx=0.0, cy=0.0, scale_factor=1.0, inward=False, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                      color="black", linewidth_scale=1.0):
    """Creates a force arrow pointing into or out of the image plane.

    Rendered as a circle with either a centered dot (out of plane, default)
    or a cross (into plane).  The circle diameter matches the width of a
    standard force arrowhead.

    Args:
        cx, cy: Application point (center of the symbol).
        scale_factor: Uniform scale.
        inward: If False (default), arrow points OUT of plane (dot).
                If True, arrow points INTO plane (cross).
        annotation: Optional label text (LaTeX supported), placed to the
                    right of the symbol.
        fontsize_scale: Scale factor for the annotation font size.
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_force_normal(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    arrow_head_width = 0.5  # matches make_force
    radius = arrow_head_width / 2
    base_lw = 0.05
    primitives = []

    primitives.append(make_circle(0, 0, radius, linewidth=base_lw, layer=8))
    if inward:
        c = radius / math.sqrt(2)
        primitives.append(make_line(-c, -c, c, c, linewidth=base_lw, layer=8))
        primitives.append(make_line(-c, c, c, -c, linewidth=base_lw, layer=8))
    else:
        primitives.append(make_circle(0, 0, radius * 0.4, linewidth=base_lw, layer=9, facecolor="black"))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        # Place label to the right of the symbol
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(radius * 1.8, 0, annotation, fs, 10, ha="left", va="center")
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_force_normal(sketch, cx=0.0, cy=0.0, scale_factor=1.0, inward=False, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                     color="black", linewidth_scale=1.0):
    """Add a force normal to plane (Kraft senkrecht zur Ebene) to ``sketch`` as an editable component.

    Draws the same primitives as make_force_normal and stores every argument in ``c_params`` (``c_type="force_normal"``), so the component can be regenerated and edited later. Circle with dot (out of the plane) or cross (into the plane); (cx, cy) = centre.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        inward: True: into the plane (cross); False: out of the plane (dot). Default False.
        name: Display name; "" (default) = automatic, e.g. 'Normalkraft out (0.0, 0.0, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_force_normal(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "force_normal", make_force_normal, params, name,
                          f"Normalkraft {'in' if inward else 'out'} ({cx}, {cy}, {scale_factor})")

def make_moment(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                sense="cw", radius=2.0, color="black", linewidth_scale=1.0):
    """Creates a moment (curved arrow around its centre).

    At angle_deg=0 the arc lies to the right of (cx, cy) with the arrow head
    at its lower end, i.e. the drawn turning sense is clockwise (the 1.4
    docstring called this counterclockwise, which was wrong). ``sense="ccw"``
    draws the mirror image (arc on the left, turning counterclockwise).

    Args:
        cx, cy: Center of the moment.
        angle_deg: Rotation in degrees.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported).
        sense: Turning sense: "cw" (default, as in 1.4) or "ccw".
        radius: Arc radius in units of scale_factor (default 2.0); the arrow
            head keeps its size, e.g. 1.2 for a moment at a hinge, 3 around a
            beam end.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_moment(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    if sense not in ("cw", "ccw"):
        raise ValueError(f"make_moment: sense must be 'cw' or 'ccw', got {sense!r}")
    arrow_head_length = 0.7
    arrow_head_width = 0.5
    base_lw = 0.05
    primitives = []

    primitives.append(make_arc(0, 0, 2 * radius, 2 * radius, -35, 45, 0.0, base_lw, 8))
    arrow_head = make_polygon([[0, 0], [-arrow_head_width/2, arrow_head_length], [arrow_head_width/2, arrow_head_length]], base_lw, 9)
    arrow_head = rotate(arrow_head, 0, 0, -35)
    arrow_head = translate(arrow_head, radius/math.sqrt(2) * 1.02, -radius/math.sqrt(2) * 1.02)
    primitives.append(arrow_head)
    if sense == "ccw":
        primitives = _mirror_x(primitives)

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0.5 if sense == "cw" else -0.5, radius + 0.5, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_moment(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
               sense="cw", radius=2.0, color="black", linewidth_scale=1.0):
    """Add moment (Moment) to ``sketch`` as an editable component.

    Draws the same primitives as make_moment and stores every argument in ``c_params`` (``c_type="moment"``), so the component can be regenerated and edited later. Curved moment arrow around (cx, cy), radius 2*scale_factor; angle 0 = arc on the right, clockwise.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation of the arc in degrees, CCW; 0 = arc on the right of the centre. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Moment (0.0, 0.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the arc. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        sense: Turning sense: 'cw' (clockwise) or 'ccw'. Default "cw".
        radius: Arc radius in units of scale_factor (the head keeps its size). Default 2.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_moment(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "moment", make_moment, params, name,
                          f"Moment ({cx}, {cy}, {angle_deg}°, {scale_factor})")

def make_moment_arrow(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, tip_at_surface=False,
                      arrow_length=3.0, color="black", linewidth_scale=1.0):
    """Creates a moment arrow (straight arrow with double arrowhead).

    A straight arrow with two arrowheads stacked at the tip (>>),
    representing a moment as a vector.  The double arrowhead at the tip
    distinguishes it visually from a single-headed force arrow.

    At angle_deg=0, the arrow points downward toward the application
    point (same convention as make_force).  The shaft extends upward
    with the double arrowhead near (cx, cy).

    The layout and label positioning follow the same conventions as
    make_force: the arrow is offset by dy_c from the application point,
    and the annotation is placed at the far end of the shaft.

    Args:
        cx, cy: Application point (where the moment acts).
        angle_deg: Rotation in degrees. 0 = downward, 90 = rightward,
                   180 = upward, -90/270 = leftward.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported).
        fontsize_scale: Scale factor for the annotation font size.
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        tip_at_surface: If True, the arrow tip is exactly at (cx, cy).
                    If False (default), there is a small gap between the
                    tip and the application point (suitable for beams).
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        arrow_length: Total arrow length (heads and shaft) in units of
            scale_factor, as for make_force (default 3.0; at least 1.6).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_moment_arrow(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    arrow_length = max(float(arrow_length), 1.6)
    arrow_head_length = 0.7
    arrow_head_width = 0.5
    dy_c = 0.1 if tip_at_surface else 0.5
    base_lw = 0.05
    primitives = []

    # Shaft line (from behind second arrowhead to far end)
    primitives.append(make_line(0, dy_c + 2 * arrow_head_length, 0, dy_c + arrow_length, base_lw, 8))

    # First arrowhead (tip, closest to application point)
    primitives.append(make_polygon(
        [[0, dy_c], [-arrow_head_width/2, dy_c + arrow_head_length], [arrow_head_width/2, dy_c + arrow_head_length]],
        base_lw, 8))

    # Second arrowhead (stacked behind the first)
    primitives.append(make_polygon(
        [[0, dy_c + arrow_head_length], [-arrow_head_width/2, dy_c + 2 * arrow_head_length], [arrow_head_width/2, dy_c + 2 * arrow_head_length]],
        base_lw, 8))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, 0.7 + dy_c + arrow_length, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_moment_arrow(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, tip_at_surface=False,
                     arrow_length=3.0, color="black", linewidth_scale=1.0):
    """Add moment vector (Momentenpfeil) to ``sketch`` as an editable component.

    Draws the same primitives as make_moment_arrow and stores every argument in ``c_params`` (``c_type="moment_arrow"``), so the component can be regenerated and edited later. Straight arrow with double head pointing at (cx, cy); angle 0 = pointing down.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction in degrees, CCW; 0 = pointing down, 90 = right, 180 = up, -90 = left. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Momentenpfeil (0.0, 0.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the tail end. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        tip_at_surface: True: arrow tip(s) touch the application point/line; False: small gap of 0.5*scale_factor (for beams). Default False.
        arrow_length: Total arrow length (heads and shaft) in units of scale_factor. Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_moment_arrow(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "moment_arrow", make_moment_arrow, params, name,
                          f"Momentenpfeil ({cx}, {cy}, {angle_deg}°, {scale_factor})")

def make_moment_arrow_pull(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="",
                           fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                           rotate_annotation=0, arrow_length=3.0, color="black",
                           linewidth_scale=1.0):
    """Creates a pulling moment arrow (double arrowhead) anchored at the structural contact point.

    Unlike make_moment_arrow (where cx/cy is near the arrowheads), here cx/cy
    is the point on the structure where the moment is applied (the far end
    of the arrow shaft). The double arrowhead points AWAY from the structure
    in the direction given by angle_deg.

    Use this for "pulling" moment representations where it is natural to
    specify the attachment point on the beam rather than the arrowhead.

    At angle_deg=0, the moment pulls downward (same convention as
    make_moment_arrow and make_force_pull).

    Args:
        cx, cy: Point on the structure where the moment is applied.
        angle_deg: Direction of the pull. 0 = downward, 90 = rightward,
                   180 = upward, -90/270 = leftward.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported), placed past the
                    double arrowhead, away from the structure.
        fontsize_scale: Relative font size multiplier.
        fontsize: Absolute font size override (overrides fontsize_scale).
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        arrow_length: Total arrow length in units of scale_factor, as for
            make_force_pull (default 3.0; at least 1.6).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_moment_arrow_pull(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    # Geometry constants (must match make_moment_arrow with tip_at_surface=False)
    dy_c = 0.5
    arrow_length = max(float(arrow_length), 1.6)
    total_h = dy_c + arrow_length  # 3.5 by default

    theta = math.radians(angle_deg)
    sin_t = math.sin(theta)
    cos_t = math.cos(theta)

    # Shift internal origin so the far end of the shaft lands at (cx, cy).
    # In make_moment_arrow local coords the far end is at (0, total_h) before scaling.
    # After scale + rotate + translate to (cx_int, cy_int):
    #   far_end = (cx_int - total_h*sf*sin(θ),  cy_int + total_h*sf*cos(θ))
    # We want far_end == (cx, cy):
    shift_x =  total_h * scale_factor * sin_t
    shift_y = -total_h * scale_factor * cos_t
    cx_int = cx + shift_x
    cy_int = cy + shift_y

    # Generate the moment_arrow without annotation (we reposition it ourselves)
    primitives = make_moment_arrow(cx_int, cy_int, angle_deg, scale_factor,
                                   arrow_length=arrow_length)

    if annotation != "":
        # Place annotation past the front arrowhead tip (away from structure).
        # Matches moment_arrow's 0.7 label spacing past the shaft.
        label_h = arrow_length + 0.7
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, -label_h, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_moment_arrow_pull(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, name="",
                          annotation="", fontsize_scale=1, fontsize=None,
                          offsetx=0.0, offsety=0.0, rotate_annotation=0, arrow_length=3.0,
                          color="black", linewidth_scale=1.0):
    """Add moment vector (pulling) (Momentenpfeil (Zug)) to ``sketch`` as an editable component.

    Draws the same primitives as make_moment_arrow_pull and stores every argument in ``c_params`` (``c_type="moment_arrow_pull"``), so the component can be regenerated and edited later. Double-headed moment arrow starting at (cx, cy), pointing away; angle 0 = down.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction in degrees, CCW; 0 = down, 90 = right. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Momentenpfeil Zug (0.0, 0.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the heads. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        arrow_length: Total arrow length (heads and shaft) in units of scale_factor. Default 3.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_moment_arrow_pull(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "moment_arrow_pull", make_moment_arrow_pull, params, name,
                          f"Momentenpfeil Zug ({cx}, {cy}, {angle_deg}°, {scale_factor})")

def _default_distribution(t):
    return 0.5

def make_distributed_load(cx=0.0, cy=0.0, length=5.0, angle_deg=0.0, scale_factor=1.0,
                           distribution=None, annotation="", fontsize_scale=1, fontsize=None,
                           offsetx=0.0, offsety=0.0, rotate_annotation=0,
                           show_distribution_line=True, tip_at_surface=False, n_arrows=None,
                           label_start="", label_end="", color="black", linewidth_scale=1.0):
    """Creates a distributed load (multiple arrows with connecting line).

    A set of evenly spaced force arrows along a span, connected by a line
    at their far ends.  The distribution function controls individual arrow
    lengths and can produce uniform, triangular, or arbitrary load profiles.

    At angle_deg=0, positive distribution values produce arrows pointing
    away from the structure (tension / positive by convention).  Negative
    values produce arrows pointing toward the structure (compression).

    Args:
        cx, cy: Center of the load span (application line on the structure).
        length: Total span in coordinate units (divided by scale_factor
                internally, so length is in the same space as beam endpoints).
        angle_deg: Rotation in degrees. 0 = upward (tension), 90 = rightward.
        scale_factor: Uniform scale.
        distribution: Load profile f(t), t in [0, 1] along the span (0 =
                      left/start, 1 = right/end): a callable, a number
                      (constant), a list of values (piecewise linear over t)
                      or an expression string in t such as "1 - t" (see
                      expressions.py). Arrow length at t = 2 × |f(t)| ×
                      base_arrow_length (2.1 × scale_factor).
                      Positive f(t): arrow points away from the structure
                      (tension, positive by convention).  Negative f(t):
                      arrow points toward the structure (compression).
                      Default None = 0.5 (uniform load). add_distributed_load
                      stores a callable sampled (see to_serialisable).
        annotation: Label text (LaTeX supported), placed above the highest
                    point of the connecting line.
        fontsize_scale: Scale factor for the annotation font size.
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        show_distribution_line: If True (default), draw the connecting line
                    showing the distribution shape.
        tip_at_surface: If True, arrow tips are exactly at the application
                    line. If False (default), there is a small gap.
        n_arrows: Number of arrows (>= 2); None (default) = about one per
                  scale_factor of span.
        label_start: Value label at the start of the span (t = 0), e.g.
            "$q_0$" of a trapezoidal load, beyond the end of the load line;
            "" (default) = none.
        label_end: Value label at the end of the span (t = 1), e.g. "$q_1$";
            "" (default) = none.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_distributed_load(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    distribution = as_function(distribution, _default_distribution)

    span = length / scale_factor
    arrow_head_length = 0.7 * 0.7    # 30% smaller than force arrowheads
    arrow_head_width = 0.5 * 0.7     # 30% smaller than force arrowheads
    dy_c = 0.1 if tip_at_surface else 0.5
    base_arrow_length = 2.1          # 30% shorter than force arrows
    base_lw = 0.05

    n_arrows = max(2, round(span)) if n_arrows is None else max(2, int(n_arrows))
    primitives = []

    # --- Arrows ---------------------------------------------------------------
    for i in range(n_arrows):
        t = i / (n_arrows - 1) if n_arrows > 1 else 0.5
        x_pos = -span / 2 + t * span
        f_val = -distribution(t)
        arrow_len = 2 * abs(f_val) * base_arrow_length

        # Skip arrows too short to fit an arrowhead
        if arrow_len < arrow_head_length * 1.05:
            continue

        if f_val >= 0:
            # Positive: tip near beam (pointing toward structure), shaft up
            tip_y = dy_c
            shaft_bottom = dy_c + arrow_head_length
            shaft_top = dy_c + arrow_len

            primitives.append(make_line(x_pos, shaft_bottom, x_pos, shaft_top, base_lw, 8))
            primitives.append(make_polygon(
                [[x_pos, tip_y],
                 [x_pos - arrow_head_width / 2, shaft_bottom],
                 [x_pos + arrow_head_width / 2, shaft_bottom]],
                base_lw, 8))
        else:
            # Negative: arrow flipped, tip points AWAY from beam (upward)
            # Shaft from beam surface to arrowhead base, head at connecting line
            line_y = dy_c + arrow_len   # connecting line is always positive
            head_base_y = line_y - arrow_head_length

            primitives.append(make_line(x_pos, dy_c, x_pos, head_base_y, base_lw, 8))
            primitives.append(make_polygon(
                [[x_pos, line_y],
                 [x_pos - arrow_head_width / 2, head_base_y],
                 [x_pos + arrow_head_width / 2, head_base_y]],
                base_lw, 8))

    # --- Connecting line (polyline, always on positive side) ------------------
    n_line_pts = max(n_arrows, 120)
    line_points_x = []
    line_points_y = []
    for j in range(n_line_pts):
        t = j / (n_line_pts - 1) if n_line_pts > 1 else 0.5
        x_pos = -span / 2 + t * span
        f_val = -distribution(t)
        arrow_len = 2 * abs(f_val) * base_arrow_length
        # Line always on the positive (far-from-beam) side
        y_pos = dy_c + arrow_len

        line_points_x.append(x_pos)
        line_points_y.append(y_pos)

    if show_distribution_line:
        for j in range(len(line_points_x) - 1):
            primitives.append(make_line(
                line_points_x[j], line_points_y[j],
                line_points_x[j + 1], line_points_y[j + 1],
                base_lw, 8))

    # --- Transforms -----------------------------------------------------------
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    # --- Annotation -----------------------------------------------------------
    if annotation != "":
        # Place label above the highest point of the connecting line
        max_y = max(line_points_y)
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, max_y + dy_c + 0.7, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    # --- Value labels at the ends (beside the ends of the load line) ----------
    for text, i, ux in ((label_start, 0, -0.5), (label_end, -1, 0.5)):
        if text:
            primitives.append(_label_out(text, line_points_x[i], line_points_y[i], ux, 1.0, cx, cy,
                                         angle_deg, scale_factor, fontsize_scale, fontsize,
                                         gap=0.25))

    return _style(primitives, color, linewidth_scale)

def add_distributed_load(sketch, cx=0.0, cy=0.0, length=5.0, angle_deg=0.0, scale_factor=1.0,
                          distribution=None, annotation="", fontsize_scale=1, fontsize=None,
                          offsetx=0.0, offsety=0.0, rotate_annotation=0,
                          show_distribution_line=True, tip_at_surface=False, name="",
                          n_arrows=None, label_start="", label_end="", color="black",
                          linewidth_scale=1.0):
    """Add distributed load (Streckenlast) to ``sketch`` as an editable component.

    Draws the same primitives as make_distributed_load and stores every argument in ``c_params`` (``c_type="distributed_load"``), so the component can be regenerated and edited later. Row of arrows with connecting line; (cx, cy) = centre of the loaded span; angle 0 = load above a horizontal beam. f > 0: arrows point away from the beam, f < 0: towards it (use -0.5 for a downward load).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        length: Loaded span in sketch units. Default 5.0.
        angle_deg: Rotation in degrees, CCW; 0 = horizontal span, load drawn above it. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        distribution: Load profile f(t), t = 0..1 along the span: number, list of values (piecewise linear) or expression in t like '1 - t'; arrow length = 2*|f|*2.1*scale_factor. None = 0.5. Default None.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the highest point. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        show_distribution_line: Draw the line through the arrow ends. Default True.
        tip_at_surface: True: arrow tip(s) touch the application point/line; False: small gap of 0.5*scale_factor (for beams). Default False.
        name: Display name; "" (default) = automatic, e.g. 'Streckenlast (0.0, 0.0, 5.0, 0.0°)'.
        n_arrows: Number of arrows; None = about one per scale_factor of span. Default None.
        label_start: Value label at the start of the span (t = 0), e.g. '$q_0$' of a trapezoidal load; '' = none. Default "".
        label_end: Value label at the end of the span (t = 1), e.g. '$q_1$'; '' = none. Default "".
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_distributed_load(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "distributed_load", make_distributed_load, params, name,
                          f"Streckenlast ({cx}, {cy}, {length}, {angle_deg}°)",
                          expr_params=("distribution",))

def _solve_shear_arrow_positions(span, n_arrows, distribution, gap):
    """Solve for arrow positions with constant gap between consecutive arrows.

    Uses iterative fixed-point method to find positions where:
    - Arrow lengths are proportional to |distribution(t)| at their centers
    - Gap between one arrow's tip and next arrow's tail is constant
    - Arrows fill the entire span from -span/2 to +span/2

    Returns:
        List of (x_position, arrow_length, f_value) tuples
    """
    if n_arrows < 1:
        return []
    if n_arrows == 1:
        t = 0.5
        f_val = distribution(t)
        # Single arrow fills span minus small margins
        arrow_len = span * 0.8
        return [(0.0, arrow_len, f_val)]

    # Initial guess: uniform t positions
    t_values = [(i + 0.5) / n_arrows for i in range(n_arrows)]
    # (1.4 bug: this was assigned only after its first use, so an all-zero
    # distribution raised UnboundLocalError.)
    arrow_head_length = 0.7 * 0.7

    for iteration in range(30):
        # Sample distribution at current positions (use small window average for stability)
        f_values = []
        for t in t_values:
            # Average over small window for stability
            samples = [distribution(max(0, min(1, t + dt)))
                      for dt in [-0.02, -0.01, 0, 0.01, 0.02]]
            f_values.append(sum(samples) / len(samples))

        abs_f_values = [abs(f) for f in f_values]

        # Total space available for arrows = span - gaps
        total_arrow_space = span - (n_arrows - 1) * gap

        # Handle case where all f values are near zero
        sum_abs_f = sum(abs_f_values)
        if sum_abs_f < 1e-10:
            # Minimal arrows when distribution is zero
            arrow_lengths = [arrow_head_length * 1.5] * n_arrows
            k = 1.0
        else:
            # Scale factor to make arrows fit the available space
            k = total_arrow_space / sum_abs_f
            arrow_lengths = [k * abs_f for abs_f in abs_f_values]

        # Ensure minimum arrow length
        arrow_head_length = 0.7 * 0.7
        min_len = arrow_head_length * 1.2
        arrow_lengths = [max(min_len, a) for a in arrow_lengths]

        # Recalculate k after applying minimum
        actual_total = sum(arrow_lengths)
        if actual_total + (n_arrows - 1) * gap > span:
            # Need to shrink - reduce gap or arrow lengths proportionally
            scale = (span - (n_arrows - 1) * gap * 0.5) / actual_total
            arrow_lengths = [a * scale for a in arrow_lengths]

        # Calculate positions sequentially
        x_positions = []
        x = -span / 2 + arrow_lengths[0] / 2
        x_positions.append(x)

        for i in range(1, n_arrows):
            x = x_positions[i-1] + arrow_lengths[i-1] / 2 + gap + arrow_lengths[i] / 2
            x_positions.append(x)

        # Check if we overshoot the right boundary
        last_tip = x_positions[-1] + arrow_lengths[-1] / 2
        if last_tip > span / 2 + 0.01:
            # Compress everything proportionally
            overshoot = last_tip - span / 2
            total_with_gaps = sum(arrow_lengths) + (n_arrows - 1) * gap
            compress = (total_with_gaps - overshoot) / total_with_gaps
            arrow_lengths = [a * compress for a in arrow_lengths]
            # Recalculate positions
            x_positions = []
            x = -span / 2 + arrow_lengths[0] / 2
            x_positions.append(x)
            for i in range(1, n_arrows):
                x = x_positions[i-1] + arrow_lengths[i-1] / 2 + gap * compress + arrow_lengths[i] / 2
                x_positions.append(x)

        # Update t values from positions
        new_t_values = [(x + span / 2) / span for x in x_positions]
        new_t_values = [max(0, min(1, t)) for t in new_t_values]

        # Check convergence
        max_diff = max(abs(new_t_values[i] - t_values[i]) for i in range(n_arrows))
        t_values = new_t_values

        if max_diff < 1e-6:
            break

    # Get final f values at converged positions
    final_f_values = [distribution(t) for t in t_values]

    return list(zip(x_positions, arrow_lengths, final_f_values))


def make_shear_distributed_load(cx=0.0, cy=0.0, length=5.0, angle_deg=0.0, scale_factor=1.0,
                                 distribution=None, annotation="", fontsize_scale=1, fontsize=None,
                                 offsetx=0.0, offsety=0.0, rotate_annotation=0,
                                 show_distribution_line=True, tip_at_surface=False, n_arrows=None,
                                 color="black", linewidth_scale=1.0):
    """Creates a shear distributed load (arrows parallel to surface).

    A set of evenly spaced arrows pointing along the span, placed slightly
    outside the beam surface.  The distribution function controls individual
    arrow lengths and can produce uniform, triangular, or arbitrary profiles.
    A connecting line above the arrows shows the distribution shape, with
    vertical end lines at the span boundaries.

    At angle_deg=0, the span is horizontal and arrows point left/right.

    Args:
        cx, cy: Center of the load span (application line on the structure).
        length: Total span in coordinate units (divided by scale_factor
                internally, so length is in the same space as beam endpoints).
        angle_deg: Rotation in degrees. 0 = horizontal span.
        scale_factor: Uniform scale.
        distribution: Load profile f(t), t in [0, 1] along the span (0 =
                      left/start, 1 = right/end): a callable, a number, a list
                      of values (piecewise linear) or an expression string in
                      t such as "0.5*(1 - t)" (see expressions.py).
                      Arrow length at t proportional to |f(t)|.
                      Positive f(t): arrow points in +x direction (rightward
                      at angle_deg=0).  Negative f(t): arrow points in -x
                      direction (leftward).
                      Default None = 0.5 (uniform load pointing right).
        annotation: Label text (LaTeX supported), placed above the load.
        fontsize_scale: Scale factor for the annotation font size.
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        show_distribution_line: If True (default), draw the distribution line
                    and vertical end lines.
        tip_at_surface: If True, arrows are exactly at the application
                    line. If False (default), there is a small gap.
        n_arrows: Number of arrows (>= 2); None (default) = about 0.7 per
                  scale_factor of span.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_shear_distributed_load(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    distribution = as_function(distribution, _default_distribution)

    span = length / scale_factor
    arrow_head_length = 0.7 * 0.7    # 30% smaller than force arrowheads
    arrow_head_width = 0.5 * 0.7     # 30% smaller than force arrowheads
    dy_c = 0.1 if tip_at_surface else 0.5  # offset from beam surface
    dist_line_height = 2.1           # height of distribution line above dy_c
    base_lw = 0.05

    # Arrow density: arrows per unit length (in scaled coordinates)
    arrows_per_unit = 0.7
    if n_arrows is None:
        n_arrows = max(2, round(span * arrows_per_unit))
    else:
        n_arrows = max(2, int(n_arrows))

    # Gap between arrows (constant spacing between tip and next tail)
    arrow_gap = 0.15

    primitives = []

    # --- Solve for arrow positions --------------------------------------------
    arrow_data = _solve_shear_arrow_positions(span, n_arrows, distribution, arrow_gap)

    # --- Draw arrows ----------------------------------------------------------
    for x_pos, arrow_len, f_val in arrow_data:
        # Skip arrows too short to fit an arrowhead
        if arrow_len < arrow_head_length * 1.1:
            continue

        if f_val >= 0:
            # Positive: arrow points in +x direction (rightward)
            tail_x = x_pos - arrow_len / 2
            tip_x = x_pos + arrow_len / 2

            # Clamp to span boundaries
            if tip_x > span / 2:
                tip_x = span / 2
            if tail_x < -span / 2:
                tail_x = -span / 2

            actual_len = tip_x - tail_x
            if actual_len < arrow_head_length * 1.1:
                continue

            shaft_end_x = tip_x - arrow_head_length

            primitives.append(make_line(tail_x, dy_c, shaft_end_x, dy_c, base_lw, 8))
            primitives.append(make_polygon(
                [[tip_x, dy_c],
                 [tip_x - arrow_head_length, dy_c - arrow_head_width / 2],
                 [tip_x - arrow_head_length, dy_c + arrow_head_width / 2]],
                base_lw, 8))
        else:
            # Negative: arrow points in -x direction (leftward)
            tail_x = x_pos + arrow_len / 2
            tip_x = x_pos - arrow_len / 2

            # Clamp to span boundaries
            if tip_x < -span / 2:
                tip_x = -span / 2
            if tail_x > span / 2:
                tail_x = span / 2

            actual_len = tail_x - tip_x
            if actual_len < arrow_head_length * 1.1:
                continue

            shaft_end_x = tip_x + arrow_head_length

            primitives.append(make_line(tail_x, dy_c, shaft_end_x, dy_c, base_lw, 8))
            primitives.append(make_polygon(
                [[tip_x, dy_c],
                 [tip_x + arrow_head_length, dy_c - arrow_head_width / 2],
                 [tip_x + arrow_head_length, dy_c + arrow_head_width / 2]],
                base_lw, 8))

    # --- Distribution line (polyline showing the distribution shape) ----------
    n_line_pts = max(n_arrows, 120)
    line_points_x = []
    line_points_y = []
    for j in range(n_line_pts):
        t = j / (n_line_pts - 1) if n_line_pts > 1 else 0.5
        x_pos = -span / 2 + t * span
        f_val = distribution(t)
        # Line height varies with |f(t)|
        y_pos = dy_c + dist_line_height * abs(f_val) * 2

        line_points_x.append(x_pos)
        line_points_y.append(y_pos)

    if show_distribution_line:
        for j in range(len(line_points_x) - 1):
            primitives.append(make_line(
                line_points_x[j], line_points_y[j],
                line_points_x[j + 1], line_points_y[j + 1],
                base_lw, 8))

        # --- Vertical end lines -----------------------------------------------
        # Left vertical line: from distribution line down to arrow level
        left_y_top = line_points_y[0]
        primitives.append(make_line(-span / 2, dy_c, -span / 2, left_y_top, base_lw, 8))

        # Right vertical line
        right_y_top = line_points_y[-1]
        primitives.append(make_line(span / 2, dy_c, span / 2, right_y_top, base_lw, 8))

    # --- Transforms -----------------------------------------------------------
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    # --- Annotation -----------------------------------------------------------
    if annotation != "":
        if show_distribution_line:
            # Place label above the highest point of the distribution line
            max_y = max(line_points_y)
            text_y = max_y + dy_c
        else:
            # Place label closer when no distribution line is drawn
            text_y = dy_c + 0.8
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, text_y, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_shear_distributed_load(sketch, cx=0.0, cy=0.0, length=5.0, angle_deg=0.0, scale_factor=1.0,
                                distribution=None, annotation="", fontsize_scale=1, fontsize=None,
                                offsetx=0.0, offsety=0.0, rotate_annotation=0,
                                show_distribution_line=True, tip_at_surface=False, name="",
                                n_arrows=None, color="black", linewidth_scale=1.0):
    """Add a shear load (Schubstreckenlast) to ``sketch`` as an editable component.

    Draws the same primitives as make_shear_distributed_load and stores every argument in ``c_params`` (``c_type="shear_distributed_load"``), so the component can be regenerated and edited later. Row of arrows parallel to the surface (tangential load); (cx, cy) = centre of the span; angle 0 = horizontal, f > 0 points right.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        length: Loaded span in sketch units. Default 5.0.
        angle_deg: Rotation in degrees, CCW; 0 = horizontal span. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        distribution: Load profile f(t), t = 0..1: number, list or expression in t; f > 0 points in +x. None = 0.5. Default None.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the load. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        show_distribution_line: Draw the profile line and end lines. Default True.
        tip_at_surface: True: arrow tip(s) touch the application point/line; False: small gap of 0.5*scale_factor (for beams). Default False.
        name: Display name; "" (default) = automatic, e.g. 'Schubstreckenlast (0.0, 0.0, 5.0, 0.0°)'.
        n_arrows: Number of arrows; None = about 0.7 per scale_factor of span. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_shear_distributed_load(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "shear_distributed_load", make_shear_distributed_load, params,
                          name, f"Schubstreckenlast ({cx}, {cy}, {length}, {angle_deg}°)",
                          expr_params=("distribution",))

def make_pressure(cx=0.0, cy=0.0, scale_factor=1.0, n=8, annotation="", fontsize_scale=1, fontsize=None,
                  offsetx=0.0, offsety=0.0, rotate_annotation=0, angle_deg=0.0, inward=False,
                  color="black", linewidth_scale=1.0):
    """Creates a pressure symbol (n arrows in a circle around a central annotation).

    A central label surrounded by n arrows arranged radially. By default the
    arrows point outward (positive pressure convention).
    Set `inward=True` for arrows pointing toward the center (e.g. negative
    pressure or external compression).

    Args:
        cx, cy: Center of the pressure symbol.
        scale_factor: Uniform scale.
        n: Number of arrows arranged around the center (default 8).
        annotation: Label text (LaTeX supported), placed at the center.
        fontsize_scale: Relative font size multiplier (default 1.0).
        fontsize: Absolute font size in points (overrides fontsize_scale when set).
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Rotation for the annotation text in degrees.
        angle_deg: Rotation of the entire arrow ring in degrees.
        inward: If False (default), arrows point outward (positive pressure).
                If True, arrows point toward the center.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_pressure(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    arrow_length = 1.5
    arrow_head_length = 0.5
    arrow_head_width = 0.35
    inner_radius = 0.9   # gap between center and arrow tip (inward) / tail (outward)
    base_lw = 0.05
    primitives = []

    for i in range(n):
        angle = 360.0 * i / n
        theta = math.radians(angle)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        # Perpendicular direction for arrowhead width
        perp_x = -sin_t
        perp_y = cos_t

        if inward:
            # Tip at inner_radius, pointing toward center
            tip_x = inner_radius * cos_t
            tip_y = inner_radius * sin_t
            tail_x = (inner_radius + arrow_length) * cos_t
            tail_y = (inner_radius + arrow_length) * sin_t
            head_base_x = tip_x + arrow_head_length * cos_t
            head_base_y = tip_y + arrow_head_length * sin_t
        else:
            # Tail at inner_radius, tip outside
            tail_x = inner_radius * cos_t
            tail_y = inner_radius * sin_t
            tip_x = (inner_radius + arrow_length) * cos_t
            tip_y = (inner_radius + arrow_length) * sin_t
            head_base_x = tip_x - arrow_head_length * cos_t
            head_base_y = tip_y - arrow_head_length * sin_t

        # Shaft
        primitives.append(make_line(head_base_x, head_base_y, tail_x, tail_y, base_lw, 8))
        # Arrowhead triangle
        primitives.append(make_polygon([
            [tip_x, tip_y],
            [head_base_x + perp_x * arrow_head_width / 2, head_base_y + perp_y * arrow_head_width / 2],
            [head_base_x - perp_x * arrow_head_width / 2, head_base_y - perp_y * arrow_head_width / 2]
        ], base_lw, 8))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, 0, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_pressure(sketch, cx=0.0, cy=0.0, scale_factor=1.0, n=8, annotation="", fontsize_scale=1, fontsize=None,
                 offsetx=0.0, offsety=0.0, rotate_annotation=0, angle_deg=0.0, inward=False, name="",
                 color="black", linewidth_scale=1.0):
    """Add a pressure symbol (Druck) to ``sketch`` as an editable component.

    Draws the same primitives as make_pressure and stores every argument in ``c_params`` (``c_type="pressure"``), so the component can be regenerated and edited later. n radial arrows around a central label; (cx, cy) = centre.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        n: Number of arrows. Default 8.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at the centre. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        angle_deg: Rotation of the arrow ring in degrees. Default 0.0.
        inward: True: arrows point to the centre. Default False.
        name: Display name; "" (default) = automatic, e.g. 'Druck (0.0, 0.0, n=8, 1.0)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_pressure(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "pressure", make_pressure, params, name,
                          f"Druck ({cx}, {cy}, n={n}, {scale_factor})")

# --- Dimensions & Coordinate System -------------------------------------------

def make_coordinate_system(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, ax1="$x$", ax2="$y$", ax3="$z$", last_axis_out_of_image=True, fontsize_scale=1, fontsize=None, rotate_annotation=0, offset_ax1_x=0.0, offset_ax1_y=0.0, offset_ax2_x=0.0, offset_ax2_y=0.0, offset_ax3_x=0.0, offset_ax3_y=0.0, abs_length_ax1=None, abs_length_ax2=None,
                           color="black", linewidth_scale=1.0):
    """Creates a coordinate system with two in-plane axes and an optional third axis.

    At angle_deg=0, ax1 points right (+x) and ax2 points up (+y).

    Args:
        cx, cy: Origin of the coordinate system.
        angle_deg: Rotation of the entire system.
        ax1, ax2, ax3: Axis labels (LaTeX supported). Set ax3="" to hide.
        last_axis_out_of_image: True = dot (out of plane), False = cross (into plane).
        scale_factor: Uniform scale.
        abs_length_ax1: Absolute length of the ax1 arrow in scene units (final
                    rendered size, independent of scale_factor). When set,
                    overrides the default length (3.0 x scale_factor).
        abs_length_ax2: Absolute length of the ax2 arrow in scene units.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        offset_ax1_x: Shift of the axis-1 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax1_y: Shift of the axis-1 label in y (sketch units, unrotated frame). Default 0.0.
        offset_ax2_x: Shift of the axis-2 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax2_y: Shift of the axis-2 label in y (sketch units, unrotated frame). Default 0.0.
        offset_ax3_x: Shift of the axis-3 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax3_y: Shift of the axis-3 label in y (sketch units, unrotated frame). Default 0.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_coordinate_system(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    arrow_length = 3.0
    # Absolute lengths are final scene sizes; the whole system is scaled by
    # scale_factor at the end, so divide here (same convention as fixed_support).
    arrow_length_1 = abs_length_ax1 / scale_factor if abs_length_ax1 is not None else arrow_length
    arrow_length_2 = abs_length_ax2 / scale_factor if abs_length_ax2 is not None else arrow_length
    # linewidth
    base_lw = 0.05
    # fontsize is absolute (final size after all scaling), so divide by scale_factor
    # since the whole coordinate system is scaled at the end
    fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
    # For make_arrow calls, pass pre-divided fontsize since arrows use scale_factor=1.0
    # and the whole coordinate system is scaled by scale_factor afterwards
    arrow_fontsize = fontsize / scale_factor if fontsize is not None else None

    # Build arrows WITHOUT label offsets — offsets are applied after the
    # rotation by angle_deg so they always act in the unrotated scene frame.
    arr1 = make_arrow(0, 0, arrow_length_1, 0, annotation=ax1,
                      fontsize_scale=fontsize_scale, fontsize=arrow_fontsize,
                      rotate_annotation=rotate_annotation)
    arr2 = make_arrow(0, 0, arrow_length_2, 90, annotation=ax2,
                      fontsize_scale=fontsize_scale, fontsize=arrow_fontsize,
                      rotate_annotation=rotate_annotation)

    # Separate label text (last element when annotation != "") from the rest.
    text_ax1 = arr1.pop() if ax1 != "" else None
    text_ax2 = arr2.pop() if ax2 != "" else None

    # Bump arrow primitives to layer 8+ so they render above the hinge (layer 7).
    for p in arr1 + arr2:
        p["l"] = 8

    primitives = arr1 + arr2
    if ax3 != "":
        primitives.append(make_circle(0, 0, 0.2, linewidth=base_lw, layer=8))  # z-Axis
        if not last_axis_out_of_image:
            c=0.2/math.sqrt(2)
            primitives.append(make_line(-c, -c, c, c, linewidth=base_lw, layer=8))
            primitives.append(make_line(-c, c, c, -c, linewidth=base_lw, layer=8))
        else:
            primitives.append(make_circle(0, 0, 0.08, linewidth=base_lw, layer=9, facecolor="black"))

    # ax3 label without offset (offset applied after rotation, like ax1/ax2)
    ax3_base = 0.5 * max(1.0, fontsize_scale)
    text_ax3 = (make_text(ax3_base, ax3_base, ax3, fs, 10, rotation=rotate_annotation)
                if ax3 != "" else None)

    # --- Transforms ---
    # Non-text primitives: scale → rotate(angle_deg) → translate(cx, cy).
    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg, ignore_text=True)
    primitives = translate(primitives, cx, cy)

    # Each label: same scale + rotation, then translated to (cx + offset, cy + offset)
    # so the offset acts in unrotated scene-coordinate directions.
    for text, ox, oy in [(text_ax1, offset_ax1_x, offset_ax1_y),
                          (text_ax2, offset_ax2_x, offset_ax2_y),
                          (text_ax3, offset_ax3_x, offset_ax3_y)]:
        if text is None:
            continue
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg, ignore_text=True)
        text = translate(text, cx + ox, cy + oy)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_coordinate_system(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, ax1="$x$", ax2="$y$", ax3="$z$", last_axis_out_of_image=True, fontsize_scale=1, fontsize=None, name="", rotate_annotation=0, offset_ax1_x=0.0, offset_ax1_y=0.0, offset_ax2_x=0.0, offset_ax2_y=0.0, offset_ax3_x=0.0, offset_ax3_y=0.0, abs_length_ax1=None, abs_length_ax2=None,
                          color="black", linewidth_scale=1.0):
    """Add a coordinate system (Koordinatensystem) to ``sketch`` as an editable component.

    Draws the same primitives as make_coordinate_system and stores every argument in ``c_params`` (``c_type="coordinate_system"``), so the component can be regenerated and edited later. Two axis arrows (and optional third axis dot/cross) at origin (cx, cy); angle 0 = ax1 right, ax2 up. Beam convention: angle -90 with ax1='$z$', ax2='$x$', ax3='$y$'.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, counter-clockwise. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        ax1: Label of the first axis (points along angle_deg). Default "$x$".
        ax2: Label of the second axis (angle_deg + 90). Default "$y$".
        ax3: Label of the third axis (out of/into the plane); '' hides it. Default "$z$".
        last_axis_out_of_image: True: third axis out of the plane (dot); False: into the plane (cross). Default True.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        name: Display name; "" (default) = automatic, e.g. 'Koordinatensystem (0.0, 0.0, 0.0°)'.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        offset_ax1_x: Shift of the axis-1 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax1_y: Shift of the axis-1 label in y (sketch units, unrotated frame). Default 0.0.
        offset_ax2_x: Shift of the axis-2 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax2_y: Shift of the axis-2 label in y (sketch units, unrotated frame). Default 0.0.
        offset_ax3_x: Shift of the axis-3 label in x (sketch units, unrotated frame). Default 0.0.
        offset_ax3_y: Shift of the axis-3 label in y (sketch units, unrotated frame). Default 0.0.
        abs_length_ax1: Absolute length of axis 1 in sketch units; None = 3*scale_factor. Default None.
        abs_length_ax2: Absolute length of axis 2 in sketch units; None = 3*scale_factor. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_coordinate_system(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "coordinate_system", make_coordinate_system, params, name,
                          f"Koordinatensystem ({cx}, {cy}, {angle_deg}°)")

def make_dimension_arrow(cx=0.0, cy=0.0, length=1.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, helper_line_1_length=0.0, helper_line_2_length=0.0,
                         color="black", linewidth_scale=1.0):
    """Creates a double-headed dimension arrow.

    Positioned by its center (cx, cy). At angle_deg=0, the dimension is
    horizontal with the arrow line and annotation above the center point.
    To place a dimension below a beam, use angle_deg=180 (flips text and
    arrow to sit below). Helper lines extend in the opposite direction
    of the text (i.e., downward when text is above, upward when text is below).

    Also available as add_dimension_arrow_pp() which takes two endpoints
    instead of center + length + angle.

    Args:
        cx, cy: Center of the dimension span.
        length: Total span in coordinate units (divided by scale_factor internally).
        angle_deg: Rotation in degrees. 0 = horizontal, text above.
                   180 = horizontal, text below. 90 = vertical, text to the left.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported), placed above the arrow line.
        helper_line_1_length: Length of perpendicular helper line at the left/start end.
            Extends opposite to the text direction (downward when text is above).
        helper_line_2_length: Length of perpendicular helper line at the right/end end.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_dimension_arrow(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    length = length/scale_factor
    arrow_head_length = 0.5
    arrow_length = length - 2 * arrow_head_length*1.12
    arrow_head_width = 0.35
    dy_c = 0.5 + arrow_head_width/2
    base_lw = 0.05
    primitives = []

    primitives.append(make_line(-arrow_length/2, dy_c, arrow_length/2, dy_c, base_lw, 8))
    head1 = make_polygon([[-arrow_head_length, dy_c], [0, dy_c - arrow_head_width/2], [0, dy_c + arrow_head_width/2]], base_lw, 8, facecolor="black")
    head2 = make_polygon([[arrow_head_length, dy_c], [0, dy_c - arrow_head_width/2], [0, dy_c + arrow_head_width/2]], base_lw, 8, facecolor="black")
    head1 = translate(head1, -arrow_length/2, 0)
    head2 = translate(head2, arrow_length/2, 0)
    primitives.append(head1)
    primitives.append(head2)

    if helper_line_1_length != 0.0:
        primitives.append(make_line(-length/2, dy_c + arrow_head_width, -length/2, -helper_line_1_length/scale_factor, base_lw/2, 8))
    if helper_line_2_length != 0.0:
        primitives.append(make_line(length/2, dy_c + arrow_head_width, length/2, -helper_line_2_length/scale_factor, base_lw/2, 8))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)
    
    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0, 2 * dy_c + 0.2, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_dimension_arrow(sketch, cx=0.0, cy=0.0, length=1.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, helper_line_1_length=0.0, helper_line_2_length=0.0,
                        color="black", linewidth_scale=1.0):
    """Add a dimension (Bemaßung) to ``sketch`` as an editable component.

    Draws the same primitives as make_dimension_arrow and stores every argument in ``c_params`` (``c_type="dimension_arrow"``), so the component can be regenerated and edited later. Double-headed dimension arrow centred at (cx, cy); angle 0 = horizontal with label above, 180 = label below.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        length: Measured length in sketch units. Default 1.0.
        angle_deg: Rotation in degrees, CCW; 0 = horizontal, label above; 180 = label below; 90 = vertical, label left. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bemaßungspfeil (0.0, 0.0, 1.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beside the arrow line. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        helper_line_1_length: Helper line at the start, in sketch units (0 = none). Default 0.0.
        helper_line_2_length: Helper line at the end, in sketch units (0 = none). Default 0.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_dimension_arrow(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "dimension_arrow", make_dimension_arrow, params, name,
                          f"Bemaßungspfeil ({cx}, {cy}, {length}, {angle_deg}°, {scale_factor})")

def make_dimension_thickness(cx=0.0, cy=0.0, thickness=1.0, angle_deg=0.0, scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                             color="black", linewidth_scale=1.0):
    """Creates a thickness dimension with inward-pointing arrows.

    Positioned by its center (cx, cy). At angle_deg=0, the dimension is
    horizontal with arrows pointing inward to indicate the measured distance.
    The annotation is placed to the right of the arrows. Use angle_deg=180
    to place the annotation to the left, or angle_deg=90 for a vertical
    thickness with annotation above.

    Also available as add_dimension_thickness_pp() which takes two endpoints
    instead of center + thickness + angle.

    Args:
        cx, cy: Center of the thickness.
        thickness: Distance being measured in coordinate units (divided by scale_factor internally).
        angle_deg: Rotation in degrees. 0 = horizontal, 90 = vertical.
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported), placed to the right of the arrows.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_dimension_thickness(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    thickness = thickness/scale_factor
    arrow_length = 2 * 1.5 + thickness
    arrow_head_length = 0.5
    arrow_head_width = 0.35
    base_lw = 0.05
    primitives = []

    primitives.append(make_line(-arrow_length/2, 0, arrow_length/2, 0, base_lw, 8))
    head1 = make_polygon([[-arrow_head_length, 0], [0, -arrow_head_width/2], [0, arrow_head_width/2]], base_lw, 8, facecolor="black")
    head2 = make_polygon([[arrow_head_length, 0], [0, -arrow_head_width/2], [0, arrow_head_width/2]], base_lw, 8, facecolor="black")
    head1 = translate(head1, thickness/2 + arrow_head_length*1.1, 0)
    head2 = translate(head2, -thickness/2 - arrow_head_length*1.1, 0)
    primitives.append(head1)
    primitives.append(head2)

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)
    
    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(arrow_length/2 + 0.5, 0, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, cx + offsetx, cy + offsety)
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_dimension_thickness(sketch, cx=0.0, cy=0.0, thickness=1.0, angle_deg=0.0, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                            color="black", linewidth_scale=1.0):
    """Add a thickness dimension (Dickenbemaßung) to ``sketch`` as an editable component.

    Draws the same primitives as make_dimension_thickness and stores every argument in ``c_params`` (``c_type="dimension_thickness"``), so the component can be regenerated and edited later. Two inward arrows measuring a thickness, centred at (cx, cy); angle 0 = horizontal, label right.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        thickness: Measured distance in sketch units. Default 1.0.
        angle_deg: Rotation in degrees, CCW; 0 = horizontal, label right; 90 = vertical, label above. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bemaßungsdicke (0.0, 0.0, 1.0, 0.0°, 1.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond the second arrow. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_dimension_thickness(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "dimension_thickness", make_dimension_thickness, params, name,
                          f"Bemaßungsdicke ({cx}, {cy}, {thickness}, {angle_deg}°, {scale_factor})")

def _pp_frame(ax, ay, bx, by):
    """Centre, distance and direction (degrees) of the segment A->B."""
    return ((ax + bx) / 2, (ay + by) / 2, math.sqrt((bx - ax) ** 2 + (by - ay) ** 2),
            math.degrees(math.atan2(by - ay, bx - ax)))

def make_dimension_arrow_pp(ax, ay, bx, by, scale_factor=1.0, annotation="", fontsize_scale=1,
                            fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                            helper_line_1_length=0.0, helper_line_2_length=0.0, color="black",
                            linewidth_scale=1.0):
    """Creates a dimension arrow between two points A and B (Bemaßung, Punkt-Punkt-Form).

    Same drawing as make_dimension_arrow with centre, length and angle
    computed from A and B: looking from A to B, the arrow line and label lie
    on the left side (A left of B: above), helper lines extend to the right
    side. Swap A and B to put the dimension on the other side.

    Args:
        ax, ay: First end point (sketch units).
        bx, by: Second end point (sketch units).
        scale_factor: Size of arrow heads, offsets and label (not the length).
        annotation: Label text (LaTeX supported), e.g. "$l$".
        fontsize_scale: Relative label size (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        helper_line_1_length: Helper line at A (sketch units, 0 = none).
        helper_line_2_length: Helper line at B (sketch units, 0 = none).
        color: Colour of lines, heads and label (default "black").
        linewidth_scale: Line-width factor (default 1.0).

    Returns:
        List of primitives.

    Example:
        >>> prims = make_dimension_arrow_pp(0, -30, 300, -30, scale_factor=18, annotation="$l$")
    """
    cx, cy, length, angle_deg = _pp_frame(ax, ay, bx, by)
    return make_dimension_arrow(cx=cx, cy=cy, length=length, angle_deg=angle_deg,
                                scale_factor=scale_factor, annotation=annotation,
                                fontsize_scale=fontsize_scale, fontsize=fontsize, offsetx=offsetx,
                                offsety=offsety, rotate_annotation=rotate_annotation,
                                helper_line_1_length=helper_line_1_length,
                                helper_line_2_length=helper_line_2_length, color=color,
                                linewidth_scale=linewidth_scale)

def add_dimension_arrow_pp(sketch, ax, ay, bx, by, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, helper_line_1_length=0.0, helper_line_2_length=0.0,
                           color="black", linewidth_scale=1.0):
    """Add a dimension (two points) (Bemaßung (Punkt-Punkt)) to ``sketch`` as an editable component.

    Draws the same primitives as make_dimension_arrow_pp and stores every argument in ``c_params`` (``c_type="dimension_arrow_pp"``), so the component can be regenerated and edited later. Dimension arrow from A to B; label on the left of A->B (above if A is left of B).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bemaßungspfeil PP (0.0, 0.0) -> (120.0, 30.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beside the arrow line. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        helper_line_1_length: Helper line at A in sketch units (0 = none). Default 0.0.
        helper_line_2_length: Helper line at B in sketch units (0 = none). Default 0.0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_dimension_arrow_pp(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "dimension_arrow_pp", make_dimension_arrow_pp, params, name,
                          f"Bemaßungspfeil PP ({ax}, {ay}) -> ({bx}, {by})")

def make_dimension_thickness_pp(ax, ay, bx, by, scale_factor=1.0, annotation="", fontsize_scale=1,
                                fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                                color="black", linewidth_scale=1.0):
    """Creates a thickness dimension between two points A and B (inward arrows).

    Same drawing as make_dimension_thickness with centre, thickness and
    angle computed from A and B; the label sits beyond B.

    Args:
        ax, ay: First point (sketch units).
        bx, by: Second point (sketch units).
        scale_factor: Size of arrow heads and label.
        annotation: Label text (LaTeX supported), e.g. "$t$".
        fontsize_scale: Relative label size (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines, heads and label (default "black").
        linewidth_scale: Line-width factor (default 1.0).

    Returns:
        List of primitives.

    Example:
        >>> prims = make_dimension_thickness_pp(0, -10, 0, 10, scale_factor=12, annotation="$t$")
    """
    cx, cy, thickness, angle_deg = _pp_frame(ax, ay, bx, by)
    return make_dimension_thickness(cx=cx, cy=cy, thickness=thickness, angle_deg=angle_deg,
                                    scale_factor=scale_factor, annotation=annotation,
                                    fontsize_scale=fontsize_scale, fontsize=fontsize,
                                    offsetx=offsetx, offsety=offsety,
                                    rotate_annotation=rotate_annotation, color=color,
                                    linewidth_scale=linewidth_scale)

def add_dimension_thickness_pp(sketch, ax, ay, bx, by, scale_factor=1.0, name="", annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                               color="black", linewidth_scale=1.0):
    """Add a thickness dimension (two points) (Dickenbemaßung (Punkt-Punkt)) to ``sketch`` as an editable component.

    Draws the same primitives as make_dimension_thickness_pp and stores every argument in ``c_params`` (``c_type="dimension_thickness_pp"``), so the component can be regenerated and edited later. Inward arrows measuring the distance A-B; label beyond B.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bemaßungsdicke PP (0.0, 0.0) -> (120.0, 30.0)'.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beyond B. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_dimension_thickness_pp(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "dimension_thickness_pp", make_dimension_thickness_pp, params,
                          name, f"Bemaßungsdicke PP ({ax}, {ay}) -> ({bx}, {by})")

# --- Winkel-Annotationen --------------------------------------------------------

def make_angle_arc(cx, cy, radius, theta1, theta2, scale_factor=1.0, annotation="",
                   arrow="end", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                   color="black", linewidth_scale=1.0):
    """Creates an angle arc between two directions, with optional arrowhead(s) and label.

    A circular arc from theta1 to theta2 (counterclockwise) around the angle
    vertex (cx, cy) — e.g. for marking rotation angles like phi or alpha
    between a reference axis and a rotated bar. The optional label is placed
    radially outside the arc at the mid-angle.

    Args:
        cx, cy: Center of the arc (the angle vertex).
        radius: Arc radius in coordinate units (divided by scale_factor internally).
        theta1, theta2: Start/end angle in degrees (0 = +x direction, CCW positive).
        scale_factor: Uniform scale (controls linewidth, arrowhead and label size).
        annotation: Label text (LaTeX supported), placed radially outside at mid-angle.
        arrow: Arrowhead placement: "end" (default, at theta2, pointing CCW),
               "start" (at theta1, pointing CW), "both" or "none".
        fontsize_scale: Relative font size multiplier.
        fontsize: Absolute font size override (overrides fontsize_scale).
        offsetx, offsety: Extra offset for the annotation position.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_angle_arc(cx=0.0, cy=0.0, radius=60.0, theta1=0.0, theta2=60.0, scale_factor=13.5)
    """
    r = radius / scale_factor
    base_lw = 0.04
    arrow_head_length = 0.42
    arrow_head_width = 0.3
    primitives = [make_arc(0, 0, 2 * r, 2 * r, theta1, theta2, 0.0, base_lw, 8)]

    def _head(theta_deg, ccw):
        th = math.radians(theta_deg)
        nx, ny = math.cos(th), math.sin(th)              # radial direction
        s = 1.0 if ccw else -1.0
        tx, ty = -s * math.sin(th), s * math.cos(th)     # tangent (flight direction)
        tip_x, tip_y = r * nx, r * ny
        base_x = tip_x - arrow_head_length * tx
        base_y = tip_y - arrow_head_length * ty
        return make_polygon([
            [tip_x, tip_y],
            [base_x + arrow_head_width/2 * nx, base_y + arrow_head_width/2 * ny],
            [base_x - arrow_head_width/2 * nx, base_y - arrow_head_width/2 * ny]],
            base_lw, 8, facecolor="black")

    if arrow in ("end", "both"):
        primitives.append(_head(theta2, ccw=True))
    if arrow in ("start", "both"):
        primitives.append(_head(theta1, ccw=False))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        theta_mid = math.radians((theta1 + theta2) / 2)
        label_r = r + 0.9
        text = make_text(label_r * math.cos(theta_mid), label_r * math.sin(theta_mid),
                         annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = translate(text, cx + offsetx, cy + offsety)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_angle_arc(sketch, cx, cy, radius, theta1, theta2, scale_factor=1.0, annotation="",
                  arrow="end", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, name="",
                  color="black", linewidth_scale=1.0):
    """Add an angle arc (Winkelbogen) to ``sketch`` as an editable component.

    Draws the same primitives as make_angle_arc and stores every argument in ``c_params`` (``c_type="angle_arc"``), so the component can be regenerated and edited later. Circular arc from theta1 to theta2 around the vertex (cx, cy) with arrow head(s) and label.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Required.
        cy: y of the reference point (sketch units). Required.
        radius: Arc radius in sketch units. Required.
        theta1: Start angle in degrees (0 = +x, CCW). Required.
        theta2: End angle in degrees (0 = +x, CCW). Required.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed outside the arc at mid-angle. Default "".
        arrow: Arrow head at 'end' (theta2), 'start', 'both' or 'none'. Default "end".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        name: Display name; "" (default) = automatic, e.g. 'Winkelbogen (0.0, 0.0, r=60.0, 0.0°..60.0°)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_angle_arc(sketch, cx=0.0, cy=0.0, radius=60.0, theta1=0.0, theta2=60.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "angle_arc", make_angle_arc, params, name,
                          f"Winkelbogen ({cx}, {cy}, r={radius}, {theta1}°..{theta2}°)")

def make_right_angle_marker(cx, cy, angle_deg=0.0, scale_factor=1.0, style="arc_dot", color="black",
                            linewidth_scale=1.0):
    """Creates a right-angle marker between two perpendicular directions.

    style="arc_dot" (default): quarter-circle arc from angle_deg to
    angle_deg + 90 with a filled dot on the bisector — the common symbol in
    German engineering-mechanics sketches.
    style="square": small square corner symbol instead.

    Args:
        cx, cy: Corner point (vertex of the right angle).
        angle_deg: Direction of the first leg in degrees (the marker spans
                   from angle_deg to angle_deg + 90).
        scale_factor: Uniform scale.
        style: "arc_dot" (default) or "square".
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_right_angle_marker(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    base_lw = 0.03
    primitives = []

    if style == "square":
        s = 0.55
        primitives.append(make_line(s, 0, s, s, base_lw, 6))
        primitives.append(make_line(s, s, 0, s, base_lw, 6))
    else:  # "arc_dot"
        r = 0.8
        primitives.append(make_arc(0, 0, 2 * r, 2 * r, 0, 90, 0.0, base_lw, 6))
        dot_r = 0.05
        dot_dist = 0.45
        c = dot_dist / math.sqrt(2)
        primitives.append(make_circle(c, c, dot_r, base_lw, 6, facecolor="black"))

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, cx, cy)

    return _style(primitives, color, linewidth_scale)

def add_right_angle_marker(sketch, cx, cy, angle_deg=0.0, scale_factor=1.0, style="arc_dot", name="",
                           color="black", linewidth_scale=1.0):
    """Add a right-angle marker (Rechter Winkel) to ``sketch`` as an editable component.

    Draws the same primitives as make_right_angle_marker and stores every argument in ``c_params`` (``c_type="right_angle_marker"``), so the component can be regenerated and edited later. Quarter arc with dot (or small square) between two perpendicular directions at the vertex (cx, cy).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Required.
        cy: y of the reference point (sketch units). Required.
        angle_deg: Direction of the first leg in degrees; the marker spans angle_deg .. angle_deg + 90. Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        style: 'arc_dot' (quarter arc with dot) or 'square'. Default "arc_dot".
        name: Display name; "" (default) = automatic, e.g. 'Rechter Winkel (0.0, 0.0, 0.0°)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_right_angle_marker(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "right_angle_marker", make_right_angle_marker, params, name,
                          f"Rechter Winkel ({cx}, {cy}, {angle_deg}°)")

# --- Feder (linear) -------------------------------------------------------------

def make_spring(ax, ay, bx, by, scale_factor=1.0, coils=6, width=1.2, lead=0.5,
                style="zigzag", linewidth=None, layer=5, annotation="",
                fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a linear tension/compression spring (Zug-/Druckfeder) A -> B.

    The spring runs along the straight line from A to B: a straight lead
    piece of length ``lead``, then ``coils`` full oscillations of the
    peak-to-peak width ``width``, then a second straight lead piece. Both
    endpoints lie exactly on A and B, so the element can be attached
    directly to a body and a foundation.

    Args:
        ax, ay: Start point A (e.g. on the body).
        bx, by: End point B (e.g. on the ground hatching).
        scale_factor: Uniform scale for width, lead and linewidth
                      (NOT for the length, which follows A and B).
        coils: Number of full oscillations (Windungen) between the leads.
               A zigzag coil has two apexes, so coils=6 gives 12 apexes.
        width: Peak-to-peak width of the spring in units of scale_factor.
        lead: Length of the straight end pieces in units of scale_factor.
              Reduced automatically if the spring is too short.
        style: "zigzag" (default, triangular wave — the usual symbol in
               German engineering mechanics) or "helix" (sinusoidal,
               "Schraubenfeder" look).
        linewidth: Absolute linewidth override. Default None =
                   0.05 * scale_factor (like the other elements).
        layer: Layer/z-order.
        annotation: Label text (LaTeX supported, e.g. the spring constant
                    "$c$"), placed beside the spring at mid-length.
        fontsize_scale: Relative font size multiplier.
        fontsize: Absolute font size override (overrides fontsize_scale).
        offsetx, offsety: Extra offset for the annotation position.
        rotate_annotation: Absolute label rotation in degrees (default 0 =
                           upright, independent of the spring direction).
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_spring(ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    if style not in ("zigzag", "helix"):
        raise ValueError(f"Unknown spring style: '{style}' "
                         f"(expected 'zigzag' or 'helix')")

    dx, dy = bx - ax, by - ay
    total = math.hypot(dx, dy)
    if total < 1e-12:
        return []
    angle_deg = math.degrees(math.atan2(dy, dx))

    base_lw = 0.05
    lw = base_lw * scale_factor if linewidth is None else linewidth

    # Local frame: A at the origin, B on the +x axis.
    length = total / scale_factor
    n_coils = max(1, int(round(coils)))
    amp = 0.5 * width
    # Keep a usable zigzag section even for very short springs.
    lead = min(lead, 0.25 * length)
    x_a, x_b = lead, length - lead

    points = [(0.0, 0.0), (x_a, 0.0)]
    if style == "zigzag":
        n_apex = 2 * n_coils
        for k in range(n_apex):
            t = (k + 0.5) / n_apex
            points.append((x_a + (x_b - x_a) * t, amp if k % 2 == 0 else -amp))
    else:  # "helix"
        n_seg = 24 * n_coils
        for i in range(1, n_seg):
            t = i / n_seg
            points.append((x_a + (x_b - x_a) * t,
                           amp * math.sin(2 * math.pi * n_coils * t)))
    points += [(x_b, 0.0), (length, 0.0)]

    primitives = [make_polyline(points, base_lw, layer)]

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = rotate(primitives, 0, 0, angle_deg)
    primitives = translate(primitives, ax, ay)
    # Apply the linewidth override / default after scaling (scale_linewidth
    # would otherwise multiply an explicitly given value again).
    for prim in primitives:
        prim["lw"] = lw

    if annotation != "":
        # fontsize is absolute (final size after scaling), fontsize_scale is relative
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        text = make_text(0.5 * length, amp + 0.9, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = rotate(text, 0, 0, angle_deg)
        text = translate(text, ax + offsetx, ay + offsety)
        # Keep the label upright unless a rotation is requested explicitly
        text = rotate(text, text["x"], text["y"], rotate_annotation - angle_deg)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_spring(sketch, ax, ay, bx, by, scale_factor=1.0, coils=6, width=1.2, lead=0.5,
               style="zigzag", linewidth=None, layer=5, annotation="",
               fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
               rotate_annotation=0, name="", color="black", linewidth_scale=1.0):
    """Add a spring (Feder) to ``sketch`` as an editable component.

    Draws the same primitives as make_spring and stores every argument in ``c_params`` (``c_type="spring"``), so the component can be regenerated and edited later. Linear spring (zigzag or helix) from A to B with straight leads.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Size of width, leads and line width; the length follows A and B. Default 1.0.
        coils: Number of full oscillations (a zigzag coil has 2 apexes). Default 6.
        width: Peak-to-peak width in units of scale_factor. Default 1.2.
        lead: Length of the straight end pieces in units of scale_factor (clamped to a quarter of the length). Default 0.5.
        style: 'zigzag' (usual symbol) or 'helix' (sinusoidal). Default "zigzag".
        linewidth: Absolute line width in sketch units; None = 0.05*scale_factor. Default None.
        layer: Drawing layer (z-order; higher is on top). Default 5.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beside the spring at mid-length. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        name: Display name; "" (default) = automatic, e.g. 'Feder (0.0, 0.0) -> (120.0, 30.0), 6 Wdg.'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_spring(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "spring", make_spring, params, name,
                          f"Feder ({ax}, {ay}) -> ({bx}, {by}), {coils} Wdg.")

# --- Drehfeder ------------------------------------------------------------------

def make_torsion_spring(cx, cy, turns=2.5, r0=0.18, dr=0.16, angle_deg=90.0,
                        scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None,
                        offsetx=0.0, offsety=0.0, color="black", linewidth_scale=1.0):
    """Creates a torsion spring (spiral) around a point, e.g. around a hinge.

    A spiral starting at radius r0 (at direction angle_deg) and growing by dr
    per full turn, drawn counterclockwise. Style matches the hand-drawn
    torsion springs in the buckling sketches (Knick-Skizzen).

    Args:
        cx, cy: Center of the spiral (e.g. the hinge point).
        turns: Number of full turns (default 2.5).
        r0: Start radius in local units (multiplied by scale_factor).
        dr: Radius growth per turn in local units (multiplied by scale_factor).
        angle_deg: Direction of the inner spiral start in degrees (default 90 = up).
        scale_factor: Uniform scale.
        annotation: Label text (LaTeX supported, e.g. the spring constant "$c$"),
                    placed to the lower right of the spiral.
        fontsize_scale: Relative font size multiplier.
        fontsize: Absolute font size override (overrides fontsize_scale).
        offsetx, offsety: Extra offset for the annotation position.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_torsion_spring(cx=0.0, cy=0.0, scale_factor=13.5)
    """
    base_lw = 0.03
    n = max(8, int(turns * 40))
    points = []
    for i in range(n + 1):
        t = i / n
        a = math.radians(angle_deg) + 2 * math.pi * turns * t
        r = r0 + dr * turns * t
        points.append((r * math.cos(a), r * math.sin(a)))
    primitives = [make_polyline(points, base_lw, 7)]

    primitives = scale(primitives, 0, 0, scale_factor, scale_linewidth=True)
    primitives = translate(primitives, cx, cy)

    if annotation != "":
        fs = fontsize / scale_factor if fontsize is not None else fontsize_scale
        r_out = r0 + dr * turns
        text = make_text(r_out + 0.9, 0.5 * r_out, annotation, fs, 10)
        text = scale(text, 0, 0, scale_factor, scale_linewidth=True)
        text = translate(text, cx + offsetx, cy + offsety)
        primitives.append(text)

    return _style(primitives, color, linewidth_scale)

def add_torsion_spring(sketch, cx, cy, turns=2.5, r0=0.18, dr=0.16, angle_deg=90.0,
                       scale_factor=1.0, annotation="", fontsize_scale=1, fontsize=None,
                       offsetx=0.0, offsety=0.0, name="", color="black", linewidth_scale=1.0):
    """Add a torsion spring (Drehfeder) to ``sketch`` as an editable component.

    Draws the same primitives as make_torsion_spring and stores every argument in ``c_params`` (``c_type="torsion_spring"``), so the component can be regenerated and edited later. Spiral around (cx, cy), e.g. around a hinge.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Required.
        cy: y of the reference point (sketch units). Required.
        turns: Number of turns. Default 2.5.
        r0: Start radius in units of scale_factor. Default 0.18.
        dr: Radius growth per turn in units of scale_factor. Default 0.16.
        angle_deg: Direction of the inner start of the spiral in degrees (90 = up). Default 90.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the lower right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        name: Display name; "" (default) = automatic, e.g. 'Drehfeder (0.0, 0.0, 2.5 Wdg.)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_torsion_spring(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "torsion_spring", make_torsion_spring, params, name,
                          f"Drehfeder ({cx}, {cy}, {turns} Wdg.)")

# --- Zeigelinie -------------------------------------------------------------------

def make_leader_line(x0, y0, x1, y1, style="straight", scale_factor=1.0,
                     amplitude=0.3, waves=1.5, curvature=0.35, color="black", linewidth_scale=1.0):
    """Creates a leader line (Zeigelinie) from a feature point to a label position.

    A thin pointer line from (x0, y0) — the feature being pointed at — to
    (x1, y1), where the label sits. Three styles are available:
    "straight" (single line), "squiggle" (sinusoidal wavy line, as in the
    buckling sketches) and "bezier" (smooth quadratic curve).

    Args:
        x0, y0: Start point (at the feature).
        x1, y1: End point (near the label).
        style: "straight" (default), "squiggle" or "bezier".
        scale_factor: Controls linewidth and squiggle amplitude.
        amplitude: Squiggle amplitude in local units (multiplied by scale_factor).
        waves: Number of full sine waves for style="squiggle" (default 1.5).
        curvature: Perpendicular offset of the bezier control point as a
                   fraction of the leader length (style="bezier"). Positive
                   values bulge to the left of the direction of travel.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        List of primitive dicts (sketch units), see base.py.

    Example:
        >>> prims = make_leader_line(x0=0.0, y0=0.0, x1=120.0, y1=30.0, scale_factor=13.5)
    """
    base_lw = 0.03
    lw = base_lw * scale_factor
    layer = 6

    if style == "straight":
        return _style([make_line(x0, y0, x1, y1, lw, layer)], color, linewidth_scale)

    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return _style([make_line(x0, y0, x1, y1, lw, layer)], color, linewidth_scale)
    nx, ny = -dy / length, dx / length   # unit normal (left of travel direction)

    n = 32
    points = []
    if style == "squiggle":
        amp = amplitude * scale_factor
        for i in range(n + 1):
            t = i / n
            off = amp * math.sin(2 * math.pi * waves * t)
            points.append((x0 + dx * t + nx * off, y0 + dy * t + ny * off))
    elif style == "bezier":
        # Quadratic bezier with control point offset perpendicular to the chord
        ctrl_x = x0 + dx * 0.5 + nx * curvature * length
        ctrl_y = y0 + dy * 0.5 + ny * curvature * length
        for i in range(n + 1):
            t = i / n
            xt = (1 - t)**2 * x0 + 2 * (1 - t) * t * ctrl_x + t**2 * x1
            yt = (1 - t)**2 * y0 + 2 * (1 - t) * t * ctrl_y + t**2 * y1
            points.append((xt, yt))
    else:
        raise ValueError(f"Unknown leader line style: '{style}' "
                         f"(expected 'straight', 'squiggle' or 'bezier')")

    return _style([make_polyline(points, lw, layer)], color, linewidth_scale)

def add_leader_line(sketch, x0, y0, x1, y1, style="straight", scale_factor=1.0,
                    amplitude=0.3, waves=1.5, curvature=0.35, name="", color="black",
                    linewidth_scale=1.0):
    """Add a leader line (Zeigelinie) to ``sketch`` as an editable component.

    Draws the same primitives as make_leader_line and stores every argument in ``c_params`` (``c_type="leader_line"``), so the component can be regenerated and edited later. Thin pointer line from a feature (x0, y0) to a label position (x1, y1).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        x0: x of the feature point (sketch units). Required.
        y0: y of the feature point (sketch units). Required.
        x1: x of the label end (sketch units). Required.
        y1: y of the label end (sketch units). Required.
        style: 'straight', 'squiggle' (wavy) or 'bezier' (curved). Default "straight".
        scale_factor: Line width 0.03*scale_factor and squiggle size. Default 1.0.
        amplitude: Squiggle amplitude in units of scale_factor. Default 0.3.
        waves: Number of sine waves of the squiggle. Default 1.5.
        curvature: Bezier bulge as a fraction of the length (positive = left of the direction). Default 0.35.
        name: Display name; "" (default) = automatic, e.g. 'Zeigelinie (0.0, 0.0) -> (120.0, 30.0)'.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_leader_line(sketch, x0=0.0, y0=0.0, x1=120.0, y1=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "leader_line", make_leader_line, params, name,
                          f"Zeigelinie ({x0}, {y0}) -> ({x1}, {y1})")

def add_text(sketch, x, y, text, fontsize=10, name="", rotation=0, scale_factor=None):
    """Adds a text to the sketch (a plain ``text`` primitive, not a component).

    Equivalent to ``add_to_sketch(sketch, make_text(x, y, text, fontsize * (scale_factor or 1), rotation=rotation))``:
    layer 10, black, centred. The exporter (codegen.to_python) writes such
    text primitives back as add_text calls.

    Args:
        x, y: Position of the text (sketch units).
        text: Text string (LaTeX supported, e.g. r"$F$").
        fontsize: Text size. Interpretation depends on scale_factor:
            - Without scale_factor: raw scene units (75 = large, 30 = medium, 10 = small).
            - With scale_factor: behaves like fontsize_scale in force/moment/dimension,
              i.e. fontsize=1.0 with scale_factor=30 gives the same size as force labels.
        name: Optional display name stored on the primitive ("" = none).
        rotation: Rotation angle in degrees.
        scale_factor: Optional. When provided, the text is scaled like other components
            (fontsize is multiplied by scale_factor). Recommended for consistent sizing.

    Returns:
        The text primitive that was appended (1.4 returned None).

    Example:
        >>> label = add_text(sketch, 0, 90, r"$A$", fontsize=20)  # doctest: +SKIP
    """
    if scale_factor is not None:
        obj = make_text(0, 0, text, fontsize, rotation=rotation)
        obj = scale(obj, 0, 0, scale_factor)
        obj = translate(obj, x, y)
    else:
        obj = make_text(x, y, text, fontsize, rotation=rotation)
    # Text stays a plain primitive (the editor treats it as one). 1.4 computed a
    # default name and dropped it; now an explicitly given name is stored.
    if name != "":
        obj["name"] = name
    add_to_sketch(sketch, obj)
    return obj


# =================================================================================
# Elements added in 1.2
# =================================================================================
# All geometry below is built in local units of scale_factor (base line width
# 0.05, hinge radius 0.4, beam half height 0.4, hatching 0.6/0.6), then scaled,
# rotated and moved with _place().

_BASE_LW = 0.05
#: Dash pattern of centre lines and centroid axes (long dash, dot), in line widths.
_CENTER_LS = (20, 4, 2.5, 4)


def _arrow_local(x0, y0, x1, y1, head_length=0.7, head_width=0.5, filled=False, lw=_BASE_LW,
                 layer=8):
    """Local arrow from (x0, y0) to the tip (x1, y1): shaft line + head triangle.

    Defaults match make_force (hollow head 0.7 x 0.5); filled=True gives the
    black head of make_arrow.
    """
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 1e-12:
        return []
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    hl = min(head_length, length)
    bx_, by_ = x1 - hl * ux, y1 - hl * uy
    nx, ny = -uy, ux
    prims = []
    if length > hl + 1e-9:
        prims.append(make_line(x0, y0, bx_, by_, lw, layer))
    prims.append(make_polygon([(x1, y1), (bx_ + 0.5 * head_width * nx, by_ + 0.5 * head_width * ny),
                               (bx_ - 0.5 * head_width * nx, by_ - 0.5 * head_width * ny)],
                              lw, layer, facecolor="black" if filled else "white"))
    return prims


def _curved_arrow_local(radius, theta_start, theta_end, head_length=0.7, head_width=0.5,
                        filled=False, lw=_BASE_LW, layer=8):
    """Local circular arrow around (0, 0) from theta_start to theta_end (degrees).

    The head sits at theta_end and points in the direction of travel (CCW if
    theta_end > theta_start, else CW); the arc stops at the head's base.
    """
    sgn = 1.0 if theta_end >= theta_start else -1.0
    dphi = math.degrees(head_length / radius) * sgn
    t_base = theta_end - dphi
    a1, a2 = sorted((theta_start, t_base))
    prims = [make_arc(0, 0, 2 * radius, 2 * radius, a1, a2, 0.0, lw, layer)]
    tip = (radius * math.cos(math.radians(theta_end)), radius * math.sin(math.radians(theta_end)))
    base_pt = (radius * math.cos(math.radians(t_base)), radius * math.sin(math.radians(t_base)))
    head = _arrow_local(base_pt[0], base_pt[1], tip[0], tip[1], head_length, head_width, filled,
                        lw, layer)
    prims.extend(p for p in head if p["type"] == "polygon")
    return prims


def _hatch_polygons(polygons, spacing, lw, layer, angle_deg=45.0):
    """Hatching lines (even-odd fill rule) inside one or more closed polygons.

    ``polygons`` is a list of point lists (holes are simply additional
    polygons). Lines run at ``angle_deg`` with the given perpendicular spacing.
    """
    a = math.radians(angle_deg)
    ca, sa = math.cos(-a), math.sin(-a)          # rotate so that hatch lines are horizontal

    def rot(p, c, s):
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)

    edges = []
    for poly in polygons:
        pts = [rot(p, ca, sa) for p in poly]
        for i in range(len(pts)):
            edges.append((pts[i], pts[(i + 1) % len(pts)]))
    ys = [p[1] for e in edges for p in e]
    if not ys:
        return []
    lines = []
    y = math.floor(min(ys) / spacing) * spacing + spacing / 2
    cb, sb = math.cos(a), math.sin(a)
    while y < max(ys):
        xs = []
        for (x1, y1), (x2, y2) in edges:
            if (y1 <= y < y2) or (y2 <= y < y1):
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            p0, p1 = rot((xs[i], y), cb, sb), rot((xs[i + 1], y), cb, sb)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-9:
                lines.append(make_line(p0[0], p0[1], p1[0], p1[1], lw, layer))
        y += spacing
    return lines


def _align_for(dx, dy):
    """(ha, va) so that a text anchored at a point extends in direction (dx, dy)."""
    d = math.hypot(dx, dy) or 1.0
    dx, dy = dx / d, dy / d
    ha = "left" if dx > 0.35 else ("right" if dx < -0.35 else "center")
    va = "bottom" if dy > 0.35 else ("top" if dy < -0.35 else "center")
    return ha, va


def _label_out(annotation, lx, ly, ux, uy, cx, cy, angle_deg, scale_factor, fontsize_scale,
               fontsize, offsetx=0.0, offsety=0.0, rotate_annotation=0, gap=0.3):
    """Label that starts at a local point and extends away from the symbol.

    (lx, ly) is a point on the outline of the element (local units, scaled by
    ``scale_factor``, rotated by ``angle_deg``, moved to (cx, cy)); (ux, uy)
    the local direction in which the label should lie. The text is anchored
    ``gap`` local units beyond the point and aligned (ha/va) by the direction
    in the sketch, so it neither touches the symbol nor jumps when the
    element is rotated, whatever the font size.
    """
    d = math.hypot(ux, uy) or 1.0
    ux, uy = ux / d, uy / d
    a = math.radians(angle_deg)
    wx = ux * math.cos(a) - uy * math.sin(a)
    wy = ux * math.sin(a) + uy * math.cos(a)
    ha, va = _align_for(wx, wy)
    return _label(annotation, lx + gap * ux, ly + gap * uy, cx, cy, angle_deg, scale_factor,
                  fontsize_scale, fontsize, offsetx, offsety, rotate_annotation, ha=ha, va=va)


def _circle_points(cx, cy, r, n=96):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def _mask_rectangle(x0, y0, x1, y1, layer=6):
    """White rectangle without visible outline (interrupts a beam drawn below it)."""
    return make_rectangle(x0, y0, x1, y1, 0.001, layer, facecolor="white", edgecolor="white")


def _two_point_frame(ax, ay, bx, by, scale_factor):
    """(length in local units, direction in degrees) of the segment A->B."""
    return (math.hypot(bx - ax, by - ay) / scale_factor,
            math.degrees(math.atan2(by - ay, bx - ax)))


# --- Dämpfer ------------------------------------------------------------------------


def make_damper(ax, ay, bx, by, scale_factor=1.0, width=1.2, cylinder=0.4, annotation="",
                fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                color="black", linewidth_scale=1.0):
    """Creates a viscous damper (Dämpfer) from A to B: piston in an open cylinder.

    A rod runs from A to the piston plate inside a cylinder that is open
    towards A; the cylinder bottom is connected to B by a straight lead.
    Both ends lie exactly on A and B (like make_spring). The cylinder takes
    the fraction ``cylinder`` of the distance A-B (at least 1.2 x its width,
    at most 80 % of the distance), so a damper drawn parallel to a spring of
    the same length looks equally long.

    Args:
        ax, ay: Point A (rod side) in sketch units.
        bx, by: Point B (cylinder side) in sketch units.
        scale_factor: Size of the symbol (width, line width, label); the
            length follows A and B. Typical 0.3*S..0.6*S.
        width: Cylinder width in units of scale_factor (default 1.2, like a
            spring).
        cylinder: Cylinder length as a fraction of the distance A-B
            (default 0.4).
        annotation: Label (e.g. "$d$" or "$k$"), beside the cylinder on the
            left of A->B; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees (0 = upright).
        color: Colour of lines and label (default "black").
        linewidth_scale: Factor on the line width 0.05*scale_factor.

    Returns:
        List of primitives (empty if A == B).

    Example:
        >>> prims = make_damper(0, 0, 0, -120, scale_factor=15, annotation="$d$")
    """
    length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
    if length < 1e-12:
        return []
    w = width
    cyl = min(max(cylinder * length, 1.2 * w), 0.8 * length)     # cylinder length
    x_open = 0.5 * length - 0.5 * cyl
    x_bottom = 0.5 * length + 0.5 * cyl
    x_piston = x_open + 0.45 * cyl
    lw = _BASE_LW
    prims = [
        make_line(0, 0, x_piston, 0, lw, 5),                                   # rod
        make_line(x_piston, -0.5 * w + 0.15, x_piston, 0.5 * w - 0.15, lw, 5),  # piston plate
        make_polyline([(x_open, 0.5 * w), (x_bottom, 0.5 * w), (x_bottom, -0.5 * w),
                       (x_open, -0.5 * w)], lw, 5),                            # cylinder
        make_line(x_bottom, 0, length, 0, lw, 5),                              # lead to B
    ]
    prims = _place(prims, ax, ay, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.5 * length, 0.5 * w, 0.0, 1.0, ax, ay, angle_deg,
                                scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_damper(sketch, ax, ay, bx, by, scale_factor=1.0, width=1.2, cylinder=0.4, annotation="",
               fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
               color="black", linewidth_scale=1.0, name=""):
    """Add damper (Dämpfer) to ``sketch`` as an editable component.

    Draws the same primitives as make_damper and stores every argument in ``c_params`` (``c_type="damper"``), so the component can be regenerated and edited later. Viscous damper from A to B: rod with piston in a cylinder open towards A.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Size of the symbol (width, line width, label); the length follows A and B. Default 1.0.
        width: Cylinder width in units of scale_factor. Default 1.2.
        cylinder: Cylinder length as a fraction of the distance A-B (at least 1.2 x width, at most 0.8). Default 0.4.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beside the cylinder, left of A->B. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Dämpfer (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_damper(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "damper", make_damper, params, name,
                          f"Dämpfer ({ax}, {ay}) -> ({bx}, {by})")


# --- Masse --------------------------------------------------------------------------


def make_mass(cx=0.0, cy=0.0, width=None, height=None, angle_deg=0.0, scale_factor=1.0,
              facecolor="white", com_marker=False, annotation="", fontsize_scale=1, fontsize=None,
              offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a rigid block / mass (Masse) as a rectangle centred at (cx, cy).

    Args:
        cx, cy: Centre of the block in sketch units.
        width: Width in sketch units; None (default) = 3 * scale_factor.
        height: Height in sketch units; None (default) = 2 * scale_factor.
        angle_deg: Rotation in degrees, CCW (e.g. a block on an inclined plane).
        scale_factor: Line width (0.05*scale_factor), marker and label size.
        facecolor: Fill colour (default "white"; e.g. "lightgray").
        com_marker: Draw a centre-of-mass marker (quartered circle) at the centre.
        annotation: Label (e.g. "$m$") at the centre, or right of the marker.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of outline, marker and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_mass(0, 0, width=90, height=60, scale_factor=15, annotation="$m$")
    """
    hw = 0.5 * (3.0 if width is None else width / scale_factor)
    hh = 0.5 * (2.0 if height is None else height / scale_factor)
    prims = [make_rectangle(-hw, -hh, hw, hh, _BASE_LW, 5, facecolor=facecolor)]
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if com_marker:
        prims.extend(make_center_of_mass(cx, cy, scale_factor=scale_factor))
    if annotation != "":
        lx = 0.95 if com_marker else 0.0
        prims.append(_label(annotation, lx, 0.0, cx, cy, angle_deg, scale_factor, fontsize_scale,
                            fontsize, offsetx, offsety, rotate_annotation,
                            ha="left" if com_marker else "center"))
    return _style(prims, color, linewidth_scale)


def add_mass(sketch, cx=0.0, cy=0.0, width=None, height=None, angle_deg=0.0, scale_factor=1.0,
             facecolor="white", com_marker=False, annotation="", fontsize_scale=1, fontsize=None,
             offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0,
             name=""):
    """Add a mass (block) (Masse) to ``sketch`` as an editable component.

    Draws the same primitives as make_mass and stores every argument in ``c_params`` (``c_type="mass"``), so the component can be regenerated and edited later. Rigid block centred at (cx, cy), optionally with centre-of-mass marker and label.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        width: Block width in sketch units; None = 3*scale_factor. Default None.
        height: Block height in sketch units; None = 2*scale_factor. Default None.
        angle_deg: Rotation in degrees, CCW (e.g. on an incline). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        com_marker: Draw a centre-of-mass marker at the centre. Default False.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at the centre (right of the marker). Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Masse (0.0, 0.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_mass(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "mass", make_mass, params, name, f"Masse ({cx}, {cy})")


# --- Schwerpunkt ------------------------------------------------------------------


def make_center_of_mass(cx=0.0, cy=0.0, scale_factor=1.0, annotation="", fontsize_scale=1,
                        fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                        color="black", linewidth_scale=1.0):
    """Creates a centre-of-mass marker (Schwerpunkt): quartered circle, 2 black quarters.

    Args:
        cx, cy: Centre of mass in sketch units.
        scale_factor: Size; the circle radius is 0.35*scale_factor.
        annotation: Label (e.g. "$S$"), to the upper right; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of outline, filled quarters and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_center_of_mass(100, 50, scale_factor=15, annotation="$S$")
    """
    r = 0.35
    lw = 0.8 * _BASE_LW
    prims = [make_circle(0, 0, r, lw, 9)]
    for start in (0, 180):
        pts = [(0.0, 0.0)] + [(r * math.cos(math.radians(start + k * 90 / 16)),
                               r * math.sin(math.radians(start + k * 90 / 16))) for k in range(17)]
        prims.append(make_polygon(pts, 0.001, 9, facecolor="black", edgecolor="black"))
    prims.append(make_circle(0, 0, r, lw, 9, facecolor="none"))
    prims = _place(prims, cx, cy, 0.0, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.25, 0.25, 1.0, 1.0, cx, cy, 0.0, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_center_of_mass(sketch, cx=0.0, cy=0.0, scale_factor=1.0, annotation="", fontsize_scale=1,
                       fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                       color="black", linewidth_scale=1.0, name=""):
    """Add a centre of mass (Schwerpunkt) to ``sketch`` as an editable component.

    Draws the same primitives as make_center_of_mass and stores every argument in ``c_params`` (``c_type="center_of_mass"``), so the component can be regenerated and edited later. Quartered circle (two black quarters) marking a centre of mass at (cx, cy).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the upper right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Schwerpunkt (0.0, 0.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_center_of_mass(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "center_of_mass", make_center_of_mass, params, name,
                          f"Schwerpunkt ({cx}, {cy})")


# --- Punkt ------------------------------------------------------------------------


def make_point(cx=0.0, cy=0.0, scale_factor=1.0, filled=True, annotation="", fontsize_scale=1,
               fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
               linewidth_scale=1.0):
    """Creates a point marker (Punkt): small dot with an optional label.

    Args:
        cx, cy: Position in sketch units.
        scale_factor: Size; the dot radius is 0.15*scale_factor.
        filled: True = black dot (default); False = open (white) circle.
        annotation: Label (e.g. "$P$"), to the upper right; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of the dot and label.
        linewidth_scale: Factor on the outline width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_point(30, 60, scale_factor=15, annotation="$P$")
    """
    prims = [make_circle(0, 0, 0.15, 0.6 * _BASE_LW, 9,
                         facecolor="black" if filled else "white")]
    prims = _place(prims, cx, cy, 0.0, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.1, 0.1, 1.0, 1.0, cx, cy, 0.0, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation,
                                gap=0.2))
    return _style(prims, color, linewidth_scale)


def add_point(sketch, cx=0.0, cy=0.0, scale_factor=1.0, filled=True, annotation="",
              fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
              color="black", linewidth_scale=1.0, name=""):
    """Add a point (Punkt) to ``sketch`` as an editable component.

    Draws the same primitives as make_point and stores every argument in ``c_params`` (``c_type="point"``), so the component can be regenerated and edited later. Small dot (radius 0.15*scale_factor) marking a point, with optional label.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        filled: True: black dot; False: open circle. Default True.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the upper right. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Punkt (0.0, 0.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_point(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "point", make_point, params, name, f"Punkt ({cx}, {cy})")


# --- Seil ------------------------------------------------------------------------


def make_rope(ax, ay, bx, by, scale_factor=1.0, linestyle="solid", annotation="", fontsize_scale=1,
              fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
              linewidth_scale=1.0):
    """Creates a rope / cable segment (Seil) from A to B: a thin straight line.

    Use it for ropes over pulleys (tangent points), cables and chains; the
    line width is 0.05*scale_factor (thinner than a truss member).

    Args:
        ax, ay: Start point A in sketch units.
        bx, by: End point B in sketch units.
        scale_factor: Line width 0.05*scale_factor and label size.
        linestyle: "solid" (default), "dashed" ... or a dash list.
        annotation: Label (e.g. "$S$"), at mid-length on the left of A->B.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of line and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_rope(0, 0, 0, -90, scale_factor=15, annotation="$S$")
    """
    prims = [make_line(ax, ay, bx, by, _BASE_LW * scale_factor, 5, linestyle=linestyle)]
    if annotation != "":
        length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
        prims.append(_label_out(annotation, 0.5 * length, 0.0, 0.0, 1.0, ax, ay, angle_deg,
                                scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_rope(sketch, ax, ay, bx, by, scale_factor=1.0, linestyle="solid", annotation="",
             fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
             color="black", linewidth_scale=1.0, name=""):
    """Add a rope (Seil) to ``sketch`` as an editable component.

    Draws the same primitives as make_rope and stores every argument in ``c_params`` (``c_type="rope"``), so the component can be regenerated and edited later. Thin straight rope/cable from A to B (line width 0.05*scale_factor).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Line width 0.05*scale_factor and label size. Default 1.0.
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at mid-length, left of A->B. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Seil (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_rope(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "rope", make_rope, params, name,
                          f"Seil ({ax}, {ay}) -> ({bx}, {by})")


# --- Rolle -------------------------------------------------------------------------


def make_pulley(cx=0.0, cy=0.0, radius=None, angle_deg=90.0, scale_factor=1.0, axle=True,
                mount=False, facecolor="white", annotation="", fontsize_scale=1, fontsize=None,
                offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
                linewidth_scale=1.0):
    """Creates a pulley (Rolle): disc with axle hinge and optional mount to a ceiling/wall.

    Args:
        cx, cy: Centre of the pulley (axle) in sketch units.
        radius: Disc radius in sketch units; None (default) = 1.5*scale_factor.
            Ropes leave the pulley tangentially at distance ``radius``.
        angle_deg: Direction of the mount from the axle in degrees (default
            90 = hanging from a ceiling above); only used with mount=True.
        scale_factor: Line width, axle size and label size.
        axle: Draw the axle as a small hinge circle (radius 0.25*scale_factor).
        mount: Draw a bar from the axle to a hatched ceiling/wall in direction
            angle_deg.
        facecolor: Fill colour of the disc (default "white").
        annotation: Label (e.g. "$R$"), to the upper right of the disc.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_pulley(0, 0, radius=30, scale_factor=15, mount=True)
    """
    r = 1.5 if radius is None else radius / scale_factor
    lw = _BASE_LW
    prims = [make_circle(0, 0, r, lw, 6, facecolor=facecolor)]
    if axle:
        prims.append(make_circle(0, 0, 0.25, lw, 7))
    if mount:
        # local frame: mount points to +y, rotated to angle_deg below
        top = r + 1.2
        prims.append(make_line(0, 0.25 if axle else 0.0, 0, top, lw, 6))
        prims.extend(translate(_make_hatching(2.5, up=True), 0, top))
        prims = rotate(prims, 0, 0, angle_deg - 90.0)
    prims = _place(prims, cx, cy, 0.0, scale_factor)
    if annotation != "":
        # upper right: ropes usually leave the disc tangentially at the sides
        d = r / math.sqrt(2)
        prims.append(_label_out(annotation, d, d, 1.0, 1.0, cx, cy, 0.0, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_pulley(sketch, cx=0.0, cy=0.0, radius=None, angle_deg=90.0, scale_factor=1.0, axle=True,
               mount=False, facecolor="white", annotation="", fontsize_scale=1, fontsize=None,
               offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0,
               name=""):
    """Add a pulley (Rolle) to ``sketch`` as an editable component.

    Draws the same primitives as make_pulley and stores every argument in ``c_params`` (``c_type="pulley"``), so the component can be regenerated and edited later. Disc with axle hinge at (cx, cy), optionally mounted to a hatched ceiling/wall.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        radius: Disc radius in sketch units; None = 1.5*scale_factor. Default None.
        angle_deg: Direction of the mount from the axle in degrees (90 = ceiling above). Default 90.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        axle: Draw the axle as a small hinge circle. Default True.
        mount: Draw a bar from the axle to a hatched ceiling/wall in direction angle_deg. Default False.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed to the upper right of the disc. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Rolle (0.0, 0.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_pulley(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "pulley", make_pulley, params, name, f"Rolle ({cx}, {cy})")


# --- Pendelstütze ---------------------------------------------------------------------


def make_pendulum_support(ax, ay, bx, by, scale_factor=1.0, ground="none", facecolor="white",
                          annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                          offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a pendulum support / two-force member (Pendelstütze): bar with hinges at both ends.

    A slim bar (half the thickness of a beam) from A to B with a hinge circle
    (radius 0.4*scale_factor) at each end. ``ground`` adds a hatched ground
    behind the hinge at A or B (perpendicular to the bar), which turns the
    member into a support.

    Args:
        ax, ay: Hinge A in sketch units.
        bx, by: Hinge B in sketch units.
        scale_factor: Size of bar thickness (0.4*scale_factor), hinges and label;
            use the scale_factor of the connected beam.
        ground: "none" (default), "a" or "b": hatched ground behind that hinge.
        facecolor: Fill colour of the bar (default "white").
        annotation: Label (e.g. "$S_1$"), at mid-length on the left of A->B.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Raises:
        ValueError: For an unknown ``ground`` value.

    Example:
        >>> prims = make_pendulum_support(0, 0, 0, -90, scale_factor=13.5, ground="b")
    """
    if ground not in ("none", "a", "b"):
        raise ValueError(f"make_pendulum_support: ground must be 'none', 'a' or 'b', got {ground!r}")
    length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
    lw = _BASE_LW
    prims = [make_rectangle(0, -0.2, length, 0.2, lw, 5, facecolor=facecolor),
             make_circle(0, 0, 0.4, lw, 7), make_circle(length, 0, 0.4, lw, 7)]
    if ground != "none":
        x = length + 0.4 if ground == "b" else -0.4
        hatch = rotate(_make_hatching(2.5, up=(ground == "a")), 0, 0, 90)
        prims.extend(translate(hatch, x, 0))
    prims = _place(prims, ax, ay, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.5 * length, 0.2, 0.0, 1.0, ax, ay, angle_deg,
                                scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_pendulum_support(sketch, ax, ay, bx, by, scale_factor=1.0, ground="none",
                         facecolor="white", annotation="", fontsize_scale=1, fontsize=None,
                         offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
                         linewidth_scale=1.0, name=""):
    """Add a pendulum support (Pendelstütze) to ``sketch`` as an editable component.

    Draws the same primitives as make_pendulum_support and stores every argument in ``c_params`` (``c_type="pendulum_support"``), so the component can be regenerated and edited later. Two-force member: slim bar from A to B with hinges at both ends, optionally grounded at A or B.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Use the beam's scale_factor (bar thickness 0.4*scale_factor, hinge radius 0.4*scale_factor). Default 1.0.
        ground: Hatched ground behind the hinge at 'a', 'b' or 'none'. Default "none".
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed at mid-length, left of A->B. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Pendelstütze (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_pendulum_support(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "pendulum_support", make_pendulum_support, params, name,
                          f"Pendelstütze ({ax}, {ay}) -> ({bx}, {by})")


# --- Querkraft- und Normalkraftgelenk ------------------------------------------------------


def make_shear_hinge(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, beam_height=None,
                     annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                     rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a shear-force hinge (Querkraftgelenk, Q = 0) in a beam.

    Drawn as two parallel strokes across the beam axis with a narrow gap: the
    beam parts can slide relative to each other transversely, while normal
    force and bending moment are transmitted. A white mask interrupts a beam
    drawn underneath (beam layer 5), so the element can be placed on a
    continuous beam.

    Args:
        cx, cy: Joint point on the beam axis (sketch units).
        angle_deg: Direction of the beam axis in degrees (0 = horizontal).
        scale_factor: Use the beam's scale_factor (beam half height 0.4*scale_factor).
        beam_height: Beam height in sketch units if the beam has a custom
            height; None (default) = 0.8*scale_factor.
        annotation: Label (e.g. "$G$"), above the joint; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of the strokes and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_shear_hinge(90, 0, scale_factor=13.5)
    """
    h = 0.4 if beam_height is None else 0.5 * beam_height / scale_factor
    gap = 0.16
    ext = h + 0.35
    lw = _BASE_LW
    prims = [_mask_rectangle(-gap, -h - 0.06, gap, h + 0.06),
             make_line(-gap, -ext, -gap, ext, lw, 7), make_line(gap, -ext, gap, ext, lw, 7)]
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.0, ext, 0.0, 1.0, cx, cy, angle_deg, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation,
                                gap=0.2))
    return _style(prims, color, linewidth_scale)


def add_shear_hinge(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, beam_height=None,
                    annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                    rotate_annotation=0, color="black", linewidth_scale=1.0, name=""):
    """Add a shear-force hinge (Querkraftgelenk) to ``sketch`` as an editable component.

    Draws the same primitives as make_shear_hinge and stores every argument in ``c_params`` (``c_type="shear_hinge"``), so the component can be regenerated and edited later. Q = 0 joint: two strokes across the beam axis at (cx, cy); masks the beam between them.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction of the beam axis in degrees. Default 0.0.
        scale_factor: Use the scale_factor of the beam (beam half height 0.4*scale_factor). Default 1.0.
        beam_height: Height of the beam it sits on, in sketch units; None = 0.8*scale_factor. Default None.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the joint. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Querkraftgelenk (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_shear_hinge(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "shear_hinge", make_shear_hinge, params, name,
                          f"Querkraftgelenk ({cx}, {cy}, {angle_deg}°)")


def make_normal_force_hinge(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, beam_height=None,
                            annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                            offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a normal-force hinge (Normalkraftgelenk, N = 0) in a beam: a sliding sleeve.

    The beam part coming from the left ends inside a sleeve (two strokes
    parallel to the axis, closed by a crossbar) that belongs to the right
    part, so the parts can slide axially while shear force and moment are
    transmitted. A white mask interrupts a beam drawn underneath.

    Args:
        cx, cy: Joint point on the beam axis (end of the inner part), sketch units.
        angle_deg: Direction of the beam axis in degrees (0 = horizontal, the
            sleeve opens to the left).
        scale_factor: Use the beam's scale_factor (beam half height 0.4*scale_factor).
        beam_height: Beam height in sketch units if the beam has a custom
            height; None (default) = 0.8*scale_factor.
        annotation: Label above the sleeve; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of the strokes and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_normal_force_hinge(90, 0, scale_factor=13.5)
    """
    h = 0.4 if beam_height is None else 0.5 * beam_height / scale_factor
    gap = 0.22                                    # sleeve wall to beam edge
    x_end, x_bar, x_open = 0.0, 0.5, -1.8          # inner end, crossbar, open end
    lw = _BASE_LW
    prims = [_mask_rectangle(x_end + 0.02, -h - 0.06, x_bar, h + 0.06),
             make_line(x_end, -h, x_end, h, lw, 7),                          # end of inner part
             make_polyline([(x_open, h + gap), (x_bar, h + gap), (x_bar, -h - gap),
                            (x_open, -h - gap)], lw, 7)]                     # sleeve + crossbar
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.5 * (x_open + x_bar), h + gap, 0.0, 1.0, cx, cy,
                                angle_deg, scale_factor, fontsize_scale, fontsize, offsetx,
                                offsety, rotate_annotation, gap=0.2))
    return _style(prims, color, linewidth_scale)


def add_normal_force_hinge(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0,
                           beam_height=None, annotation="", fontsize_scale=1, fontsize=None,
                           offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
                           linewidth_scale=1.0, name=""):
    """Add a normal-force hinge (Normalkraftgelenk) to ``sketch`` as an editable component.

    Draws the same primitives as make_normal_force_hinge and stores every argument in ``c_params`` (``c_type="normal_force_hinge"``), so the component can be regenerated and edited later. N = 0 joint: the left beam part ends at (cx, cy) inside a sleeve of the right part.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction of the beam axis in degrees (0 = sleeve opens to the left). Default 0.0.
        scale_factor: Use the scale_factor of the beam (beam half height 0.4*scale_factor). Default 1.0.
        beam_height: Height of the beam it sits on, in sketch units; None = 0.8*scale_factor. Default None.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the sleeve. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Normalkraftgelenk (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_normal_force_hinge(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "normal_force_hinge", make_normal_force_hinge, params, name,
                          f"Normalkraftgelenk ({cx}, {cy}, {angle_deg}°)")


# --- Parallelführung ----------------------------------------------------------------------


def make_parallel_guide(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="",
                        fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                        rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a parallel guide support (Parallelführung): beam end plate on rollers along a wall.

    The beam end is fixed to a plate that rolls on two rollers along a hatched
    wall: it transmits a force along the beam and a moment, but allows the
    displacement along the wall (perpendicular to the beam). Same orientation
    convention as make_fixed_support. (For moment-only support use
    make_sleeve_support.)

    Args:
        cx, cy: Beam end (centre of the plate) in sketch units.
        angle_deg: Rotation in degrees, CCW; 0 = support on the left of (cx, cy),
            beam to the right, free to move vertically.
        scale_factor: Size of the symbol (use the beam's scale_factor).
        annotation: Label above the wall; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_parallel_guide(0, 0, scale_factor=13.5)
    """
    lw = _BASE_LW
    r = 0.2
    x_wall = -2 * r - 0.02
    prims = [make_line(0, -1.0, 0, 1.0, lw, 6)]                             # plate
    for y in (-0.6, 0.6):
        prims.append(make_circle(-r - 0.01, y, r, lw, 6))                    # rollers
    # wall: ground hatching turned by -90 degrees (strokes on the left)
    prims.extend(translate(rotate(_make_hatching(2.5), 0, 0, -90.0), x_wall, 0))
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, x_wall - 0.3, 1.25, 0.0, 1.0, cx, cy, angle_deg,
                                scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_parallel_guide(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, annotation="",
                       fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                       rotate_annotation=0, color="black", linewidth_scale=1.0, name=""):
    """Add a parallel guide (Parallelführung) to ``sketch`` as an editable component.

    Draws the same primitives as make_parallel_guide and stores every argument in ``c_params`` (``c_type="parallel_guide"``), so the component can be regenerated and edited later. Beam end plate on two rollers along a hatched wall: free along the wall, resists force along the beam and moment; angle 0 = wall on the left.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = wall on the left of (cx, cy), beam to the right. Default 0.0.
        scale_factor: Use the scale_factor of the beam (beam half height 0.4*scale_factor). Default 1.0.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the wall. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Parallelführung (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_parallel_guide(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "parallel_guide", make_parallel_guide, params, name,
                          f"Parallelführung ({cx}, {cy}, {angle_deg}°)")


# --- Federlager / Drehfederlager --------------------------------------------------------------


def make_spring_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, spring_length=3.0,
                        coils=4, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                        offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a spring support (Federlager): linear spring to a hatched ground.

    Args:
        cx, cy: Attachment point on the structure (top of the spring), sketch units.
        angle_deg: Rotation in degrees, CCW; 0 = spring below the point, ground
            at the bottom (like a pinned support under a beam).
        scale_factor: Size of the symbol (spring width 1.2, ground 2.5, line width).
        spring_length: Spring length in units of scale_factor (default 3).
        coils: Number of zigzag coils (default 4).
        annotation: Label (e.g. "$c$"), beside the spring; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_spring_support(300, 0, scale_factor=13.5, annotation="$c$")
    """
    L = spring_length
    prims = make_spring(0, 0, 0, -L, scale_factor=1.0, coils=coils, width=1.2, lead=0.4)
    prims.extend(translate(_make_hatching(2.5), 0, -L))
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.6, -0.5 * L, 1.0, 0.0, cx, cy, angle_deg,
                                scale_factor, fontsize_scale, fontsize, offsetx, offsety,
                                rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_spring_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, spring_length=3.0,
                       coils=4, annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                       offsety=0.0, rotate_annotation=0, color="black", linewidth_scale=1.0,
                       name=""):
    """Add a spring support (Federlager) to ``sketch`` as an editable component.

    Draws the same primitives as make_spring_support and stores every argument in ``c_params`` (``c_type="spring_support"``), so the component can be regenerated and edited later. Linear spring from (cx, cy) to a hatched ground; angle 0 = spring below the point.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = spring below (cx, cy). Default 0.0.
        scale_factor: Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30. Default 1.0.
        spring_length: Spring length in units of scale_factor. Default 3.0.
        coils: Number of zigzag coils. Default 4.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed beside the spring. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Federlager (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_spring_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "spring_support", make_spring_support, params, name,
                          f"Federlager ({cx}, {cy}, {angle_deg}°)")


def make_torsion_spring_support(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, turns=2.0,
                                annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                                offsety=0.0, rotate_annotation=0, color="black",
                                linewidth_scale=1.0):
    """Creates a torsion-spring support (Drehfeder-Einspannung, elastic clamping).

    The beam end is hinged at (cx, cy); a spiral spring around the hinge is
    connected to a hatched wall, so the support resists rotation elastically.
    Same orientation convention as make_fixed_support.

    Args:
        cx, cy: Beam end / hinge centre in sketch units.
        angle_deg: Rotation in degrees, CCW; 0 = wall on the left, beam to the right.
        scale_factor: Size of the symbol (use the beam's scale_factor).
        turns: Number of turns of the spiral (default 2).
        annotation: Label (e.g. "$c_T$"), above the spiral; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of lines and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_torsion_spring_support(0, 0, scale_factor=13.5, annotation="$c_T$")
    """
    lw = _BASE_LW
    r0, r1 = 0.55, 1.05
    n = max(16, int(turns * 48))
    pts = []
    for i in range(n + 1):
        t = i / n
        a = math.pi / 2 + 2 * math.pi * turns * t           # CCW from the top
        r = r0 + (r1 - r0) * t
        pts.append((r * math.cos(a), r * math.sin(a)))
    ex, ey = pts[-1]
    x_wall = -r1 - 0.7
    # spiral and arm on layer 4: a beam (layer 5) ending at the hinge covers
    # the part of the spiral behind it, so the spring seems to wrap around it
    prims = [make_polyline(pts, 0.7 * lw, 4),
             make_line(ex, ey, x_wall, ey, 0.7 * lw, 4),            # arm to the wall
             make_circle(0, 0, 0.4, lw, 7)]                         # hinge
    prims.extend(translate(rotate(_make_hatching(2.5), 0, 0, -90.0), x_wall, ey))
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    if annotation != "":
        prims.append(_label_out(annotation, 0.0, r1, 0.0, 1.0, cx, cy, angle_deg, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_torsion_spring_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, turns=2.0,
                               annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0,
                               offsety=0.0, rotate_annotation=0, color="black",
                               linewidth_scale=1.0, name=""):
    """Add a torsion-spring support (Drehfederlager) to ``sketch`` as an editable component.

    Draws the same primitives as make_torsion_spring_support and stores every argument in ``c_params`` (``c_type="torsion_spring_support"``), so the component can be regenerated and edited later. Beam end hinged at (cx, cy) with a spiral spring to a hatched wall (elastic clamping); angle 0 = wall on the left.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Rotation in degrees, CCW; 0 = wall on the left, beam to the right. Default 0.0.
        scale_factor: Use the scale_factor of the beam (beam half height 0.4*scale_factor). Default 1.0.
        turns: Number of turns of the spiral. Default 2.0.
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed above the spiral. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Drehfederlager (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_torsion_spring_support(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "torsion_spring_support", make_torsion_spring_support, params,
                          name, f"Drehfederlager ({cx}, {cy}, {angle_deg}°)")


# --- Biegesteife Ecke -------------------------------------------------------------------------


def make_rigid_corner(cx=0.0, cy=0.0, angle_deg=0.0, corner_angle=90.0, scale_factor=1.0,
                      beam_height=None, size=0.9, joint=True, color="black", linewidth_scale=1.0):
    """Creates a rigid-corner marker (biegesteife Ecke): filled triangle in the inner corner.

    Two members meet at (cx, cy) (intersection of their axes): the first
    leaves in direction ``angle_deg``, the second in ``angle_deg +
    corner_angle``. The black triangle sits in the inner corner between
    their inner edges. With ``joint=True`` (default) the joint of the two
    members is closed: two beams drawn from (cx, cy) outwards leave a notch
    at the outer corner and their end lines inside the joint; a white patch
    covers the joint and its two outer edges are drawn, so the frame corner
    looks like one piece. (For members that run on through the corner use
    joint=False.)

    Args:
        cx, cy: Intersection of the member axes (sketch units).
        angle_deg: Direction of the first member in degrees (CCW from +x).
        corner_angle: Angle between the members in degrees (CCW from the first;
            default 90).
        scale_factor: Use the members' scale_factor (half height 0.4*scale_factor).
        beam_height: Member height in sketch units if custom; None = 0.8*scale_factor.
        size: Leg length of the triangle in units of scale_factor (default 0.9).
        joint: Close the joint of the two members (white patch with the outer
            edges, layer 6); default True.
        color: Fill colour (default "black").
        linewidth_scale: Factor on the outline width.

    Returns:
        List of primitives.

    Raises:
        ValueError: If corner_angle is not between 1 and 179 degrees.

    Example:
        >>> prims = make_rigid_corner(0, 120, angle_deg=-90, scale_factor=13.5)
    """
    if not 1.0 <= abs(corner_angle) <= 179.0:
        raise ValueError(f"make_rigid_corner: corner_angle must be between 1 and 179 degrees, "
                         f"got {corner_angle}")
    h = 0.4 if beam_height is None else 0.5 * beam_height / scale_factor
    th = math.radians(corner_angle)
    u1 = (1.0, 0.0)
    u2 = (math.cos(th), math.sin(th))
    k = h / math.sin(th)
    p = (k * (u1[0] + u2[0]), k * (u1[1] + u2[1]))           # inner corner point
    pts = [p, (p[0] + size * u1[0], p[1] + size * u1[1]), (p[0] + size * u2[0], p[1] + size * u2[1])]
    prims = []
    if joint:
        # the joint is the parallelogram where both member strips overlap; its
        # corners are +-k*u1 +-k*u2 (inner corner p, outer corner -p)
        v1 = (k * (u1[0] - u2[0]), k * (u1[1] - u2[1]))           # outer edge of member 1
        v2 = (k * (u2[0] - u1[0]), k * (u2[1] - u1[1]))           # outer edge of member 2
        q = (-p[0], -p[1])
        prims += [make_polygon([p, v1, q, v2], 0.001, 6, facecolor="white", edgecolor="white"),
                  make_polyline([v1, q, v2], _BASE_LW, 6)]
    prims.append(make_polygon(pts, 0.5 * _BASE_LW, 8, facecolor="black"))
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    return _style(prims, color, linewidth_scale)


def add_rigid_corner(sketch, cx=0.0, cy=0.0, angle_deg=0.0, corner_angle=90.0, scale_factor=1.0,
                     beam_height=None, size=0.9, joint=True, color="black", linewidth_scale=1.0,
                     name=""):
    """Add rigid corner (Biegesteife Ecke) to ``sketch`` as an editable component.

    Draws the same primitives as make_rigid_corner and stores every argument in ``c_params`` (``c_type="rigid_corner"``), so the component can be regenerated and edited later. Black triangle in the inner corner where two members meet rigidly at (cx, cy); closes the joint of two beams drawn from (cx, cy) outwards.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction of the first member in degrees. Default 0.0.
        corner_angle: Angle to the second member in degrees (CCW). Default 90.0.
        scale_factor: Use the scale_factor of the beam (beam half height 0.4*scale_factor). Default 1.0.
        beam_height: Height of the beam it sits on, in sketch units; None = 0.8*scale_factor. Default None.
        size: Leg length of the triangle in units of scale_factor. Default 0.9.
        joint: Close the joint of two members drawn from (cx, cy) outwards (white patch with the outer edges, no notch). Default True.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Biegesteife Ecke (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_rigid_corner(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "rigid_corner", make_rigid_corner, params, name,
                          f"Biegesteife Ecke ({cx}, {cy}, {angle_deg}°)")


# --- Schnittgrößen -----------------------------------------------------------------------------


def make_cut_forces(cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, face="positive",
                    n_label="$N$", q_label="$Q$", m_label="$M$", z_down=True, cut_line=False,
                    fontsize_scale=1, fontsize=None, color="black", linewidth_scale=1.0):
    """Creates the internal forces N, Q, M at a cut face (Schnittgrößen, positive by convention).

    German sign convention: at the positive cut face (outward normal along
    the beam axis, +x) N points outward (tension), Q points in +z and M turns
    from z to x. With z downward (default) Q points down and M is drawn
    counterclockwise; at the negative face everything is reversed (N points
    to the left, away from the face, Q up, M clockwise). (Before the second
    1.5 pass the negative face showed M counterclockwise, which was wrong.)

    Args:
        cx, cy: Centre of the cut face (on the beam axis), sketch units.
        angle_deg: Direction of the beam axis x in degrees (0 = horizontal).
        scale_factor: Arrow size (force arrows are 3*scale_factor long); use
            the beam's scale_factor.
        face: "positive" (material on the left, face looks along +x) or
            "negative" (material on the right).
        n_label: Label of the normal force; "" = do not draw N.
        q_label: Label of the shear force; "" = do not draw Q.
        m_label: Label of the bending moment; "" = do not draw M.
        z_down: True (default): z axis points down (to the right of x); False: up.
        cut_line: Also draw the cut face as a dashed line across the beam.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        color: Colour of arrows and labels.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Raises:
        ValueError: For an unknown ``face``.

    Example:
        >>> prims = make_cut_forces(180, 0, scale_factor=13.5, face="positive")
    """
    if face not in ("positive", "negative"):
        raise ValueError(f"make_cut_forces: face must be 'positive' or 'negative', got {face!r}")
    s = 1.0 if face == "positive" else -1.0
    qs = -s if z_down else s                        # direction of Q along local y
    ccw_pos = z_down            # sense of a positive M at the positive face (z down: CCW)
    prims, labels = [], []
    if cut_line:
        prims.append(make_line(0, -1.0, 0, 1.0, 0.6 * _BASE_LW, 7, linestyle=[5, 3]))
    # Layout (positive face, local units): Q along the face at x = 0.25, the M
    # arc (radius 1.3, +-50 degrees) right of it, N starting outside the arc,
    # so no two arrows cross. The negative face is the mirror image, which also
    # reverses the turning sense of M; its Q and M heads then lie at the same
    # end, so the Q label always goes to the right of the Q tip (the M label
    # sits radially outside the M head).
    if n_label:
        prims.extend(_arrow_local(s * 1.55, 0, s * 4.3, 0))
        labels.append((n_label, s * 4.3, 0.0, s, 0.0))
    if q_label:
        xq = s * 0.25
        prims.extend(_arrow_local(xq, -qs * 1.6, xq, qs * 1.6))
        labels.append((q_label, xq, qs * 1.6, 0.5, qs))
    if m_label:
        r = 1.3
        a0, a1 = (-50.0, 50.0) if ccw_pos else (50.0, -50.0)
        arc = _curved_arrow_local(r, a0, a1)              # head 0.7 x 0.5 as make_moment
        if s < 0:
            arc = _mirror_x(arc)
        prims.extend(arc)
        hx, hy = s * r * math.cos(math.radians(a1)), r * math.sin(math.radians(a1))
        labels.append((m_label, hx, hy, hx, hy))
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    for text, lx, ly, ux, uy in labels:
        prims.append(_label_out(text, lx, ly, ux, uy, cx, cy, angle_deg, scale_factor,
                                fontsize_scale, fontsize, gap=0.25))
    return _style(prims, color, linewidth_scale)


def add_cut_forces(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, face="positive",
                   n_label="$N$", q_label="$Q$", m_label="$M$", z_down=True, cut_line=False,
                   fontsize_scale=1, fontsize=None, color="black", linewidth_scale=1.0, name=""):
    """Add the internal forces at a cut (Schnittgrößen) to ``sketch`` as an editable component.

    Draws the same primitives as make_cut_forces and stores every argument in ``c_params`` (``c_type="cut_forces"``), so the component can be regenerated and edited later. N, Q, M arrows at a cut face (positive by the German convention, z down); (cx, cy) = centre of the face, angle = beam axis.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        angle_deg: Direction of the beam axis x in degrees. Default 0.0.
        scale_factor: Arrow size (arrows 3*scale_factor long); use the beam's scale_factor. Default 1.0.
        face: 'positive': material on the left, face normal +x; 'negative': material on the right. Default "positive".
        n_label: Normal force label; '' = no N arrow. Default "$N$".
        q_label: Shear force label; '' = no Q arrow. Default "$Q$".
        m_label: Bending moment label; '' = no M arrow. Default "$M$".
        z_down: True: z points down (German convention); False: z up. Default True.
        cut_line: Draw the cut face as a dashed line. Default False.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Schnittgrößen positive (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_cut_forces(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "cut_forces", make_cut_forces, params, name,
                          f"Schnittgrößen {face} ({cx}, {cy}, {angle_deg}°)")


# --- Spannungselement -------------------------------------------------------------------------


def make_stress_element(cx=0.0, cy=0.0, size=None, angle_deg=0.0, scale_factor=1.0,
                        sigma_x="tension", sigma_y="tension", tau="positive",
                        label_sigma_x=r"$\sigma_x$", label_sigma_y=r"$\sigma_y$",
                        label_tau=r"$\tau_{xy}$", label_sigma_x_neg="", label_sigma_y_neg="",
                        label_tau_neg="", facecolor="white", fontsize_scale=1,
                        fontsize=None, color="black", linewidth_scale=1.0):
    r"""Creates a plane stress element (Spannungselement): square with sigma and tau arrows.

    Normal stress arrows sit at the face centres (pointing outward for
    tension, inward for compression), shear arrows run along all four faces
    (positive tau_xy: up on the right face, right on the top face). By
    default labels are written at the positive faces (right, top) only; the
    ``*_neg`` labels add labels at the left and bottom faces, e.g. for an
    infinitesimal element with increments (``label_sigma_x`` =
    r"$\sigma_x + rac{\partial\sigma_x}{\partial x}dx$",
    ``label_sigma_x_neg`` = r"$\sigma_x$"). Labels keep clear of the arrows
    at any rotation and font size.

    Args:
        cx, cy: Centre of the element in sketch units.
        size: Edge length in sketch units; None (default) = 2.5*scale_factor.
        angle_deg: Rotation of the element in degrees (e.g. principal axes).
        scale_factor: Arrow size, line width and label size.
        sigma_x: "tension" (default), "compression" or "none".
        sigma_y: "tension" (default), "compression" or "none".
        tau: "positive" (default), "negative" or "none".
        label_sigma_x: Label of sigma_x at the right face (LaTeX); "" = none.
        label_sigma_y: Label of sigma_y at the top face (LaTeX); "" = none.
        label_tau: Label of tau_xy near the head of the top shear arrow; "" = none.
        label_sigma_x_neg: Label at the left face (default "" = none).
        label_sigma_y_neg: Label at the bottom face (default "" = none).
        label_tau_neg: Label near the head of the bottom shear arrow (default "" = none).
        facecolor: Fill of the square (default "white"; e.g. "lightblue").
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        color: Colour of lines, arrows and labels.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Raises:
        ValueError: For an unknown sigma/tau mode.

    Example:
        >>> prims = make_stress_element(0, 0, size=60, scale_factor=12, sigma_y="compression")
    """
    for nm, v, ok in (("sigma_x", sigma_x, ("tension", "compression", "none")),
                      ("sigma_y", sigma_y, ("tension", "compression", "none")),
                      ("tau", tau, ("positive", "negative", "none"))):
        if v not in ok:
            raise ValueError(f"make_stress_element: {nm} must be one of {ok}, got {v!r}")
    a = 0.5 * (2.5 if size is None else size / scale_factor)
    hl, hw = 0.5, 0.35                       # filled heads as make_arrow
    gap_n, len_n = 0.65, 1.4                 # normal arrows start beyond the shear arrows
    gap_t, len_t = 0.22, 0.75 * 2 * a        # shear arrows along the faces
    prims = [make_rectangle(-a, -a, a, a, _BASE_LW, 5, facecolor=facecolor)]
    labels = []
    tip = a + gap_n + len_n

    def normal(ux, uy, mode):
        x0, y0 = ux * (a + gap_n), uy * (a + gap_n)
        x1, y1 = ux * tip, uy * tip
        if mode == "compression":
            x0, y0, x1, y1 = x1, y1, x0, y0
        prims.extend(_arrow_local(x0, y0, x1, y1, hl, hw, filled=True, layer=8))

    if sigma_x != "none":
        normal(1, 0, sigma_x)
        normal(-1, 0, sigma_x)
        labels += [(label_sigma_x, tip, 0.0, 1.0, 0.0), (label_sigma_x_neg, -tip, 0.0, -1.0, 0.0)]
    if sigma_y != "none":
        normal(0, 1, sigma_y)
        normal(0, -1, sigma_y)
        labels += [(label_sigma_y, 0.0, tip, 0.0, 1.0), (label_sigma_y_neg, 0.0, -tip, 0.0, -1.0)]
    if tau != "none":
        sg = 1.0 if tau == "positive" else -1.0
        d = a + gap_t
        h = 0.5 * len_t
        for (x0, y0, x1, y1) in ((d, -sg * h, d, sg * h), (-d, sg * h, -d, -sg * h),
                                 (-sg * h, d, sg * h, d), (sg * h, -d, -sg * h, -d)):
            prims.extend(_arrow_local(x0, y0, x1, y1, hl, hw, filled=True, layer=8))
        labels += [(label_tau, sg * h, d, 0.7 * sg, 1.0),            # head of the top arrow
                   (label_tau_neg, -sg * h, -d, -0.7 * sg, -1.0)]    # head of the bottom arrow
    prims = _place(prims, cx, cy, angle_deg, scale_factor)
    for text, lx, ly, ux, uy in labels:
        if text:
            prims.append(_label_out(text, lx, ly, ux, uy, cx, cy, angle_deg, scale_factor,
                                    fontsize_scale, fontsize, gap=0.2))
    return _style(prims, color, linewidth_scale)


def add_stress_element(sketch, cx=0.0, cy=0.0, size=None, angle_deg=0.0, scale_factor=1.0,
                       sigma_x="tension", sigma_y="tension", tau="positive",
                       label_sigma_x=r"$\sigma_x$", label_sigma_y=r"$\sigma_y$",
                       label_tau=r"$\tau_{xy}$", label_sigma_x_neg="", label_sigma_y_neg="",
                       label_tau_neg="", facecolor="white", fontsize_scale=1,
                       fontsize=None, color="black", linewidth_scale=1.0, name=""):
    r"""Add plane stress element (Spannungselement) to ``sketch`` as an editable component.

    Draws the same primitives as make_stress_element and stores every argument in ``c_params`` (``c_type="stress_element"``), so the component can be regenerated and edited later. Square element with sigma_x, sigma_y (normal) and tau_xy (shear) arrows, rotatable.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        size: Edge length in sketch units; None = 2.5*scale_factor. Default None.
        angle_deg: Rotation of the element in degrees. Default 0.0.
        scale_factor: Arrow size, line width and label size. Default 1.0.
        sigma_x: Normal stress in x: 'tension', 'compression' or 'none'. Default "tension".
        sigma_y: Normal stress in y: 'tension', 'compression' or 'none'. Default "tension".
        tau: Shear stress: 'positive', 'negative' or 'none'. Default "positive".
        label_sigma_x: Label of sigma_x at the right face; '' = none. Default r"$\sigma_x$".
        label_sigma_y: Label of sigma_y at the top face; '' = none. Default r"$\sigma_y$".
        label_tau: Label of tau_xy at the head of the top shear arrow; '' = none. Default r"$\tau_{xy}$".
        label_sigma_x_neg: Label at the left face (e.g. sigma_x when the right face shows the increment); '' = none. Default "".
        label_sigma_y_neg: Label at the bottom face; '' = none. Default "".
        label_tau_neg: Label at the head of the bottom shear arrow; '' = none. Default "".
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Spannungselement (0.0, 0.0, 0.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_stress_element(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "stress_element", make_stress_element, params, name,
                          f"Spannungselement ({cx}, {cy}, {angle_deg}°)")


# --- Querschnitte --------------------------------------------------------------------------------

_SECTION_SHAPES = ("rectangle", "circle", "tube", "box", "I", "T", "U", "L")


def _section_outline(shape, b, h, t, tf):
    """(outer polygon, list of hole polygons) of a cross-section, local units, bbox-centred."""
    hb, hh = 0.5 * b, 0.5 * h
    if shape == "rectangle":
        return [(-hb, -hh), (hb, -hh), (hb, hh), (-hb, hh)], []
    if shape == "circle":
        return _circle_points(0, 0, hb), []
    if shape == "tube":
        return _circle_points(0, 0, hb), [_circle_points(0, 0, max(hb - t, 0.0))]
    if shape == "box":
        return ([(-hb, -hh), (hb, -hh), (hb, hh), (-hb, hh)],
                [[(-hb + t, -hh + tf), (hb - t, -hh + tf), (hb - t, hh - tf), (-hb + t, hh - tf)]])
    if shape == "I":
        return [(-hb, hh), (hb, hh), (hb, hh - tf), (t / 2, hh - tf), (t / 2, -hh + tf),
                (hb, -hh + tf), (hb, -hh), (-hb, -hh), (-hb, -hh + tf), (-t / 2, -hh + tf),
                (-t / 2, hh - tf), (-hb, hh - tf)], []
    if shape == "T":
        return [(-hb, hh), (hb, hh), (hb, hh - tf), (t / 2, hh - tf), (t / 2, -hh),
                (-t / 2, -hh), (-t / 2, hh - tf), (-hb, hh - tf)], []
    if shape == "U":
        return [(-hb, hh), (hb, hh), (hb, hh - tf), (-hb + t, hh - tf), (-hb + t, -hh + tf),
                (hb, -hh + tf), (hb, -hh), (-hb, -hh)], []
    if shape == "L":
        return [(-hb, hh), (-hb + t, hh), (-hb + t, -hh + tf), (hb, -hh + tf), (hb, -hh),
                (-hb, -hh)], []
    raise ValueError(f"cross_section: shape must be one of {_SECTION_SHAPES}, got {shape!r}")


def _polygon_area_centroid(pts):
    a = cx = cy = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    a *= 0.5
    if abs(a) < 1e-15:
        return 0.0, 0.0, 0.0
    return a, cx / (6 * a), cy / (6 * a)


def make_cross_section(cx=0.0, cy=0.0, shape="rectangle", b=None, h=None, t=None, tf=None,
                       angle_deg=0.0, scale_factor=1.0, facecolor="lightgray", hatching=False,
                       centroid=False, centroid_label="$S$", centroid_axes=False,
                       fontsize_scale=1, fontsize=None, color="black", linewidth_scale=1.0):
    """Creates a cross-section (Querschnitt): rectangle, circle, tube, box, I, T, U or L.

    The shape is centred on its bounding box at (cx, cy) (for T, U and L the
    centroid differs; ``centroid=True`` marks it). Dimensions are in sketch
    units so they match dimension arrows; scale_factor only sets line width,
    hatching density and label size.

    Shapes and dimensions (t = wall/web thickness, tf = flange thickness):
    rectangle b x h; circle diameter b; tube outer diameter b, wall t;
    box b x h with webs t and flanges tf; I flange width b, height h, web t,
    flanges tf; T flange width b (top), height h, web t, flange tf; U height h,
    flange width b, web t on the left, flanges tf, opening to the right;
    L legs b (horizontal, bottom) and h (vertical, left), thicknesses tf and t.

    Args:
        cx, cy: Centre of the bounding box in sketch units.
        shape: One of "rectangle", "circle", "tube", "box", "I", "T", "U", "L".
        b: Width (or diameter) in sketch units; None = 2*scale_factor.
        h: Height in sketch units; None = 3*scale_factor.
        t: Web/wall thickness in sketch units; None = 0.3*scale_factor.
        tf: Flange thickness in sketch units; None = t.
        angle_deg: Rotation in degrees, CCW.
        scale_factor: Line width (0.05*scale_factor), hatching spacing and labels.
        facecolor: Fill colour (default "lightgray"; "white" for hatching only).
        hatching: Add 45-degree section hatching (spacing 0.35*scale_factor).
        centroid: Mark the centroid with a dot and ``centroid_label``.
        centroid_label: Label of the centroid (default "$S$"; "" = none).
        centroid_axes: Draw dash-dot axes through the centroid (local y and z).
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        color: Colour of outlines, hatching and labels.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Raises:
        ValueError: Unknown shape, or walls thicker than the section.

    Example:
        >>> prims = make_cross_section(0, 0, shape="I", b=60, h=90, t=8, tf=10, scale_factor=10)
    """
    sf = scale_factor
    bl = 2.0 if b is None else b / sf
    hl = 3.0 if h is None else h / sf
    tl = 0.3 if t is None else t / sf
    tfl = tl if tf is None else tf / sf
    if shape not in _SECTION_SHAPES:
        raise ValueError(f"make_cross_section: shape must be one of {_SECTION_SHAPES}, got {shape!r}")
    if shape == "tube" and tl >= 0.5 * bl:
        raise ValueError("make_cross_section: wall t must be smaller than half the diameter b")
    limits = {"box": (0.5 * bl, 0.5 * hl), "I": (bl, 0.5 * hl), "U": (bl, 0.5 * hl),
              "T": (bl, hl), "L": (bl, hl)}
    if shape in limits and (tl >= limits[shape][0] or tfl >= limits[shape][1]):
        raise ValueError(f"make_cross_section: for shape {shape!r} t must be < "
                         f"{limits[shape][0] * sf:g} and tf < {limits[shape][1] * sf:g} (sketch units)")
    outer, holes = _section_outline(shape, bl, hl, tl, tfl)
    lw = _BASE_LW
    prims = []
    if shape in ("circle", "tube"):
        prims.append(make_circle(0, 0, 0.5 * bl, lw, 5, facecolor=facecolor))
        if shape == "tube":
            prims.append(make_circle(0, 0, max(0.5 * bl - tl, 0.0), lw, 5, facecolor="white"))
    else:
        prims.append(make_polygon(outer, lw, 5, facecolor=facecolor))
        for hole in holes:
            prims.append(make_polygon(hole, lw, 5, facecolor="white"))
    if hatching:
        prims.extend(_hatch_polygons([outer] + holes, 0.35, 0.5 * lw, 5))
    a, gx, gy = _polygon_area_centroid(outer)
    for hole in holes:
        ah, hx, hy = _polygon_area_centroid(hole)
        a, gx, gy = a - ah, (a * gx - ah * hx) / (a - ah), (a * gy - ah * hy) / (a - ah)
    if centroid_axes:
        ext = 0.7
        ls = list(_CENTER_LS)
        prims.append(make_line(-0.5 * bl - ext, gy, 0.5 * bl + ext, gy, 0.5 * lw, 8, linestyle=ls))
        prims.append(make_line(gx, -0.5 * hl - ext if shape not in ("circle", "tube") else -0.5 * bl - ext,
                               gx, 0.5 * hl + ext if shape not in ("circle", "tube") else 0.5 * bl + ext,
                               0.5 * lw, 8, linestyle=ls))
    if centroid:
        prims.append(make_circle(gx, gy, 0.12, 0.5 * lw, 9, facecolor="black"))
    prims = _place(prims, cx, cy, angle_deg, sf)
    if centroid and centroid_label:
        ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
        px, py = gx * ca - gy * sa, gx * sa + gy * ca
        prims.append(_label_out(centroid_label, px, py, 1.0, 1.0, cx, cy, 0.0, sf, fontsize_scale,
                                fontsize, gap=0.2))
    return _style(prims, color, linewidth_scale)


def add_cross_section(sketch, cx=0.0, cy=0.0, shape="rectangle", b=None, h=None, t=None, tf=None,
                      angle_deg=0.0, scale_factor=1.0, facecolor="lightgray", hatching=False,
                      centroid=False, centroid_label="$S$", centroid_axes=False, fontsize_scale=1,
                      fontsize=None, color="black", linewidth_scale=1.0, name=""):
    """Add cross-section (Querschnitt) to ``sketch`` as an editable component.

    Draws the same primitives as make_cross_section and stores every argument in ``c_params`` (``c_type="cross_section"``), so the component can be regenerated and edited later. Rectangle, circle, tube, box, I, T, U or L section centred on its bounding box, optional hatching, centroid and centroid axes.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        shape: Section shape. Default "rectangle".
        b: Width (circle/tube: outer diameter) in sketch units; None = 2*scale_factor. Default None.
        h: Height in sketch units (unused for circle/tube); None = 3*scale_factor. Default None.
        t: Web/wall thickness in sketch units; None = 0.3*scale_factor. Default None.
        tf: Flange thickness in sketch units; None = t. Default None.
        angle_deg: Rotation in degrees, CCW. Default 0.0.
        scale_factor: Line width, hatching spacing and label size; the dimensions are absolute. Default 1.0.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "lightgray".
        hatching: Add 45-degree section hatching. Default False.
        centroid: Mark the centroid with a dot and label. Default False.
        centroid_label: Label of the centroid; '' = none. Default "$S$".
        centroid_axes: Draw dash-dot axes through the centroid. Default False.
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Querschnitt rectangle (0.0, 0.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_cross_section(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "cross_section", make_cross_section, params, name,
                          f"Querschnitt {shape} ({cx}, {cy})")


# --- Mittellinie / Bruchlinie ---------------------------------------------------------------------


def make_center_line(ax, ay, bx, by, scale_factor=1.0, overhang=0.0, linestyle=(20, 4, 2.5, 4),
                     color="black", linewidth_scale=1.0):
    """Creates a centre line (Mittellinie / Symmetrieachse): thin dash-dot line from A to B.

    Args:
        ax, ay: Start point A in sketch units.
        bx, by: End point B in sketch units.
        scale_factor: Line width 0.025*scale_factor, half the outline width
            (the dash lengths follow the line width).
        overhang: Extension beyond A and B in units of scale_factor (default 0).
        linestyle: Dash pattern in units of the line width (default long
            dash-dot [20, 4, 2.5, 4], dashes about 3 mm in print at
            scale_factor 13.5); any linestyle is accepted.
        color: Line colour.
        linewidth_scale: Factor on the line width.

    Returns:
        List with one line primitive.

    Example:
        >>> prims = make_center_line(-20, 0, 320, 0, scale_factor=15)
    """
    length = math.hypot(bx - ax, by - ay)
    ux, uy = ((bx - ax) / length, (by - ay) / length) if length > 1e-12 else (1.0, 0.0)
    e = overhang * scale_factor
    ls = list(linestyle) if isinstance(linestyle, tuple) else linestyle
    prims = [make_line(ax - e * ux, ay - e * uy, bx + e * ux, by + e * uy,
                       0.5 * _BASE_LW * scale_factor, 4, linestyle=ls)]
    return _style(prims, color, linewidth_scale)


def add_center_line(sketch, ax, ay, bx, by, scale_factor=1.0, overhang=0.0,
                    linestyle=(20, 4, 2.5, 4), color="black", linewidth_scale=1.0, name=""):
    """Add a centre line (Mittellinie) to ``sketch`` as an editable component.

    Draws the same primitives as make_center_line and stores every argument in ``c_params`` (``c_type="center_line"``), so the component can be regenerated and edited later. Thin long-dash-dot line from A to B (symmetry axis, beam axis).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Line width 0.02*scale_factor (dash lengths follow the line width). Default 1.0.
        overhang: Extension beyond A and B in units of scale_factor. Default 0.0.
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default [12, 3, 2, 3].
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Mittellinie (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_center_line(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    if isinstance(params["linestyle"], tuple):
        params["linestyle"] = list(params["linestyle"])
    return _add_component(sketch, "center_line", make_center_line, params, name,
                          f"Mittellinie ({ax}, {ay}) -> ({bx}, {by})")


def make_break_line(ax, ay, bx, by, scale_factor=1.0, size=0.12, double=False, gap=0.6,
                    color="black", linewidth_scale=1.0):
    """Creates a break line (Bruchlinie): line from A to B with a Z-kink in the middle.

    Draw it across a member to show that the member continues (the member
    itself is drawn up to the break line). The kink grows with the length
    A-B, so it stays visible at any scale_factor. With ``double=True`` two
    parallel break lines are drawn and the member between them is masked
    white: the usual symbol for a long member drawn shortened.

    Args:
        ax, ay: Start point A in sketch units (one side of the member).
        bx, by: End point B in sketch units (other side of the member).
        scale_factor: Line width (0.035*scale_factor) and the gap of a double line.
        size: Half-width of the kink along A-B as a fraction of the length
            A-B (default 0.12); the kink height is 0.9 times that.
        double: Two parallel break lines with the member masked between
            them (default False).
        gap: Distance of the two lines of a double break line in units of
            scale_factor (default 0.6).
        color: Line colour.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives (one polyline, or two polylines and a white mask).

    Example:
        >>> prims = make_break_line(300, -20, 300, 20, scale_factor=13.5, double=True)
    """
    length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
    m = 0.5 * length
    k = max(0.0, min(size, 0.45)) * length
    a = 0.9 * k
    pts = [(0, 0), (m - k, 0), (m - 0.25 * k, a), (m + 0.25 * k, -a), (m + k, 0), (length, 0)]
    if not double:
        prims = [make_polyline(pts, 0.7 * _BASE_LW, 7)]
    else:
        g = 0.5 * gap
        lower = [(x, y - g) for x, y in pts]
        upper = [(x, y + g) for x, y in pts]
        prims = [make_polygon(lower + upper[::-1], 0.001, 6, facecolor="white", edgecolor="white"),
                 make_polyline(lower, 0.7 * _BASE_LW, 7), make_polyline(upper, 0.7 * _BASE_LW, 7)]
    prims = _place(prims, ax, ay, angle_deg, scale_factor)
    return _style(prims, color, linewidth_scale)


def add_break_line(sketch, ax, ay, bx, by, scale_factor=1.0, size=0.12, double=False, gap=0.6,
                   color="black", linewidth_scale=1.0, name=""):
    """Add break line (Bruchlinie) to ``sketch`` as an editable component.

    Draws the same primitives as make_break_line and stores every argument in ``c_params`` (``c_type="break_line"``), so the component can be regenerated and edited later. Line from A to B across a member with a Z-kink in the middle (member continues); double=True: two lines with the member masked between them.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        scale_factor: Line width (0.035*scale_factor) and gap of a double line; the kink follows the length A-B. Default 1.0.
        size: Half-width of the kink as a fraction of the length A-B (dimensionless). Default 0.12.
        double: Two parallel break lines with the member masked between them (shortened member). Default False.
        gap: Distance of the two lines of a double break line in units of scale_factor. Default 0.6.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bruchlinie (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_break_line(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "break_line", make_break_line, params, name,
                          f"Bruchlinie ({ax}, {ay}) -> ({bx}, {by})")


# --- Bogenträger / verformter Balken -----------------------------------------------------------


def _band_polygon(center, half, normals):
    left = [(x + half * nx, y + half * ny) for (x, y), (nx, ny) in zip(center, normals)]
    right = [(x - half * nx, y - half * ny) for (x, y), (nx, ny) in zip(center, normals)]
    return left + right[::-1]


def make_curved_beam(cx=0.0, cy=0.0, radius=None, theta1=0.0, theta2=90.0, scale_factor=1.0,
                     height=None, facecolor="white", linestyle="solid", fibre="none",
                     annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                     rotate_annotation=0, color="black", linewidth_scale=1.0):
    """Creates a curved beam / arch member (Bogenträger) along a circular arc.

    Args:
        cx, cy: Centre of curvature in sketch units.
        radius: Radius of the beam axis in sketch units; None = 5*scale_factor.
        theta1: Start angle of the axis in degrees (0 = +x, CCW).
        theta2: End angle in degrees (CCW from theta1 if larger).
        scale_factor: Beam thickness 0.8*scale_factor (or ``height``), line width, label.
        height: Beam height in sketch units; None = 0.8*scale_factor.
        facecolor: Fill colour (default "white").
        linestyle: Outline style (default "solid").
        fibre: Dashed reference fibre: "none" (default), "inner" or "outer".
        annotation: Label at the middle of the arc, outside; "" = none.
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Label shift in sketch units.
        rotate_annotation: Absolute label rotation in degrees.
        color: Colour of outline and label.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Raises:
        ValueError: For an unknown ``fibre`` value.

    Example:
        >>> prims = make_curved_beam(0, 0, radius=150, theta1=0, theta2=180, scale_factor=13.5)
    """
    if fibre not in ("none", "inner", "outer"):
        raise ValueError(f"make_curved_beam: fibre must be 'none', 'inner' or 'outer', got {fibre!r}")
    r = 5.0 if radius is None else radius / scale_factor
    half = 0.4 if height is None else 0.5 * height / scale_factor
    n = max(12, int(abs(theta2 - theta1) / 2.0))
    angles = [math.radians(theta1 + (theta2 - theta1) * k / n) for k in range(n + 1)]
    center = [(r * math.cos(a), r * math.sin(a)) for a in angles]
    normals = [(math.cos(a), math.sin(a)) for a in angles]
    prims = [make_polygon(_band_polygon(center, half, normals), _BASE_LW, 5, facecolor=facecolor,
                          linestyle=linestyle)]
    if fibre != "none":
        rf = r + (0.55 * half if fibre == "outer" else -0.55 * half)
        a1, a2 = sorted((theta1, theta2))
        inset = math.degrees(min(0.25 * abs(math.radians(a2 - a1)) * rf, 0.4) / rf)
        prims.append(make_arc(0, 0, 2 * rf, 2 * rf, a1 + inset, a2 - inset, 0.0, 0.6 * _BASE_LW, 6,
                              linestyle=[5, 3]))
    prims = _place(prims, cx, cy, 0.0, scale_factor)
    if annotation != "":
        am = math.radians(0.5 * (theta1 + theta2))
        rl = r + half
        prims.append(_label_out(annotation, rl * math.cos(am), rl * math.sin(am), math.cos(am),
                                math.sin(am), cx, cy, 0.0, scale_factor, fontsize_scale, fontsize,
                                offsetx, offsety, rotate_annotation))
    return _style(prims, color, linewidth_scale)


def add_curved_beam(sketch, cx=0.0, cy=0.0, radius=None, theta1=0.0, theta2=90.0, scale_factor=1.0,
                    height=None, facecolor="white", linestyle="solid", fibre="none",
                    annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
                    rotate_annotation=0, color="black", linewidth_scale=1.0, name=""):
    """Add a curved beam (arch) (Bogenträger) to ``sketch`` as an editable component.

    Draws the same primitives as make_curved_beam and stores every argument in ``c_params`` (``c_type="curved_beam"``), so the component can be regenerated and edited later. Beam along a circular arc around (cx, cy) from theta1 to theta2.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        cx: x of the reference point (sketch units). Default 0.0.
        cy: y of the reference point (sketch units). Default 0.0.
        radius: Radius of the beam axis in sketch units; None = 5*scale_factor. Default None.
        theta1: Start angle in degrees (0 = +x, CCW). Default 0.0.
        theta2: End angle in degrees. Default 90.0.
        scale_factor: Thickness of the member symbol (and size of its label); its length follows A and B. Typical 0.3*S..1*S with S = 30. Default 1.0.
        height: Beam height in sketch units; None = 0.8*scale_factor. Default None.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        fibre: Dashed reference fibre: 'none', 'inner' or 'outer'. Default "none".
        annotation: Label text, LaTeX allowed (e.g. '$A$'); '' = no label. Placed outside at the middle of the arc. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the label in x (sketch units). Default 0.0.
        offsety: Shift of the label in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the label in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Bogenträger (0.0, 0.0, 0.0°..90.0°)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_curved_beam(sketch, cx=0.0, cy=0.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "curved_beam", make_curved_beam, params, name,
                          f"Bogenträger ({cx}, {cy}, {theta1}°..{theta2}°)")


def make_deflected_beam(ax, ay, bx, by, deflection="sin(pi*t)", amplitude=None, scale_factor=1.0,
                        height=None, facecolor="white", linestyle="solid", centerline=False,
                        undeformed=False, color="black", linewidth_scale=1.0):
    """Creates a deflected beam / buckled column (verformter Balken, Biegelinie).

    The beam axis runs from A to B and is displaced perpendicular to A->B by
    ``amplitude * f(t)``, t = 0 at A and 1 at B; positive values go to the
    right of the direction A->B (downward for a beam drawn left to right, i.e.
    +z in the German convention).

    Args:
        ax, ay: Start of the undeformed axis (sketch units).
        bx, by: End of the undeformed axis (sketch units).
        deflection: Shape f(t): expression string in t (default "sin(pi*t)"),
            number, list of values (piecewise linear) or callable.
        amplitude: Scale of f in sketch units; None = 1.5*scale_factor.
        scale_factor: Beam thickness 0.8*scale_factor (or ``height``) and line width.
        height: Beam height in sketch units; None = 0.8*scale_factor.
        facecolor: Fill colour (default "white"; e.g. "#e8e8e8").
        linestyle: Outline style (default "solid").
        centerline: Draw the deflected axis as a dashed line (Biegelinie).
        undeformed: Draw the undeformed beam outline dashed behind it.
        color: Colour of outlines.
        linewidth_scale: Factor on the line width.

    Returns:
        List of primitives.

    Example:
        >>> prims = make_deflected_beam(0, 0, 0, 240, deflection="sin(pi*t)", amplitude=20,
        ...                             scale_factor=13.5, centerline=True)
    """
    f = as_function(deflection, lambda t: 0.0)
    length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
    amp = 1.5 if amplitude is None else amplitude / scale_factor
    half = 0.4 if height is None else 0.5 * height / scale_factor
    n = 80
    ts = [k / n for k in range(n + 1)]
    center = [(t * length, -amp * f(t)) for t in ts]
    normals = []
    for k in range(n + 1):
        k0, k1 = max(0, k - 1), min(n, k + 1)
        dx = center[k1][0] - center[k0][0]
        dy = center[k1][1] - center[k0][1]
        d = math.hypot(dx, dy) or 1.0
        normals.append((-dy / d, dx / d))
    prims = []
    if undeformed:
        prims.append(make_rectangle(0, -half, length, half, 0.6 * _BASE_LW, 4, facecolor="none",
                                    linestyle=[5, 3]))
    prims.append(make_polygon(_band_polygon(center, half, normals), _BASE_LW, 5,
                              facecolor=facecolor, linestyle=linestyle))
    if centerline:
        prims.append(make_polyline(center, 0.6 * _BASE_LW, 6, linestyle=[5, 3]))
    prims = _place(prims, ax, ay, angle_deg, scale_factor)
    return _style(prims, color, linewidth_scale)


def add_deflected_beam(sketch, ax, ay, bx, by, deflection="sin(pi*t)", amplitude=None,
                       scale_factor=1.0, height=None, facecolor="white", linestyle="solid",
                       centerline=False, undeformed=False, color="black", linewidth_scale=1.0,
                       name=""):
    """Add a deflected beam (Verformter Balken) to ``sketch`` as an editable component.

    Draws the same primitives as make_deflected_beam and stores every argument in ``c_params`` (``c_type="deflected_beam"``), so the component can be regenerated and edited later. Beam from A to B whose axis is displaced by amplitude*f(t) to the right of A->B (buckled column, bending line).

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        deflection: Shape f(t), t = 0 at A .. 1 at B: expression in t (e.g. 'sin(pi*t)'), number or list of values. Default "sin(pi*t)".
        amplitude: Scale of f in sketch units (positive = right of A->B); None = 1.5*scale_factor. Default None.
        scale_factor: Thickness of the member symbol (and size of its label); its length follows A and B. Typical 0.3*S..1*S with S = 30. Default 1.0.
        height: Beam height in sketch units; None = 0.8*scale_factor. Default None.
        facecolor: Fill colour (CSS name or '#rrggbb'; 'none' = no fill). Default "white".
        linestyle: Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units of the line width. Default "solid".
        centerline: Draw the deflected axis dashed (bending line). Default False.
        undeformed: Draw the undeformed beam dashed behind it. Default False.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Verformter Balken (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_deflected_beam(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "deflected_beam", make_deflected_beam, params, name,
                          f"Verformter Balken ({ax}, {ay}) -> ({bx}, {by})",
                          expr_params=("deflection",))


# --- Schnittgrößenverlauf (Zustandslinie) -----------------------------------------------------

_DIAGRAM_FILLS = ("hatch", "solid", "arrows", "none")


def _sign_symbol(x, y, positive, scale_factor, r=0.4, lw=0.6 * _BASE_LW, layer=8):
    """Upright circled plus or minus sign at the sketch point (x, y).

    The white disc masks hatching below it; size in units of scale_factor.
    """
    prims = [make_circle(0, 0, r, lw, layer), make_line(-0.55 * r, 0, 0.55 * r, 0, lw, layer)]
    if positive:
        prims.append(make_line(0, -0.55 * r, 0, 0.55 * r, lw, layer))
    return _place(prims, x, y, 0.0, scale_factor)


def _diagram_samples(values, n=160):
    """Sample t values: uniform plus the break points of a list (piecewise linear) profile."""
    ts = {k / n for k in range(n + 1)}
    if isinstance(values, (list, tuple)) and len(values) > 1:
        m = len(values) - 1
        ts |= {k / m for k in range(m + 1)}
    return sorted(ts)


def make_internal_force_diagram(ax, ay, bx, by, values="4*t*(1-t)", scale=None, scale_factor=1.0,
                                side="right", fill="hatch", spacing=0.5, facecolor="lightgray",
                                signs=True, baseline="line", label_start="", label_end="",
                                label_extremum="", annotation="", fontsize_scale=1, fontsize=None,
                                offsetx=0.0, offsety=0.0, rotate_annotation=0, color="black",
                                linewidth_scale=1.0):
    r"""Creates an internal-force diagram (Schnittgrößenverlauf, Zustandslinie) over one field A->B.

    The axis of the diagram runs from A to B (one field of the member, e.g.
    between a support and a load); the curve is drawn at the ordinate
    ``scale * f(t)`` perpendicular to it, t = 0 at A and 1 at B. A diagram of
    a whole member with jumps is a row of such fields that share ``scale``:
    each field is closed by its end ordinates, so a jump appears as a
    vertical step. The same element draws stress distributions over a
    cross-section height (``fill="arrows"``) and shear flow along a profile
    wall.

    Sign convention: positive values are drawn on ``side`` of A->B; the
    default "right" puts them below a member drawn from left to right, i.e.
    on the side of the positive z axis (z downward), as N, Q, M and w are
    usually plotted in German textbooks. Circled signs mark positive and
    negative areas.

    Args:
        ax, ay: Start A of the axis (sketch units).
        bx, by: End B of the axis (sketch units).
        values: Profile f(t): expression in t (e.g. "1 - 2*t" for a linear
            shear force, "4*t*(1-t)" for a parabolic moment), a number
            (constant), a list of values (piecewise linear through equally
            spaced points, e.g. [1, 1, -0.5]) or a callable.
        scale: Drawn ordinate of f = 1 in sketch units; None (default) =
            2*scale_factor. Use one scale for all fields of a diagram.
        scale_factor: Size of the symbols (line width 0.05*scale_factor,
            hatch spacing, signs, labels); the length follows A and B.
        side: "right" (default): positive values on the right of A->B
            (below a member drawn left to right); "left": the other side.
        fill: "hatch" (default): thin ordinate lines perpendicular to the
            axis, the textbook look; "solid": area filled with facecolor;
            "arrows": ordinate arrows from the axis to the curve (stress
            distributions); "none": curve only.
        spacing: Distance of hatch lines or arrows in units of scale_factor
            (default 0.5).
        facecolor: Fill colour for fill="solid" (default "lightgray").
        signs: Draw circled + / - signs in the positive and negative areas
            (each area that is large enough). Default True.
        baseline: "line" (default): the axis from A to B; "arrow": the axis
            extended beyond B with an arrow head (an x axis, for the last
            field); "none": no axis line.
        label_start: Value label at the ordinate at A (e.g.
            r"$\frac{q_0 l}{2}$"); "" = none. Placed outside the area.
        label_end: Value label at the ordinate at B; "" = none.
        label_extremum: Label at the largest |f| (e.g. r"$\frac{q_0 l^2}{8}$");
            "" = none.
        annotation: Name of the diagram (e.g. "$M$" or "$Q(x)$"), written
            before A on the axis; "" = none (set it on the first field only).
        fontsize_scale: Label height relative to scale_factor (default 1).
        fontsize: Absolute label height in sketch units (overrides fontsize_scale).
        offsetx, offsety: Shift of the diagram name (annotation) in sketch units.
        rotate_annotation: Absolute rotation of the name in degrees.
        color: Colour of lines, signs and labels (default "black").
        linewidth_scale: Factor on all line widths.

    Returns:
        List of primitives (empty if A == B).

    Raises:
        ValueError: For an unknown side, fill or baseline.

    Example:
        >>> prims = make_internal_force_diagram(0, -100, 300, -100, values="4*t*(1-t)",
        ...                                     scale=40, scale_factor=12,
        ...                                     label_extremum=r"$\frac{q_0 l^2}{8}$")
    """
    if side not in ("right", "left"):
        raise ValueError(f"make_internal_force_diagram: side must be 'right' or 'left', got {side!r}")
    if fill not in _DIAGRAM_FILLS:
        raise ValueError(f"make_internal_force_diagram: fill must be one of {_DIAGRAM_FILLS}, "
                         f"got {fill!r}")
    if baseline not in ("line", "arrow", "none"):
        raise ValueError(f"make_internal_force_diagram: baseline must be 'line', 'arrow' or "
                         f"'none', got {baseline!r}")
    length, angle_deg = _two_point_frame(ax, ay, bx, by, scale_factor)
    if length < 1e-12:
        return []
    f = as_function(values, lambda t: 0.0)
    k = (2.0 if scale is None else scale / scale_factor) * (-1.0 if side == "right" else 1.0)
    ts = _diagram_samples(values)
    curve = [(t * length, k * f(t)) for t in ts]
    lw = _BASE_LW
    tiny = 1e-9 * max(1.0, max(abs(y) for _, y in curve))
    prims = []
    if baseline != "none":
        x_end = length + (1.4 if baseline == "arrow" else 0.0)
        prims.append(make_line(0, 0, x_end, 0, lw, 6))
        if baseline == "arrow":
            prims.append(make_polygon([(x_end, -0.175), (x_end + 0.5, 0), (x_end, 0.175)], lw, 6,
                                      facecolor="black"))
    if fill == "solid":
        prims.append(make_polygon([(0.0, 0.0)] + curve + [(length, 0.0)], 0.001, 4,
                                  facecolor=facecolor, edgecolor=facecolor))
    elif fill in ("hatch", "arrows"):
        step = max(spacing, 0.05)
        n = max(1, int(round(length / step)))
        xs = [length * (i + 0.5) / n for i in range(n)] if fill == "arrows" else \
             [length * i / n for i in range(1, n)]
        for x in xs:
            y = k * f(x / length)
            if abs(y) <= tiny:
                continue
            if fill == "hatch":
                prims.append(make_line(x, 0, x, y, 0.5 * lw, 5))
            else:
                hl = min(0.4, 0.6 * abs(y))
                prims.extend(_arrow_local(x, 0, x, y, hl, 0.7 * hl, filled=True, lw=0.6 * lw,
                                          layer=6))
    prims.append(make_polyline(curve, lw, 7))
    for x, y in (curve[0], curve[-1]):
        if abs(y) > tiny:
            prims.append(make_line(x, 0, x, y, lw, 7))
    sign_at = []
    if signs:
        runs, run = [], []
        for t, (x, y) in zip(ts, curve):
            s = 0 if abs(y) <= tiny else (1 if y * k > 0 else -1)   # sign of f
            if run and (s != run[0][0]):
                runs.append(run)
                run = []
            if s != 0:
                run.append((s, t, x, y))
        if run:
            runs.append(run)
        r = 0.4
        for run in runs:
            if len(run) < 2:
                continue
            w = sum(abs(y) for _, _, _, y in run)
            tc = sum(t * abs(y) for _, t, _, y in run) / w
            yc = k * f(tc)
            width = run[-1][2] - run[0][2]
            if abs(yc) >= 2 * r + 0.3 and width >= 2 * r + 0.3:
                sign_at.append((tc * length, 0.5 * yc, run[0][0] > 0))
    prims = _place(prims, ax, ay, angle_deg, scale_factor)
    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    for x, y, positive in sign_at:          # upright, whatever the direction of A->B
        prims.extend(_sign_symbol(ax + scale_factor * (x * ca - y * sa),
                                  ay + scale_factor * (x * sa + y * ca), positive, scale_factor))
    labels = []
    if label_start:
        y0 = curve[0][1]
        labels.append((label_start, 0.0, y0, -0.6, (1 if y0 >= 0 else -1) if abs(y0) > tiny else
                       (1 if k > 0 else -1)))
    if label_end:
        y1 = curve[-1][1]
        labels.append((label_end, length, y1, 0.6, (1 if y1 >= 0 else -1) if abs(y1) > tiny else
                       (1 if k > 0 else -1)))
    if label_extremum:
        xe, ye = max(curve, key=lambda p: abs(p[1]))
        labels.append((label_extremum, xe, ye, 0.0, 1 if ye >= 0 else -1))
    for text, lx, ly, ux, uy in labels:
        prims.append(_label_out(text, lx, ly, ux, uy, ax, ay, angle_deg, scale_factor,
                                fontsize_scale, fontsize, gap=0.25))
    if annotation != "":
        prims.append(_label_out(annotation, 0.0, 0.0, -1.0, 0.0, ax, ay, angle_deg, scale_factor,
                                fontsize_scale, fontsize, offsetx, offsety, rotate_annotation,
                                gap=0.5))
    return _style(prims, color, linewidth_scale)


def add_internal_force_diagram(sketch, ax, ay, bx, by, values="4*t*(1-t)", scale=None,
                               scale_factor=1.0, side="right", fill="hatch", spacing=0.5,
                               facecolor="lightgray", signs=True, baseline="line", label_start="",
                               label_end="", label_extremum="", annotation="", fontsize_scale=1,
                               fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0,
                               color="black", linewidth_scale=1.0, name=""):
    """Add internal-force diagram (Schnittgrößenverlauf) to ``sketch`` as an editable component.

    Draws the same primitives as make_internal_force_diagram and stores every argument in ``c_params`` (``c_type="internal_force_diagram"``), so the component can be regenerated and edited later. One field of an N, Q, M (or w, sigma, tau) diagram over the axis A->B: ordinate scale*f(t), hatched, with circled signs and value labels; positive values on the right of A->B (below a member drawn left to right). Fields side by side give jumps.

    Args:
        sketch: Target sketch dict (or a group dict) to append to.
        ax: x of start point A (sketch units). Required.
        ay: y of start point A (sketch units). Required.
        bx: x of end point B (sketch units). Required.
        by: y of end point B (sketch units). Required.
        values: Profile f(t), t = 0 at A .. 1 at B: expression in t (e.g. '1 - 2*t', '4*t*(1-t)'), number or list of values (piecewise linear); the drawn ordinate is scale*f. Default "4*t*(1-t)".
        scale: Drawn ordinate of f = 1 in sketch units; None = 2*scale_factor (use one scale for all fields of a diagram). Default None.
        scale_factor: Size of hatching, signs, line width and labels (0.05*scale_factor line width); the length follows A and B. Default 1.0.
        side: Side of A->B for positive values: 'right' (below a member drawn left to right, German convention z down) or 'left'. Default "right".
        fill: 'hatch' (ordinate lines, textbook), 'solid' (facecolor), 'arrows' (ordinate arrows, for stress distributions) or 'none'. Default "hatch".
        spacing: Distance of hatch lines or arrows in units of scale_factor. Default 0.5.
        facecolor: Fill colour for fill='solid' (CSS name or '#rrggbb'). Default "lightgray".
        signs: Draw circled + and - signs in the positive and negative areas. Default True.
        baseline: Axis A->B as 'line', as 'arrow' (x axis extended beyond B, for the last field) or 'none'. Default "line".
        label_start: Value label at the ordinate at A (LaTeX); '' = none. Default "".
        label_end: Value label at the ordinate at B (LaTeX); '' = none. Default "".
        label_extremum: Label at the largest |f| (LaTeX); '' = none. Default "".
        annotation: Name of the diagram, e.g. '$M$' or '$Q(x)$', written before A on the axis; '' = none. Default "".
        fontsize_scale: Label height relative to scale_factor (height = fontsize_scale * scale_factor sketch units). Default 1.
        fontsize: Absolute label height in sketch units, independent of scale_factor; None = use fontsize_scale. Default None.
        offsetx: Shift of the diagram name in x (sketch units). Default 0.0.
        offsety: Shift of the diagram name in y (sketch units). Default 0.0.
        rotate_annotation: Absolute rotation of the diagram name in degrees (0 = upright). Default 0.
        color: Colour of lines, filled arrow heads and label (CSS name or '#rrggbb'). Default "black".
        linewidth_scale: Factor on all line widths (1 = standard 0.05*scale_factor). Default 1.0.
        name: Display name; "" (default) = automatic, e.g. 'Schnittgrößenverlauf (0.0, 0.0) -> (120.0, 30.0)'.

    Returns:
        The component group dict that was appended ({"type": "group", "name", "objects", "c_type", "c_params"}).

    Example:
        >>> group = add_internal_force_diagram(sketch, ax=0.0, ay=0.0, bx=120.0, by=30.0, scale_factor=13.5)
    """
    params = _params(locals())
    return _add_component(sketch, "internal_force_diagram", make_internal_force_diagram, params,
                          name, f"Schnittgrößenverlauf ({ax}, {ay}) -> ({bx}, {by})",
                          expr_params=("values",))
