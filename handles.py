"""Drag handles of every element: where they sit and what dragging one changes.

Pure Python (no Qt). The editor draws and drags what this module declares; an
agent, a script or a test can use the same functions. The public way in is the
registry, which knows the parameters of an object::

    for h in registry.handles(obj):            # Handle objects of a component or primitive
        print(h.name, h.kind, h.x, h.y, h.params)
    changes = registry.drag_handle(obj, "end", 200, 50)     # {"cx": ..., "length": ...}
    new = registry.set_params(obj, changes)                 # or document.update(id, changes)

Kinds of handles:

* ``anchor`` - a point the element is defined by (beam ends, the point of a
  support); dragging moves that point only;
* ``end`` - an end of an element that is stored as point + angle + length
  (arrows, loads, walls) or of a dimension (the measured point at the foot of
  its helper line); dragging it leaves the other end where it is and changes
  length and angle, and the stored point as needed;
* ``point`` - a corner of a polygon or polyline (a rectangle stays one);
* ``size`` - one size: a radius, a width, the length of an axis;
* ``angle`` - the start or end angle of an arc.

A size or angle handle first measures what the dragged point means (a number),
then sets it; ``snap`` may round that number in between, so a snapped size is
a round number even if the handle moves along a slanted line.

How to add handles to an element: write a function ``params -> [Handle]`` and
enter it in :data:`_PROVIDERS`. Elements without an entry get one handle per
anchor. ``tests/test_handles.py`` drags every declared handle.
"""

import math
from dataclasses import dataclass

from .expressions import as_function

__all__ = ["Handle", "KINDS", "handles_for", "is_rectangle", "DIMENSION_LINE", "dimension_between",
           "dimension_feet"]

KINDS = ("anchor", "end", "point", "size", "angle")


@dataclass(frozen=True)
class Handle:
    """One drag handle of an element with given parameters.

    Attributes:
        name: Name of the handle, unique within the element ("a", "tip", "radius").
        kind: One of :data:`KINDS`.
        x, y: Its position in sketch units.
        params: Names of the parameters a drag may change; the first one is
            the parameter the handle is about.
        fixed: The point (x, y) that stays while dragging - the other end, the
            opposite corner, the centre - or None (the element moves).
        axis: Unit vector along which the handle moves, or None (freely).
        value: Size in sketch units or angle in degrees (kinds ``size`` and
            ``angle``), else None.
        label: (English, German) name of the value where the parameter's own
            form label does not fit, else ().
        measured: True for an ``end`` that is a point to be met (the foot of a
            dimension): it belongs on grid points. False: the direction from
            the fixed end is what matters (an arrow), it takes angle steps.
    """

    name: str
    kind: str
    x: float
    y: float
    params: tuple
    fixed: tuple = None
    axis: tuple = None
    value: float = None
    label: tuple = ()
    measured: bool = False
    move: object = None         # (x, y) -> changes               (anchor, end, point)
    measure: object = None      # (x, y) -> value                 (size, angle)
    change: object = None       # value -> changes                (size, angle)

    def drag(self, x, y, snap=None):
        """Parameter changes if the handle is dragged to (x, y).

        Args:
            x, y: The new position in sketch units. Sizes that are too small
                for the element are limited, the fixed point stays anyway.
            snap: Optional function ``value -> value`` that rounds the size or
                angle (kinds ``size`` and ``angle`` only).

        Returns:
            Dict for ``registry.set_params`` / ``SketchDocument.update``.

        Example:
            >>> from MechanicsSketches import registry
            >>> h = registry.handles(registry.create("circle", x=0, y=0, r=10))[1]
            >>> h.name, h.drag(0, 23), h.drag(0, 23, snap=lambda r: 5 * round(r / 5))
            ('radius', {'r': 23.0}, {'r': 25.0})
        """
        if self.move is not None:
            return self.move(float(x), float(y))
        value = self.measure(float(x), float(y))
        return self.change(snap(value) if snap is not None else value)


# =============================================================================
# Numbers and frames
# =============================================================================

def _c(v):
    """A coordinate, length or angle without the noise of the trigonometry."""
    return round(float(v), 6) + 0.0


def _s(v):
    """A ratio (multiple of scale_factor, fraction) with 9 significant digits."""
    return float(f"{float(v):.9g}") + 0.0


def _near(angle, old):
    """``angle`` in the turn nearest to ``old`` (270 dragged to -85 becomes 275)."""
    return _c(old + (angle - old + 180.0) % 360.0 - 180.0)


def _clamp(v, lo, hi=None):
    v = max(v, lo)
    return v if hi is None else min(v, max(lo, hi))


def _val(p, name, default):
    v = p.get(name)
    return float(default if v is None else v)


class _Frame:
    """Local frame of an element: origin and rotation, lengths in sketch units."""

    def __init__(self, x, y, angle_deg=0.0):
        self.x, self.y = float(x), float(y)
        a = math.radians(angle_deg)
        self.c, self.s = math.cos(a), math.sin(a)

    def out(self, lx, ly):
        return (self.x + lx * self.c - ly * self.s, self.y + lx * self.s + ly * self.c)

    def into(self, x, y):
        dx, dy = x - self.x, y - self.y
        return (dx * self.c + dy * self.s, -dx * self.s + dy * self.c)

    def turn(self, ux, uy):
        return (ux * self.c - uy * self.s, ux * self.s + uy * self.c)


def _point_frame(p):
    return _Frame(p["cx"], p["cy"], _val(p, "angle_deg", 0.0))


# =============================================================================
# Building blocks
# =============================================================================

def _anchors(p, pairs):
    """One handle per anchor; the other anchor of a two-point element stays fixed."""
    names = ("position",) if len(pairs) == 1 else ("a", "b")
    if pairs and pairs[0] == ("x0", "y0"):
        names = ("start", "end")
    pts = [(p[a], p[b]) for a, b in pairs]
    out = []
    for i, (a, b) in enumerate(pairs):
        out.append(Handle(names[i], "anchor", pts[i][0], pts[i][1], (a, b),
                          fixed=pts[1 - i] if len(pts) == 2 else None,
                          move=lambda x, y, a=a, b=b: {a: _c(x), b: _c(y)}))
    return out


def _ends(names, p0, p1, params, shortest, build, measured=False):
    """Two end handles; ``build(p0, p1)`` gives the parameters of the element between them.

    The dragged end comes no nearer to the fixed one than ``shortest``.
    """
    def handle(i):
        here, fixed = (p0, p1) if i == 0 else (p1, p0)

        def move(x, y):
            dx, dy = x - fixed[0], y - fixed[1]
            d = math.hypot(dx, dy)
            if d < shortest:
                if d < 1e-9 * max(1.0, shortest):        # onto the fixed end: keep the direction
                    dx, dy = here[0] - fixed[0], here[1] - fixed[1]
                    d = math.hypot(dx, dy)
                    if d == 0:
                        dx, dy, d = 1.0, 0.0, 1.0
                x, y = fixed[0] + dx / d * shortest, fixed[1] + dy / d * shortest
            return build((x, y), fixed) if i == 0 else build(fixed, (x, y))
        return Handle(names[i], "end", here[0], here[1], params, fixed=fixed, move=move,
                      measured=measured)
    return [handle(0), handle(1)]


def _between(a, b):
    """(unit vector, distance) from a to b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy)
    return (dx / d, dy / d), d


def _size(name, f, at, axis, param, value, measure, change, lo, hi=None, params=None, label=(),
          fixed=(0.0, 0.0)):
    """A size handle at the local point ``at`` of frame ``f`` moving along the local ``axis``.

    ``measure(lx, ly)`` gets local coordinates; ``change(value)`` a value within [lo, hi].
    """
    x, y = f.out(*at)
    return Handle(name, "size", x, y, params or (param,), fixed=f.out(*fixed), axis=f.turn(*axis),
                  value=value, label=label, measure=lambda px, py: measure(*f.into(px, py)),
                  change=lambda v: change(_clamp(v, lo, hi)))


def _edge(name, f, at, axis, param, size, lo, hi=None):
    """The edge of a box centred at (cx, cy); the opposite edge stays, so the centre moves."""
    def change(v):
        k = 0.5 * (v - size)
        x, y = f.out(k * axis[0], k * axis[1])
        return {param: _c(v), "cx": _c(x), "cy": _c(y)}
    half = 0.5 * size
    return _size(name, f, at, axis, param, size,
                 lambda lx, ly: lx * axis[0] + ly * axis[1] + half, change, lo, hi,
                 params=(param, "cx", "cy"), fixed=(-half * axis[0], -half * axis[1]))


def _swept(value, fixed, old):
    """The dragged angle in the turn that keeps the sense of the arc (0 < |sweep| <= 360)."""
    if old >= fixed:
        return fixed + ((value - fixed) % 360.0 or 360.0)
    return fixed - ((fixed - value) % 360.0 or 360.0)


def _arc_angles(f, a, b, t1, t2):
    """Handles for theta1 and theta2 of an (elliptical) arc with semi-axes a, b in frame ``f``."""
    def handle(name, param, t, other):
        tr = math.radians(t)
        at = (a * math.cos(tr), b * math.sin(tr))
        d = math.hypot(a * math.sin(tr), b * math.cos(tr)) or 1.0
        x, y = f.out(*at)

        def measure(px, py):
            lx, ly = f.into(px, py)
            return math.degrees(math.atan2(ly / b, lx / a))

        def change(v):
            return {param: _c(_swept(v, other, t))}
        return Handle(name, "angle", x, y, (param,), fixed=f.out(0.0, 0.0),
                      axis=f.turn(-a * math.sin(tr) / d, b * math.cos(tr) / d), value=t,
                      measure=measure, change=change)
    return [handle("start", "theta1", t1, t2), handle("end", "theta2", t2, t1)]


def _direction(t):
    return (math.cos(math.radians(t)), math.sin(math.radians(t)))


def _radius(name, f, t, param, r, lo, change, hi=None, **kw):
    """A radius handle on the circle at the local direction ``t`` degrees; the circle passes
    through the dragged point wherever that is."""
    u = _direction(t)
    return _size(name, f, (r * u[0], r * u[1]), u, param, r, math.hypot, change, lo, hi, **kw)


# =============================================================================
# Elements between two points
# =============================================================================

_AB = (("ax", "ay"), ("bx", "by"))


def _ab_frame(p):
    """(frame at A with x towards B, distance A-B); distance 0 if they coincide."""
    dx, dy = p["bx"] - p["ax"], p["by"] - p["ay"]
    return _Frame(p["ax"], p["ay"], math.degrees(math.atan2(dy, dx))), math.hypot(dx, dy)


def _spring(p):
    hs = _anchors(p, _AB)
    f, length = _ab_frame(p)
    if length > 0:
        sf = p["scale_factor"]
        width = p["width"] * sf
        lead = min(p["lead"] * sf, 0.25 * length)
        n = max(1, int(round(p["coils"])))
        t = ((n - 1) // 2 + 0.25) / n                       # an apex near the middle
        hs.append(_size("width", f, (lead + (length - 2 * lead) * t, 0.5 * width), (0.0, 1.0),
                        "width", width, lambda _x, y: 2 * y, lambda v: {"width": _s(v / sf)},
                        0.2 * sf, fixed=(0.5 * length, 0.0)))
    return hs


def _damper(p):
    hs = _anchors(p, _AB)
    f, length = _ab_frame(p)
    if length > 0:
        sf = p["scale_factor"]
        width = p["width"] * sf
        cyl = min(max(p["cylinder"] * length, 1.2 * width), 0.8 * length)
        mid = (0.5 * length, 0.0)
        hs.append(_size("width", f, (0.5 * length, 0.5 * width), (0.0, 1.0), "width", width,
                        lambda _x, y: 2 * y, lambda v: {"width": _s(v / sf)}, 0.4 * sf, fixed=mid))
        shortest = max(0.1 * length, 1.2 * width)
        if shortest < 0.8 * length:
            hs.append(_size("cylinder", f, (0.5 * length + 0.5 * cyl, 0.0), (1.0, 0.0), "cylinder",
                            cyl, lambda x, _y: 2 * x - length,
                            lambda v: {"cylinder": _s(v / length)}, shortest, 0.8 * length,
                            fixed=mid))
    return hs


def _peak(f):
    """(t, f(t)) where |f| is largest on [0, 1]; (0.5, 0) if f is zero."""
    t = max((k / 160 for k in range(161)), key=lambda s: (round(abs(f(s)), 9), -abs(s - 0.5)))
    return t, f(t)


def _deflected_beam(p):
    hs = _anchors(p, _AB)
    f, length = _ab_frame(p)
    t, top = _peak(as_function(p["deflection"], lambda _t: 0.0))
    if length > 0 and abs(top) > 1e-9:
        amp = _val(p, "amplitude", 1.5 * p["scale_factor"])
        side = -1.0 if top > 0 else 1.0                     # f > 0 is drawn right of A->B
        hs.append(_size("amplitude", f, (t * length, -amp * top), (0.0, side), "amplitude",
                        amp * abs(top), lambda _x, y: side * y,
                        lambda v: {"amplitude": _s(v / abs(top))}, -math.inf,
                        fixed=(t * length, 0.0)))
    return hs


def _diagram(p):
    hs = _anchors(p, _AB)
    f, length = _ab_frame(p)
    t, top = _peak(as_function(p["values"], lambda _t: 0.0))
    if length > 0 and abs(top) > 1e-9:
        sf = p["scale_factor"]
        ordinate = _val(p, "scale", 2.0 * sf) * abs(top)
        side = math.copysign(1.0, top) * (-1.0 if p["side"] == "right" else 1.0)
        hs.append(_size("scale", f, (t * length, side * ordinate), (0.0, side), "scale", ordinate,
                        lambda _x, y: side * y, lambda v: {"scale": _s(v / abs(top))}, 0.1 * sf,
                        fixed=(t * length, 0.0)))
    return hs


def _leader_line(p):
    hs = _anchors(p, (("x0", "y0"), ("x1", "y1")))
    dx, dy = p["x1"] - p["x0"], p["y1"] - p["y0"]
    length = math.hypot(dx, dy)
    if p["style"] == "bezier" and length > 0:
        f = _Frame(p["x0"], p["y0"], math.degrees(math.atan2(dy, dx)))
        bend = 0.5 * p["curvature"] * length                # the curve's middle above the chord
        hs.append(_size("curvature", f, (0.5 * length, bend), (0.0, 1.0), "curvature", bend,
                        lambda _x, y: y, lambda v: {"curvature": _s(2 * v / length)}, -math.inf,
                        fixed=(0.5 * length, 0.0)))
    return hs


# =============================================================================
# Elements of a point, an angle and a length: two end handles
# =============================================================================

def _arrow(p):
    sf = p["scale_factor"]
    head = 0.5 * p["head_scale"] * sf
    back = head if p["heads"] in ("start", "both") else 0.0
    front = head if p["heads"] in ("end", "both") else 0.0
    f = _point_frame(p)

    def build(tail, tip):
        u, d = _between(tail, tip)
        return {"cx": _c(tail[0] + back * u[0]), "cy": _c(tail[1] + back * u[1]),
                "length": _c(d - back - front),
                "angle_deg": _near(math.degrees(math.atan2(u[1], u[0])), p["angle_deg"])}
    return _ends(("tail", "tip"), f.out(-back, 0.0), f.out(p["length"] + front, 0.0),
                 ("length", "angle_deg", "cx", "cy"), back + front + 0.2 * sf, build)


def _pushing(shortest):
    """Force and moment vector: from the point (cx, cy) they act on to the tail."""
    def provider(p):
        sf = p["scale_factor"]
        gap = 0.1 if p["tip_at_surface"] else 0.5
        f = _point_frame(p)
        length = max(float(p["arrow_length"]), shortest) if shortest > 1.5 else p["arrow_length"]

        def build(point, tail):
            u, d = _between(point, tail)
            return {"cx": _c(point[0]), "cy": _c(point[1]), "arrow_length": _s(d / sf - gap),
                    "angle_deg": _near(math.degrees(math.atan2(-u[0], u[1])), p["angle_deg"])}
        return _ends(("point", "tail"), f.out(0.0, 0.0), f.out(0.0, (gap + length) * sf),
                     ("arrow_length", "angle_deg", "cx", "cy"), (gap + shortest) * sf, build)
    return provider


def _pulling(shortest):
    """Pulling force and moment vector: from the tail (cx, cy) to the tip."""
    def provider(p):
        sf = p["scale_factor"]
        f = _point_frame(p)
        length = max(float(p["arrow_length"]), shortest) if shortest > 1.5 else p["arrow_length"]

        def build(tail, tip):
            u, d = _between(tail, tip)
            return {"cx": _c(tail[0]), "cy": _c(tail[1]), "arrow_length": _s(d / sf),
                    "angle_deg": _near(math.degrees(math.atan2(u[0], -u[1])), p["angle_deg"])}
        return _ends(("tail", "tip"), f.out(0.0, 0.0), f.out(0.0, -length * sf),
                     ("arrow_length", "angle_deg", "cx", "cy"), shortest * sf, build)
    return provider


def _span(param, shortest, upright=False):
    """Elements stored by the centre (cx, cy) of a span of length ``param`` in the direction
    angle_deg (``upright``: angle 0 is the vertical span)."""
    turn = 90.0 if upright else 0.0

    def provider(p):
        sf = p["scale_factor"]
        f = _Frame(p["cx"], p["cy"], p["angle_deg"] + turn)
        half = 0.5 * (_val(p, param, 0.0) if param != "abs_length" else
                      _val(p, param, 2.5 * _val(p, "length", 1.0) * sf))

        def build(a, b):
            u, d = _between(a, b)
            return {"cx": _c(0.5 * (a[0] + b[0])), "cy": _c(0.5 * (a[1] + b[1])), param: _c(d),
                    "angle_deg": _near(math.degrees(math.atan2(u[1], u[0])) - turn,
                                       p["angle_deg"])}
        return _ends(("start", "end"), f.out(-half, 0.0), f.out(half, 0.0),
                     (param, "angle_deg", "cx", "cy"), shortest * sf, build)
    return provider


def _spring_support(p):
    sf = p["scale_factor"]
    f = _point_frame(p)

    def build(point, ground):
        u, d = _between(point, ground)
        return {"cx": _c(point[0]), "cy": _c(point[1]), "spring_length": _s(d / sf),
                "angle_deg": _near(math.degrees(math.atan2(u[0], -u[1])), p["angle_deg"])}
    return _ends(("point", "ground"), f.out(0.0, 0.0), f.out(0.0, -p["spring_length"] * sf),
                 ("spring_length", "angle_deg", "cx", "cy"), 1.0 * sf, build)


# =============================================================================
# Dimensions with helper lines
# =============================================================================

#: Distance of the drawn arrow line from the line through the element's end points, in scale
#: factors (``dy_c`` in ``elements.make_dimension_arrow``).
DIMENSION_LINE = 0.675


def dimension_between(name, p, q, gap, side=1):
    """Position parameters of a dimension that measures from ``p`` to ``q`` and stands off.

    The end points of the element are shifted sideways by ``gap`` and the helper lines get that
    length: they end exactly at p and q. The arrow line is :data:`DIMENSION_LINE` scale factors
    further out.

    Args:
        name: "dimension_arrow" (centre, length, angle) or "dimension_arrow_pp" (two points).
        p, q: The measured points (x, y), not equal.
        gap: Length of the helper lines in sketch units.
        side: 1 = to the left of the direction p -> q, -1 = to the right.

    Returns:
        The parameters that say where the dimension is, helper lines included.

    Example:
        >>> d = dimension_between("dimension_arrow_pp", (0, 0), (90, 0), 20)
        >>> d["ay"], d["by"], d["helper_line_1_length"]
        (20.0, 20.0, 20.0)
    """
    if side < 0:               # the element draws on the left of its direction
        p, q = q, p
    (ux, uy), length = _between(p, q)
    a = (_c(p[0] - uy * gap), _c(p[1] + ux * gap))
    b = (_c(q[0] - uy * gap), _c(q[1] + ux * gap))
    if name == "dimension_arrow_pp":
        out = {"ax": a[0], "ay": a[1], "bx": b[0], "by": b[1]}
    else:
        out = {"length": _c(length), "angle_deg": _c(math.degrees(math.atan2(uy, ux))),
               "cx": _c((a[0] + b[0]) / 2), "cy": _c((a[1] + b[1]) / 2)}
    out["helper_line_1_length"] = out["helper_line_2_length"] = _c(gap)
    return out


def dimension_feet(params):
    """The two measured points of a dimension: where its helper lines end.

    Without helper lines these are the end points of the element.
    """
    f, length = _dimension_frame(params)
    return (f.out(0.0, -params["helper_line_1_length"]),
            f.out(length, -params["helper_line_2_length"]))


def _dimension_frame(p):
    """(frame at the first end point with x along the dimension, its length)."""
    if "ax" in p:
        return _ab_frame(p)
    x, y = _point_frame(p).out(-0.5 * p["length"], 0.0)
    return _Frame(x, y, p["angle_deg"]), p["length"]


def _dimension(name):
    """The feet of the helper lines (the measured points) and the distance of the arrow line.

    A foot takes the arrow line with it at the same distance. If the helper lines differ in
    length, the dimension measures along a direction of its own (the horizontal distance of two
    points at different heights): then the arrow line keeps its place and direction.
    """
    two_points = name == "dimension_arrow_pp"
    names = ("a", "b") if two_points else ("start", "end")
    helpers = ("helper_line_1_length", "helper_line_2_length")
    place = ("ax", "ay", "bx", "by") if two_points else ("length", "angle_deg", "cx", "cy")

    def provider(p):
        sf = p["scale_factor"]
        f, length = _dimension_frame(p)
        if length <= 0:
            return _anchors(p, _AB if two_points else _CXY)
        h1, h2 = (float(p[h]) for h in helpers)
        feet = dimension_feet(p)
        shortest, line = 1.2 * sf, DIMENSION_LINE * sf
        even = abs(h1 - h2) <= 1e-6 * sf
        least = min(h1, h2)

        def between(a, b, gap, side=1):
            out = dimension_between(name, a, b, gap, side)
            if not two_points:
                out["angle_deg"] = _near(out["angle_deg"], p["angle_deg"])
            return out

        def foot(i):                            # lengths differ: one foot on its own
            def move(x, y):
                lx, ly = f.into(x, y)
                a, b = (min(lx, length - shortest), length) if i == 0 else (0.0, max(lx, shortest))
                a, b = f.out(a, 0.0), f.out(b, 0.0)
                out = {helpers[i]: _c(-ly)}
                if two_points:
                    out.update({"ax": _c(a[0]), "ay": _c(a[1])} if i == 0 else
                               {"bx": _c(b[0]), "by": _c(b[1])})
                else:
                    out.update(length=_c(math.hypot(b[0] - a[0], b[1] - a[1])),
                               cx=_c((a[0] + b[0]) / 2), cy=_c((a[1] + b[1]) / 2))
                return out
            own = place[2 * i:2 * i + 2] if two_points else ("length", "cx", "cy")
            return Handle(names[i], "end", feet[i][0], feet[i][1], (helpers[i],) + own, move=move,
                          measured=True)

        def shift(v):                           # v: length of the (shorter) helper line
            if even:                            # negative: on the other side of the object
                return between(feet[0], feet[1], abs(v), 1 if math.copysign(1.0, v) > 0 else -1)
            d = max(v, 0.0) - least
            x, y = f.out(0.0, d)
            dx, dy = x - f.x, y - f.y
            out = {n: _c(p[n] + (dx if n.endswith("x") else dy)) for n in place if n[-1] in "xy"}
            out.update({helpers[0]: _c(h1 + d), helpers[1]: _c(h2 + d)})
            return out

        def measure(_lx, ly):
            t = ly + least                      # from the measured points to the mouse
            return math.copysign(max(abs(t) - line, 0.0), t)
        ends = _ends(names, feet[0], feet[1], place + helpers, shortest,
                     lambda a, b: between(a, b, h1), measured=True) if even else [foot(0), foot(1)]
        return ends + [_size("distance", f, (0.5 * length, line), (0.0, 1.0), helpers[0], least,
                             measure, shift, -math.inf, params=helpers + place,
                             label=("Extension lines", "Maßhilfslinien"),
                             fixed=(0.5 * length, -least))]
    return provider


# =============================================================================
# Elements around a point: sizes
# =============================================================================

_CXY = (("cx", "cy"),)


def _coordinate_system(p):
    sf = p["scale_factor"]
    f = _point_frame(p)
    head = 0.5 * sf                                         # the arrow head beyond the length
    hs = _anchors(p, _CXY)
    for i, axis in ((1, (1.0, 0.0)), (2, (0.0, 1.0))):
        name = f"abs_length_ax{i}"
        length = _val(p, name, 3.0 * sf)
        hs.append(_size(f"axis{i}", f, ((length + head) * axis[0], (length + head) * axis[1]), axis,
                        name, length,
                        lambda x, y, axis=axis: x * axis[0] + y * axis[1] - head,
                        lambda v, name=name: {name: _c(v)}, 0.5 * sf))
    return hs


def _moment(p):
    sf = p["scale_factor"]
    f = _point_frame(p)
    middle = 5.0 if p["sense"] == "cw" else 175.0           # of the arc -35..45 or its mirror image
    return _anchors(p, _CXY) + [_radius("radius", f, middle, "radius", p["radius"] * sf, 0.5 * sf,
                                        lambda v: {"radius": _s(v / sf)})]


def _angle_arc(p):
    f = _Frame(p["cx"], p["cy"])
    r, t1, t2 = p["radius"], p["theta1"], p["theta2"]
    return (_anchors(p, _CXY) + _arc_angles(f, r, r, t1, t2)
            + [_radius("radius", f, 0.5 * (t1 + t2), "radius", r, 0.5 * p["scale_factor"],
                       lambda v: {"radius": _c(v)})])


def _curved_beam(p):
    sf = p["scale_factor"]
    f = _Frame(p["cx"], p["cy"])
    r, t1, t2 = _val(p, "radius", 5.0 * sf), p["theta1"], p["theta2"]
    half = 0.5 * _val(p, "height", 0.8 * sf)
    return (_anchors(p, _CXY) + _arc_angles(f, r, r, t1, t2)
            + [_radius("radius", f, 0.5 * (t1 + t2), "radius", r, 1.05 * half,
                       lambda v: {"radius": _c(v)})])


def _torsion_spring(p):
    sf = p["scale_factor"]
    turns, r0 = p["turns"], p["r0"] * sf
    f = _Frame(p["cx"], p["cy"])
    return _anchors(p, _CXY) + [
        _radius("outer", f, _val(p, "angle_deg", 0.0) + 360.0 * turns, "dr",
                r0 + p["dr"] * turns * sf, r0 + 0.02 * turns * sf,
                lambda v: {"dr": _s((v - r0) / (turns * sf))},
                label=("Outer radius", "Außenradius"))]


def _pulley(p):
    f = _Frame(p["cx"], p["cy"], _val(p, "angle_deg", 90.0))
    r = _val(p, "radius", 1.5 * p["scale_factor"])
    return _anchors(p, _CXY) + [_radius("radius", f, -90.0, "radius", r, 0.3 * p["scale_factor"],
                                        lambda v: {"radius": _c(v)})]


def _gear(p, side_view):
    f = _point_frame(p)
    ri, ra, tf = p["r_i"], p["r_a"], p["tooth_fraction"]
    root, tip = 1.0 - 0.5 * tf, 1.0 + 0.5 * tf              # tooth root and tip in units of r_a
    hs = _anchors(p, _CXY)

    def bore(v):
        return {"r_i": _c(v)}

    def pitch(v):
        return {"r_a": _c(v)}
    smallest = max(ri / root * 1.02, 0.02 * ra)
    if side_view:
        hs.append(_radius("inner", f, 90.0, "r_i", ri, 0.0, bore, hi=0.98 * ra * root))
        hs.append(_size("outer", f, (ra * tip, 0.0), (1.0, 0.0), "r_a", ra,
                        lambda x, y: math.hypot(x, y) / tip, pitch, smallest))
    else:
        hs.append(_size("inner", f, (0.0, ri), (0.0, 1.0), "r_i", ri, lambda _x, y: y, bore, 0.0,
                        0.98 * ra * root))
        hs.append(_size("outer", f, (0.0, ra * tip), (0.0, 1.0), "r_a", ra, lambda _x, y: y / tip,
                        pitch, smallest))
        hs.append(_size("width", f, (0.5 * p["b"], 0.5 * (ri + ra * root)), (1.0, 0.0), "b", p["b"],
                        lambda x, _y: 2 * x, lambda v: {"b": _c(v)}, 0.02 * p["b"]))
    return hs


def _mass(p):
    sf = p["scale_factor"]
    f = _point_frame(p)
    w, h = _val(p, "width", 3.0 * sf), _val(p, "height", 2.0 * sf)
    return _anchors(p, _CXY) + [
        _edge("width", f, (0.5 * w, 0.0), (1.0, 0.0), "width", w, 0.2 * sf),
        _edge("height", f, (0.0, 0.5 * h), (0.0, 1.0), "height", h, 0.2 * sf)]


def _stress_element(p):
    f = _point_frame(p)
    size = _val(p, "size", 2.5 * p["scale_factor"])
    k = math.sqrt(0.5)
    # the corner between the tails of the shear arrows: free of arrow heads and labels
    s = -1.0 if p["tau"] == "negative" else 1.0
    return _anchors(p, _CXY) + [
        _size("size", f, (0.5 * s * size, -0.5 * size), (s * k, -k), "size", size,
              lambda x, y: s * x - y, lambda v: {"size": _c(v)}, 0.5 * p["scale_factor"])]


def _rigid_corner(p):
    sf = p["scale_factor"]
    f = _Frame(p["cx"], p["cy"], p["angle_deg"] + 0.5 * p["corner_angle"])       # x = bisector
    half = math.radians(0.5 * p["corner_angle"])
    inner = _val(p, "beam_height", 0.8 * sf) * 0.5 / math.sin(half)              # inner corner
    leg = p["size"] * sf
    return _anchors(p, _CXY) + [
        _size("size", f, (inner + leg * math.cos(half), 0.0), (1.0, 0.0), "size", leg,
              lambda x, _y: (x - inner) / math.cos(half), lambda v: {"size": _s(v / sf)}, 0.1 * sf,
              fixed=(inner, 0.0))]


def _cross_section(p):
    sf, shape = p["scale_factor"], p["shape"]
    f = _point_frame(p)
    b, h = _val(p, "b", 2.0 * sf), _val(p, "h", 3.0 * sf)
    t = _val(p, "t", 0.3 * sf)
    tf = _val(p, "tf", t)
    hb, hh = 0.5 * b, 0.5 * h
    follows = p.get("tf") is None                           # t also sets the flanges
    small = 0.02 * sf
    hs = _anchors(p, _CXY)

    def wall(name, at, axis, value, measure, hi):
        return _size(name, f, at, axis, name, value, measure, lambda v: {name: _c(v)}, small,
                     0.98 * hi, fixed=at)
    if shape in ("circle", "tube"):
        lo = 2.05 * t if shape == "tube" else 0.1 * sf
        hs.append(_size("b", f, (hb, 0.0), (1.0, 0.0), "b", b, lambda x, y: 2 * math.hypot(x, y),
                        lambda v: {"b": _c(v)}, lo, label=("Diameter", "Durchmesser")))
        if shape == "tube":
            hs.append(wall("t", (-(hb - t), 0.0), (1.0, 0.0), t, lambda x, y: hb - math.hypot(x, y),
                           hb))
        return hs
    lo_b = {"rectangle": 0.1 * sf, "box": 2.05 * t}.get(shape, 1.05 * t)
    lo_h = {"rectangle": 0.1 * sf, "T": 1.05 * tf, "L": 1.05 * tf}.get(shape, 2.05 * tf)
    at_b = {"I": (hb, hh - 0.5 * tf), "T": (hb, hh - 0.5 * tf), "U": (hb, hh - 0.5 * tf),
            "L": (hb, -hh + 0.5 * tf)}.get(shape, (hb, 0.0))
    at_h = (-hb + 0.5 * t, hh) if shape == "L" else (0.0, hh)
    hs.append(_edge("b", f, at_b, (1.0, 0.0), "b", b, lo_b))
    hs.append(_edge("h", f, at_h, (0.0, 1.0), "h", h, lo_h))
    if shape == "rectangle":
        return hs
    flange = 0.5 * h if shape in ("box", "I", "U") else h                        # limit of tf
    web = 0.5 * b if shape == "box" else b                                       # limit of t
    if follows:
        web = min(web, flange)
    if shape in ("I", "T"):
        hs.append(wall("t", (0.5 * t, -0.25 * h), (1.0, 0.0), t, lambda x, _y: 2 * x, web))
        hs.append(wall("tf", (0.25 * t + 0.5 * hb, hh - tf), (0.0, 1.0), tf, lambda _x, y: hh - y,
                       flange))
    else:                                                   # box, U, L: the wall on the left
        hs.append(wall("t", (-hb + t, 0.0), (1.0, 0.0), t, lambda x, _y: x + hb, web))
        if shape == "U":
            hs.append(wall("tf", (0.5 * t, hh - tf), (0.0, 1.0), tf, lambda _x, y: hh - y, flange))
        else:
            hs.append(wall("tf", (0.5 * t, -hh + tf), (0.0, 1.0), tf, lambda _x, y: y + hh, flange))
    return hs


# =============================================================================
# Primitives
# =============================================================================

_XY = (("x", "y"),)
_RADIUS = ("Radius", "Radius")


def _circle(p):
    return _anchors(p, _XY) + [_radius("radius", _Frame(p["x"], p["y"]), 0.0, "r", p["r"],
                                       0.02 * p["r"], lambda v: {"r": _c(v)})]


def _ellipse(p):
    f = _Frame(p["x"], p["y"], _val(p, "angle", 0.0))
    return _anchors(p, _XY) + [
        _size("rx", f, (p["rx"], 0.0), (1.0, 0.0), "rx", p["rx"], lambda x, _y: x,
              lambda v: {"rx": _c(v)}, 0.02 * p["rx"]),
        _size("ry", f, (0.0, p["ry"]), (0.0, 1.0), "ry", p["ry"], lambda _x, y: y,
              lambda v: {"ry": _c(v)}, 0.02 * p["ry"])]


def _arc(p):
    hs = _anchors(p, _XY)
    a, b = 0.5 * p["width"], 0.5 * p["height"]
    if a <= 0 or b <= 0:
        return hs
    t1, t2 = p["theta1"], p["theta2"]
    f = _Frame(p["x"], p["y"], _val(p, "angle", 0.0))
    hs += _arc_angles(f, a, b, t1, t2)
    if abs(a - b) <= 1e-9 * a:
        return hs + [_radius("radius", f, 0.5 * (t1 + t2), "width", a, 0.02 * a,
                             lambda v: {"width": _c(2 * v), "height": _c(2 * v)},
                             params=("width", "height"), label=_RADIUS)]

    def drawn(t):                                           # is this end of a semi-axis on the arc?
        lo, sweep = min(t1, t2), abs(t2 - t1)
        return (t - lo) % 360.0 <= sweep
    for name, half, ends in (("width", a, (0, 180)), ("height", b, (90, 270))):
        for t in ends:
            if drawn(t):
                ux, uy = (round(c) + 0.0 for c in _direction(t))
                hs.append(_size(name, f, (half * ux, half * uy), (ux, uy), name, 2 * half,
                                lambda x, y, ux=ux, uy=uy: 2 * (x * ux + y * uy),
                                lambda v, name=name: {name: _c(v)}, 0.04 * half))
                break
    return hs


def is_rectangle(pts):
    """True for the four corners of a rectangle, whatever its direction.

    Example:
        >>> is_rectangle([(0, 0), (4, 0), (4, 2), (0, 2)]), is_rectangle([(0, 0), (4, 0), (5, 2), (1, 2)])
        (True, False)
    """
    if len(pts) != 4:
        return False
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts
    ux, uy, vx, vy = x1 - x0, y1 - y0, x3 - x0, y3 - y0
    w, h = math.hypot(ux, uy), math.hypot(vx, vy)
    if w == 0 or h == 0:
        return False
    tol = 1e-6 * max(w, h)
    return (abs(ux * vx + uy * vy) <= 1e-6 * w * h and abs(x2 - x1 - vx) <= tol
            and abs(y2 - y1 - vy) <= tol)


def _rectangle(pts):
    """Corners (the opposite corner stays) and edges (the opposite edge stays)."""
    (x0, y0), (x1, y1), _p2, (x3, y3) = pts
    w, h = math.hypot(x1 - x0, y1 - y0), math.hypot(x3 - x0, y3 - y0)
    f = _Frame(x0, y0, math.degrees(math.atan2(y1 - y0, x1 - x0)))
    if f.into(x3, y3)[1] < 0:
        h = -h                                              # drawn clockwise: y runs down
    # corner i lies on the sides s[i] (0 or w) and t[i] (0 or h)
    side_s, side_t = (0, 1, 1, 0), (0, 0, 1, 1)

    def points(s, t):
        return {"points": [tuple(_c(v) for v in f.out(s[side_s[i]], t[side_t[i]]))
                           for i in range(4)]}
    hs = []
    for i in range(4):
        def move(x, y, i=i):
            lx, ly = f.into(x, y)
            s, t = [0.0, w], [0.0, h]
            s[side_s[i]], t[side_t[i]] = lx, ly
            return points(s, t)
        hs.append(Handle(f"corner{i + 1}", "point", pts[i][0], pts[i][1], ("points",),
                         fixed=tuple(pts[(i + 2) % 4]), move=move))
    width, height = ("Width", "Breite"), ("Height", "Höhe")
    for k, (name, value, label) in enumerate((("edge1", h, height), ("edge2", w, width),
                                              ("edge3", h, height), ("edge4", w, width))):
        far = k in (1, 2)                                   # the side at w or h moves
        across = k in (0, 2)                                # an edge along x moves in y
        size, sign = abs(value), math.copysign(1.0, value)
        out = sign if far else -sign                        # direction away from the rectangle
        axis = (0.0, out) if across else (out, 0.0)
        mid = (0.5 * w, value if far else 0.0) if across else (value if far else 0.0, 0.5 * h)

        def measure(lx, ly, across=across, out=out, opposite=0.0 if far else size):
            return out * (ly if across else lx) + opposite

        def change(v, across=across, far=far, sign=sign, value=value):
            s, t = [0.0, w], [0.0, h]
            line = t if across else s
            if far:
                line[1] = sign * v
            else:
                line[0] = value - sign * v
            return points(s, t)
        fixed = (mid[0], 0.0 if far else value) if across else (0.0 if far else value, mid[1])
        hs.append(_size(name, f, mid, axis, "points", size, measure, change, 0.02 * size,
                        label=label, fixed=fixed))
    return hs


def _polygon(p):
    pts = [(float(x), float(y)) for x, y in p.get("points") or []]
    if is_rectangle(pts):
        return _rectangle(pts)
    return _polyline(p)


def _polyline(p):
    pts = [(float(x), float(y)) for x, y in p.get("points") or []]
    hs = []
    for i, (x, y) in enumerate(pts):
        def move(nx, ny, i=i):
            new = list(pts)
            new[i] = (_c(nx), _c(ny))
            return {"points": new}
        fixed = None if len(pts) < 2 else pts[i - 1] if i else pts[1]
        hs.append(Handle(f"point{i + 1}", "point", x, y, ("points",), fixed=fixed, move=move))
    return hs


# =============================================================================
# The table
# =============================================================================

#: Element -> function of its parameters that returns its handles. Elements that are
#: not listed have one handle per anchor (supports, hinges, beams, ropes ...).
_PROVIDERS = {
    # two points, and a size across them
    "spring": _spring, "damper": _damper, "deflected_beam": _deflected_beam,
    "internal_force_diagram": _diagram, "leader_line": _leader_line,
    # point + angle + length: two ends
    "arrow": _arrow, "force": _pushing(1.0), "moment_arrow": _pushing(1.6),
    "force_pull": _pulling(1.0), "moment_arrow_pull": _pulling(1.6),
    "distributed_load": _span("length", 1.0), "shear_distributed_load": _span("length", 1.0),
    "ground_hatching": _span("length", 0.6), "wall_hatching": _span("length", 0.6, upright=True),
    "fixed_support": _span("abs_length", 0.6, upright=True),
    "dimension_arrow": _dimension("dimension_arrow"),
    "dimension_arrow_pp": _dimension("dimension_arrow_pp"),
    "dimension_thickness": _span("thickness", 0.1),
    "spring_support": _spring_support,
    # a point and sizes
    "coordinate_system": _coordinate_system, "moment": _moment, "angle_arc": _angle_arc,
    "curved_beam": _curved_beam, "torsion_spring": _torsion_spring, "pulley": _pulley,
    "gear_cut": lambda p: _gear(p, False), "gear_side": lambda p: _gear(p, True),
    "mass": _mass, "stress_element": _stress_element, "rigid_corner": _rigid_corner,
    "cross_section": _cross_section,
    # primitives
    "circle": _circle, "ellipse": _ellipse, "arc": _arc, "polygon": _polygon,
    "polyline": _polyline,
}


def handles_for(name, params, anchors=()):
    """The handles of an element with the given complete parameters.

    Args:
        name: Element or primitive name.
        params: All its parameters (``registry.get_params``).
        anchors: The element's anchor pairs (``ElementSpec.anchors``).

    Returns:
        List of :class:`Handle`: anchors and ends first, then sizes and
        angles. Empty if the parameters are unusable (a file with a text
        where a number belongs).

    Example:
        >>> [h.name for h in handles_for("hinge", {"cx": 1, "cy": 2}, (("cx", "cy"),))]
        ['position']
    """
    provider = _PROVIDERS.get(name)
    try:
        hs = provider(params) if provider is not None else _anchors(params, tuple(anchors))
        ok = all(math.isfinite(h.x) and math.isfinite(h.y) for h in hs)
    except (TypeError, ValueError, KeyError, ZeroDivisionError, OverflowError):
        return []
    return hs if ok else []
