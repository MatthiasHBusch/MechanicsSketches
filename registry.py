"""Registry: the single source of truth about every element and primitive.

Pure Python (no Qt). The editor builds its library dock and property forms
from it, the MCP server exposes :func:`catalogue` to an LLM, and
:mod:`MechanicsSketches.document` / :mod:`MechanicsSketches.codegen` use it
to validate, create, regenerate, move and rotate objects.

Vocabulary:

* *element* / *component*: a mechanical symbol made by a ``make_<name>`` /
  ``add_<name>`` pair in ``elements.py``; stored in a sketch as a group
  ``{"type": "group", "name", "objects", "c_type": <name>, "c_params": {...}}``.
* *primitive*: ``line``, ``circle``, ``arc``, ``polygon``, ``polyline``,
  ``ellipse``, ``text`` (and ``rectangle``, which creates a ``polygon``).
  Their parameters are the stored dict keys (``lw``, ``l``, ``edgecolor`` ...);
  for a line the virtual parameters ``x0, y0, x1, y1`` stand for
  ``x[0], y[0], x[1], y[1]``.
* *plain group*: a group without ``c_type``; it has no parameters.

Uniform access for GUI and MCP (no special cases needed)::

    get_params(obj) -> dict            # parameters of any component or primitive
    set_params(obj, {"angle_deg": 90}) -> new object (validated, regenerated)

Example:
    >>> from MechanicsSketches import registry
    >>> spec = registry.get_spec("force")
    >>> spec.label_de, spec.anchors, spec.rotation_param
    ('Kraft', (('cx', 'cy'),), 'angle_deg')
    >>> obj = registry.create("force", cx=150, cy=0, scale_factor=30, annotation="$F$")
    >>> obj["c_type"], obj["c_params"]["angle_deg"]
    ('force', 0.0)
"""

import copy
import dataclasses
import difflib
import inspect
import math
import re
from dataclasses import dataclass, field

from . import base as _base
from . import elements as _el
from . import handles as _handles
from .expressions import to_serialisable, validate_expr

__all__ = [
    "ParamSpec", "ElementSpec", "UnknownElementError", "KINDS", "GROUPS", "CATEGORIES",
    "element_names", "get_spec", "spec_for", "is_component_type", "object_kind", "catalogue",
    "create", "regenerate", "validate_params", "get_params", "set_params", "default_name",
    "translate_component", "rotate_component", "scale_component", "scale_params",
    "anchor_points", "connection_points", "reference_point", "direction", "handles", "drag_handle", "PRIMITIVE_TYPES",
]

#: Parameter kinds (how a value is edited and validated).
KINDS = ("float", "int", "bool", "str", "text", "choice", "color", "linestyle", "points", "expr")
#: Sections of a property form.
GROUPS = ("Geometry", "Annotation", "Style", "Advanced")
#: Library categories in display order.
CATEGORIES = ("Supports", "Members", "Joints", "Loads", "Internal forces & stresses",
              "Springs & dampers", "Machine elements", "Cross-sections",
              "Dimensions & annotation", "Primitives")
#: Stored ``type`` values of primitives.
PRIMITIVE_TYPES = ("line", "circle", "arc", "polygon", "polyline", "ellipse", "text")

_LINESTYLES = ("solid", "dashed", "dotted", "dashdot")

# CSS/SVG colour names understood by Qt (QColor) and matplotlib.
_COLOR_NAMES = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet
brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue
darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange
darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise
darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia
gainsboro ghostwhite gold goldenrod gray grey green greenyellow honeydew hotpink indianred indigo
ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue
lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon
mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin
navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen
paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red
rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue
slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white
whitesmoke yellow yellowgreen transparent none
""".split())
_HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


class UnknownElementError(KeyError):
    """Raised by :func:`get_spec` for an unknown element or primitive name."""

    def __str__(self):  # KeyError would show the message in quotes
        return str(self.args[0]) if self.args else ""


# =============================================================================
# Spec classes
# =============================================================================

@dataclass(frozen=True)
class ParamSpec:
    """Description of one parameter of an element or primitive.

    Attributes:
        name: Parameter name (= ``make_*`` keyword for components, stored dict
            key for primitives, ``x0/y0/x1/y1`` for line end points).
        kind: One of :data:`KINDS`: ``float``, ``int``, ``bool``, ``str``
            (plain), ``text`` (label, LaTeX allowed), ``choice`` (one of
            ``choices``), ``color`` (CSS name or ``#rrggbb``; ``"none"`` = no
            fill), ``linestyle`` ("solid", "dashed", "dotted", "dashdot" or a
            dash list in units of the line width), ``points`` (list of (x, y)),
            ``expr`` (function of t in [0, 1]: number, list of values or
            expression string, see ``expressions.py``).
        default: Default value (from the ``make_*`` signature).
        doc: One sentence including the unit.
        required: True if the parameter has no default.
        optional: True if None is allowed; ``none_means`` says what None does.
        none_means: Meaning of None (e.g. "0.8 * scale_factor").
        choices: Allowed values of a ``choice``.
        min, max: Inclusive numeric bounds (None = unbounded);
            ``min_exclusive`` makes ``min`` exclusive.
        step: Suggested spin-box step.
        role: Semantic role for editors: ``x``, ``y``, ``angle``, ``scale``,
            ``length``, ``annotation``, ``fontsize``, ``offset``, ``color``,
            ``style``, ``layer``, ``count``, ``shape`` or "".
        scaling: What a uniform scaling of the element does to the value:
            ``"position"`` (a coordinate: moves with the pivot), ``"length"``
            (in sketch units: multiplied by the factor - ``scale_factor``,
            absolute lengths, label offsets, absolute font sizes and line
            widths) or ``""`` (unchanged: angles, counts, multiples of
            ``scale_factor``, fractions, styles). See :func:`scale_params`.
        group: Property-form section, one of :data:`GROUPS`.
        label: Short English label for a property form, e.g. "Angle (°)"
            (every parameter has one; see :data:`PARAM_LABELS`).
        label_de: Short German label in textbook terms, e.g. "Winkel (°)".
        arg: Name of the ``make_*`` argument when it differs from ``name``
            (primitives: ``lw`` -> ``linewidth``, ``l`` -> ``layer`` ...).
    """

    name: str
    kind: str
    default: object = None
    doc: str = ""
    required: bool = False
    optional: bool = False
    none_means: str = ""
    choices: tuple = ()
    min: object = None
    max: object = None
    min_exclusive: bool = False
    step: object = None
    role: str = ""
    group: str = "Geometry"
    label: str = ""
    arg: str = ""
    label_de: str = ""
    scaling: str = ""

    def label_for(self, language="en"):
        """The form label in ``language`` ("de" or "en"); the name if none is set.

        Example:
            >>> get_spec("force").param("angle_deg").label_for("de")
            'Richtung (°)'
        """
        text = self.label_de if language == "de" else self.label
        return text or self.label or self.name

    def to_dict(self, compact=True):
        """JSON-serialisable description; ``compact`` omits empty fields and editor-only keys.

        Example:
            >>> get_spec("force").param("angle_deg").to_dict()["kind"]
            'float'
        """
        d = {"name": self.name, "kind": self.kind}
        if self.required:
            d["required"] = True
        else:
            d["default"] = _jsonable(self.default)
        d["doc"] = self.doc
        if self.optional:
            d["none"] = self.none_means or "allowed"
        if self.choices:
            d["choices"] = list(self.choices)
        if self.min is not None:
            d["gt" if self.min_exclusive else "min"] = self.min
        if self.max is not None:
            d["max"] = self.max
        if not compact:
            d.update(role=self.role, group=self.group, label=self.label or self.name,
                     label_de=self.label_de or self.label or self.name,
                     step=self.step, arg=self.arg or self.name, scaling=self.scaling)
        return d

    def check(self, value):
        """Validate and normalise one value.

        Returns:
            ``(normalised_value, problem)`` where ``problem`` is None or a
            message naming the parameter and the allowed values.

        Example:
            >>> get_spec("force").param("scale_factor").check(-1)[1]
            'scale_factor: -1 is too small (must be > 0)'
        """
        n = self.name
        if value is None:
            if self.optional:
                return None, None
            return value, f"{n}: None is not allowed ({_kind_text(self)})"
        k = self.kind
        if k in ("float", "int"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return value, f"{n}: expected a number ({k}), got {_short_repr(value)}"
            if not math.isfinite(value):
                return value, f"{n}: {value!r} is not a finite number"
            if k == "int":
                if isinstance(value, float):
                    if not value.is_integer():
                        return value, f"{n}: expected an integer, got {value!r}"
                    value = int(value)
            if self.min is not None:
                if value < self.min or (self.min_exclusive and value == self.min):
                    op = ">" if self.min_exclusive else ">="
                    return value, f"{n}: {value!r} is too small (must be {op} {self.min})"
            if self.max is not None and value > self.max:
                return value, f"{n}: {value!r} is too large (must be <= {self.max})"
            return value, None
        if k == "bool":
            if isinstance(value, bool):
                return value, None
            if isinstance(value, int) and value in (0, 1):
                return bool(value), None
            return value, f"{n}: expected true or false, got {_short_repr(value)}"
        if k in ("str", "text"):
            if isinstance(value, str):
                return value, None
            return value, f"{n}: expected a string, got {_short_repr(value)}"
        if k == "choice":
            if value in self.choices:
                return value, None
            close = difflib.get_close_matches(str(value), [str(c) for c in self.choices], 1)
            hint = f" (did you mean {close[0]!r}?)" if close else ""
            return value, (f"{n}: {value!r} is not allowed{hint}; choose one of "
                           f"{', '.join(repr(c) for c in self.choices)}")
        if k == "color":
            if not isinstance(value, str) or not value.strip():
                return value, f"{n}: expected a colour string such as 'black' or '#cc0000'"
            if _HEX_COLOR.match(value) or value.lower() in _COLOR_NAMES:
                return value, None
            close = difflib.get_close_matches(value.lower(), sorted(_COLOR_NAMES), 1)
            hint = f" (did you mean {close[0]!r}?)" if close else ""
            return value, (f"{n}: unknown colour {value!r}{hint}; use a CSS colour name, "
                           f"'#rrggbb' or 'none'")
        if k == "linestyle":
            if isinstance(value, str):
                value = _base.LINESTYLE_ALIASES.get(value, value)     # "--" -> "dashed" ...
                if value in _LINESTYLES:
                    return value, None
                close = difflib.get_close_matches(value, _LINESTYLES, 1)
                hint = f" (did you mean {close[0]!r}?)" if close else ""
                return value, (f"{n}: unknown linestyle {value!r}{hint}; use one of "
                               f"{', '.join(_LINESTYLES)} or a dash list like [6, 4]")
            if isinstance(value, (list, tuple)) and len(value) >= 2 and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in value):
                return list(value), None
            return value, (f"{n}: a dash pattern must be a list of at least two positive numbers "
                           f"(on, off, ...), got {_short_repr(value)}")
        if k == "points":
            if not isinstance(value, (list, tuple)) or not value:
                return value, f"{n}: expected a non-empty list of [x, y] points"
            pts = []
            for i, p in enumerate(value):
                if (not isinstance(p, (list, tuple)) or len(p) != 2 or any(
                        isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c)
                        for c in p)):
                    return value, f"{n}: point {i} must be [x, y] with two finite numbers, got {_short_repr(p)}"
                pts.append((float(p[0]), float(p[1])))
            return pts, None
        if k == "expr":
            try:
                validate_expr(value, n, allow_none=self.optional)
                return to_serialisable(value), None
            except ValueError as exc:
                return value, str(exc) if str(exc).startswith(n) else f"{n}: {exc}"
        return value, f"{n}: unknown parameter kind {k!r}"  # pragma: no cover


@dataclass(frozen=True)
class ElementSpec:
    """Description of one element (component) or primitive.

    Attributes:
        name: ``c_type`` of a component, or primitive name (``line`` ...).
        kind: ``"component"`` or ``"primitive"``.
        label_en, label_de: Display names, e.g. "Pinned support" / "Festlager".
        category: One of :data:`CATEGORIES`.
        summary: One line describing the element and its orientation at angle 0.
        params: Tuple of :class:`ParamSpec` in ``make_*`` signature order.
        anchors: Pairs of (x-param, y-param) that are points of the element.
            Moving an element translates every anchor; one anchor = placement by
            one click, two anchors = two clicks (start, end); each anchor can be
            a drag handle. Polygons/polylines use their ``points`` parameter.
        rotation: Parameters that receive a rotation angle (degrees) when the
            element is rotated; empty if the symbol is rotation-invariant or its
            direction follows the anchors.
        make: The ``make_*`` callable (returns a primitive list or dict).
        add: The ``add_*`` callable (components) or None.
        make_name, add_name: Public function names, for code generation.
        stored_type: For primitives the stored ``type`` (``rectangle`` -> ``polygon``).
        in_library: False hides the entry from the editor's library and Insert
            menu. It stays fully usable everywhere else: scripts, files, the
            code panel, agents, :func:`create`, :func:`catalogue`.
        superseded_by: Name of the element that stands for a hidden one in the
            library ("" = none); searching the library for the hidden
            element's names finds it.
    """

    name: str
    kind: str
    label_en: str
    label_de: str
    category: str
    summary: str
    params: tuple
    anchors: tuple = ()
    rotation: tuple = ()
    make: object = None
    add: object = None
    make_name: str = ""
    add_name: str = ""
    stored_type: str = ""
    in_library: bool = True
    superseded_by: str = ""
    _index: dict = field(default_factory=dict, compare=False, repr=False)

    def param(self, name):
        """Return the :class:`ParamSpec` called ``name``.

        Raises:
            KeyError: Unknown parameter; the message names the closest one.
        """
        if not self._index:
            self._index.update({p.name: p for p in self.params})
        try:
            return self._index[name]
        except KeyError:
            raise KeyError(_unknown_param_msg(self, name)) from None

    @property
    def param_names(self):
        """Parameter names in signature order."""
        return [p.name for p in self.params]

    @property
    def rotation_param(self):
        """The (first) rotation parameter, or None - for a rotate handle."""
        return self.rotation[0] if self.rotation else None

    @property
    def placement(self):
        """How an editor places it: ``"point"``, ``"two_points"`` or ``"points"``."""
        if len(self.anchors) >= 2:
            return "two_points"
        if self.anchors:
            return "point"
        return "points"

    def defaults(self):
        """Dict of all parameters with their defaults (required ones as None)."""
        return {p.name: copy.deepcopy(p.default) for p in self.params}

    def to_dict(self, compact=True):
        """JSON-serialisable description (see :func:`catalogue`)."""
        d = {"name": self.name, "kind": self.kind, "label_en": self.label_en,
             "label_de": self.label_de, "category": self.category, "summary": self.summary}
        if self.kind == "component":
            d["python"] = f"{self.add_name}(sketch, ...)"
        else:
            d["python"] = f"add_to_sketch(sketch, {self.make_name}(...))"
            if self.stored_type and self.stored_type != self.name:
                d["stored_as"] = self.stored_type
        d["anchors"] = [list(a) for a in self.anchors]
        if self.rotation:
            d["rotation"] = list(self.rotation)
        if not compact:
            d.update(in_library=self.in_library, superseded_by=self.superseded_by)
        d["params"] = [p.to_dict(compact) for p in self.params]
        return d


def _jsonable(v):
    if isinstance(v, tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def _short_repr(v, limit=60):
    r = repr(v)
    return r if len(r) <= limit else r[:limit - 3] + "..."


def _kind_text(p):
    if p.kind == "choice":
        return "one of " + ", ".join(repr(c) for c in p.choices)
    return {"float": "a number", "int": "an integer", "bool": "true or false", "str": "a string",
            "text": "a string", "color": "a colour", "linestyle": "a linestyle",
            "points": "a list of points", "expr": "a number, list or expression"}.get(p.kind, p.kind)


def _closest(name, candidates, n=1, cutoff=0.5):
    """Closest candidates, case-insensitive (an exact case-insensitive match wins)."""
    low = {str(c).lower(): c for c in candidates}
    key = str(name).lower()
    if key in low:
        return [low[key]]
    return [low[m] for m in difflib.get_close_matches(key, list(low), n, cutoff=cutoff)]


def _unknown_param_msg(spec, name):
    close = _closest(name, spec.param_names)
    hint = f" (did you mean {close[0]!r}?)" if close else ""
    return (f"unknown parameter {name!r} for {spec.name}{hint}; valid parameters: "
            f"{', '.join(spec.param_names)}")


# =============================================================================
# Common parameter documentation (components)
# =============================================================================

_SF_DOC = ("Size of the symbol (line width 0.05*scale_factor, arrow heads, hatching, label "
           "size); coordinates and explicit lengths are not scaled. Typical 0.3*S..1*S with S = 30.")

COMMON = {
    "cx": dict(kind="float", role="x", doc="x of the reference point (sketch units)."),
    "cy": dict(kind="float", role="y", doc="y of the reference point (sketch units)."),
    "ax": dict(kind="float", role="x", doc="x of start point A (sketch units)."),
    "ay": dict(kind="float", role="y", doc="y of start point A (sketch units)."),
    "bx": dict(kind="float", role="x", doc="x of end point B (sketch units)."),
    "by": dict(kind="float", role="y", doc="y of end point B (sketch units)."),
    "x0": dict(kind="float", role="x", doc="x of the start point (sketch units)."),
    "y0": dict(kind="float", role="y", doc="y of the start point (sketch units)."),
    "x1": dict(kind="float", role="x", doc="x of the end point (sketch units)."),
    "y1": dict(kind="float", role="y", doc="y of the end point (sketch units)."),
    "angle_deg": dict(kind="float", role="angle", step=15,
                      doc="Rotation in degrees, counter-clockwise."),
    "scale_factor": dict(kind="float", role="scale", min=0, min_exclusive=True, step=1,
                         doc=_SF_DOC),
    "length": dict(kind="float", role="length", min=0, doc="Length in sketch units."),
    "annotation": dict(kind="text", role="annotation", group="Annotation",
                       doc="Label text, LaTeX allowed (e.g. '$F$'); '' = no label."),
    "fontsize_scale": dict(kind="float", role="fontsize", group="Annotation", min=0,
                           min_exclusive=True, step=0.1,
                           doc="Label height relative to scale_factor (height = fontsize_scale * "
                               "scale_factor sketch units)."),
    "fontsize": dict(kind="float", role="fontsize", group="Annotation", min=0,
                     min_exclusive=True, none_means="use fontsize_scale",
                     doc="Absolute label height in sketch units, independent of scale_factor; "
                         "None = use fontsize_scale."),
    "offsetx": dict(kind="float", role="offset", group="Annotation",
                    doc="Shift of the label in x (sketch units)."),
    "offsety": dict(kind="float", role="offset", group="Annotation",
                    doc="Shift of the label in y (sketch units)."),
    "rotate_annotation": dict(kind="float", role="angle", group="Annotation", step=15,
                              doc="Absolute rotation of the label in degrees (0 = upright)."),
    "color": dict(kind="color", role="color", group="Style",
                  doc="Colour of lines, filled arrow heads and label (CSS name or '#rrggbb')."),
    "linewidth_scale": dict(kind="float", role="scale", group="Style", min=0, min_exclusive=True,
                            step=0.1, doc="Factor on all line widths (1 = standard "
                                          "0.05*scale_factor)."),
    "facecolor": dict(kind="color", role="color", group="Style",
                      doc="Fill colour (CSS name or '#rrggbb'; 'none' = no fill)."),
    "linestyle": dict(kind="linestyle", role="style", group="Style",
                      doc="Line style: 'solid', 'dashed', 'dotted', 'dashdot' or a dash list "
                          "[on, off, ...] in units of the line width."),
    "hatching": dict(kind="bool", role="style", group="Style",
                     doc="Draw the 45-degree hatching strokes."),
    "tip_at_surface": dict(kind="bool", group="Geometry",
                           doc="True: arrow tip(s) touch the application point/line; "
                               "False: small gap of 0.5*scale_factor (for beams)."),
}


# =============================================================================
# Element table
# =============================================================================

_SPECS = {}          # name -> ElementSpec (components and primitives)
_ORDER = []          # display order


def _default_scaling(name, role, anchor_names):
    """``ParamSpec.scaling`` where the table does not say it: anchors are positions; the
    symbol size, lengths, offsets and absolute font sizes are in sketch units."""
    if name in anchor_names:
        return "position"
    return "length" if name in ("scale_factor", "fontsize") or role in ("length", "offset") else ""


def _component(name, label_en, label_de, category, summary, anchors=(("cx", "cy"),),
               rotation=("angle_deg",), params=None, superseded_by=""):
    """Register the component ``name`` built from make_<name>/add_<name> signatures.

    ``superseded_by`` names the element that replaces this one in the editor's
    library; the entry is then hidden there (and only there).
    """
    make = getattr(_el, f"make_{name}")
    add = getattr(_el, f"add_{name}")
    overrides = params or {}
    unknown = set(overrides) - set(inspect.signature(make).parameters)
    if unknown:
        raise RuntimeError(f"registry: overrides for unknown parameters of {name}: {unknown}")
    specs = []
    anchor_names = {n for pair in anchors for n in pair}
    for pname, p in inspect.signature(make).parameters.items():
        info = dict(COMMON.get(pname, {}))
        info.update(overrides.get(pname, {}))
        if "kind" not in info or "doc" not in info:
            raise RuntimeError(f"registry: parameter {pname!r} of make_{name} has no kind/doc; "
                               f"add it to COMMON or to the overrides of {name!r}")
        required = p.default is inspect.Parameter.empty
        default = None if required else p.default
        optional = info.pop("optional", default is None and not required)
        info.setdefault("scaling", _default_scaling(pname, info.get("role", ""), anchor_names))
        if info.get("kind") == "choice" and not info.get("choices"):
            raise RuntimeError(f"registry: choice parameter {pname!r} of {name} has no choices")
        specs.append(ParamSpec(name=pname, default=default, required=required, optional=optional,
                               **info))
    for ax_, ay_ in anchors:
        assert ax_ in [s.name for s in specs] and ay_ in [s.name for s in specs], (name, ax_, ay_)
    for r in rotation:
        assert r in [s.name for s in specs], (name, r)
    spec = ElementSpec(name=name, kind="component", label_en=label_en, label_de=label_de,
                       category=category, summary=summary, params=tuple(specs),
                       anchors=tuple(tuple(a) for a in anchors), rotation=tuple(rotation),
                       make=make, add=add, make_name=make.__name__, add_name=add.__name__,
                       in_library=not superseded_by, superseded_by=superseded_by)
    _SPECS[name] = spec
    _ORDER.append(name)


def _annot(lx="", **extra):
    """Overrides shared by elements whose label position is described by ``lx``."""
    d = {"annotation": dict(doc=f"Label text, LaTeX allowed (e.g. '$A$'); '' = no label. {lx}".strip())}
    d.update(extra)
    return d


_TWO = (("ax", "ay"), ("bx", "by"))
_SF_MEMBER = ("Thickness of the member symbol (and size of its label); its length follows A "
              "and B. Typical 0.3*S..1*S with S = 30.")

# --- Supports ---------------------------------------------------------------------
_component("pinned_support", "Pinned support", "Festlager", "Supports",
           "Triangle with hinge circle and hatched ground; (cx, cy) = hinge point; angle 0 = "
           "below a horizontal beam.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = support below the "
                                          "beam (triangle pointing up)."),
                       hatching=dict(doc="Draw the ground hatching strokes under the baseline."),
                       **_annot("Placed left of the triangle.")))
_component("roller_support", "Roller support", "Loslager", "Supports",
           "Pinned support with sliding gap above the ground; (cx, cy) = hinge point; angle 0 = "
           "below a horizontal beam.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = support below the "
                                          "beam (triangle pointing up)."),
                       hatching=dict(doc="Draw the ground hatching strokes under the baseline."),
                       **_annot("Placed left of the triangle.")))
_component("fixed_support", "Fixed support", "Einspannung", "Supports",
           "Clamped wall with hatching; with length and angle also any free-standing ground or "
           "wall; (cx, cy) = where the beam meets the wall (its centre); angle 0 = vertical wall, "
           "hatching on the left, beam to the right.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = vertical wall with "
                                          "hatching on the left (beam to the right), 90 = "
                                          "horizontal wall with hatching below."),
                       length=dict(kind="float", min=0, min_exclusive=True, step=0.1, scaling="",
                                   doc="Wall length as a multiple of 2.5*scale_factor "
                                       "(dimensionless, default 1)."),
                       abs_length=dict(kind="float", role="length", min=0, min_exclusive=True,
                                       none_means="use length",
                                       doc="Absolute wall length in sketch units (independent "
                                           "of scale_factor); None = use length."),
                       side=dict(kind="choice", choices=("left", "right"),
                                 doc="Side of the wall material at angle 0: 'left' or 'right' "
                                     "(mirrored hatching)."),
                       **_annot("Placed above the wall.")))
_component("sleeve_support", "Sliding sleeve", "Verschiebehülse", "Supports",
           "Moment-only support: pi-shaped sleeve plus wall; (cx, cy) = beam end; angle 0 = "
           "support on the left, beam to the right.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = support on the left of "
                                          "(cx, cy), beam to the right."),
                       **_annot("Placed above the wall.")))
# The two hatchings are a fixed support with abs_length, angle_deg and side; the editor offers
# only that one. They stay for the scripts and files that use them.
_component("ground_hatching", "Ground hatching", "Bodenschraffur", "Supports",
           "Free-standing baseline with 45-degree hatching (ground); (cx, cy) = centre of the "
           "baseline; angle 0 = horizontal, hatching below.", superseded_by="fixed_support",
           params=dict(length=dict(doc="Baseline length in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees, CCW; 0 = horizontal baseline."),
                       up=dict(kind="bool", doc="True: hatching above the line (ceiling).")))
_component("wall_hatching", "Wall hatching", "Wandschraffur", "Supports",
           "Free-standing vertical baseline with hatching (wall); (cx, cy) = centre; angle 0 = "
           "vertical, hatching on the left.", superseded_by="fixed_support",
           params=dict(length=dict(doc="Baseline length in sketch units."),
                       angle_deg=dict(doc="Additional rotation in degrees, CCW; 0 = vertical."),
                       side=dict(kind="choice", choices=("left", "right"),
                                 doc="Side of the wall material: 'left' or 'right'.")))

# --- Members ------------------------------------------------------------------------
_component("beam", "Beam", "Balken", "Members",
           "Rectangular beam from A to B; thickness 0.8*scale_factor or 'height'.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc=_SF_MEMBER),
                       height=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="0.8 * scale_factor",
                                   doc="Beam height across its axis in sketch units; None = "
                                       "0.8*scale_factor."),
                       fibre=dict(kind="choice", choices=("none", "bottom", "top"), group="Style",
                                  doc="Dashed reference fibre (gestrichelte Faser): 'none', "
                                      "'bottom' (right of the direction A->B) or 'top'."),
                       **_annot("Placed at mid-span on the 'top' side (left of A->B).")))
_component("truss", "Truss member", "Stab", "Members",
           "Thick line from A to B (Dehnstab / Fachwerkstab); line width = scale_factor.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Line width of the member in sketch units (typical "
                                             "0.06*S..0.1*S with S = 30); also sizes the label."),
                       **_annot("Placed at mid-length, left of A->B.")))

# --- Joints ---------------------------------------------------------------------------
_component("hinge", "Hinge", "Gelenk", "Joints",
           "Small white circle (radius 0.4*scale_factor) at an internal hinge; (cx, cy) = centre.",
           rotation=(), params=_annot("Placed to the upper right."))

# --- Loads ------------------------------------------------------------------------------
_component("arrow", "Arrow", "Pfeil", "Loads",
           "General straight arrow with filled head(s); (cx, cy) = tail; angle 0 = pointing "
           "right.",
           params=dict(length=dict(doc="Shaft length in sketch units (the head is added "
                                       "beyond it)."),
                       angle_deg=dict(doc="Direction in degrees, CCW; 0 = right, 90 = up."),
                       heads=dict(kind="choice", choices=("end", "start", "both", "none"),
                                  doc="Arrow heads: 'end', 'start', 'both' or 'none'."),
                       head_scale=dict(kind="float", min=0, min_exclusive=True, step=0.1,
                                       group="Style", doc="Size factor of the arrow head(s)."),
                       **_annot("Placed beyond the tip.")))
_FORCE_ANGLE = dict(doc="Direction in degrees, CCW; 0 = pointing down, 90 = right, 180 = up, "
                        "-90 = left.")
_component("force", "Force", "Kraft", "Loads",
           "Force arrow pointing at (cx, cy) (hollow head, tip near the point); angle 0 = "
           "pointing down.",
           params=dict(angle_deg=_FORCE_ANGLE,
                       arrow_length=dict(kind="float", min=0, min_exclusive=True, step=0.5,
                                         doc="Total arrow length in units of "
                                             "scale_factor."),
                       **_annot("Placed beyond the tail end.")))
_component("force_pull", "Pulling force", "Zugkraft", "Loads",
           "Force arrow starting at (cx, cy) and pointing away from it (tension); angle 0 = "
           "pulling down.",
           params=dict(angle_deg=dict(doc="Pull direction in degrees, CCW; 0 = down, 90 = right, "
                                          "180 = up."),
                       arrow_length=dict(kind="float", min=0, min_exclusive=True, step=0.5,
                                         doc="Total arrow length in units of "
                                             "scale_factor."),
                       **_annot("Placed beyond the arrow head.")))
_component("force_normal", "Force normal to plane", "Kraft senkrecht zur Ebene", "Loads",
           "Circle with dot (out of the plane) or cross (into the plane); (cx, cy) = centre.",
           rotation=(),
           params=dict(inward=dict(kind="bool", doc="True: into the plane (cross); False: out "
                                                    "of the plane (dot)."),
                       **_annot("Placed to the right.")))
_component("moment", "Moment", "Moment", "Loads",
           "Curved moment arrow around (cx, cy), radius 2*scale_factor; angle 0 = arc on the "
           "right, clockwise.",
           params=dict(angle_deg=dict(doc="Rotation of the arc in degrees, CCW; 0 = arc on the "
                                          "right of the centre."),
                       sense=dict(kind="choice", choices=("cw", "ccw"),
                                  doc="Turning sense: 'cw' (clockwise) or 'ccw'."),
                       radius=dict(kind="float", min=0.5, step=0.25,
                                   doc="Arc radius in units of scale_factor (the head keeps its "
                                       "size)."),
                       **_annot("Placed above the arc.")))
_ARROW_LEN = dict(kind="float", min=1.6, step=0.5,
                  doc="Total arrow length (heads and shaft) in units of scale_factor.")
_component("moment_arrow", "Moment vector", "Momentenpfeil", "Loads",
           "Straight arrow with double head pointing at (cx, cy); angle 0 = pointing down.",
           params=dict(angle_deg=_FORCE_ANGLE, arrow_length=_ARROW_LEN,
                       **_annot("Placed beyond the tail end.")))
_component("moment_arrow_pull", "Moment vector (pulling)", "Momentenpfeil (Zug)", "Loads",
           "Double-headed moment arrow starting at (cx, cy), pointing away; angle 0 = down.",
           params=dict(angle_deg=dict(doc="Direction in degrees, CCW; 0 = down, 90 = right."),
                       arrow_length=_ARROW_LEN, **_annot("Placed beyond the heads.")))
_DIST = dict(kind="expr", none_means="0.5 (uniform)",
             doc="Load profile f(t), t = 0..1 along the span: number, list of values (piecewise "
                 "linear) or expression in t like '1 - t'; arrow length = 2*|f|*2.1*scale_factor. "
                 "None = 0.5.")
_component("distributed_load", "Distributed load", "Streckenlast", "Loads",
           "Row of arrows with connecting line; (cx, cy) = centre of the loaded span; angle 0 = "
           "load above a horizontal beam. f > 0: arrows point away from the beam, f < 0: towards "
           "it (use -0.5 for a downward load).",
           params=dict(length=dict(doc="Loaded span in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees, CCW; 0 = horizontal span, load "
                                          "drawn above it."),
                       distribution=_DIST,
                       show_distribution_line=dict(kind="bool", group="Style",
                                                   doc="Draw the line through the arrow ends."),
                       n_arrows=dict(kind="int", role="count", min=2, none_means="automatic",
                                     doc="Number of arrows; None = about one per scale_factor "
                                         "of span."),
                       label_start=dict(kind="text", role="annotation", group="Annotation",
                                        doc="Value label at the start of the span (t = 0), e.g. "
                                            "'$q_0$' of a trapezoidal load; '' = none."),
                       label_end=dict(kind="text", role="annotation", group="Annotation",
                                      doc="Value label at the end of the span (t = 1), e.g. "
                                          "'$q_1$'; '' = none."),
                       **_annot("Placed above the highest point.")))
_component("shear_distributed_load", "Shear load", "Schubstreckenlast", "Loads",
           "Row of arrows parallel to the surface (tangential load); (cx, cy) = centre of the "
           "span; angle 0 = horizontal, f > 0 points right.",
           params=dict(length=dict(doc="Loaded span in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees, CCW; 0 = horizontal span."),
                       distribution=dict(_DIST, doc="Load profile f(t), t = 0..1: number, list or "
                                                    "expression in t; f > 0 points in +x. None = "
                                                    "0.5."),
                       show_distribution_line=dict(kind="bool", group="Style",
                                                   doc="Draw the profile line and end lines."),
                       n_arrows=dict(kind="int", role="count", min=2, none_means="automatic",
                                     doc="Number of arrows; None = about 0.7 per scale_factor "
                                         "of span."),
                       **_annot("Placed above the load.")))
_component("pressure", "Pressure symbol", "Druck", "Loads",
           "n radial arrows around a central label; (cx, cy) = centre.",
           params=dict(n=dict(kind="int", role="count", min=1, doc="Number of arrows."),
                       angle_deg=dict(doc="Rotation of the arrow ring in degrees."),
                       inward=dict(kind="bool", doc="True: arrows point to the centre."),
                       **_annot("Placed at the centre.")))

# --- Machine elements -----------------------------------------------------------------
_GEAR = dict(r_i=dict(kind="float", role="length", min=0, doc="Bore radius in sketch units."),
             r_a=dict(kind="float", role="length", min=0, min_exclusive=True,
                      doc="Pitch radius in sketch units (teeth extend around it)."),
             tooth_fraction=dict(kind="float", min=0, max=1, step=0.05,
                                 doc="Tooth height as a fraction of r_a (0 = no teeth)."),
             scale_factor=dict(doc="Line width (0.05*scale_factor) and hatching density; the "
                                   "radii are absolute."))
_component("gear_cut", "Gear (section)", "Zahnrad (Schnitt)", "Machine elements",
           "Gear cross-section: hatched body above and below the shaft; (cx, cy) = centre; "
           "angle 0 = axis horizontal.",
           params=dict(_GEAR, b=dict(kind="float", role="length", min=0, min_exclusive=True,
                                     doc="Gear width along the axis in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees; 0 = axis along x.")))
_component("gear_side", "Gear (side view)", "Zahnrad (Seitenansicht)", "Machine elements",
           "Gear seen along its axis: tooth polygon and bore; (cx, cy) = centre.",
           params=dict(_GEAR, n_teeth=dict(kind="int", role="count", min=3,
                                           doc="Number of teeth."),
                       angle_deg=dict(doc="Rotation of the gear in degrees.")))

# --- Dimensions & annotation ------------------------------------------------------------
_component("coordinate_system", "Coordinate system", "Koordinatensystem",
           "Dimensions & annotation",
           "Two axis arrows (and optional third axis dot/cross) at origin (cx, cy); angle 0 = ax1 "
           "right, ax2 up. Beam convention: angle -90 with ax1='$z$', ax2='$x$', ax3='$y$'.",
           params=dict(ax1=dict(kind="text", role="annotation", group="Annotation",
                                doc="Label of the first axis (points along angle_deg)."),
                       ax2=dict(kind="text", role="annotation", group="Annotation",
                                doc="Label of the second axis (angle_deg + 90)."),
                       ax3=dict(kind="text", role="annotation", group="Annotation",
                                doc="Label of the third axis (out of/into the plane); '' hides it."),
                       last_axis_out_of_image=dict(kind="bool",
                                                   doc="True: third axis out of the plane (dot); "
                                                       "False: into the plane (cross)."),
                       **{f"offset_ax{i}_{c}": dict(kind="float", role="offset", group="Annotation",
                                                    doc=f"Shift of the axis-{i} label in {c} "
                                                        f"(sketch units, unrotated frame).")
                          for i in (1, 2, 3) for c in ("x", "y")},
                       abs_length_ax1=dict(kind="float", role="length", min=0, min_exclusive=True,
                                           none_means="3*scale_factor",
                                           doc="Absolute length of axis 1 in sketch units; "
                                               "None = 3*scale_factor."),
                       abs_length_ax2=dict(kind="float", role="length", min=0, min_exclusive=True,
                                           none_means="3*scale_factor",
                                           doc="Absolute length of axis 2 in sketch units; "
                                               "None = 3*scale_factor.")))
_HELPER = dict(kind="float", role="length", doc="")
_component("dimension_arrow", "Dimension", "Bemaßung", "Dimensions & annotation",
           "Double-headed dimension arrow centred at (cx, cy); angle 0 = horizontal with label "
           "above, 180 = label below.",
           params=dict(length=dict(doc="Measured length in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees, CCW; 0 = horizontal, label "
                                          "above; 180 = label below; 90 = vertical, label left."),
                       helper_line_1_length=dict(_HELPER, doc="Helper line at the start, in "
                                                              "sketch units (0 = none)."),
                       helper_line_2_length=dict(_HELPER, doc="Helper line at the end, in "
                                                              "sketch units (0 = none)."),
                       **_annot("Placed beside the arrow line.")))
_component("dimension_thickness", "Thickness dimension", "Dickenbemaßung",
           "Dimensions & annotation",
           "Two inward arrows measuring a thickness, centred at (cx, cy); angle 0 = horizontal, "
           "label right.",
           params=dict(thickness=dict(kind="float", role="length", min=0,
                                      doc="Measured distance in sketch units."),
                       angle_deg=dict(doc="Rotation in degrees, CCW; 0 = horizontal, label "
                                          "right; 90 = vertical, label above."),
                       **_annot("Placed beyond the second arrow.")))
_component("dimension_arrow_pp", "Dimension (two points)", "Bemaßung (Punkt-Punkt)",
           "Dimensions & annotation",
           "Dimension arrow from A to B; label on the left of A->B (above if A is left of B).",
           anchors=_TWO, rotation=(),
           params=dict(helper_line_1_length=dict(_HELPER, doc="Helper line at A in sketch units "
                                                              "(0 = none)."),
                       helper_line_2_length=dict(_HELPER, doc="Helper line at B in sketch units "
                                                              "(0 = none)."),
                       **_annot("Placed beside the arrow line.")))
_component("dimension_thickness_pp", "Thickness dimension (two points)",
           "Dickenbemaßung (Punkt-Punkt)", "Dimensions & annotation",
           "Inward arrows measuring the distance A-B; label beyond B.",
           anchors=_TWO, rotation=(), params=_annot("Placed beyond B."))
_component("angle_arc", "Angle arc", "Winkelbogen", "Dimensions & annotation",
           "Circular arc from theta1 to theta2 around the vertex (cx, cy) with arrow head(s) and "
           "label.",
           rotation=("theta1", "theta2"),
           params=dict(radius=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   doc="Arc radius in sketch units."),
                       theta1=dict(kind="float", role="angle", step=15,
                                   doc="Start angle in degrees (0 = +x, CCW)."),
                       theta2=dict(kind="float", role="angle", step=15,
                                   doc="End angle in degrees (0 = +x, CCW)."),
                       arrow=dict(kind="choice", choices=("end", "start", "both", "none"),
                                  doc="Arrow head at 'end' (theta2), 'start', 'both' or 'none'."),
                       **_annot("Placed outside the arc at mid-angle.")))
_component("right_angle_marker", "Right-angle marker", "Rechter Winkel",
           "Dimensions & annotation",
           "Quarter arc with dot (or small square) between two perpendicular directions at the "
           "vertex (cx, cy).",
           params=dict(angle_deg=dict(doc="Direction of the first leg in degrees; the marker "
                                          "spans angle_deg .. angle_deg + 90."),
                       style=dict(kind="choice", choices=("arc_dot", "square"),
                                  doc="'arc_dot' (quarter arc with dot) or 'square'.")))
_component("leader_line", "Leader line", "Zeigelinie", "Dimensions & annotation",
           "Thin pointer line from a feature (x0, y0) to a label position (x1, y1).",
           anchors=(("x0", "y0"), ("x1", "y1")), rotation=(),
           params=dict(x0=dict(doc="x of the feature point (sketch units)."),
                       y0=dict(doc="y of the feature point (sketch units)."),
                       x1=dict(doc="x of the label end (sketch units)."),
                       y1=dict(doc="y of the label end (sketch units)."),
                       style=dict(kind="choice", choices=("straight", "squiggle", "bezier"),
                                  doc="'straight', 'squiggle' (wavy) or 'bezier' (curved)."),
                       scale_factor=dict(doc="Line width 0.03*scale_factor and squiggle size."),
                       amplitude=dict(kind="float", min=0, step=0.1,
                                      doc="Squiggle amplitude in units of scale_factor."),
                       waves=dict(kind="float", min=0, step=0.5,
                                  doc="Number of sine waves of the squiggle."),
                       curvature=dict(kind="float", step=0.05,
                                      doc="Bezier bulge as a fraction of the length (positive = "
                                          "left of the direction).")))

# --- Springs & dampers ------------------------------------------------------------------
_component("spring", "Spring", "Feder", "Springs & dampers",
           "Linear spring (zigzag or helix) from A to B with straight leads.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Size of width, leads and line width; the length "
                                             "follows A and B."),
                       coils=dict(kind="int", role="count", min=1,
                                  doc="Number of full oscillations (a zigzag coil has 2 apexes)."),
                       width=dict(kind="float", min=0, step=0.1,
                                  doc="Peak-to-peak width in units of scale_factor."),
                       lead=dict(kind="float", min=0, step=0.1,
                                 doc="Length of the straight end pieces in units of "
                                     "scale_factor (clamped to a quarter of the length)."),
                       style=dict(kind="choice", choices=("zigzag", "helix"),
                                  doc="'zigzag' (usual symbol) or 'helix' (sinusoidal)."),
                       linewidth=dict(kind="float", min=0, min_exclusive=True, group="Style",
                                      scaling="length",
                                      none_means="0.05 * scale_factor",
                                      doc="Absolute line width in sketch units; None = "
                                          "0.05*scale_factor."),
                       layer=dict(kind="int", role="layer", group="Advanced",
                                  doc="Drawing layer (z-order; higher is on top)."),
                       **_annot("Placed beside the spring at mid-length.")))
_component("torsion_spring", "Torsion spring", "Drehfeder", "Springs & dampers",
           "Spiral around (cx, cy), e.g. around a hinge.",
           params=dict(turns=dict(kind="float", min=0, min_exclusive=True, step=0.5,
                                  doc="Number of turns."),
                       r0=dict(kind="float", min=0, step=0.05,
                               doc="Start radius in units of scale_factor."),
                       dr=dict(kind="float", min=0, step=0.05,
                               doc="Radius growth per turn in units of scale_factor."),
                       angle_deg=dict(doc="Direction of the inner start of the spiral in "
                                          "degrees (90 = up)."),
                       **_annot("Placed to the lower right.")))

# --- Elements added in 1.2 ------------------------------------------------------------------
_BEAM_H = dict(kind="float", role="length", min=0, min_exclusive=True,
               none_means="0.8 * scale_factor",
               doc="Height of the beam it sits on, in sketch units; None = 0.8*scale_factor.")
_JOINT_SF = dict(doc="Use the scale_factor of the beam (beam half height 0.4*scale_factor).")

_component("damper", "Damper", "Dämpfer", "Springs & dampers",
           "Viscous damper from A to B: rod with piston in a cylinder open towards A.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Size of the symbol (width, line width, label); "
                                             "the length follows A and B."),
                       width=dict(kind="float", min=0, min_exclusive=True, step=0.1,
                                  doc="Cylinder width in units of scale_factor."),
                       cylinder=dict(kind="float", min=0.1, max=0.8, step=0.05,
                                     doc="Cylinder length as a fraction of the distance A-B "
                                         "(at least 1.2 x width, at most 0.8)."),
                       **_annot("Placed beside the cylinder, left of A->B.")))
_component("mass", "Mass (block)", "Masse", "Members",
           "Rigid block centred at (cx, cy), optionally with centre-of-mass marker and label.",
           params=dict(width=dict(kind="float", role="length", min=0, min_exclusive=True,
                                  none_means="3 * scale_factor",
                                  doc="Block width in sketch units; None = 3*scale_factor."),
                       height=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="2 * scale_factor",
                                   doc="Block height in sketch units; None = 2*scale_factor."),
                       angle_deg=dict(doc="Rotation in degrees, CCW (e.g. on an incline)."),
                       com_marker=dict(kind="bool", doc="Draw a centre-of-mass marker at the "
                                                        "centre."),
                       **_annot("Placed at the centre (right of the marker).")))
_component("center_of_mass", "Centre of mass", "Schwerpunkt", "Dimensions & annotation",
           "Quartered circle (two black quarters) marking a centre of mass at (cx, cy).",
           rotation=(), params=_annot("Placed to the upper right."))
_component("point", "Point", "Punkt", "Dimensions & annotation",
           "Small dot (radius 0.15*scale_factor) marking a point, with optional label.",
           rotation=(),
           params=dict(filled=dict(kind="bool", group="Style",
                                   doc="True: black dot; False: open circle."),
                       **_annot("Placed to the upper right.")))
_component("rope", "Rope", "Seil", "Members",
           "Thin straight rope/cable from A to B (line width 0.05*scale_factor).",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Line width 0.05*scale_factor and label size."),
                       **_annot("Placed at mid-length, left of A->B.")))
_component("pulley", "Pulley", "Rolle", "Machine elements",
           "Disc with axle hinge at (cx, cy), optionally mounted to a hatched ceiling/wall.",
           params=dict(radius=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="1.5 * scale_factor",
                                   doc="Disc radius in sketch units; None = 1.5*scale_factor."),
                       angle_deg=dict(doc="Direction of the mount from the axle in degrees "
                                          "(90 = ceiling above)."),
                       axle=dict(kind="bool", doc="Draw the axle as a small hinge circle."),
                       mount=dict(kind="bool", doc="Draw a bar from the axle to a hatched "
                                                   "ceiling/wall in direction angle_deg."),
                       **_annot("Placed to the upper right of the disc.")))
_component("pendulum_support", "Pendulum support", "Pendelstütze", "Supports",
           "Two-force member: slim bar from A to B with hinges at both ends, optionally "
           "grounded at A or B.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Use the beam's scale_factor (bar thickness "
                                             "0.4*scale_factor, hinge radius 0.4*scale_factor)."),
                       ground=dict(kind="choice", choices=("none", "a", "b"),
                                   doc="Hatched ground behind the hinge at 'a', 'b' or 'none'."),
                       **_annot("Placed at mid-length, left of A->B.")))
_component("shear_hinge", "Shear-force hinge", "Querkraftgelenk", "Joints",
           "Q = 0 joint: two strokes across the beam axis at (cx, cy); masks the beam between "
           "them.",
           params=dict(angle_deg=dict(doc="Direction of the beam axis in degrees."),
                       scale_factor=_JOINT_SF, beam_height=_BEAM_H,
                       **_annot("Placed above the joint.")))
_component("normal_force_hinge", "Normal-force hinge", "Normalkraftgelenk", "Joints",
           "N = 0 joint: the left beam part ends at (cx, cy) inside a sleeve of the right part.",
           params=dict(angle_deg=dict(doc="Direction of the beam axis in degrees (0 = sleeve "
                                          "opens to the left)."),
                       scale_factor=_JOINT_SF, beam_height=_BEAM_H,
                       **_annot("Placed above the sleeve.")))
_component("parallel_guide", "Parallel guide", "Parallelführung", "Supports",
           "Beam end plate on two rollers along a hatched wall: free along the wall, resists "
           "force along the beam and moment; angle 0 = wall on the left.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = wall on the left of "
                                          "(cx, cy), beam to the right."),
                       scale_factor=_JOINT_SF, **_annot("Placed above the wall.")))
_component("spring_support", "Spring support", "Federlager", "Supports",
           "Linear spring from (cx, cy) to a hatched ground; angle 0 = spring below the point.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = spring below (cx, cy)."),
                       spring_length=dict(kind="float", role="length", min=0, min_exclusive=True,
                                          scaling="", step=0.5, doc="Spring length in units of "
                                                        "scale_factor."),
                       coils=dict(kind="int", role="count", min=1, doc="Number of zigzag coils."),
                       **_annot("Placed beside the spring.")))
_component("torsion_spring_support", "Torsion-spring support", "Drehfederlager", "Supports",
           "Beam end hinged at (cx, cy) with a spiral spring to a hatched wall (elastic "
           "clamping); angle 0 = wall on the left.",
           params=dict(angle_deg=dict(doc="Rotation in degrees, CCW; 0 = wall on the left, beam "
                                          "to the right."),
                       turns=dict(kind="float", min=0.5, step=0.5,
                                  doc="Number of turns of the spiral."),
                       scale_factor=_JOINT_SF, **_annot("Placed above the spiral.")))
_component("rigid_corner", "Rigid corner", "Biegesteife Ecke", "Joints",
           "Black triangle in the inner corner where two members meet rigidly at (cx, cy); "
           "closes the joint of two beams drawn from (cx, cy) outwards.",
           params=dict(angle_deg=dict(doc="Direction of the first member in degrees."),
                       corner_angle=dict(kind="float", role="angle", min=1, max=179, step=15,
                                         doc="Angle to the second member in degrees (CCW)."),
                       scale_factor=_JOINT_SF, beam_height=_BEAM_H,
                       size=dict(kind="float", min=0, min_exclusive=True, step=0.1,
                                 doc="Leg length of the triangle in units of scale_factor."),
                       joint=dict(kind="bool", group="Style",
                                  doc="Close the joint of two members drawn from (cx, cy) "
                                      "outwards (white patch with the outer edges, no notch).")))
_LBL = dict(kind="text", role="annotation", group="Annotation")
_component("cut_forces", "Internal forces at a cut", "Schnittgrößen",
           "Internal forces & stresses",
           "N, Q, M arrows at a cut face (positive by the German convention, z down); "
           "(cx, cy) = centre of the face, angle = beam axis.",
           params=dict(angle_deg=dict(doc="Direction of the beam axis x in degrees."),
                       scale_factor=dict(doc="Arrow size (arrows 3*scale_factor long); use the "
                                             "beam's scale_factor."),
                       face=dict(kind="choice", choices=("positive", "negative"),
                                 doc="'positive': material on the left, face normal +x; "
                                     "'negative': material on the right."),
                       n_label=dict(_LBL, doc="Normal force label; '' = no N arrow."),
                       q_label=dict(_LBL, doc="Shear force label; '' = no Q arrow."),
                       m_label=dict(_LBL, doc="Bending moment label; '' = no M arrow."),
                       z_down=dict(kind="bool", doc="True: z points down (German convention); "
                                                    "False: z up."),
                       cut_line=dict(kind="bool", group="Style",
                                     doc="Draw the cut face as a dashed line.")))
_STRESS = ("tension", "compression", "none")
_component("stress_element", "Plane stress element", "Spannungselement",
           "Internal forces & stresses",
           "Square element with sigma_x, sigma_y (normal) and tau_xy (shear) arrows, rotatable.",
           params=dict(size=dict(kind="float", role="length", min=0, min_exclusive=True,
                                 none_means="2.5 * scale_factor",
                                 doc="Edge length in sketch units; None = 2.5*scale_factor."),
                       angle_deg=dict(doc="Rotation of the element in degrees."),
                       scale_factor=dict(doc="Arrow size, line width and label size."),
                       sigma_x=dict(kind="choice", choices=_STRESS,
                                    doc="Normal stress in x: 'tension', 'compression' or 'none'."),
                       sigma_y=dict(kind="choice", choices=_STRESS,
                                    doc="Normal stress in y: 'tension', 'compression' or 'none'."),
                       tau=dict(kind="choice", choices=("positive", "negative", "none"),
                                doc="Shear stress: 'positive', 'negative' or 'none'."),
                       label_sigma_x=dict(_LBL, doc="Label of sigma_x at the right face; '' = "
                                                    "none."),
                       label_sigma_y=dict(_LBL, doc="Label of sigma_y at the top face; '' = none."),
                       label_tau=dict(_LBL, doc="Label of tau_xy at the head of the top shear "
                                                "arrow; '' = none."),
                       label_sigma_x_neg=dict(_LBL, doc="Label at the left face (e.g. sigma_x when "
                                                        "the right face shows the increment); '' "
                                                        "= none."),
                       label_sigma_y_neg=dict(_LBL, doc="Label at the bottom face; '' = none."),
                       label_tau_neg=dict(_LBL, doc="Label at the head of the bottom shear arrow; "
                                                    "'' = none.")))
_DIM = dict(kind="float", role="length", min=0, min_exclusive=True)
_component("cross_section", "Cross-section", "Querschnitt", "Cross-sections",
           "Rectangle, circle, tube, box, I, T, U or L section centred on its bounding box, "
           "optional hatching, centroid and centroid axes.",
           params=dict(shape=dict(kind="choice", role="shape",
                                  choices=("rectangle", "circle", "tube", "box", "I", "T", "U", "L"),
                                  doc="Section shape."),
                       b=dict(_DIM, none_means="2 * scale_factor",
                              doc="Width (circle/tube: outer diameter) in sketch units; None = "
                                  "2*scale_factor."),
                       h=dict(_DIM, none_means="3 * scale_factor",
                              doc="Height in sketch units (unused for circle/tube); None = "
                                  "3*scale_factor."),
                       t=dict(_DIM, none_means="0.3 * scale_factor",
                              doc="Web/wall thickness in sketch units; None = 0.3*scale_factor."),
                       tf=dict(_DIM, none_means="t",
                               doc="Flange thickness in sketch units; None = t."),
                       angle_deg=dict(doc="Rotation in degrees, CCW."),
                       scale_factor=dict(doc="Line width, hatching spacing and label size; the "
                                             "dimensions are absolute."),
                       hatching=dict(doc="Add 45-degree section hatching."),
                       centroid=dict(kind="bool", doc="Mark the centroid with a dot and label."),
                       centroid_label=dict(_LBL, doc="Label of the centroid; '' = none."),
                       centroid_axes=dict(kind="bool", group="Style",
                                          doc="Draw dash-dot axes through the centroid.")))
_component("center_line", "Centre line", "Mittellinie", "Dimensions & annotation",
           "Thin long-dash-dot line from A to B (symmetry axis, beam axis).",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Line width 0.025*scale_factor, half the outline "
                                             "width (dash lengths follow the line width)."),
                       overhang=dict(kind="float", step=0.5,
                                     doc="Extension beyond A and B in units of scale_factor.")))
_component("break_line", "Break line", "Bruchlinie", "Dimensions & annotation",
           "Line from A to B across a member with a Z-kink in the middle (member continues); "
           "double=True: two lines with the member masked between them.",
           anchors=_TWO, rotation=(),
           params=dict(scale_factor=dict(doc="Line width (0.035*scale_factor) and gap of a double "
                                             "line; the kink follows the length A-B."),
                       size=dict(kind="float", min=0, max=0.45, step=0.02,
                                 doc="Half-width of the kink as a fraction of the length A-B "
                                     "(dimensionless)."),
                       double=dict(kind="bool", doc="Two parallel break lines with the member "
                                                    "masked between them (shortened member)."),
                       gap=dict(kind="float", min=0, step=0.1,
                                doc="Distance of the two lines of a double break line in units of "
                                    "scale_factor.")))
_component("curved_beam", "Curved beam (arch)", "Bogenträger", "Members",
           "Beam along a circular arc around (cx, cy) from theta1 to theta2.",
           rotation=("theta1", "theta2"),
           params=dict(radius=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="5 * scale_factor",
                                   doc="Radius of the beam axis in sketch units; None = "
                                       "5*scale_factor."),
                       theta1=dict(kind="float", role="angle", step=15,
                                   doc="Start angle in degrees (0 = +x, CCW)."),
                       theta2=dict(kind="float", role="angle", step=15,
                                   doc="End angle in degrees."),
                       scale_factor=dict(doc=_SF_MEMBER),
                       height=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="0.8 * scale_factor",
                                   doc="Beam height in sketch units; None = 0.8*scale_factor."),
                       fibre=dict(kind="choice", choices=("none", "inner", "outer"), group="Style",
                                  doc="Dashed reference fibre: 'none', 'inner' or 'outer'."),
                       **_annot("Placed outside at the middle of the arc.")))
_component("deflected_beam", "Deflected beam", "Verformter Balken", "Members",
           "Beam from A to B whose axis is displaced by amplitude*f(t) to the right of A->B "
           "(buckled column, bending line).",
           anchors=_TWO, rotation=(),
           params=dict(deflection=dict(kind="expr", role="shape",
                                       doc="Shape f(t), t = 0 at A .. 1 at B: expression in t "
                                           "(e.g. 'sin(pi*t)'), number or list of values."),
                       amplitude=dict(kind="float", role="length", none_means="1.5 * scale_factor",
                                      doc="Scale of f in sketch units (positive = right of A->B); "
                                          "None = 1.5*scale_factor."),
                       scale_factor=dict(doc=_SF_MEMBER),
                       height=dict(kind="float", role="length", min=0, min_exclusive=True,
                                   none_means="0.8 * scale_factor",
                                   doc="Beam height in sketch units; None = 0.8*scale_factor."),
                       centerline=dict(kind="bool", group="Style",
                                       doc="Draw the deflected axis dashed (bending line)."),
                       undeformed=dict(kind="bool", group="Style",
                                       doc="Draw the undeformed beam dashed behind it.")))

# --- Elements added in 1.5 (second pass) ----------------------------------------------------
_VALUE_LABEL = dict(kind="text", role="annotation", group="Annotation")
_component("internal_force_diagram", "Internal-force diagram", "Schnittgrößenverlauf",
           "Internal forces & stresses",
           "One field of an N, Q, M (or w, sigma, tau) diagram over the axis A->B: ordinate "
           "scale*f(t), hatched, with circled signs and value labels; positive values on the right "
           "of A->B (below a member drawn left to right). Fields side by side give jumps.",
           anchors=_TWO, rotation=(),
           params=dict(values=dict(kind="expr", role="shape",
                                   doc="Profile f(t), t = 0 at A .. 1 at B: expression in t (e.g. "
                                       "'1 - 2*t', '4*t*(1-t)'), number or list of values "
                                       "(piecewise linear); the drawn ordinate is scale*f."),
                       scale=dict(kind="float", role="length", min=0, min_exclusive=True,
                                  none_means="2 * scale_factor",
                                  doc="Drawn ordinate of f = 1 in sketch units; None = "
                                      "2*scale_factor (use one scale for all fields of a diagram)."),
                       scale_factor=dict(doc="Size of hatching, signs, line width and labels "
                                             "(0.05*scale_factor line width); the length follows A "
                                             "and B."),
                       side=dict(kind="choice", choices=("right", "left"),
                                 doc="Side of A->B for positive values: 'right' (below a member "
                                     "drawn left to right, German convention z down) or 'left'."),
                       fill=dict(kind="choice", choices=_el._DIAGRAM_FILLS, group="Style",
                                 doc="'hatch' (ordinate lines, textbook), 'solid' (facecolor), "
                                     "'arrows' (ordinate arrows, for stress distributions) or "
                                     "'none'."),
                       spacing=dict(kind="float", min=0.05, step=0.1, group="Style",
                                    doc="Distance of hatch lines or arrows in units of "
                                        "scale_factor."),
                       facecolor=dict(doc="Fill colour for fill='solid' (CSS name or '#rrggbb')."),
                       signs=dict(kind="bool", group="Style",
                                  doc="Draw circled + and - signs in the positive and negative "
                                      "areas."),
                       baseline=dict(kind="choice", choices=("line", "arrow", "none"),
                                     group="Style",
                                     doc="Axis A->B as 'line', as 'arrow' (x axis extended beyond "
                                         "B, for the last field) or 'none'."),
                       label_start=dict(_VALUE_LABEL, doc="Value label at the ordinate at A "
                                                          "(LaTeX); '' = none."),
                       label_end=dict(_VALUE_LABEL, doc="Value label at the ordinate at B "
                                                        "(LaTeX); '' = none."),
                       label_extremum=dict(_VALUE_LABEL, doc="Label at the largest |f| (LaTeX); "
                                                             "'' = none."),
                       annotation=dict(doc="Name of the diagram, e.g. '$M$' or '$Q(x)$', written "
                                           "before A on the axis; '' = none."),
                       offsetx=dict(doc="Shift of the diagram name in x (sketch units)."),
                       offsety=dict(doc="Shift of the diagram name in y (sketch units)."),
                       rotate_annotation=dict(doc="Absolute rotation of the diagram name in "
                                                  "degrees (0 = upright).")))


# =============================================================================
# Primitives
# =============================================================================

_P_LW = dict(name="lw", kind="float", arg="linewidth", min=0, group="Style", role="style", step=0.5,
             scaling="length", doc="Line width in sketch units (elements use 0.05*scale_factor).")
_P_L = dict(name="l", kind="int", arg="layer", group="Advanced", role="layer",
            doc="Layer (z-order); higher is drawn on top. Elements use 3..10.")
_P_EC = dict(name="edgecolor", kind="color", group="Style", role="color",
             doc="Line colour (CSS name or '#rrggbb').")
_P_FC = dict(name="facecolor", kind="color", group="Style", role="color",
             doc="Fill colour (CSS name, '#rrggbb', 'none' = no fill).")
_P_LS = dict(name="linestyle", kind="linestyle", group="Style", role="style",
             doc="'solid', 'dashed', 'dotted', 'dashdot' or a dash list [on, off, ...] in units "
                 "of the line width.")


def _primitive(name, label_en, label_de, summary, make, params, anchors=(), rotation=(),
               stored_type=None):
    sig = inspect.signature(make).parameters
    specs = []
    for info in params:
        info = dict(info)
        arg = info.get("arg") or info["name"]
        if "default" not in info:
            if arg not in sig:
                raise RuntimeError(f"registry: primitive {name}: no default for {info['name']}")
            p = sig[arg]
            info["default"] = None if p.default is inspect.Parameter.empty else p.default
            info.setdefault("required", p.default is inspect.Parameter.empty)
        positions = {n for pair in anchors for n in pair} | {"points"}
        info.setdefault("scaling", _default_scaling(info["name"], info.get("role", ""), positions))
        specs.append(ParamSpec(**info))
    _SPECS[name] = ElementSpec(name=name, kind="primitive", label_en=label_en, label_de=label_de,
                               category="Primitives", summary=summary, params=tuple(specs),
                               anchors=tuple(anchors), rotation=tuple(rotation), make=make,
                               make_name=make.__name__, stored_type=stored_type or name)
    _ORDER.append(name)


def _xy(name, doc, role):
    return dict(name=name, kind="float", role=role, doc=doc)


_primitive("line", "Line", "Linie", "Straight line from (x0, y0) to (x1, y1); stored as "
           "x=[x0, x1], y=[y0, y1].", _base.make_line,
           [_xy("x0", "x of the start point (sketch units).", "x"),
            _xy("y0", "y of the start point (sketch units).", "y"),
            _xy("x1", "x of the end point (sketch units).", "x"),
            _xy("y1", "y of the end point (sketch units).", "y"),
            _P_LW, _P_L, _P_EC, _P_LS],
           anchors=(("x0", "y0"), ("x1", "y1")))
_primitive("circle", "Circle", "Kreis", "Circle (filled white by default) with centre (x, y).",
           _base.make_circle,
           [_xy("x", "x of the centre (sketch units).", "x"),
            _xy("y", "y of the centre (sketch units).", "y"),
            dict(name="r", kind="float", role="length", min=0, doc="Radius in sketch units."),
            _P_LW, _P_L, _P_FC, _P_EC, _P_LS],
           anchors=(("x", "y"),))
_primitive("arc", "Arc", "Bogen", "Elliptical arc outline around (x, y) from theta1 to theta2 "
           "(CCW, degrees).", _base.make_arc,
           [_xy("x", "x of the centre (sketch units).", "x"),
            _xy("y", "y of the centre (sketch units).", "y"),
            dict(name="width", kind="float", role="length", min=0,
                 doc="Full width of the ellipse (2 * radius) in sketch units."),
            dict(name="height", kind="float", role="length", min=0,
                 doc="Full height of the ellipse (2 * radius) in sketch units."),
            dict(name="theta1", kind="float", role="angle", step=15,
                 doc="Start angle in degrees (relative to the ellipse axis, CCW)."),
            dict(name="theta2", kind="float", role="angle", step=15,
                 doc="End angle in degrees (relative to the ellipse axis, CCW)."),
            dict(name="angle", kind="float", role="angle", step=15,
                 doc="Rotation of the ellipse in degrees."),
            _P_LW, _P_L, _P_EC, _P_LS],
           anchors=(("x", "y"),), rotation=("theta1", "theta2"))
_POINTS = dict(name="points", kind="points", role="shape", doc="Corner points [[x, y], ...] in "
                                                                "sketch units.")
_primitive("polygon", "Polygon", "Polygon", "Closed filled polygon through 'points'.",
           _base.make_polygon, [_POINTS, _P_LW, _P_L, _P_FC, _P_EC, _P_LS])
_primitive("rectangle", "Rectangle", "Rechteck", "Axis-parallel rectangle with corners "
           "(x0, y0), (x1, y1); creates a 'polygon' primitive.", _base.make_rectangle,
           [_xy("x0", "x of the first corner (sketch units).", "x"),
            _xy("y0", "y of the first corner (sketch units).", "y"),
            _xy("x1", "x of the opposite corner (sketch units).", "x"),
            _xy("y1", "y of the opposite corner (sketch units).", "y"),
            _P_LW, _P_L, _P_FC, _P_EC, _P_LS],
           anchors=(("x0", "y0"), ("x1", "y1")), stored_type="polygon")
_primitive("polyline", "Polyline", "Linienzug", "Open polyline through 'points' (no fill).",
           _base.make_polyline,
           [dict(_POINTS, doc="Points [[x, y], ...] in sketch units."), _P_LW, _P_L, _P_EC, _P_LS])
_primitive("ellipse", "Ellipse", "Ellipse", "Filled ellipse with centre (x, y), semi-axes rx, ry, "
           "rotated by 'angle'.", _base.make_ellipse,
           [dict(_xy("x", "x of the centre (sketch units).", "x"), arg="cx"),
            dict(_xy("y", "y of the centre (sketch units).", "y"), arg="cy"),
            dict(name="rx", kind="float", role="length", min=0,
                 doc="Semi-axis along the (unrotated) x direction in sketch units."),
            dict(name="ry", kind="float", role="length", min=0,
                 doc="Semi-axis along the (unrotated) y direction in sketch units."),
            dict(name="angle", kind="float", role="angle", arg="angle_deg", step=15,
                 doc="Rotation in degrees, CCW."),
            _P_LW, _P_L, _P_FC, _P_EC, _P_LS],
           anchors=(("x", "y"),), rotation=("angle",))
_primitive("text", "Text", "Text", "Text at (x, y); '$...$' parts are typeset as LaTeX math.",
           _base.make_text,
           [_xy("x", "x of the anchor point (sketch units).", "x"),
            _xy("y", "y of the anchor point (sketch units).", "y"),
            dict(name="text", kind="text", role="annotation", group="Annotation",
                 doc="The text; LaTeX math in $...$ (e.g. '$F_1$')."),
            dict(name="fontsize", kind="float", role="fontsize", group="Annotation", min=0,
                 min_exclusive=True, doc="Text height in sketch units (forces use "
                                         "1*scale_factor, typical 20..30)."),
            dict(_P_L, doc="Layer (z-order); texts of elements use 10."),
            dict(name="color", kind="color", role="color", group="Style",
                 doc="Text colour (CSS name or '#rrggbb')."),
            dict(name="ha", kind="choice", choices=("left", "center", "right"), group="Annotation",
                 doc="Horizontal alignment at the anchor."),
            dict(name="va", kind="choice", choices=("top", "center", "bottom", "baseline"),
                 group="Annotation", doc="Vertical alignment at the anchor."),
            dict(name="rotation", kind="float", role="angle", group="Annotation", step=15,
                 doc="Rotation in degrees, CCW."),
            dict(name="render_mode", kind="choice", optional=True, group="Advanced",
                 none_means="editor default",
                 choices=("auto", "mpl_latex", "mpl_mathtext", "typst", "qt"),
                 doc="Text engine; None = editor default ('auto': LaTeX if '$' in the text).")],
           anchors=(("x", "y"),), rotation=("rotation",))


# =============================================================================
# Form labels (English / German)
# =============================================================================

#: Short form labels (English, German) by parameter name; German in the terms of
#: German mechanics textbooks. :data:`PARAM_LABEL_OVERRIDES` refines them per element.
PARAM_LABELS = {
    "cx": ("x", "x"), "cy": ("y", "y"),
    "ax": ("A: x", "A: x"), "ay": ("A: y", "A: y"), "bx": ("B: x", "B: x"), "by": ("B: y", "B: y"),
    "x0": ("Start x", "Anfang x"), "y0": ("Start y", "Anfang y"),
    "x1": ("End x", "Ende x"), "y1": ("End y", "Ende y"),
    "x": ("Centre x", "Mittelpunkt x"), "y": ("Centre y", "Mittelpunkt y"),
    "angle_deg": ("Angle (°)", "Winkel (°)"),
    "scale_factor": ("Scale factor", "Scale factor"),      # on purpose the same in German
    "length": ("Length", "Länge"),
    "annotation": ("Label", "Beschriftung"),
    "fontsize_scale": ("Label size (factor)", "Schriftgröße (Faktor)"),
    "fontsize": ("Label size", "Schriftgröße"),
    "offsetx": ("Label offset x", "Beschriftung verschieben x"),
    "offsety": ("Label offset y", "Beschriftung verschieben y"),
    "rotate_annotation": ("Label rotation (°)", "Beschriftung drehen (°)"),
    "color": ("Colour", "Farbe"),
    "linewidth_scale": ("Line width (factor)", "Linienstärke (Faktor)"),
    "facecolor": ("Fill colour", "Füllfarbe"),
    "linestyle": ("Line style", "Linienart"),
    "hatching": ("Hatching", "Schraffur"),
    "tip_at_surface": ("Tip on surface", "Spitze an Oberfläche"),
    "lw": ("Line width", "Linienstärke"), "l": ("Layer", "Ebene"),
    "edgecolor": ("Line colour", "Linienfarbe"),
    "height": ("Height", "Höhe"), "width": ("Width", "Breite"),
    "radius": ("Radius", "Radius"),
    "theta1": ("Start angle (°)", "Anfangswinkel (°)"), "theta2": ("End angle (°)", "Endwinkel (°)"),
    "beam_height": ("Beam height", "Balkenhöhe"),
    "style": ("Style", "Darstellung"),
    "side": ("Side", "Seite"),
    "coils": ("Coils", "Windungen"), "turns": ("Turns", "Windungen"),
    "fibre": ("Dashed fibre", "Gestrichelte Faser"),
    "amplitude": ("Amplitude", "Amplitude"),
    "size": ("Size", "Größe"),
    "arrow_length": ("Arrow length", "Pfeillänge"),
    "inward": ("Inward", "Nach innen"),
    "distribution": ("Load profile q(t)", "Lastverlauf q(t)"),
    "show_distribution_line": ("Load line", "Lastlinie"),
    "n_arrows": ("Number of arrows", "Anzahl Pfeile"),
    "r_i": ("Bore radius", "Bohrungsradius"), "r_a": ("Pitch radius", "Teilkreisradius"),
    "b": ("Width b", "Breite b"),
    "tooth_fraction": ("Tooth height (fraction)", "Zahnhöhe (Anteil)"),
    "helper_line_1_length": ("Extension line A", "Maßhilfslinie A"),
    "helper_line_2_length": ("Extension line B", "Maßhilfslinie B"),
    "angle": ("Rotation (°)", "Drehung (°)"),
    "points": ("Points", "Punkte"),
    "abs_length": ("Wall length (absolute)", "Wandlänge (absolut)"),
    "up": ("Hatching above", "Schraffur oben"),
    "ground": ("Ground at", "Boden bei"),
    "spring_length": ("Spring length", "Federlänge"),
    "com_marker": ("Centre-of-mass marker", "Schwerpunktsymbol"),
    "deflection": ("Deflection f(t)", "Durchbiegung f(t)"),
    "centerline": ("Deflected axis", "Biegelinie"),
    "undeformed": ("Undeformed beam", "Unverformter Balken"),
    "corner_angle": ("Corner angle (°)", "Eckwinkel (°)"),
    "heads": ("Arrow heads", "Pfeilspitzen"),
    "head_scale": ("Head size", "Spitzengröße"),
    "sense": ("Sense of rotation", "Drehsinn"),
    "n": ("Number of arrows", "Anzahl Pfeile"),
    "face": ("Cut face", "Schnittufer"),
    "n_label": ("Normal force label", "Beschriftung Normalkraft"),
    "q_label": ("Shear force label", "Beschriftung Querkraft"),
    "m_label": ("Moment label", "Beschriftung Moment"),
    "z_down": ("z downward", "z nach unten"),
    "cut_line": ("Cut line", "Schnittlinie"),
    "sigma_x": ("Normal stress x", "Normalspannung x"),
    "sigma_y": ("Normal stress y", "Normalspannung y"),
    "tau": ("Shear stress", "Schubspannung"),
    "label_sigma_x": ("σx label", "Beschriftung σx"),
    "label_sigma_y": ("σy label", "Beschriftung σy"),
    "label_tau": ("τ label", "Beschriftung τ"),
    "label_sigma_x_neg": ("σx label, left face", "Beschriftung σx, linkes Ufer"),
    "label_sigma_y_neg": ("σy label, bottom face", "Beschriftung σy, unteres Ufer"),
    "label_tau_neg": ("τ label, bottom face", "Beschriftung τ, unteres Ufer"),
    "values": ("Values f(t)", "Werte f(t)"),
    "scale": ("Ordinate scale", "Ordinatenmaßstab"),
    "fill": ("Fill", "Füllung"),
    "spacing": ("Hatch spacing", "Schraffurabstand"),
    "signs": ("Signs + / −", "Vorzeichen + / −"),
    "baseline": ("Axis", "Bezugsachse"),
    "label_start": ("Value label at start", "Wert am Anfang"),
    "label_end": ("Value label at end", "Wert am Ende"),
    "label_extremum": ("Value label at extremum", "Wert am Extremum"),
    "lead": ("Lead length", "Anschlusslänge"),
    "linewidth": ("Line width (absolute)", "Linienstärke (absolut)"),
    "layer": ("Layer", "Ebene"),
    "r0": ("Start radius", "Anfangsradius"), "dr": ("Radius growth per turn", "Radiuszuwachs je Windung"),
    "n_teeth": ("Number of teeth", "Zähnezahl"),
    "axle": ("Axle", "Achse"), "mount": ("Mount", "Aufhängung"),
    "shape": ("Shape", "Form"),
    "h": ("Height h", "Höhe h"),
    "t": ("Web / wall thickness t", "Steg-/Wanddicke t"),
    "tf": ("Flange thickness", "Flanschdicke"),
    "centroid": ("Centroid", "Schwerpunkt"),
    "centroid_label": ("Centroid label", "Beschriftung Schwerpunkt"),
    "centroid_axes": ("Centroid axes", "Schwerachsen"),
    "ax1": ("Axis 1 label", "Achse 1 Beschriftung"), "ax2": ("Axis 2 label", "Achse 2 Beschriftung"),
    "ax3": ("Axis 3 label", "Achse 3 Beschriftung"),
    "last_axis_out_of_image": ("Axis 3 out of the plane", "Achse 3 aus der Ebene"),
    "abs_length_ax1": ("Axis 1 length", "Länge Achse 1"),
    "abs_length_ax2": ("Axis 2 length", "Länge Achse 2"),
    "thickness": ("Thickness", "Dicke"),
    "arrow": ("Arrow heads", "Pfeilspitzen"),
    "waves": ("Waves", "Wellen"), "curvature": ("Curvature", "Krümmung"),
    "filled": ("Filled", "Gefüllt"),
    "overhang": ("Overhang", "Überstand"),
    "r": ("Radius", "Radius"), "rx": ("Semi-axis x", "Halbachse x"), "ry": ("Semi-axis y", "Halbachse y"),
    "text": ("Text", "Text"),
    "ha": ("Horizontal alignment", "Horizontale Ausrichtung"),
    "va": ("Vertical alignment", "Vertikale Ausrichtung"),
    "rotation": ("Rotation (°)", "Drehung (°)"),
    "render_mode": ("Text engine", "Textsatz"),
    "cylinder": ("Cylinder length (fraction)", "Zylinderlänge (Anteil)"),
    "double": ("Double line", "Doppellinie"),
    "gap": ("Gap", "Abstand"),
    "joint": ("Close the joint", "Stoß schließen"),
}
PARAM_LABELS.update({f"offset_ax{i}_{c}": (f"Axis {i} label offset {c}",
                                           f"Achse {i} Beschriftung verschieben {c}")
                     for i in (1, 2, 3) for c in ("x", "y")})

_DIRECTION = ("Direction (°)", "Richtung (°)")
_AXIS_DIR = ("Beam axis (°)", "Balkenachse (°)")
#: Labels of single parameters of single elements where the generic one would mislead.
PARAM_LABEL_OVERRIDES = {
    ("fixed_support", "length"): ("Wall length (factor)", "Wandlänge (Faktor)"),
    ("arrow", "length"): ("Shaft length", "Schaftlänge"),
    ("distributed_load", "length"): ("Loaded length", "Belastete Länge"),
    ("shear_distributed_load", "length"): ("Loaded length", "Belastete Länge"),
    ("dimension_arrow", "length"): ("Dimension", "Maß"),
    ("arrow", "angle_deg"): _DIRECTION, ("force", "angle_deg"): _DIRECTION,
    ("force_pull", "angle_deg"): _DIRECTION, ("moment_arrow", "angle_deg"): _DIRECTION,
    ("moment_arrow_pull", "angle_deg"): _DIRECTION,
    ("shear_hinge", "angle_deg"): _AXIS_DIR, ("normal_force_hinge", "angle_deg"): _AXIS_DIR,
    ("cut_forces", "angle_deg"): _AXIS_DIR,
    ("rigid_corner", "angle_deg"): ("First member (°)", "Erster Stab (°)"),
    ("right_angle_marker", "angle_deg"): ("First leg (°)", "Erster Schenkel (°)"),
    ("torsion_spring", "angle_deg"): ("Start direction (°)", "Anfangsrichtung (°)"),
    ("pulley", "angle_deg"): ("Mount direction (°)", "Richtung Aufhängung (°)"),
    ("moment", "radius"): ("Arc radius", "Bogenradius"),
    ("angle_arc", "radius"): ("Arc radius", "Bogenradius"),
    ("curved_beam", "radius"): ("Axis radius", "Radius der Achse"),
    ("rigid_corner", "size"): ("Triangle size", "Dreiecksgröße"),
    ("stress_element", "size"): ("Edge length", "Kantenlänge"),
    ("break_line", "size"): ("Kink size (fraction)", "Knickgröße (Anteil)"),
    ("break_line", "gap"): ("Gap of double line", "Abstand der Doppellinie"),
    ("leader_line", "style"): ("Line shape", "Linienform"),
    ("wall_hatching", "side"): ("Material side", "Materialseite"),
    ("fixed_support", "side"): ("Material side", "Materialseite"),
    ("internal_force_diagram", "side"): ("Positive side", "Positive Seite"),
    ("internal_force_diagram", "annotation"): ("Diagram name", "Name des Verlaufs"),
    ("internal_force_diagram", "offsetx"): ("Name offset x", "Name verschieben x"),
    ("internal_force_diagram", "offsety"): ("Name offset y", "Name verschieben y"),
    ("internal_force_diagram", "rotate_annotation"): ("Name rotation (°)", "Name drehen (°)"),
    ("internal_force_diagram", "label_start"): ("Value label at A", "Wert bei A"),
    ("internal_force_diagram", "label_end"): ("Value label at B", "Wert bei B"),
    ("gear_cut", "b"): ("Gear width", "Zahnradbreite"),
    ("cross_section", "b"): ("Width b / diameter", "Breite b / Durchmesser"),
    ("force_normal", "inward"): ("Into the plane", "In die Ebene hinein"),
    ("pressure", "inward"): ("Arrows inward", "Pfeile nach innen"),
    ("damper", "width"): ("Cylinder width", "Zylinderbreite"),
    ("spring", "width"): ("Spring width", "Federbreite"),
    ("mass", "width"): ("Block width", "Blockbreite"), ("mass", "height"): ("Block height", "Blockhöhe"),
    ("beam", "height"): ("Beam height", "Balkenhöhe"),
    ("curved_beam", "height"): ("Beam height", "Balkenhöhe"),
    ("deflected_beam", "height"): ("Beam height", "Balkenhöhe"),
    ("deflected_beam", "amplitude"): ("Deflection scale", "Maßstab der Durchbiegung"),
    ("leader_line", "amplitude"): ("Wave amplitude", "Wellenamplitude"),
    ("leader_line", "x0"): ("Point x", "Punkt x"), ("leader_line", "y0"): ("Point y", "Punkt y"),
    ("leader_line", "x1"): ("Label end x", "Ende x"), ("leader_line", "y1"): ("Label end y", "Ende y"),
    ("rectangle", "x0"): ("Corner 1 x", "Ecke 1 x"), ("rectangle", "y0"): ("Corner 1 y", "Ecke 1 y"),
    ("rectangle", "x1"): ("Corner 2 x", "Ecke 2 x"), ("rectangle", "y1"): ("Corner 2 y", "Ecke 2 y"),
    ("text", "x"): ("x", "x"), ("text", "y"): ("y", "y"),
    ("text", "fontsize"): ("Text size", "Schriftgröße"), ("text", "color"): ("Colour", "Farbe"),
    ("arc", "width"): ("Width (2 × radius)", "Breite (2 × Radius)"),
    ("arc", "height"): ("Height (2 × radius)", "Höhe (2 × Radius)"),
    ("spring_support", "coils"): ("Coils", "Windungen"),
    ("pendulum_support", "ground"): ("Ground at", "Boden bei"),
    ("ground_hatching", "length"): ("Length", "Länge"),
}


def _apply_labels():
    """Give every ParamSpec its English and German form label (fails on a missing one)."""
    missing = []
    for name in list(_SPECS):
        spec = _SPECS[name]
        params = []
        for p in spec.params:
            en, de = PARAM_LABEL_OVERRIDES.get((name, p.name)) or PARAM_LABELS.get(p.name, ("", ""))
            if not (p.label or en) or not (p.label_de or de):
                missing.append(f"{name}.{p.name}")
            params.append(dataclasses.replace(p, label=p.label or en, label_de=p.label_de or de))
        _SPECS[name] = dataclasses.replace(spec, params=tuple(params), _index={})
    if missing:
        raise RuntimeError(f"registry: no form label (en/de) for {', '.join(missing)}; add them "
                           f"to PARAM_LABELS or PARAM_LABEL_OVERRIDES")


_apply_labels()


# =============================================================================
# Lookup
# =============================================================================

def element_names(kind=None, category=None, library=False):
    """Names of all registered elements, in library order (by category).

    Args:
        kind: None (all), "component" or "primitive".
        category: Restrict to one of :data:`CATEGORIES` (default all).
        library: True: only those the editor offers in its library and Insert
            menu (:attr:`ElementSpec.in_library`).

    Returns:
        List of names (``c_type`` values and primitive names).

    Example:
        >>> "beam" in element_names("component")
        True
        >>> "wall_hatching" in element_names(), "wall_hatching" in element_names(library=True)
        (True, False)
    """
    names = [n for n in _ORDER if (kind is None or _SPECS[n].kind == kind)
             and (category is None or _SPECS[n].category == category)
             and (_SPECS[n].in_library or not library)]
    order = {c: i for i, c in enumerate(CATEGORIES)}
    return sorted(names, key=lambda n: (order.get(_SPECS[n].category, 99), _ORDER.index(n)))


def get_spec(name):
    """Return the :class:`ElementSpec` of an element or primitive.

    Args:
        name: ``c_type`` (e.g. "pinned_support") or primitive name ("line",
            "rectangle", ...). German/English labels are accepted too.

    Returns:
        The ElementSpec.

    Raises:
        UnknownElementError: (a KeyError) naming the closest valid names.

    Example:
        >>> get_spec("Festlager").name
        'pinned_support'
    """
    spec = _SPECS.get(name)
    if spec is not None:
        return spec
    if isinstance(name, str):
        low = name.strip().lower()
        for s in _SPECS.values():
            if low in (s.label_en.lower(), s.label_de.lower(), s.make_name, s.add_name):
                return s
    close = _closest(name, list(_SPECS), 3)
    hint = f" Did you mean {', '.join(repr(c) for c in close)}?" if close else ""
    raise UnknownElementError(f"unknown element type {name!r}.{hint} Known: "
                              f"{', '.join(element_names())}")


def is_component_type(c_type):
    """True if ``c_type`` is a registered component.

    Example:
        >>> is_component_type("force"), is_component_type("line")
        (True, False)
    """
    spec = _SPECS.get(c_type)
    return spec is not None and spec.kind == "component"


def object_kind(obj):
    """Classify a stored object dict.

    Returns:
        ``"component"`` (group with a known c_type), ``"unknown_component"``
        (group with an unknown c_type - kept as a plain group), ``"group"``,
        ``"primitive"`` or ``"unknown"``.

    Example:
        >>> object_kind(create("hinge"))
        'component'
    """
    t = obj.get("type")
    if t == "group":
        if "c_type" in obj:
            return "component" if is_component_type(obj["c_type"]) else "unknown_component"
        return "group"
    if t in PRIMITIVE_TYPES:
        return "primitive"
    return "unknown"


def spec_for(obj):
    """The ElementSpec describing a stored object, or None (plain/unknown group).

    A polygon is described by the ``polygon`` spec (even if it was created as
    a rectangle).

    Example:
        >>> spec_for(_base.make_line(0, 0, 1, 1)).name
        'line'
    """
    kind = object_kind(obj)
    if kind == "component":
        return _SPECS[obj["c_type"]]
    if kind == "primitive":
        return _SPECS[obj["type"]]
    return None


def catalogue(names=None, kind=None, compact=True, summary_only=False):
    """JSON-serialisable description of the elements, compact enough for an LLM.

    Args:
        names: Only these elements (default all).
        kind: None, "component" or "primitive".
        compact: Omit editor-only fields (role, group, label, step).
        summary_only: Only name, labels, category and summary per element
            (an index; ask again with ``names`` for the parameters).

    Returns:
        ``{"conventions": str, "categories": [...], "elements": [...]}``;
        each element as in :meth:`ElementSpec.to_dict`.

    Example:
        >>> cat = catalogue(names=["force"])
        >>> cat["elements"][0]["params"][0]["name"]
        'cx'
    """
    if names is None:
        names = element_names(kind)
    else:
        names = [get_spec(n).name for n in names]
    if summary_only:
        elements = [{k: v for k, v in get_spec(n).to_dict(compact).items()
                     if k in ("name", "kind", "label_en", "label_de", "category", "summary")}
                    for n in names]
    else:
        elements = [get_spec(n).to_dict(compact) for n in names]
    return {
        "conventions": (
            "Sketch units, y up, angles in degrees CCW. Typical scale S = 30: beams 6*S long, "
            "symbols with scale_factor 0.4*S..1*S, labels fontsize 20. Components are created "
            "with their parameters (coordinates in sketch units; scale_factor scales the symbol, "
            "not the coordinates). Primitives use their stored keys (lw = line width, l = layer). "
            "'expr' parameters take a number, a list of values over t = 0..1 or an expression "
            "string in t such as '1 - t' or 'sin(pi*t)'."),
        "categories": [c for c in CATEGORIES if any(get_spec(n).category == c for n in names)],
        "elements": elements,
    }


# =============================================================================
# Validation and parameter access
# =============================================================================

def validate_params(c_type, params, partial=False):
    """Validate parameters of an element or primitive, reporting ALL problems at once.

    Args:
        c_type: Element or primitive name.
        params: Dict of parameter values (callables are accepted for ``expr``
            parameters and converted to their JSON form).
        partial: If True, only the given keys are checked and returned
            (missing required parameters are not an error).

    Returns:
        The normalised dict: with ``partial=False`` every parameter (defaults
        filled in), otherwise only the given ones. Integers stay integers for
        float parameters; tuples become lists; ``expr`` values become JSON.

    Raises:
        ValueError: One message listing every unknown name (with the closest
            valid name), wrong type, out-of-range value and missing required
            parameter.
        UnknownElementError: For an unknown ``c_type``.

    Example:
        >>> validate_params("force", {"cx": 1, "angle_deg": 90})["scale_factor"]
        1.0
        >>> validate_params("force", {"cX": 1, "scale_factor": 0})
        Traceback (most recent call last):
        ...
        ValueError: force: 2 invalid parameters:
          - unknown parameter 'cX' for force (did you mean 'cx'?); valid parameters: ...
    """
    spec = get_spec(c_type)
    if not isinstance(params, dict):
        raise ValueError(f"{spec.name}: parameters must be a dict, got {type(params).__name__}")
    problems, out = [], {}
    names = set(spec.param_names)
    for key, value in params.items():
        if key not in names:
            problems.append(_unknown_param_msg(spec, key))
            continue
        norm, problem = spec.param(key).check(value)
        if problem:
            problems.append(problem)
        else:
            out[key] = norm
    if not partial:
        missing = [p.name for p in spec.params if p.required and p.name not in params]
        for m in missing:
            problems.append(f"{m}: required parameter is missing ({spec.param(m).doc})")
    if problems:
        short = [p if not p.startswith("unknown parameter") else
                 p.split("; valid parameters")[0] + "; valid parameters: ..." for p in problems]
        detail = "\n  - ".join(problems if len(problems) == 1 else short)
        raise ValueError(f"{spec.name}: {len(problems)} invalid parameter"
                         f"{'s' if len(problems) > 1 else ''}:\n  - {detail}")
    if partial:
        return out
    full = spec.defaults()
    full.update(out)
    return full


def _component_params(obj):
    """Full, known c_params of a component (missing ones filled with defaults)."""
    spec = _SPECS[obj["c_type"]]
    params = spec.defaults()
    for k, v in (obj.get("c_params") or {}).items():
        if k in params:
            params[k] = v
    return params


def get_params(obj):
    """Parameters of any component or primitive as a plain dict (a copy).

    Components: the ``c_params`` completed with defaults. Primitives: the
    stored keys (``lw``, ``l``, ``edgecolor`` ...), a line as ``x0, y0, x1, y1``.
    Plain groups and unknown components: ``{}``.

    Example:
        >>> get_params(_base.make_line(0, 0, 3, 4))["x1"]
        3.0
    """
    kind = object_kind(obj)
    if kind == "component":
        return copy.deepcopy(_component_params(obj))
    if kind != "primitive":
        return {}
    spec = _SPECS[obj["type"]]
    out = {}
    for p in spec.params:
        if obj["type"] == "line" and p.name in ("x0", "y0", "x1", "y1"):
            key, idx = p.name[0], int(p.name[1])
            out[p.name] = obj[key][idx]
        else:
            out[p.name] = copy.deepcopy(obj.get(p.name, p.default))
    return out


def default_name(c_type, params):
    """The automatic display name ``add_<c_type>`` gives for these parameters.

    Example:
        >>> default_name("hinge", {"cx": 1, "cy": 2})
        'Gelenk (1, 2, 1.0)'
    """
    spec = get_spec(c_type)
    if spec.kind != "component":
        return ""
    full = spec.defaults()
    full.update({k: v for k, v in params.items() if k in full})
    tmp = {"objects": []}
    return spec.add(tmp, **full)["name"]


def create(c_type, name="", **params):
    """Create a new object dict (not added to any sketch).

    Args:
        c_type: Element name (component) or primitive name; "rectangle"
            creates a polygon.
        name: Display name; "" = automatic for components, none for primitives.
        **params: Parameters (validated; missing ones take their defaults).

    Returns:
        A component group ``{"type": "group", "name", "objects", "c_type",
        "c_params"}`` with complete ``c_params``, or a primitive dict.

    Raises:
        ValueError: Listing all invalid parameters.
        UnknownElementError: For an unknown type.

    Example:
        >>> create("beam", ax=0, ay=0, bx=300, by=0, scale_factor=13.5)["name"]
        'Balken (0, 0, 300, 0, 13.5)'
    """
    spec = get_spec(c_type)
    full = validate_params(spec.name, params)
    if spec.kind == "component":
        tmp = {"objects": []}
        return spec.add(tmp, name=name or "", **full)
    kwargs = {(p.arg or p.name): full[p.name] for p in spec.params}
    obj = spec.make(**kwargs)
    if name:
        obj["name"] = name
    return obj


def regenerate(obj):
    """Rebuild the primitives of a component from its ``c_params`` (in place).

    Missing parameters are filled with defaults (and stored); unknown keys in
    ``c_params`` are kept but ignored; ``expr`` values are converted to JSON.
    Plain groups and primitives are returned unchanged.

    Args:
        obj: A component group dict.

    Returns:
        The same dict (for chaining).

    Raises:
        ValueError: If the stored parameters are invalid for the element.

    Example:
        >>> g = create("hinge"); g["objects"] = []
        >>> len(regenerate(g)["objects"])
        1
    """
    if object_kind(obj) != "component":
        return obj
    spec = _SPECS[obj["c_type"]]
    params = _component_params(obj)
    obj["objects"] = spec.make(**params)
    stored = dict(obj.get("c_params") or {})
    for p in spec.params:
        stored[p.name] = to_serialisable(params[p.name]) if p.kind == "expr" else params[p.name]
    obj["c_params"] = stored
    return obj


def set_params(obj, changes):
    """Return a copy of ``obj`` with some parameters changed (validated, regenerated).

    Works for components (``c_params``) and primitives (stored keys; a line
    accepts ``x0, y0, x1, y1``). If a component still carries its automatic
    name, the name is updated to match the new parameters.

    Args:
        obj: Component group or primitive dict (not modified).
        changes: Dict of new values (partial).

    Returns:
        A new object dict.

    Raises:
        ValueError: Listing all invalid parameters, or for plain groups
            ("plain groups have no parameters").

    Example:
        >>> f = create("force", cx=0, cy=0)
        >>> set_params(f, {"angle_deg": 90})["c_params"]["angle_deg"]
        90
    """
    kind = object_kind(obj)
    if kind == "component":
        spec = _SPECS[obj["c_type"]]
        norm = validate_params(spec.name, changes, partial=True)
        old = _component_params(obj)
        new = dict(old)
        new.update(norm)
        validate_params(spec.name, {k: v for k, v in new.items()})
        auto = obj.get("name", "") in ("", default_name(spec.name, old))
        tmp = {"objects": []}
        out = spec.add(tmp, name="" if auto else obj.get("name", ""), **new)
        result = {k: v for k, v in obj.items() if k not in ("objects", "c_params", "name")}
        result.update(name=out["name"], objects=out["objects"])
        extra = {k: v for k, v in (obj.get("c_params") or {}).items() if k not in new}
        result["c_params"] = dict(out["c_params"], **extra)
        return result
    if kind == "primitive":
        spec = _SPECS[obj["type"]]
        norm = validate_params(spec.name, changes, partial=True)
        result = copy.deepcopy(obj)
        for key, value in norm.items():
            if obj["type"] == "line" and key in ("x0", "y0", "x1", "y1"):
                result[key[0]][int(key[1])] = float(value)
            else:
                result[key] = value
        return result
    if kind == "unknown_component":
        raise ValueError(f"component type {obj.get('c_type')!r} is unknown to this version; it is "
                         f"kept as a plain group and has no editable parameters")
    raise ValueError("plain groups have no parameters; use rename, move or rotate, or edit the "
                     "objects inside the group")


# =============================================================================
# Geometry operations on components
# =============================================================================

def anchor_points(obj):
    """Anchor points of a component or primitive as a list of (x, y).

    Polygons and polylines return their points. Plain groups return [].

    Example:
        >>> anchor_points(create("beam", ax=0, ay=0, bx=10, by=0))
        [(0, 0), (10, 0)]
    """
    spec = spec_for(obj)
    if spec is None:
        return []
    params = get_params(obj)
    if spec.name in ("polygon", "polyline"):
        return [tuple(p) for p in params["points"]]
    return [(params[a], params[b]) for a, b in spec.anchors]


def handles(obj):
    """The drag handles of a component or primitive (see :mod:`MechanicsSketches.handles`).

    Args:
        obj: Object dict.

    Returns:
        List of :class:`~MechanicsSketches.handles.Handle` (name, kind, x, y,
        params, fixed, axis, value); ``[]`` for plain groups.

    Example:
        >>> [(h.name, h.x, h.y) for h in handles(create("arrow", cx=0, cy=0, length=90,
        ...                                             scale_factor=20))]
        [('tail', 0.0, 0.0), ('tip', 100.0, 0.0)]
    """
    spec = spec_for(obj)
    return [] if spec is None else _handles.handles_for(spec.name, get_params(obj), spec.anchors)


def drag_handle(obj, name, x, y, snap=None):
    """The parameter changes of dragging the handle ``name`` of ``obj`` to (x, y).

    The object is not changed; pass the result to :func:`set_params` or
    ``SketchDocument.update``.

    Args:
        obj: Object dict.
        name: Name of the handle (:func:`handles`).
        x, y: Where it is dragged to, in sketch units.
        snap: Optional function rounding a size or angle (size and angle
            handles only).

    Raises:
        ValueError: If the object has no such handle (the message lists them).

    Example:
        >>> wall = create("fixed_support", cx=0, cy=0, scale_factor=20)     # 50 long, upright
        >>> drag_handle(wall, "end", 100, -25)["angle_deg"]               # start (0, -25) stays
        -90.0
    """
    for h in handles(obj):
        if h.name == name:
            return h.drag(x, y, snap)
    names = ", ".join(h.name for h in handles(obj)) or "none"
    raise ValueError(f"no handle {name!r}; this object has: {names}")


def connection_points(obj):
    """The points of an object that belong onto points of other objects, as a list of (x, y).

    The anchor points; for loads, ground and wall hatchings and thickness dimensions also the
    ends of the span; for a dimension the measured points at the feet of its helper lines. The
    editor snaps these points when an object is moved, and snaps other objects to them.

    Example:
        >>> connection_points(create("distributed_load", cx=50, cy=0, length=100))
        [(50, 0), (0.0, 0.0), (100.0, 0.0)]
    """
    spec = spec_for(obj)
    if spec is None:
        return []
    if spec.name in ("dimension_arrow", "dimension_arrow_pp"):
        return list(_handles.dimension_feet(get_params(obj)))
    points = anchor_points(obj)
    if spec.name in ("distributed_load", "shear_distributed_load", "ground_hatching",
                     "wall_hatching", "dimension_thickness"):
        points += [(h.x, h.y) for h in handles(obj)]
    return points


def reference_point(obj):
    """The one point (x, y) an element hangs on, or None if there is no such point.

    The hinge of a support, the point a force acts on, the centre of a wheel or of a load: the
    anchor of an element that has exactly one. The editor resizes such an element about this
    point, so that it stays where it is attached. None for elements between two points, for
    dimensions (they measure between two points, however they are stored), primitives and groups.

    Example:
        >>> reference_point(create("force", cx=40, cy=5))
        (40, 5)
        >>> reference_point(create("beam", ax=0, ay=0, bx=50, by=0)) is None
        True
    """
    spec = spec_for(obj)
    if (spec is None or spec.kind != "component" or len(spec.anchors) != 1
            or spec.name.startswith("dimension_")):
        return None
    return anchor_points(obj)[0]


def direction(obj):
    """The angle in degrees that says how an object is turned, or None.

    The rotation parameter of an element, the direction A->B of one between
    two points, the first side of a rectangle; None for objects without a
    direction (hinge, circle, other polygons, groups). Rotating the object by
    ``d`` changes it by ``d``.

    Example:
        >>> direction(create("force", angle_deg=30)), direction(create("hinge"))
        (30.0, None)
        >>> direction(create("beam", ax=0, ay=0, bx=0, by=50))
        90.0
    """
    spec = spec_for(obj)
    if spec is None:
        return None
    params = get_params(obj)
    try:
        if spec.name == "arc" and params["width"] != params["height"]:
            return float(params["angle"])           # rotating turns the ellipse, not theta
        if spec.rotation_param:
            return float(params[spec.rotation_param] or 0.0)
        points = anchor_points(obj)
        if spec.name == "polygon" and not _handles.is_rectangle(points):
            return None
        if spec.name == "polyline" or len(points) < 2:
            return None
        (x0, y0), (x1, y1) = points[:2]
        return math.degrees(math.atan2(y1 - y0, x1 - x0))
    except (TypeError, ValueError):
        return None


def translate_component(obj, dx, dy):
    """Return a copy of a component moved by (dx, dy) through its anchor parameters.

    Example:
        >>> translate_component(create("hinge", cx=1, cy=1), 2, 0)["c_params"]["cx"]
        3
    """
    spec = _SPECS[obj["c_type"]]
    params = _component_params(obj)
    changes = {}
    for a, b in spec.anchors:
        changes[a] = params[a] + dx
        changes[b] = params[b] + dy
    return set_params(obj, changes)


def rotate_component(obj, angle_deg, cx, cy):
    """Return a copy of a component rotated by ``angle_deg`` (CCW) about (cx, cy).

    Every anchor point is rotated about the pivot and the rotation
    parameters (e.g. ``angle_deg``, or ``theta1``/``theta2`` of an angle arc)
    are increased by the angle; labels stay upright.

    Example:
        >>> f = rotate_component(create("force", cx=10, cy=0), 90, 0, 0)
        >>> round(f["c_params"]["cy"], 6), f["c_params"]["angle_deg"]
        (10.0, 90.0)
    """
    spec = _SPECS[obj["c_type"]]
    params = _component_params(obj)
    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    changes = {}
    for a, b in spec.anchors:
        x, y = params[a] - cx, params[b] - cy
        changes[a] = cx + x * ca - y * sa
        changes[b] = cy + x * sa + y * ca
    for r in spec.rotation:
        changes[r] = (params[r] or 0.0) + angle_deg
    return set_params(obj, changes)


def scale_params(c_type, params, factor, cx=0.0, cy=0.0):
    """The parameters that change when an element is scaled uniformly about (cx, cy).

    The scaled element draws exactly the scaled drawing (positions, sizes, text
    heights and line widths) and stays an element with all its parameters:
    coordinates move, ``scale_factor`` and every value in sketch units are
    multiplied, multiples of ``scale_factor``, angles, counts and styles stay
    (:attr:`ParamSpec.scaling`).

    Args:
        c_type: Element or primitive name.
        params: Its complete parameters (:func:`get_params`).
        factor: Scale factor (> 0).
        cx, cy: Fixed point in sketch units.

    Returns:
        Dict of the changed parameters only, for :func:`set_params`.

    Raises:
        ValueError: If ``factor`` is not a finite number > 0 or a scaled value
            is out of range (e.g. infinite).

    Example:
        >>> f = get_params(create("force", cx=10, cy=0, scale_factor=20, offsetx=4))
        >>> ch = scale_params("force", f, 1.5)
        >>> ch["cx"], ch["scale_factor"], ch["offsetx"], "arrow_length" in ch
        (15.0, 30.0, 6.0, False)
    """
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or not (
            math.isfinite(factor) and factor > 0):
        raise ValueError(f"the scale factor must be a finite number > 0, got {factor!r}")
    spec = get_spec(c_type)
    old_sf = params.get("scale_factor")
    lengths = {}
    if isinstance(old_sf, (int, float)) and old_sf:
        lengths = _scaled_lengths({p.name: params[p.name] for p in spec.params if p.scaling ==
                                   "length" and params.get(p.name) is not None}, old_sf, factor)
    out = {}
    for p in spec.params:
        value = params.get(p.name)
        if not p.scaling or value is None:
            continue
        if p.kind == "points":
            out[p.name] = [(cx + (x - cx) * factor, cy + (y - cy) * factor) for x, y in value]
        elif p.scaling == "position":
            pivot = cy if p.role == "y" else cx
            out[p.name] = pivot + (value - pivot) * factor
        else:
            out[p.name] = lengths.get(p.name, _twelve(value * factor))
    return validate_params(spec.name, out, partial=True)


def _twelve(v):
    """``v`` with 12 significant digits (13.5 * 1.15 -> 15.525, not 15.524999999999999)."""
    return float(f"{v:.12g}")


def _scaled_lengths(values, old_sf, factor):
    """``{name: value * factor}`` with every ratio to the scale factor kept to the last bit.

    The elements work in units of scale_factor and decide there: 75/30 = 2.5
    units of span draw 2 load arrows, 2.5000000000000004 would draw 3; a hatch
    line through a corner comes and goes the same way. So the rounding of the
    products (and, if need be, of the new scale factor) is chosen to give the
    same quotients.
    """
    first = None
    new_sf = _twelve(old_sf * factor)
    for k in range(17):                        # 0, +1, -1, +2, ... units in the last place
        sf = new_sf + (k + 1) // 2 * (1 if k % 2 else -1) * math.ulp(new_sf)
        out, exact = {"scale_factor": sf}, True
        for name, value in values.items():
            if name == "scale_factor":
                continue
            ratio = value / old_sf
            near = ratio * sf
            for v in (_twelve(value * factor), near, math.nextafter(near, math.inf),
                      math.nextafter(near, -math.inf)):
                if v / sf == ratio:
                    break
            else:
                v, exact = _twelve(value * factor), False
            out[name] = v
        if exact:
            return out
        first = first or out
    return first


def scale_component(obj, factor, cx=0.0, cy=0.0):
    """Return a copy of a component scaled uniformly by ``factor`` about (cx, cy).

    Unlike :func:`MechanicsSketches.base.scale`, which returns a plain group,
    the result is still the element, with its parameters scaled
    (:func:`scale_params`).

    Example:
        >>> s = scale_component(create("beam", ax=0, ay=0, bx=100, by=0, scale_factor=10), 2)
        >>> s["c_type"], s["c_params"]["bx"], s["c_params"]["scale_factor"]
        ('beam', 200.0, 20.0)
    """
    return set_params(obj, scale_params(obj["c_type"], _component_params(obj), factor, cx, cy))
