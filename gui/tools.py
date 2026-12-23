"""Canvas tools: selecting/moving/editing (SelectTool) and placing elements (PlaceTool).

Every tool shows its live state without touching the document (offsets of
the scene items, translucent previews, overlay drawings) and commits ONE
document operation when the gesture ends:

* drag objects            -> ``move``
* drag a handle           -> ``update`` of the parameters the registry
  declares for it (:mod:`MechanicsSketches.handles`)
* drag the frame          -> ``scale`` about the reference point of a single
  element that has one (a support stays on its beam end), else about the
  opposite corner; Shift swaps
* drag the rotate handle  -> ``rotate`` about the pivot (an element's anchor
  for a single one-anchor element, else the centre of the selection)
* rubber band             -> selection only
* place an element        -> ``add`` (a dimension: two measured points, then side and distance;
  polygon and polyline: click the points, right click / Enter / double click finishes)

Changes of the document during a gesture (an agent, the code panel) are
taken into account: the tool works with ids, re-applies its offsets to
rebuilt items and cancels if its objects disappear.
"""

import math

from .. import base, registry
from ..document import _walk
from ..handles import DIMENSION_LINE, dimension_between
from . import overlay
from .i18n import label_of, language, tr
from .qt import QPointF, QRectF, Qt, event_pos
from .settings import positive

DRAG_THRESHOLD_PX = 4
PICK_TOLERANCE_PX = 4
ROTATE_HANDLE_PX = 28
#: The selection frame can be grabbed this far outside its line (inside: up to the drawing).
FRAME_OUTSIDE_PX = 4
#: Handles nearer than this to another one are left out until the user zooms in.
HANDLE_SPACING_PX = 14
#: Objects smaller than this on the screen (and ends nearer together) show no handles.
SMALL_PX = 22

#: Dragging the frame this far (or further: the distance of the grabbed place from the point that
#: stays) doubles the size.
MIN_LEVER_PX = 24

#: Values for required, non-anchor parameters of newly placed elements.
PLACE_DEFAULTS = {"theta1": 0.0, "theta2": 60.0, "text": "Text"}
#: The same for lengths, in multiples of the scale factor for new elements: whatever that is set
#: to, a new circle or arc has the size of the supports and forces next to it.
PLACE_SIZES = {"length": 4.0, "radius": 3.0, "r": 1.5, "width": 4.0, "height": 4.0,
               "rx": 3.0, "ry": 1.5}
#: Lengths with a default in the library (1 or 5 units) that would give a sliver, likewise.
PLACE_LENGTHS = {"distributed_load": {"length": 4.0}, "shear_distributed_load": {"length": 4.0},
                 "arrow": {"length": 2.5}, "dimension_thickness": {"thickness": 1.0}}
#: Length of a two-point element placed at one point (drop, double-click), likewise.
PLACE_SPAN = 4.0
#: The scale factor of a truss member is the width of its line, not the size of a symbol.
SCALE_SHARE = {"truss": 0.1}


def _mods(ev):
    m = ev.modifiers()
    return tuple(bool(m & k) for k in (Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier,
                                       Qt.KeyboardModifier.AltModifier))


def placement_params(spec, settings, anchors):
    """Parameters of a new element: anchors + required defaults + editor defaults.

    Args:
        spec: ElementSpec.
        settings: Settings (new_scale_factor, new_fontsize, new_linewidth).
        anchors: List of (x, y) for the spec's anchor pairs.
    """
    params = {}
    unit = positive(settings, "new_scale_factor")
    for (px, py), (x, y) in zip(spec.anchors, anchors):
        params[px] = float(x)
        params[py] = float(y)
    names = spec.param_names
    for p in spec.params:
        if p.name in params or not p.required:
            continue
        if p.name in PLACE_DEFAULTS:
            params[p.name] = PLACE_DEFAULTS[p.name]
        elif p.name in PLACE_SIZES:
            params[p.name] = PLACE_SIZES[p.name] * unit
        elif p.kind == "points":
            continue
        elif p.role == "angle":
            params[p.name] = 0.0
        elif p.kind in ("text", "str"):
            params[p.name] = "Text"
        else:
            params[p.name] = unit
    if spec.kind == "component" and "scale_factor" in names:
        params["scale_factor"] = SCALE_SHARE.get(spec.name, 1.0) * unit
    if spec.name == "text":
        params["fontsize"] = positive(settings, "new_fontsize")
    for name, size in PLACE_LENGTHS.get(spec.name, {}).items():
        params[name] = size * unit
    if spec.kind == "primitive" and "lw" in names:
        params["lw"] = positive(settings, "new_linewidth")
    params.update(PLACE_OVERRIDES.get(spec.name, {}))
    return params


def params_at(spec, settings, x, y):
    """Parameters of an element placed at one point (drop, double-click, preview before the first
    click): two-point elements get a second point, polygons and polylines a sample shape."""
    unit = positive(settings, "new_scale_factor")
    length = PLACE_SPAN * unit
    if spec.name in DIMENSION_ELEMENTS:
        x0 = x if spec.placement == "two_points" else x - length / 2
        return dimension_params(spec, settings, (x0, y), (x0 + length, y))
    if spec.placement == "two_points":
        # a rectangle needs a height, everything else lies horizontal
        height = 2.5 * unit if spec.name == "rectangle" else 0.0
        return placement_params(spec, settings, [(x, y), (x + length, y + height)])
    params = placement_params(spec, settings, [(x, y)])
    if spec.placement == "points":
        d = length / 2
        params["points"] = ([[x, y], [x + 2 * d, y], [x + d, y + d]] if spec.name == "polygon" else
                            [[x, y], [x + d, y + d], [x + 2 * d, y]])
    return params


#: Element-specific starting values (beyond PLACE_DEFAULTS). A distributed load is placed
#: pointing towards the beam (the element's default points away from it).
PLACE_OVERRIDES = {"arc": {"theta2": 180.0}, "distributed_load": {"distribution": -0.5}}

#: Elements with a span (centre cx, cy; length; angle 0 = horizontal): a drag from one end of the
#: span to the other sets centre, length and direction; a click places a span of 4 scale factors
#: (a fixed support: its usual length of 2.5).
SPAN_ELEMENTS = ("distributed_load", "shear_distributed_load", "ground_hatching", "fixed_support")


def _size_by_drag(name, params, a, b):
    """Element-specific sizing when a point element is placed by dragging."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy)
    if d <= 0:
        return params
    if name == "circle":
        params["r"] = d
    elif name == "ellipse":
        params["rx"], params["ry"] = max(abs(dx), 1e-6), max(abs(dy), 1e-6)
    elif name == "arc":
        params["width"] = params["height"] = 2 * d
    elif name == "angle_arc":
        params["radius"] = d
        params["theta2"] = params.get("theta1", 0.0) + max(15.0, (math.degrees(
            math.atan2(dy, dx)) - params.get("theta1", 0.0)) % 360.0)
    elif name == "fixed_support":           # left to right: ground, downwards: wall on the left
        params.update(cx=a[0] + dx / 2, cy=a[1] + dy / 2, abs_length=d,
                      angle_deg=round(math.degrees(math.atan2(dx, -dy)), 9) + 0.0)
    elif name in SPAN_ELEMENTS:
        params["cx"], params["cy"] = a[0] + dx / 2, a[1] + dy / 2
        params["length"] = d
        params["angle_deg"] = round(math.degrees(math.atan2(dy, dx)), 9) + 0.0
    return params


SIZED_BY_DRAG = {"circle", "ellipse", "arc", "angle_arc"} | set(SPAN_ELEMENTS)

#: Dimensions with helper lines: placed by the two measured points, then side and distance.
DIMENSION_ELEMENTS = ("dimension_arrow", "dimension_arrow_pp")
#: Default and smallest length of the helper lines of a new dimension, in scale factors.
DIMENSION_GAP, DIMENSION_GAP_MIN = 1.0, 0.25


def dimension_params(spec, settings, p, q, gap=None, side=1):
    """Parameters of a dimension that measures from ``p`` to ``q`` and stands off from them.

    See :func:`MechanicsSketches.handles.dimension_between`, which the handles of a dimension use
    as well.

    Args:
        p, q: The measured points (x, y), not equal.
        gap: Length of the helper lines (default: ``DIMENSION_GAP`` scale factors).
        side: 1 = to the left of the direction p -> q, -1 = to the right.
    """
    gap = DIMENSION_GAP * positive(settings, "new_scale_factor") if gap is None else gap
    place = dimension_between(spec.name, p, q, gap, side)
    params = placement_params(spec, settings, [(place[x], place[y]) for x, y in spec.anchors])
    params.update(place)
    return params


class Tool:
    """Base class: receives the view's events (scene positions in sketch units)."""

    name = "tool"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, window):
        self.win = window
        self.view = window.view
        self.core = window.core

    # lifecycle
    def activate(self):
        self.view.viewport().setCursor(self.cursor)

    def deactivate(self):
        self.cancel()

    def cancel(self):
        pass

    # events (return value ignored unless documented)
    def press(self, ev, p):
        pass

    def move(self, ev, p):
        pass

    def release(self, ev, p):
        pass

    def double_click(self, ev, p):
        pass

    def leave(self):
        pass

    def key_press(self, ev):
        """Return True if the key was used."""
        return False

    def wants_key(self, ev):
        """True if the key must reach the tool even if it is a window shortcut."""
        return ev.key() == Qt.Key.Key_Escape

    def paint(self, painter, mapper):
        pass

    def document_changed(self, event):
        pass

    def frame_rects(self):
        """Sketch rects to frame as the selection, or None for those of the selected objects."""
        return None

    # helpers
    def snap(self, p, exclude=(), ref=None, ev=None, along=False):
        shift = alt = False
        if ev is not None:
            shift, _ctrl, alt = _mods(ev)
        x, y, kind = self.win.snapper.snap(p.x(), p.y(), self.view.scale_factor, exclude=exclude,
                                           ref=ref, angle=shift, disabled=alt, along=along)
        self._snap_mark = (x, y, kind) if kind else None
        return x, y

    _snap_mark = None

    def paint_snap(self, painter, mapper):
        if self._snap_mark:
            overlay.draw_snap(painter, mapper, *self._snap_mark)


# =============================================================================
# Select / move / handles / rotate
# =============================================================================

class SelectTool(Tool):
    """Click/Shift/Ctrl selection, rubber band, moving, handles, resizing at the frame, rotating.

    What the mouse is over decides what a drag does, in this order: a handle
    (:mod:`MechanicsSketches.handles` says what each changes), the dashed
    selection frame (scale, proportions kept), an object (move), nothing
    (rubber band). The cursor and a hint in the status bar say which.
    """

    name = "select"

    def __init__(self, window):
        super().__init__(window)
        # None, "pending", "moving", "rubber", "handle", "rotate", "scale"
        self._state = None
        self._press = None
        self._drag_ids = []
        self._delta = (0.0, 0.0)
        self._ref = None
        self._band = None
        self._handle = None         # the grabbed handle: (kind, x, y, Handle)
        self._changes = None
        self._preview = None        # the object dict shown instead of the dragged one
        self._angle = 0.0
        self._pivot = None          # rotating: the point it turns about
        self._corner = None         # scaling: the corner opposite to the grabbed one
        self._scale_pivot = None    # scaling: the point that stays (see _fixed_points)
        self._factor = 1.0
        self._hover = None          # ("handle", index) / ("frame", corner)
        self._rects_key = None
        self._rects = []

    # ------------------------------------------------------- frame and handles
    def _selection_rects(self):
        """Drawn bounds of each selected object (cached: every mouse move asks)."""
        doc = self.core.document
        key = (id(doc), doc.revision, tuple(self.core.selection))
        if key != self._rects_key or self._state is not None:
            rects = [self.core.visual_rect([i]) for i in self.core.selection if doc.has(i)]
            self._rects = [r for r in rects if r is not None]
            self._rects_key = key if self._state is None else None
        return self._rects

    def frame_rects(self):
        """Rects to frame instead of the objects' own while a preview replaces them, else None."""
        if self._state in ("handle", "rotate"):
            return self.core.scene.preview_rects() or None
        return None

    def handles(self):
        """``[(kind, x, y, handle)]`` shown for the selection; the last one is ("rotate", ...)."""
        sel = self.core.selection
        doc = self.core.document
        rects = self._selection_rects() if sel else []
        if not rects:
            return []
        whole = overlay.united(rects)
        out = []
        if len(sel) == 1:
            out = self._shown_handles(registry.handles(doc.get(sel[0])), whole)
        top = max([whole.bottom()] + [h[2] for h in out])        # above a point outside the frame
        out.append(("rotate", whole.center().x(), top + ROTATE_HANDLE_PX / self.view.scale_factor,
                    None))
        return out

    def _shown_handles(self, handles, rect):
        """The handles there is room for on the screen: none on a tiny object (it can still be
        dragged, and resized at its frame), and none that covers another one."""
        s = self.view.scale_factor
        if max(rect.width(), rect.height()) * s < SMALL_PX:
            return []
        points = [h for h in handles if h.kind == "point"]
        order = [h for h in handles if h.kind in ("anchor", "end")]
        if len(order) == 2 and math.hypot(order[0].x - order[1].x,
                                          order[0].y - order[1].y) * s < SMALL_PX:
            order = []
        order += points[:1] + points[-1:] * (len(points) > 1) + points[1:-1]
        order += [h for h in handles if h.kind in ("size", "angle")]
        cell = HANDLE_SPACING_PX / s
        taken, out = {}, []
        for h in order:
            i, j = math.floor(h.x / cell), math.floor(h.y / cell)
            near = (q for a in (-1, 0, 1) for b in (-1, 0, 1) for q in taken.get((i + a, j + b), ()))
            if all(math.hypot(h.x - x, h.y - y) >= cell for x, y in near):
                taken.setdefault((i, j), []).append((h.x, h.y))
                out.append((h.kind, h.x, h.y, h))
        return out

    def _handle_index(self, hs, p):
        m = self.view.mapper()
        dev = m.point(p.x(), p.y())
        return overlay.handle_at(m, [(h[0], h[1], h[2]) for h in hs], dev.x(), dev.y())

    def _frame_corner(self, p):
        """``(right, top)`` of the frame corner nearest to p if p is on the frame, else None."""
        rects = self._selection_rects()
        if not rects:
            return None
        m = self.view.mapper()
        d, q = overlay.selection_frame(m, rects), m.point(p.x(), p.y())
        o, i = FRAME_OUTSIDE_PX, overlay.FRAME_GAP
        if not d.adjusted(-o, -o, o, o).contains(q) or d.adjusted(i, i, -i, -i).contains(q):
            return None
        return (q.x() >= d.center().x(), q.y() < d.center().y())

    # ---------------------------------------------------------------- hovering
    def _hover_at(self, p, ctrl=False):
        """Cursor, highlighted handle and hint for what a drag from here would do."""
        hover, cursor, hint = None, Qt.CursorShape.ArrowCursor, ""
        if self.core.selection and not ctrl:             # Ctrl: a click changes the selection
            hs = self.handles()
            i = self._handle_index(hs, p)
            corner = self._frame_corner(p) if i is None else None
            if i is not None:
                hover, cursor, hint = ("handle", i), _handle_cursor(hs[i]), self._handle_hint(hs[i])
            elif corner is not None:
                hover, cursor = ("frame", corner), _corner_cursor(corner)
                fixed = [f[1] for f in self._fixed_points()]
                hint = tr("Drag to resize, the proportions stay. Fixed: %s (Shift: %s). "
                          "Alt: without steps.") % tuple(fixed)
        self.view.viewport().setCursor(cursor)
        if hover != self._hover:
            had, self._hover = self._hover, hover
            self.view.viewport().setToolTip(hint)
            if hint or had:
                self.win.show_status(hint)
            self.view.viewport().update()

    def _handle_hint(self, item):
        kind, _x, _y, h = item
        if kind == "rotate":
            return tr("Drag to rotate. Shift: 15° steps, Alt: free.")
        if kind in ("size", "angle"):
            return tr("Drag to change: %s") % f"{self._label(h, h.params[0])} = {_value_text(h)}"
        if kind == "end" or (kind == "anchor" and h.fixed):
            return tr("Drag this end, the other one stays. Shift: 15° steps, Alt: free.")
        return tr("Drag this corner.") if kind == "point" else tr("Drag to move the point.")

    def _label(self, handle, param):
        if handle.label:
            return handle.label[1 if language() == "de" else 0]
        spec = registry.spec_for(self.core.document.get(self.core.selection[0]))
        return spec.param(param).label_for(language()).replace(" (°)", "")

    def leave(self):
        if self._state is None and self._hover is not None:
            self._hover = None
            self.view.viewport().setToolTip("")
            self.win.show_status("")
            self.view.viewport().update()

    # --------------------------------------------------------------- events
    def press(self, ev, p):
        shift, ctrl, _alt = _mods(ev)
        self._press = {"p": p, "dev": event_pos(ev), "shift": shift, "ctrl": ctrl, "dragged": False}
        if self._state is not None:
            self.cancel()
        # handles and frame win over Shift (it then means 15-degree steps), not over Ctrl
        if not ctrl and self.core.selection:
            hs = self.handles()
            i = self._handle_index(hs, p)
            corner = self._frame_corner(p) if i is None else None
            if i is not None:
                self._start_handle(hs[i])
                return
            if corner is not None:
                self._start_scale(corner)
                return
        tol = PICK_TOLERANCE_PX / self.view.scale_factor
        oid = self.core.scene.object_at(p, tol)
        if oid is None:
            if not (shift or ctrl):
                self.core.set_selection([])
            self._state = "rubber"
            self._band = (p, p)
            return
        if shift or ctrl:
            self.core.select_toggle(oid)
            self._state = None
            return
        if oid not in self.core.selection:
            self.core.set_selection([oid])
        self._press["hit"] = oid
        self._state = "pending"

    def _start_handle(self, item):
        if item[0] == "rotate":
            self._drag_ids = self.core.top_level(self.core.selection)
            self._pivot = self.core.rotation_pivot(self._drag_ids)
            self._angle = 0.0
            self._state = "rotate"
        else:
            self._drag_ids = [self.core.selection[0]]
            self._handle = item
            self._changes = None
            self._state = "handle"

    def _fixed_points(self):
        """What stays where it is when the frame is dragged, without and with Shift.

        A single element that hangs on one point is resized about that point; everything else
        about the corner opposite to the grabbed one. Shift takes the other choice; for objects
        without a reference point that is their centre.

        Returns:
            Two pairs (point, name); the point of the corner is None.
        """
        ids = [i for i in self.core.top_level(self.core.selection) if self.core.document.has(i)]
        obj = self.core.document.get(ids[0]) if len(ids) == 1 else None
        spec = registry.spec_for(obj) if obj else None
        corner = (None, tr("opposite corner"))
        if obj and registry.reference_point(obj) is not None:
            return (registry.reference_point(obj), tr("reference point")), corner
        one = spec is not None and len(spec.anchors) == 1
        return corner, (self.core.rotation_pivot(ids),
                        tr("reference point") if one else tr("centre"))

    def _start_scale(self, corner):
        whole = overlay.united(self._selection_rects())
        right, top = corner
        self._drag_ids = self.core.top_level(self.core.selection)
        self._corner = (whole.left() if right else whole.right(),         # the opposite corner
                        whole.top() if top else whole.bottom())           # (y up: top() is below)
        self._press["size"] = math.hypot(whole.width(), whole.height())
        self._factor = 1.0
        self._state = "scale"

    def _moved_enough(self, ev):
        d = event_pos(ev) - self._press["dev"]
        return abs(d.x()) + abs(d.y()) >= DRAG_THRESHOLD_PX

    def move(self, ev, p):
        st = self._state
        if st is None:
            self._hover_at(p, ctrl=_mods(ev)[1])
            return
        if not (ev.buttons() & Qt.MouseButton.LeftButton):
            return
        if st in ("pending", "handle", "rotate", "scale") and not self._press["dragged"]:
            if not self._moved_enough(ev):
                return
            self._press["dragged"] = True
        if st == "pending":
            self._state = st = "moving"
            self._drag_ids = self.core.top_level(self.core.selection)
            self._ref = self._grab_point(self._press["p"])
        if st == "moving":
            p0 = self._press["p"]
            target = QPointF(self._ref[0] + p.x() - p0.x(), self._ref[1] + p.y() - p0.y())
            x, y = self.snap(target, exclude=self._drag_ids, ref=self._ref, ev=ev)
            self._delta = (x - self._ref[0], y - self._ref[1])
            self.core.scene.set_offset(self._drag_ids, *self._delta)
            self.win.show_status(f"Δx = {self._delta[0]:.4g}   Δy = {self._delta[1]:.4g}")
        elif st == "rubber":
            self._band = (self._band[0], p)
        elif st == "handle":
            self._drag_handle(ev, p)
        elif st == "rotate":
            self._drag_rotate(ev, p)
        elif st == "scale":
            self._drag_scale(ev, p)
        self.view.viewport().update()

    def _grab_point(self, p):
        """The point that snaps while moving: the connection point of the dragged objects nearest to
        the grabbed place, wherever that is (so a support moved at its hatching still lands with
        its hinge on the grid or on a beam end); p itself for objects without one."""
        best, best_d = (p.x(), p.y()), math.inf
        for oid in self._drag_ids:
            for obj, _parent, _path in _walk([self.core.document.get(oid)]):
                try:
                    pts = registry.connection_points(obj)
                    near = min((math.hypot(x - p.x(), y - p.y()), x, y) for x, y in pts)
                except (TypeError, ValueError):                  # no points, or unusable ones
                    continue
                if near[0] < best_d:
                    best, best_d = (float(near[1]), float(near[2])), near[0]
        return best

    # ------------------------------------------------------------- handle drag
    def _drag_handle(self, ev, p):
        oid = self._drag_ids[0] if self._drag_ids else None
        doc = self.core.document
        obj = doc.get(oid) if oid is not None and doc.has(oid) else None
        name = self._handle[3].name
        h = next((q for q in registry.handles(obj) if q.name == name), None) if obj else None
        if h is None:                       # deleted, or changed by an agent: no such handle now
            self.cancel()
            return
        p0 = self._press["p"]               # the handle keeps its distance from the cursor
        target = QPointF(self._handle[1] + p.x() - p0.x(), self._handle[2] + p.y() - p0.y())
        if h.kind in ("size", "angle"):
            changes = self._size_changes(h, target, oid, ev)
        else:
            along = h.kind == "end" and not (h.measured and self.win.snapper.on_grid(h.fixed))
            x, y = self.snap(target, exclude=[oid], ref=h.fixed, ev=ev, along=along)
            changes = h.drag(x, y)
        try:
            preview = registry.set_params(obj, changes)
        except (ValueError, TypeError, ZeroDivisionError):
            return                  # keep the last valid preview
        self._changes, self._preview = changes, preview
        self.core.scene.set_hidden([oid], True)
        self.core.scene.clear_previews()
        self.core.scene.add_preview(preview, opacity=1.0)
        self.win.show_status(self._readout(h, changes, preview))

    def _size_changes(self, h, target, oid, ev):
        """A size or angle snaps as a number (round value); near an object's point it reaches it."""
        shift, _ctrl, alt = _mods(ev)
        snapper, scale = self.win.snapper, self.view.scale_factor
        self._snap_mark = None
        hit = None if alt else snapper.object_point(target.x(), target.y(), scale, [oid])
        if hit is not None:
            self._snap_mark = (hit[0], hit[1], "object")
            return h.drag(*hit)
        if h.kind == "angle":
            return h.drag(target.x(), target.y(),
                          snapper.snap_angle if snapper.angle_steps(shift, alt) else None)
        return h.drag(target.x(), target.y(),
                      None if alt else lambda v: snapper.snap_size(v, scale))

    def _readout(self, h, changes, preview):
        """Status text while dragging: the values the drag gives the element."""
        params, handles = registry.get_params(preview), registry.handles(preview)
        now = next((q for q in handles if q.name == h.name), h)
        if h.kind in ("size", "angle"):
            if h.label:
                return f"{self._label(h, h.params[0])} = {_value_text(now)}"
            shown = [n for n in h.params if n not in ("cx", "cy")]
            return "   ".join(self._param_text(h, n, params[n]) for n in shown)
        parts = [f"x = {now.x:.4g}   y = {now.y:.4g}"]
        if h.kind == "end" and (not h.fixed or "angle_deg" in h.params):
            names = ("cx", "cy", "ax", "ay", "bx", "by")
            parts += [self._param_text(h, n, params[n]) for n in h.params[:2] if n not in names]
        elif h.name.startswith("corner"):                   # of a rectangle: its two sizes
            parts += [f"{self._label(q, 'points')} = {_value_text(q)}" for q in handles
                      if q.name in ("edge2", "edge3")]
        elif h.fixed:                                       # between two points
            dx, dy = now.x - h.fixed[0], now.y - h.fixed[1]
            if h.name in ("a", "start"):                    # always the direction A -> B
                dx, dy = -dx, -dy
            parts.append(tr("Length = %s   Angle = %s°") % (f"{math.hypot(dx, dy):.4g}",
                                                            _degrees(math.atan2(dy, dx))))
        return "   ".join(parts)

    def _param_text(self, h, name, value):
        spec = registry.spec_for(self.core.document.get(self._drag_ids[0]))
        text = _angle_text(value) if spec.param(name).role == "angle" else f"{value:.4g}"
        return f"{self._label(h, name)} = {text}"

    # ----------------------------------------------------------- rotate, scale
    def _drag_rotate(self, ev, p):
        cx, cy = self._pivot
        p0 = self._press["p"]
        a0 = math.degrees(math.atan2(p0.y() - cy, p0.x() - cx))
        a1 = math.degrees(math.atan2(p.y() - cy, p.x() - cx))
        angle = (a1 - a0 + 180.0) % 360.0 - 180.0
        shift, _ctrl, alt = _mods(ev)
        doc, snapper = self.core.document, self.win.snapper
        ids = [i for i in self._drag_ids if doc.has(i)]
        # the resulting angle of a single element snaps (10 degrees -> 15), else the turn itself
        old = registry.direction(doc.get(ids[0])) if len(ids) == 1 else None
        if snapper.angle_steps(shift, alt):
            angle = snapper.snap_angle((old or 0.0) + angle) - (old or 0.0)
        self._angle = angle
        previews = []
        for i in ids:
            try:
                previews.append(base.rotate(doc.get(i), cx, cy, angle))
            except Exception:  # noqa: BLE001
                return
        self.core.scene.set_hidden(ids, True)
        self.core.scene.clear_previews()
        self.core.scene.add_preview(previews, opacity=1.0)
        self.win.show_status(f"{angle:+.4g}°" if old is None else
                             f"{_angle_text(old + angle)}   ({angle:+.4g}°)")

    def _drag_scale(self, ev, p):
        """The size follows the cursor's distance from the fixed point: twice as far away as the
        grabbed place of the frame is twice as large."""
        shift, _ctrl, alt = _mods(ev)
        ids = [i for i in self._drag_ids if self.core.document.has(i)]
        if not ids:
            self.cancel()
            return
        point, name = self._fixed_points()[1 if shift else 0]
        pivot = self._corner if point is None else point
        p0, size, s = self._press["p"], self._press["size"], self.view.scale_factor
        gx, gy = p0.x() - pivot[0], p0.y() - pivot[1]
        cx, cy = p.x() - pivot[0], p.y() - pivot[1]
        reach = math.hypot(gx, gy)
        # beyond the fixed point the distance counts negative: the drawing does not grow again
        behind = min(0.0, (cx * gx + cy * gy) / reach) if reach else 0.0
        distance = math.hypot(cx, cy) + 2.0 * behind
        # grabbed right beside the fixed point: as if further away, it would be too sensitive
        lever = max(reach, size / 5.0, MIN_LEVER_PX / s)
        factor = 1.0 + (distance - reach) / lever
        if self.win.settings.get("snap_grid") and not alt:
            step = next((q for q in (0.1, 0.05, 0.02) if q * lever * s <= 20.0), 0.01)
            factor = round(factor / step) * step
        smallest = min(1.0, max(0.02, 8.0 / max(size * s, 1e-9)))
        self._factor = max(round(factor, 6), smallest)
        self._scale_pivot = pivot
        self.core.scene.set_scaling(ids, self._factor, *pivot)
        self.win.show_status(self._scale_text(ids) + "   " + tr("Fixed: %s") % name)

    def _scale_text(self, ids):
        text = tr("Size × %s") % f"{self._factor:.4g}"
        obj = self.core.document.get(ids[0]) if len(ids) == 1 else None
        spec = registry.spec_for(obj) if obj else None
        if spec is not None and "scale_factor" in spec.param_names:
            sf = registry.get_params(obj)["scale_factor"]
            if isinstance(sf, (int, float)):
                name = spec.param("scale_factor").label_for(language())
                text += f"   {name} = {sf * self._factor:.4g}"
        return text

    # ---------------------------------------------------------------- release
    def release(self, ev, p):
        st = self._state
        self._state = None
        scene = self.core.scene
        ids = [i for i in self._drag_ids if self.core.document.has(i)]
        dragged = self._press is not None and self._press["dragged"]
        try:
            if st == "pending":
                # a click on one object of a multi-selection selects just that one
                shift, ctrl = self._press["shift"], self._press["ctrl"]
                hit = self._press.get("hit")
                if hit and not (shift or ctrl) and len(self.core.selection) > 1:
                    self.core.set_selection([hit])
            elif st == "moving":
                dx, dy = self._delta
                scene.set_offset(ids, 0.0, 0.0)
                if ids and (dx or dy):
                    self.win.run(self.core.move, ids, dx, dy)
            elif st == "rubber":
                a, b = self._band
                rect = QRectF(a, b).normalized()
                found = scene.objects_in_rect(rect) if rect.width() > 0 or rect.height() > 0 else []
                if self._press["shift"] or self._press["ctrl"]:
                    sel = list(self.core.selection) + [i for i in found
                                                       if i not in self.core.selection]
                else:
                    sel = found
                self.core.set_selection(sel)
            elif st == "handle":
                scene.clear_previews()
                scene.set_hidden(ids, False)
                changes = _changed(self.core.document.get(ids[0]), self._changes) if ids else {}
                if changes:
                    self.win.run(self.core.drag_handle, ids[0], self._handle[3], changes)
            elif st == "rotate":
                scene.clear_previews()
                scene.set_hidden(ids, False)
                if ids and dragged and abs(self._angle) > 1e-9:
                    self.win.run(self.core.rotate, ids, self._angle, self._pivot)
            elif st == "scale":
                scene.set_scaling(ids, 1.0, 0.0, 0.0)
                if ids and dragged and abs(self._factor - 1.0) > 1e-9:
                    self.win.run(self.core.scale, ids, self._factor, self._scale_pivot)
            if st in ("handle", "rotate", "scale") and not dragged:
                # just a click: it was meant for the object that lies there (a hinge on a beam end)
                oid = scene.object_at(p, PICK_TOLERANCE_PX / self.view.scale_factor)
                if oid is not None and oid not in self.core.selection:
                    self.core.set_selection([oid])
        finally:
            self._reset()
            self.view.viewport().update()

    def right_click(self, ev, p):
        """A right click during a drag cancels it (instead of opening the context menu, which would
        swallow the release of the left button)."""
        if self._state is None:
            return False
        self.cancel()
        return True

    def double_click(self, ev, p):
        """Double-click selects the innermost object (inside plain groups)."""
        tol = PICK_TOLERANCE_PX / self.view.scale_factor
        oid = self.core.scene.object_at(p, tol, deep=True)
        if oid is not None:
            self.core.set_selection([oid])
            self.win.focus_properties()

    def _reset(self):
        self._band = None
        self._handle = None
        self._changes = None
        self._preview = None
        self._drag_ids = []
        self._delta = (0.0, 0.0)
        self._factor = 1.0
        self._snap_mark = None
        self._hover = None
        self._rects_key = None
        self.view.viewport().setToolTip("")
        self.win.show_status("")

    def cancel(self):
        scene = self.core.scene
        ids = [i for i in self._drag_ids if self.core.document.has(i)]
        if self._state == "moving":
            scene.set_offset(ids, 0.0, 0.0)
        if self._state == "scale":
            scene.set_scaling(ids, 1.0, 0.0, 0.0)
        if self._state in ("handle", "rotate"):
            scene.clear_previews()
            scene.set_hidden(ids, False)
        self._state = None
        self._reset()
        self.view.viewport().update()

    def key_press(self, ev):
        key = ev.key()
        if key == Qt.Key.Key_Escape:
            if self._state is not None:
                self.cancel()
            else:
                self.core.set_selection([])
            return True
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, 1),
                  Qt.Key.Key_Down: (0, -1)}
        if key in arrows and self._state is None and self.core.selection:
            shift, ctrl, _alt = _mods(ev)
            step = self.win.snapper.grid_step() or 1.0
            if shift:
                step *= 10
            if ctrl:
                step /= 10
            dx, dy = arrows[key]
            self.win.run(self.core.move, None, dx * step, dy * step,
                         label=f"Nudge {len(self.core.selection)} object(s)")
            return True
        return False

    def document_changed(self, event):
        doc = self.core.document
        if self._state in ("moving", "scale"):
            self._drag_ids = [i for i in self._drag_ids if doc.has(i)]
            if not self._drag_ids:
                self.cancel()
            elif self._state == "moving":       # rebuilt items start at their data
                self.core.scene.set_offset(self._drag_ids, *self._delta)
            elif self._press["dragged"]:
                self.core.scene.set_scaling(self._drag_ids, self._factor, *self._scale_pivot)
        elif self._state in ("handle", "rotate"):
            ids = [i for i in self._drag_ids if doc.has(i)]
            if not ids:
                self.cancel()
            elif self._press["dragged"]:
                self.core.scene.set_hidden(ids, True)

    def paint(self, painter, mapper):
        if self._state == "rubber" and self._band:
            a, b = self._band
            overlay.draw_rubber_band(painter, mapper.rect(QRectF(a, b).normalized()))
        if self._state in (None, "pending"):
            hs = self.handles()
            if hs:
                active = self._hover[1] if self._hover and self._hover[0] == "handle" else None
                overlay.draw_handles(painter, mapper, [(h[0], h[1], h[2]) for h in hs], active)
        elif self._state == "handle":
            self._paint_dragged_handle(painter, mapper)
        elif self._state == "rotate" and self._pivot:
            p = self._press["p"]
            overlay.draw_guide(painter, mapper, self._pivot, (p.x(), p.y()))
        elif self._state == "scale" and self._press["dragged"]:
            overlay.draw_fixed_point(painter, mapper, *self._scale_pivot)
        self.paint_snap(painter, mapper)

    def _paint_dragged_handle(self, painter, mapper):
        """The handles where the preview has them, the dragged one filled, and its line to the
        fixed point."""
        obj = self._preview or self.core.document.get(self._drag_ids[0])
        rects = self.core.scene.preview_rects() or self._selection_rects()
        shown = self._shown_handles(registry.handles(obj), overlay.united(rects)) if rects else []
        name = self._handle[3].name
        active = next((i for i, h in enumerate(shown) if h[3].name == name), None)
        if active is None:                      # no room for it now: it is being dragged, show it
            shown += [(q.kind, q.x, q.y, q) for q in registry.handles(obj) if q.name == name]
            active = len(shown) - 1
        if shown:
            kind, x, y, h = shown[active]
            if h.fixed and kind != "point":
                overlay.draw_guide(painter, mapper, h.fixed, (x, y))
            overlay.draw_handles(painter, mapper, [(q[0], q[1], q[2]) for q in shown], active)


def _handle_cursor(item):
    """Cursor for a handle: the direction it moves in, or four arrows if it moves freely."""
    kind, _x, _y, h = item
    if kind == "rotate":
        return Qt.CursorShape.CrossCursor
    if h.axis is None:
        return Qt.CursorShape.SizeAllCursor
    a = math.degrees(math.atan2(h.axis[1], h.axis[0])) % 180.0            # y up
    return (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeBDiagCursor, Qt.CursorShape.SizeVerCursor,
            Qt.CursorShape.SizeFDiagCursor)[int((a + 22.5) // 45.0) % 4]


def _corner_cursor(corner):
    right, top = corner
    return Qt.CursorShape.SizeBDiagCursor if right == top else Qt.CursorShape.SizeFDiagCursor


def _degrees(radians):
    return f"{round(math.degrees(radians), 2) + 0.0:.4g}"


def _angle_text(degrees):
    """An angle within (-180, 180] as text; the parameter itself may be a full turn away."""
    a = round((degrees + 180.0) % 360.0 - 180.0, 2) + 0.0
    return f"{180.0 if a == -180.0 else a:.4g}°"


def _value_text(handle):
    return _angle_text(handle.value) if handle.kind == "angle" else f"{handle.value:.4g}"


def _changed(obj, changes):
    """The changes that really change something: a drag back to the start gives no undo step, and
    a coordinate that stayed is not rewritten (``cx=100`` stays an integer in the code)."""
    params = registry.get_params(obj)

    def same(a, b):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) <= 1e-6
        return a == b
    return {k: v for k, v in (changes or {}).items() if not same(params.get(k), v)}


# =============================================================================
# Placing elements
# =============================================================================

class PlaceTool(Tool):
    """Place one element type.

    Modes: "point" - one click (or a drag that sets the size); "two_points" - two clicks or a
    drag; "dimension" - the two measured points likewise, then a click that sets side and
    distance; "points" - a sequence of clicks, finished by a right click, Enter or a double click.
    """

    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, window, element):
        super().__init__(window)
        self.spec = registry.get_spec(element)
        self.element = self.spec.name
        self.name = f"place:{self.element}"
        self.mode = self.spec.placement           # point, two_points, points
        if self.element in DIMENSION_ELEMENTS:
            self.mode = "dimension"
        self._a = None                            # first point
        self._b = None                            # dimension: second measured point
        self._pressed = None                      # press position (device)
        self._points = []                         # for polygon/polyline
        self._cursor_pos = None
        self._second = False                      # waiting for the second click
        self._mouse = None                        # device position for the hint at the cursor
        self.hint_box = None                      # where it was painted
        self._too_few = False                     # tried to finish with too few points
        self._side, self._gap, self._grabbed = 1, None, False      # dimension: see _aim

    def activate(self):
        super().activate()
        # after a click in the library the keys went there: Esc did not leave the tool
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)
        lbl = label_of(self.spec)
        if self.mode == "point" and self.element in SPAN_ELEMENTS:
            msg = tr("Drag along the span to place %s (or click). Esc: back to Select.") % lbl
        elif self.mode == "point":
            msg = tr("Click to place %s. Esc: back to Select.") % lbl
        elif self.mode == "two_points":
            msg = tr("Click start point and end point (or drag) of %s. Shift: 15° steps.") % lbl
        elif self.mode == "dimension":
            msg = tr("%s: click the two measured points (or drag), then click on the side and at "
                     "the distance for the dimension line. Esc cancels.") % lbl
        else:
            msg = tr("Click the points of %s one after the other. Right click finishes (also Enter "
                     "or double click), Backspace removes the last point, Esc cancels.") % lbl
        self.win.show_status(msg, sticky=True)

    def deactivate(self):
        self.cancel()
        self.win.show_status("", sticky=True)

    def cancel(self):
        self._a = self._b = None
        self._pressed = None
        self._points = []
        self._second = False
        self._too_few = False
        self.core.scene.clear_previews()
        self.view.viewport().update()

    def _params(self, anchors):
        return placement_params(self.spec, self.win.settings, anchors)

    def _preview(self, params):
        self.core.scene.clear_previews()
        try:
            obj = registry.create(self.element, **params)
        except (ValueError, TypeError, ZeroDivisionError):
            return
        self.core.scene.add_preview(obj, opacity=0.45)

    def _place(self, params):
        self.core.scene.clear_previews()
        oid = self.win.run(self.core.add_element, self.element, params)
        if oid is None:
            return
        if self.element == "text":
            self.win.focus_properties("text")
        if not self.win.settings.get("keep_tool"):
            self.win.set_tool("select")

    def press(self, ev, p):
        self._mouse = event_pos(ev)
        self._pressed = event_pos(ev)
        if self._b is not None:
            return                      # dimension line: placed on release
        x, y = self.snap(p, ev=ev, ref=self._a if self._a else
                         (self._points[-1] if self._points else None))
        if self.mode == "points":
            if not self._points or (x, y) != self._points[-1]:      # a double click adds one point
                self._points.append((x, y))
            if self._too_few:
                self._too_few = False
                self.win.show_status("")
            self._preview_points((x, y))
            return
        if self.mode in ("two_points", "dimension") and self._a is not None:
            return                      # second click: placed on release
        self._a = (x, y)

    def move(self, ev, p):
        self._mouse = event_pos(ev)
        if self._b is not None:
            self._aim(ev, p)
            self._preview(self._dimension())
            self.view.viewport().update()
            return
        if self.mode == "points":
            ref = self._points[-1] if self._points else None
            self._cursor_pos = self.snap(p, ev=ev, ref=ref)
            self._preview_points(self._cursor_pos)
            self.view.viewport().update()
            return
        x, y = self.snap(p, ev=ev, ref=self._a)
        self._cursor_pos = (x, y)
        if self.mode == "point":
            if self._a is not None and ev.buttons() & Qt.MouseButton.LeftButton and \
                    self.element in SIZED_BY_DRAG:
                params = _size_by_drag(self.element, self._params([self._a]), self._a, (x, y))
            else:
                params = self._params([(x, y)])
            self._preview(params)
        elif self._a is None:
            unit = positive(self.win.settings, "new_scale_factor")
            # a dimension measures from the cursor, wherever its reference point is
            self._preview(dimension_params(self.spec, self.win.settings, (x, y),
                                           (x + PLACE_SPAN * unit, y))
                          if self.mode == "dimension" else
                          params_at(self.spec, self.win.settings, x, y))
        elif self._a != (x, y):
            self._preview(dimension_params(self.spec, self.win.settings, self._a, (x, y),
                                           side=self._upper_side(self._a, (x, y)))
                          if self.mode == "dimension" else self._params([self._a, (x, y)]))
        self.view.viewport().update()

    def release(self, ev, p):
        if self._pressed is None:
            return
        d = event_pos(ev) - self._pressed
        dragged = abs(d.x()) + abs(d.y()) >= DRAG_THRESHOLD_PX
        self._pressed = None
        if self.mode == "points":
            return
        if self._b is not None:
            self._aim(ev, p)
            params = self._dimension()
            self._a = self._b = None
            self._place(params)
            return
        x, y = self.snap(p, ev=ev, ref=self._a)
        if self.mode == "point":
            a = self._a
            self._a = None
            params = self._params([a])
            if dragged and self.element in SIZED_BY_DRAG:
                params = _size_by_drag(self.element, params, a, (x, y))
            self._place(params)
            return
        # two points: drag = done; click = wait for the second click
        a = self._a
        if a is None:
            return
        if (dragged or self._second) and math.hypot(x - a[0], y - a[1]) > 1e-9:
            self._second = False
            if self.mode == "dimension":
                self._b = (x, y)
                self._side, self._gap, self._grabbed = self._upper_side(a, self._b), None, False
                self._snap_mark = None
                self._preview(self._dimension())
                self.view.viewport().update()
                return
            self._a = None
            self._place(self._params([a, (x, y)]))
        else:
            self._second = True

    def double_click(self, ev, p):
        if self.mode == "points":
            self._finish_points()       # the first press of the double click added the point
        elif self._b is not None:       # on the second measured point: place it as it is shown
            self._pressed = event_pos(ev)

    def right_click(self, ev, p):
        """A right click (no drag: that pans) on the canvas; True if it was used here, else the
        view opens the context menu. Finishes a polygon or polyline; without any point it leaves
        the tool."""
        if self.mode != "points":
            return False
        self._mouse = event_pos(ev)
        if self._points:
            self._finish_points()
        else:
            self.win.set_tool("select")
        return True

    # ---------------------------------------------------------- dimension line
    @staticmethod
    def _upper_side(p, q):
        """The side of p -> q that lies above (for a vertical direction: to the left)."""
        dx, dy = q[0] - p[0], q[1] - p[1]
        return 1 if (dx > 1e-9 or (abs(dx) <= 1e-9 and dy > 0)) else -1

    def _aim(self, ev, p):
        """Side and distance of the dimension line from the mouse.

        The line waits at the default distance on the side of the mouse until the mouse has
        reached it; from then on it follows, also closer to the object. The helper lines keep
        to the grid (if snapping to it is on and Alt is not held), so that dimensions placed one
        after the other line up.
        """
        (ax, ay), (bx, by) = self._a, self._b
        unit = positive(self.win.settings, "new_scale_factor")
        t = ((bx - ax) * (p.y() - ay) - (by - ay) * (p.x() - ax)) / math.hypot(bx - ax, by - ay)
        if abs(t) * self.view.scale_factor > DRAG_THRESHOLD_PX:       # not right on the line
            self._side = 1 if t > 0 else -1
        gap = abs(t) - DIMENSION_LINE * unit
        if not self._grabbed and gap < DIMENSION_GAP * unit:
            return
        self._grabbed = True
        free = _mods(ev)[2]
        step = self.win.snapper.grid_step() if self.win.settings.get("snap_grid") and not free else 0
        least = 0.0 if free else DIMENSION_GAP_MIN * unit
        if step:
            gap, least = round(gap / step) * step, math.ceil(least / step - 1e-9) * step
        self._gap = max(gap, least)
        self.win.show_status(tr("Extension lines: %s") % f"{self._gap:.4g}")

    def _dimension(self):
        return dimension_params(self.spec, self.win.settings, self._a, self._b, self._gap, self._side)

    # ------------------------------------------------------ polygon, polyline
    def _preview_points(self, cursor):
        pts = self._points + ([cursor] if not self._points or cursor != self._points[-1] else [])
        self.core.scene.clear_previews()
        if len(pts) < 2:
            return
        maker = base.make_polygon if self.element == "polygon" else base.make_polyline
        try:
            obj = maker(pts, linewidth=positive(self.win.settings, "new_linewidth"))
            self.core.scene.add_preview(obj, opacity=0.5)
        except (ValueError, TypeError):
            pass

    @property
    def _needed(self):
        return 3 if self.element == "polygon" else 2

    def _finish_points(self):
        """Create the polygon/polyline from the clicked points; with too few of them say so and
        go on (they used to be thrown away without a word)."""
        if len(self._points) < self._needed:
            self._too_few = True
            self.win.show_status(self._too_few_text(), error=True)
            self.view.viewport().update()
            return
        pts = [list(q) for q in self._points]
        self._points = []
        self._too_few = False
        self._place({"points": pts, "lw": positive(self.win.settings, "new_linewidth")})
        self.view.viewport().update()

    def _too_few_text(self):
        return tr("%s: at least %d points are needed.") % (label_of(self.spec), self._needed)

    # -------------------------------------------------------------------- keys
    def key_press(self, ev):
        key = ev.key()
        if key == Qt.Key.Key_Escape:
            if self._a is not None or self._points:
                self.cancel()
            else:
                self.win.set_tool("select")
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.mode == "points":
                self._finish_points()
                return True
            if self._b is not None:
                params = self._dimension()
                self._a = self._b = None
                self._place(params)
                return True
        if self.mode == "points" and key == Qt.Key.Key_Backspace and self._points:
            self._points.pop()
            self._too_few = False
            if self._cursor_pos:
                self._preview_points(self._cursor_pos)
            else:
                self.core.scene.clear_previews()
            self.view.viewport().update()
            return True
        return False

    def wants_key(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            return True
        return self.mode == "points" and bool(self._points) and ev.key() in (
            Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter)

    def leave(self):
        self._mouse = None
        if self._a is None and not self._points:
            self.core.scene.clear_previews()
            self._snap_mark = None
        self.view.viewport().update()

    # ---------------------------------------------------------------- painting
    def hint(self):
        """``[(text, important)]`` for the box at the cursor; [] = none."""
        if self.mode == "dimension" and self._b is not None:
            return [(tr("Click: place the dimension line here"), False)]
        if self.mode != "points":
            return []
        lines = [(tr("Click: next point") if self._points else tr("Click: first point"), False)]
        if self._too_few:
            lines.append((self._too_few_text(), True))
        elif len(self._points) >= self._needed:
            lines.append((tr("Right click: finish"), False))
        else:
            lines.append((tr("Right click: finish (from %d points)") % self._needed, False))
        lines.append((tr("Esc: cancel"), False))
        return lines

    def paint(self, painter, mapper):
        if self.mode in ("two_points", "dimension") and self._a is not None and self._cursor_pos:
            overlay.draw_guide(painter, mapper, self._a, self._b or self._cursor_pos)
        self.paint_snap(painter, mapper)
        lines = self.hint() if self._mouse is not None else []
        if lines:
            drawn = [mapper.point(*q) for q in self._points]
            if self._points and self._cursor_pos:
                drawn.append(mapper.point(*self._cursor_pos))
            if self.element == "polygon" and len(drawn) > 2:
                drawn.append(drawn[0])
            if self._b is not None:
                drawn = [mapper.point(*self._a), mapper.point(*self._b)]
            self.hint_box = overlay.draw_hint(painter, self._mouse, lines, drawn,
                                              bounds=QRectF(self.view.viewport().rect()))
