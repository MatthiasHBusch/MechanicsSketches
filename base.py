"""Sketch structure, primitives and transformations (pure Python, no Qt).

A sketch is a plain dict ``{"name": str, "objects": [...], "parameters": {}}``.
``objects`` holds primitives (dicts with a ``"type"`` key: ``line``,
``polyline``, ``circle``, ``ellipse``, ``polygon``, ``arc``, ``text``) and
groups (``{"type": "group", "name": ..., "objects": [...]}``). A group that
also carries ``c_type`` and ``c_params`` is a *component* (an element such as
a beam or a force) that can be regenerated from its parameters.

All coordinates are sketch units (y upward); angles are degrees,
counter-clockwise positive. Stored keys of primitives are short: ``lw`` =
line width (sketch units), ``l`` = layer (z-order, higher is on top).
"""

import copy
import json
import math
from math import cos, sin, radians

# --- Sketch Structure ---------------------------------------------------------


def create_sketch(name="Sketch", parameters=None):
    """Create an empty sketch.

    Args:
        name: Display name of the sketch (default "Sketch"); also the default
            file name of exports.
        parameters: Optional dict of free user parameters (default {}).

    Returns:
        The sketch dict ``{"name", "objects": [], "parameters"}``.

    Example:
        >>> sketch = create_sketch("Kragarm")
        >>> sketch["objects"]
        []
    """
    if parameters is None:
        parameters = {}
    return {"name": name, "objects": [], "parameters": parameters}


def add_to_sketch(sketch, obj):
    """Append a primitive, a group, or a list/tuple of them to a sketch.

    Also works with a group dict as target (anything with an ``"objects"``
    list), which is how nested groups are built in exported scripts.

    Args:
        sketch: The sketch (or group) dict.
        obj: One object dict, or a list/tuple of object dicts.

    Returns:
        ``obj`` unchanged (handy for chaining).

    Raises:
        TypeError: If ``obj`` is neither a dict nor a list/tuple of dicts.

    Example:
        >>> sketch = create_sketch()
        >>> line = add_to_sketch(sketch, make_line(0, 0, 10, 0))
        >>> len(sketch["objects"])
        1
    """
    if isinstance(obj, (list, tuple)):
        bad = [o for o in obj if not isinstance(o, dict)]
        if bad:
            raise TypeError(f"add_to_sketch: every list entry must be an object dict, "
                            f"got {type(bad[0]).__name__}")
        sketch["objects"].extend(obj)
    elif isinstance(obj, dict):
        sketch["objects"].append(obj)
    else:
        raise TypeError(f"add_to_sketch: expected an object dict or a list of them, "
                        f"got {type(obj).__name__}")
    return obj


def make_group(objects, name):
    """Create a plain group of objects.

    Args:
        objects: List of primitives/groups (not copied).
        name: Display name of the group.

    Returns:
        ``{"type": "group", "name": name, "objects": objects}``.

    Example:
        >>> g = make_group([make_line(0, 0, 1, 0)], "Achse")
        >>> g["type"]
        'group'
    """
    return {
        "type": "group",
        "name": name,
        "objects": objects
    }


def save_sketch(sketch, filename):
    """Save a sketch as JSON (ASCII, readable by every version).

    For atomic saving with ids and undo history use
    :class:`MechanicsSketches.document.SketchDocument`.

    Args:
        sketch: The sketch dict.
        filename: Target path (``.msketch`` or ``.json``).

    Example:
        >>> save_sketch(create_sketch(), "empty.json")  # doctest: +SKIP
    """
    with open(filename, 'w', encoding="utf-8") as f:
        json.dump(sketch, f, indent=4)


def load_sketch(filename):
    """Load a sketch from a JSON file (``.msketch`` or ``.json``).

    Args:
        filename: Path of the file.

    Returns:
        The sketch dict as stored (tuples come back as lists).

    Raises:
        OSError: If the file cannot be read.
        json.JSONDecodeError: If it is not valid JSON.

    Example:
        >>> sketch = load_sketch("beam.msketch")  # doctest: +SKIP
    """
    with open(filename, 'r', encoding="utf-8") as f:
        return json.load(f)

# --- Primitives -------------------------------------------------------

#: matplotlib shorthands accepted for ``linestyle`` (stored under their names;
#: the renderers only know the names - before 1.2 "--" was drawn solid).
LINESTYLE_ALIASES = {"-": "solid", "--": "dashed", ":": "dotted", "-.": "dashdot"}


def _ls(linestyle):
    return LINESTYLE_ALIASES.get(linestyle, linestyle) if isinstance(linestyle, str) else linestyle


def make_line(x0, y0, x1, y1, linewidth=1.0, layer=5, edgecolor="black", linestyle="solid"):
    """Create a straight line from (x0, y0) to (x1, y1).

    Args:
        x0, y0, x1, y1: End points in sketch units.
        linewidth: Line width in sketch units (default 1.0); stored as ``lw``.
        layer: Z-order, higher is drawn on top (default 5); stored as ``l``.
        edgecolor: Line colour (name or ``#rrggbb``, default "black").
        linestyle: "solid" (default), "dashed", "dotted", "dashdot" or a dash
            tuple (on, off, ...) in units of the line width.

    Returns:
        ``{"type": "line", "x": [x0, x1], "y": [y0, y1], "lw", "l", "edgecolor", "linestyle"}``.

    Example:
        >>> make_line(0, 0, 10, 0, linewidth=1.5)["x"]
        [0.0, 10.0]
    """
    return {"type": "line", "x": [float(x0), float(x1)], "y": [float(y0), float(y1)], "lw": linewidth, "l": layer, "edgecolor": edgecolor, "linestyle": _ls(linestyle)}


def make_circle(x, y, r, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid"):
    """Create a circle (filled white by default).

    Args:
        x, y: Centre in sketch units.
        r: Radius in sketch units.
        linewidth: Outline width in sketch units (default 1.0).
        layer: Z-order (default 5).
        facecolor: Fill colour, "none" for no fill (default "white").
        edgecolor: Outline colour (default "black").
        linestyle: See :func:`make_line`.

    Returns:
        ``{"type": "circle", "x", "y", "r", "lw", "l", "facecolor", "edgecolor", "linestyle"}``.

    Example:
        >>> make_circle(0, 0, 0.4)["r"]
        0.4
    """
    return {"type": "circle", "x": float(x), "y": float(y), "r": float(r), "lw": linewidth, "l": layer, "facecolor": facecolor, "edgecolor": edgecolor, "linestyle": _ls(linestyle)}


def make_arc(x, y, width, height, theta1, theta2, angle=0.0, linewidth=1.0, layer=5, edgecolor="black", linestyle="solid"):
    """Create an (elliptical) arc outline, counter-clockwise from theta1 to theta2.

    Args:
        x, y: Centre of the ellipse in sketch units.
        width, height: Full axes of the ellipse in sketch units (2 * radius for a circle).
        theta1, theta2: Start/end angle in degrees, measured from the
            ellipse's (rotated) x axis, counter-clockwise.
        angle: Rotation of the ellipse in degrees (default 0).
        linewidth: Line width in sketch units (default 1.0).
        layer: Z-order (default 5).
        edgecolor: Line colour (default "black").
        linestyle: See :func:`make_line`.

    Returns:
        ``{"type": "arc", "x", "y", "width", "height", "theta1", "theta2", "angle", "lw", "l", "edgecolor", "linestyle"}``.

    Example:
        >>> make_arc(0, 0, 4, 4, 0, 90)["theta2"]
        90.0
    """
    return {
        "type": "arc",
        "x": float(x),
        "y": float(y),
        "width": float(width),
        "height": float(height),
        "theta1": float(theta1),
        "theta2": float(theta2),
        "angle": float(angle),
        "lw": linewidth,
        "l": layer,
        "edgecolor": edgecolor,
        "linestyle": _ls(linestyle)
    }


def make_polygon(points, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid"):
    """Create a closed, filled polygon.

    Args:
        points: Sequence of (x, y) pairs in sketch units (stored as tuples;
            after a JSON round trip they are lists - both are accepted everywhere).
        linewidth: Outline width in sketch units (default 1.0).
        layer: Z-order (default 5).
        facecolor: Fill colour, "none" for no fill (default "white").
        edgecolor: Outline colour (default "black").
        linestyle: See :func:`make_line`.

    Returns:
        ``{"type": "polygon", "points", "lw", "l", "edgecolor", "facecolor", "linestyle"}``.

    Example:
        >>> len(make_polygon([(0, 0), (1, 0), (0, 1)])["points"])
        3
    """
    return {"type": "polygon", "points": [tuple(map(float, p)) for p in points], "lw": linewidth, "l": layer, "edgecolor": edgecolor, "facecolor": facecolor, "linestyle": _ls(linestyle)}


def make_rectangle(x0, y0, x1, y1, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid"):
    """Create an axis-parallel rectangle (stored as a 4-point polygon).

    Args:
        x0, y0, x1, y1: Two opposite corners in sketch units.
        linewidth: Outline width in sketch units (default 1.0).
        layer: Z-order (default 5).
        facecolor: Fill colour, "none" for no fill (default "white").
        edgecolor: Outline colour (default "black").
        linestyle: See :func:`make_line`.

    Returns:
        A ``"polygon"`` primitive with the four corners.

    Example:
        >>> make_rectangle(0, 0, 4, 2)["type"]
        'polygon'
    """
    return {"type": "polygon", "points": [(float(x0), float(y0)), (float(x1), float(y0)), (float(x1), float(y1)), (float(x0), float(y1))], "lw": linewidth, "l": layer, "edgecolor": edgecolor, "facecolor": facecolor, "linestyle": _ls(linestyle)}


def make_polyline(points, linewidth=1.0, layer=5, edgecolor="black", linestyle="solid"):
    """Create an open polyline (connected line segments, not closed, no fill).

    Use this for open curves such as deflection lines, trajectories, buckling
    eigenmodes or splines. Unlike make_polygon, the last point is NOT connected
    back to the first one and there is no fill.

    Args:
        points: List of (x, y) tuples in sketch units.
        linewidth: Line width in sketch units (default 1.0).
        layer: Layer/z-order (default 5).
        edgecolor: Line color (default "black").
        linestyle: "solid" (default), "dashed", "dotted", "dashdot" or a
                   custom dash tuple (on, off, ...) in units of linewidth.
                   Dash patterns run continuously across the segment joints.

    Returns:
        ``{"type": "polyline", "points", "lw", "l", "edgecolor", "linestyle"}``.

    Example:
        >>> make_polyline([(0, 0), (1, 1), (2, 0)])["type"]
        'polyline'
    """
    return {"type": "polyline", "points": [tuple(map(float, p)) for p in points], "lw": linewidth, "l": layer, "edgecolor": edgecolor, "linestyle": _ls(linestyle)}


def make_ellipse(cx, cy, rx, ry, angle_deg=0.0, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid"):
    """Create a (rotatable, fillable) ellipse primitive.

    Unlike make_arc (which draws an unfilled elliptical arc outline), this is a
    closed ellipse AREA primitive with fill — e.g. for axonometric circular
    discs, spheres or shaft cross-sections.

    Args:
        cx, cy: Center of the ellipse in sketch units.
        rx, ry: Semi-axes along the (unrotated) x and y direction, sketch units.
        angle_deg: Rotation of the ellipse around its center in degrees (CCW);
            stored as ``angle``.
        linewidth: Outline width in sketch units (default 1.0).
        layer: Layer/z-order (default 5).
        facecolor: Fill color ("none" for no fill, default "white").
        edgecolor: Outline color (default "black").
        linestyle: "solid" (default), "dashed", "dotted", "dashdot" or a
                   custom dash tuple (on, off, ...) in units of linewidth.

    Returns:
        ``{"type": "ellipse", "x", "y", "rx", "ry", "angle", "lw", "l", "facecolor", "edgecolor", "linestyle"}``.

    Example:
        >>> make_ellipse(0, 0, 2, 1, angle_deg=30)["angle"]
        30.0
    """
    return {"type": "ellipse", "x": float(cx), "y": float(cy), "rx": float(rx), "ry": float(ry), "angle": float(angle_deg), "lw": linewidth, "l": layer, "facecolor": facecolor, "edgecolor": edgecolor, "linestyle": _ls(linestyle)}


def make_text(x, y, text, fontsize=75, layer=10, color="black", ha="center", va="center", rotation=0.0, render_mode=None):
    """Create a text primitive (LaTeX math such as ``r"$F_1$"`` is supported).

    Args:
        x, y: Anchor point in sketch units.
        text: The text; ``$...$`` parts are typeset as math.
        fontsize: Text height in sketch units (default 75).
        layer: Z-order (default 10).
        color: Text colour (default "black").
        ha: Horizontal alignment at the anchor: "left", "center" (default), "right".
        va: Vertical alignment: "top", "center" (default), "bottom", "baseline".
        rotation: Rotation in degrees, counter-clockwise (default 0).
        render_mode: None = editor default; "auto", "mpl_latex",
            "mpl_mathtext", "typst" or "qt".

    Returns:
        ``{"type": "text", "x", "y", "text", "fontsize", "l", "color", "ha", "va", "rotation", "render_mode"}``.

    Example:
        >>> make_text(0, 0, r"$F$", fontsize=20)["fontsize"]
        20
    """
    return {"type": "text", "x": float(x), "y": float(y), "text": text, "fontsize": fontsize, "l": layer, "color": color, "ha": ha, "va": va, "rotation": rotation, "render_mode": render_mode}

# --- Helpers ---------------------------------------------------------


def _as_list(obj_or_list):
    """Ensures input is a list (tuples are accepted as lists)."""
    if isinstance(obj_or_list, list):
        return obj_or_list
    if isinstance(obj_or_list, tuple):
        return list(obj_or_list)
    return [obj_or_list]


def _copy(obj):
    """Copy of an object dict without shared mutable values (children excluded)."""
    return {k: (copy.deepcopy(v) if isinstance(v, (list, dict)) and k != "objects" else v)
            for k, v in obj.items()}


def _known_component(obj):
    """The registry module if ``obj`` is a component of a known c_type, else None."""
    if obj.get("type") != "group" or "c_type" not in obj:
        return None
    from . import registry  # lazy: registry imports elements, which imports base
    return registry if registry.is_component_type(obj["c_type"]) else None

# --- Transformations ---------------------------------------------------------


def translate(obj_or_list, dx, dy):
    """Return a translated copy of an object or a list of objects.

    Components (groups with a known ``c_type``) are moved through their
    anchor parameters (``cx/cy``, ``ax/ay`` ...) and regenerated, so their
    ``c_params`` stay consistent with the drawing. The input is not modified.

    Args:
        obj_or_list: One object dict, or a list/tuple of them.
        dx, dy: Offset in sketch units.

    Returns:
        A new object (if a dict was given) or a new list.

    Example:
        >>> translate(make_line(0, 0, 1, 0), 2, 3)["y"]
        [3.0, 3.0]
    """
    objs = _as_list(obj_or_list)
    out = []
    for obj in objs:
        reg = _known_component(obj)
        if reg is not None:
            out.append(reg.translate_component(obj, dx, dy))
            continue
        o = _copy(obj)
        if o["type"] == "line":
            o["x"] = [o["x"][0] + dx, o["x"][1] + dx]
            o["y"] = [o["y"][0] + dy, o["y"][1] + dy]
        elif o["type"] == "circle":
            o["x"] += dx
            o["y"] += dy
        elif o["type"] in ("polygon", "polyline"):
            o["points"] = [(x + dx, y + dy) for x, y in o["points"]]
        elif o["type"] in ("arc", "ellipse"):
            o["x"] += dx
            o["y"] += dy
        elif o["type"] == "text":
            o["x"] += dx
            o["y"] += dy
        elif o["type"] == "group":
            o["objects"] = translate(o["objects"], dx, dy)
        out.append(o)
    return out if isinstance(obj_or_list, (list, tuple)) else out[0]


def rotate(obj_or_list, cx, cy, angle_deg, ignore_text=False):
    """Return a copy rotated by ``angle_deg`` (CCW) about (cx, cy).

    Texts move with the rotation and their ``rotation`` grows by the angle,
    unless ``ignore_text`` is True (then they keep their orientation) - this
    now also applies inside nested groups. Components of a known ``c_type``
    are rotated through their parameters (anchors and rotation parameter)
    and regenerated. Circular arcs get the angle added to ``theta1/theta2``,
    elliptical arcs to ``angle``.

    Args:
        obj_or_list: One object dict, or a list/tuple of them.
        cx, cy: Pivot in sketch units.
        angle_deg: Rotation angle in degrees, counter-clockwise positive.
        ignore_text: Keep text orientation (default False).

    Returns:
        A new object or a new list.

    Example:
        >>> [round(v, 9) for v in rotate(make_line(0, 0, 1, 0), 0, 0, 90)["y"]]
        [0.0, 1.0]
    """
    objs = _as_list(obj_or_list)
    out = []
    ang = radians(angle_deg)
    ca, sa = cos(ang), sin(ang)

    def _rot(x, y):
        dx, dy = x - cx, y - cy
        return cx + dx*ca - dy*sa, cy + dx*sa + dy*ca

    for obj in objs:
        reg = _known_component(obj)
        if reg is not None:
            out.append(reg.rotate_component(obj, angle_deg, cx, cy))
            continue
        o = _copy(obj)
        if o["type"] == "line":
            x0, y0 = _rot(o["x"][0], o["y"][0])
            x1, y1 = _rot(o["x"][1], o["y"][1])
            o["x"] = [x0, x1]
            o["y"] = [y0, y1]
        elif o["type"] == "circle":
            x, y = _rot(o["x"], o["y"])
            o["x"], o["y"] = x, y
        elif o["type"] in ("polygon", "polyline"):
            o["points"] = [_rot(x, y) for x, y in o["points"]]
        elif o["type"] == "arc":
            o["x"], o["y"] = _rot(o["x"], o["y"])
            if abs(o.get("width", 0.0) - o.get("height", 0.0)) <= 1e-12 * max(1.0, abs(o.get("width", 0.0))):
                o["theta1"] += angle_deg
                o["theta2"] += angle_deg
            else:  # elliptical arc: rotate the ellipse itself
                o["angle"] = o.get("angle", 0.0) + angle_deg
        elif o["type"] == "ellipse":
            o["x"], o["y"] = _rot(o["x"], o["y"])
            o["angle"] = o.get("angle", 0.0) + angle_deg
        elif o["type"] == "text":
            o["x"], o["y"] = _rot(o["x"], o["y"])
            if not ignore_text:
                o["rotation"] = o.get("rotation", 0.0) + angle_deg
        elif o["type"] == "group":
            o["objects"] = rotate(o["objects"], cx, cy, angle_deg, ignore_text=ignore_text)
        out.append(o)
    return out if isinstance(obj_or_list, (list, tuple)) else out[0]


def scale(obj_or_list, cx, cy, factor, scale_linewidth=False):
    """Return a copy scaled by ``factor`` relative to (cx, cy).

    Texts move and their ``fontsize`` is scaled (a missing ``fontsize`` is
    taken as 20, the renderers' default). Line widths are scaled only if
    ``scale_linewidth`` is True. A component (group with ``c_type``) cannot
    express every such scaling in its parameters (its line widths belong to
    its size), so its scaled copy is returned as a plain group
    (``c_type``/``c_params`` removed). To scale a component as a component,
    line widths included, use ``registry.scale_component`` or the ``scale``
    operation of a ``SketchDocument``.

    Args:
        obj_or_list: One object dict, or a list/tuple of them.
        cx, cy: Centre of scaling in sketch units.
        factor: Scale factor (dimensionless).
        scale_linewidth: Also multiply line widths ``lw`` (default False).

    Returns:
        A new object or a new list.

    Example:
        >>> scale(make_circle(1, 0, 1), 0, 0, 2)["r"]
        2.0
    """
    objs = _as_list(obj_or_list)
    out = []

    for obj in objs:
        o = _copy(obj)
        if o["type"] == "line":
            o["x"] = [cx + (x - cx)*factor for x in o["x"]]
            o["y"] = [cy + (y - cy)*factor for y in o["y"]]
            if scale_linewidth:
                o["lw"] = o.get("lw", 1.0) * factor
        elif o["type"] == "circle":
            o["x"] = cx + (o["x"] - cx)*factor
            o["y"] = cy + (o["y"] - cy)*factor
            o["r"] *= factor
            if scale_linewidth:
                o["lw"] = o.get("lw", 1.0) * factor
        elif o["type"] in ("polygon", "polyline"):
            o["points"] = [(cx + (x - cx)*factor, cy + (y - cy)*factor) for x, y in o["points"]]
            if scale_linewidth:
                o["lw"] = o.get("lw", 1.0) * factor
        elif o["type"] == "arc":
            o["x"], o["y"] = (cx + (o["x"] - cx)*factor, cy + (o["y"] - cy)*factor)
            o["width"], o["height"] = (o["width"] * factor, o["height"] * factor)
            if scale_linewidth:
                o["lw"] = o.get("lw", 1.0) * factor
        elif o["type"] == "ellipse":
            o["x"], o["y"] = (cx + (o["x"] - cx)*factor, cy + (o["y"] - cy)*factor)
            o["rx"], o["ry"] = (o["rx"] * factor, o["ry"] * factor)
            if scale_linewidth:
                o["lw"] = o.get("lw", 1.0) * factor
        elif o["type"] == "text":
            o["x"] = cx + (o["x"] - cx)*factor
            o["y"] = cy + (o["y"] - cy)*factor
            o["fontsize"] = o.get("fontsize", 20) * factor
        elif o["type"] == "group":
            o["objects"] = scale(o["objects"], cx, cy, factor, scale_linewidth)
            o.pop("c_type", None)
            o.pop("c_params", None)
        out.append(o)
    return out if isinstance(obj_or_list, (list, tuple)) else out[0]
