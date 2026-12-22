"""Canvas tools: selecting/moving/editing (SelectTool) and placing elements (PlaceTool).

Every tool shows its live state without touching the document (offsets of
the scene items, translucent previews, overlay drawings) and commits ONE
document operation when the gesture ends:

* drag objects            -> ``move``
* drag an anchor handle   -> ``update`` of the anchor parameters
* drag the rotate handle  -> ``rotate`` about the pivot (an element's anchor
  for a single one-anchor element, else the centre of the selection)
* rubber band             -> selection only
* place an element        -> ``add``

Changes of the document during a gesture (an agent, the code panel) are
taken into account: the tool works with ids, re-applies its offsets to
rebuilt items and cancels if its objects disappear.
"""

import math

from PyQt5.QtCore import QRectF, Qt

from .. import base, registry
from . import overlay
from .i18n import label_of, tr

DRAG_THRESHOLD_PX = 4
PICK_TOLERANCE_PX = 4
ROTATE_HANDLE_PX = 28

#: Values for required, non-anchor parameters of newly placed elements.
PLACE_DEFAULTS = {
    "length": 150.0, "radius": 40.0, "theta1": 0.0, "theta2": 60.0, "r": 20.0,
    "width": 60.0, "height": 40.0, "rx": 40.0, "ry": 20.0, "text": "Text",
}


def _mods(ev):
    m = ev.modifiers()
    return bool(m & Qt.ShiftModifier), bool(m & Qt.ControlModifier), bool(m & Qt.AltModifier)


def placement_params(spec, settings, anchors):
    """Parameters of a new element: anchors + required defaults + editor defaults.

    Args:
        spec: ElementSpec.
        settings: Settings (new_scale_factor, new_fontsize, new_linewidth).
        anchors: List of (x, y) for the spec's anchor pairs.
    """
    params = {}
    for (px, py), (x, y) in zip(spec.anchors, anchors):
        params[px] = float(x)
        params[py] = float(y)
    names = spec.param_names
    for p in spec.params:
        if p.name in params or not p.required:
            continue
        if p.name in PLACE_DEFAULTS:
            params[p.name] = PLACE_DEFAULTS[p.name]
        elif p.kind == "points":
            continue
        elif p.role == "angle":
            params[p.name] = 0.0
        elif p.kind in ("text", "str"):
            params[p.name] = "Text"
        else:
            params[p.name] = 30.0
    if spec.kind == "component" and "scale_factor" in names:
        params["scale_factor"] = float(settings.get("new_scale_factor") or 13.5)
    if spec.name == "text":
        params["fontsize"] = float(settings.get("new_fontsize") or 20.0)
    if spec.name in SPAN_ELEMENTS and spec.name != "fixed_support" and "length" not in params:
        # the element default (5 units) gave a sliver with one arrow; a span like a placed beam's
        params["length"] = 4 * float(settings.get("new_scale_factor") or 13.5)
    if spec.kind == "primitive" and "lw" in names:
        params["lw"] = float(settings.get("new_linewidth") or 1.0)
    params.update(PLACE_OVERRIDES.get(spec.name, {}))
    return params


#: Element-specific starting values (beyond PLACE_DEFAULTS). A distributed load is placed
#: pointing towards the beam (the element's default points away from it).
PLACE_OVERRIDES = {"arc": {"width": 60.0, "height": 60.0, "theta2": 180.0},
                   "distributed_load": {"distribution": -0.5}}

#: Elements with a span (centre cx, cy; length; angle 0 = horizontal): a drag from one end of the
#: span to the other sets centre, length and direction; a click places a span of 4 symbol sizes
#: (a fixed support: its usual size).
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


class Tool:
    """Base class: receives the view's events (scene positions in sketch units)."""

    name = "tool"
    cursor = Qt.ArrowCursor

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
        return ev.key() == Qt.Key_Escape

    def paint(self, painter, mapper):
        pass

    def document_changed(self, event):
        pass

    # helpers
    def snap(self, p, exclude=(), ref=None, ev=None):
        shift = alt = False
        if ev is not None:
            shift, _ctrl, alt = _mods(ev)
        x, y, kind = self.win.snapper.snap(p.x(), p.y(), self.view.scale_factor, exclude=exclude,
                                           ref=ref, angle=shift, disabled=alt)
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
    """Click/Shift/Ctrl selection, rubber band, drag to move, handles, rotate handle."""

    name = "select"

    def __init__(self, window):
        super().__init__(window)
        self._state = None          # None, "pending", "moving", "rubber", "handle", "rotate"
        self._press = None
        self._drag_ids = []
        self._delta = (0.0, 0.0)
        self._ref = None
        self._band = None
        self._handle = None
        self._changes = None
        self._angle = 0.0
        self._pivot = None
        self._hover_handle = None

    # ------------------------------------------------------------- handles
    def handles(self):
        """``[(kind, x, y, info)]`` for the current selection."""
        sel = self.core.selection
        if not sel:
            return []
        out = []
        doc = self.core.document
        if len(sel) == 1 and doc.has(sel[0]):
            obj = doc.get(sel[0])
            spec = registry.spec_for(obj)
            if spec is not None:
                params = registry.get_params(obj)
                if spec.name in ("polygon", "polyline"):
                    for i, (x, y) in enumerate(params.get("points") or []):
                        out.append(("point", float(x), float(y), i))
                else:
                    for ax, ay in spec.anchors:
                        x, y = params.get(ax), params.get(ay)
                        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                            out.append(("anchor", float(x), float(y), (ax, ay)))
        r = self.core.visual_rect([i for i in sel if doc.has(i)])
        if r is not None:
            s = self.view.scale_factor
            out.append(("rotate", r.center().x(), r.bottom() + ROTATE_HANDLE_PX / s, None))
        return out

    def _handle_at(self, p):
        hs = self.handles()
        m = self.view.mapper()
        dev = m.point(p.x(), p.y())
        i = overlay.handle_at(m, [(h[0], h[1], h[2]) for h in hs], dev.x(), dev.y())
        return hs[i] if i is not None else None

    # --------------------------------------------------------------- events
    def press(self, ev, p):
        shift, ctrl, _alt = _mods(ev)
        self._press = {"p": p, "dev": ev.localPos(), "shift": shift, "ctrl": ctrl}
        if self._state is not None:
            self.cancel()
        # handles win over Shift (Shift then means 15-degree steps), not over Ctrl
        h = None if ctrl else self._handle_at(p)
        if h is not None:
            if h[0] == "rotate":
                ids = self.core.top_level(self.core.selection)
                self._state = "rotate"
                self._drag_ids = ids
                self._pivot = self.core.rotation_pivot(ids)
                self._angle = 0.0
            else:
                self._state = "handle"
                self._handle = h
                self._drag_ids = [self.core.selection[0]]
                self._changes = None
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

    def _moved_enough(self, ev):
        d = ev.localPos() - self._press["dev"]
        return abs(d.x()) + abs(d.y()) >= DRAG_THRESHOLD_PX

    def move(self, ev, p):
        st = self._state
        if st is None:
            hov = self._handle_at(p) if self.core.selection else None
            cur = Qt.SizeAllCursor if hov is not None else Qt.ArrowCursor
            if hov is not None and hov[0] == "rotate":
                cur = Qt.CrossCursor
            self.view.viewport().setCursor(cur)
            return
        if not (ev.buttons() & Qt.LeftButton):
            return
        if st == "pending":
            if not self._moved_enough(ev):
                return
            self._state = st = "moving"
            self._drag_ids = self.core.top_level(self.core.selection)
            self._ref = self._grab_point(self._press["p"])
        if st == "moving":
            p0 = self._press["p"]
            target = (self._ref[0] + p.x() - p0.x(), self._ref[1] + p.y() - p0.y())
            from PyQt5.QtCore import QPointF
            x, y = self.snap(QPointF(*target), exclude=self._drag_ids, ref=self._ref, ev=ev)
            self._delta = (x - self._ref[0], y - self._ref[1])
            self.core.scene.set_offset(self._drag_ids, *self._delta)
            self.win.show_status(f"Δx = {self._delta[0]:.4g}   Δy = {self._delta[1]:.4g}")
        elif st == "rubber":
            self._band = (self._band[0], p)
        elif st == "handle":
            self._drag_handle(ev, p)
        elif st == "rotate":
            self._drag_rotate(ev, p)
        self.view.viewport().update()

    def _grab_point(self, p):
        """The anchor of the dragged objects nearest to p (if close), else p itself."""
        tol = 10.0 / self.view.scale_factor
        best, best_d = (p.x(), p.y()), tol
        for oid in self._drag_ids:
            try:
                pts = registry.anchor_points(self.core.document.get(oid))
            except Exception:  # noqa: BLE001
                pts = []
            for x, y in pts:
                d = math.hypot(x - p.x(), y - p.y())
                if d <= best_d:
                    best, best_d = (float(x), float(y)), d
        return best

    def _drag_handle(self, ev, p):
        oid = self._drag_ids[0] if self._drag_ids else None
        doc = self.core.document
        if oid is None or not doc.has(oid):
            self.cancel()
            return
        obj = doc.get(oid)
        kind, hx, hy, info = self._handle
        ref = None
        if kind == "anchor":
            spec = registry.spec_for(obj)
            params = registry.get_params(obj)
            others = [(params[a], params[b]) for a, b in spec.anchors if (a, b) != info]
            ref = others[0] if others else None
        elif kind == "point":
            pts = registry.get_params(obj).get("points") or []
            if len(pts) > 1:
                ref = pts[info - 1] if info > 0 else pts[1]
        x, y = self.snap(p, exclude=[oid], ref=ref, ev=ev)
        if kind == "anchor":
            changes = {info[0]: x, info[1]: y}
        else:
            pts = [list(q) for q in registry.get_params(obj).get("points") or []]
            if not 0 <= info < len(pts):
                self.cancel()
                return
            pts[info] = [x, y]
            changes = {"points": pts}
        try:
            preview = registry.set_params(obj, changes)
        except (ValueError, TypeError, ZeroDivisionError):
            return                  # keep the last valid preview
        self._changes = changes
        self.core.scene.set_hidden([oid], True)
        self.core.scene.clear_previews()
        self.core.scene.add_preview(preview, opacity=1.0)
        self.win.show_status(f"x = {x:.4g}   y = {y:.4g}")

    def _drag_rotate(self, ev, p):
        cx, cy = self._pivot
        p0 = self._press["p"]
        a0 = math.degrees(math.atan2(p0.y() - cy, p0.x() - cx))
        a1 = math.degrees(math.atan2(p.y() - cy, p.x() - cx))
        angle = (a1 - a0 + 180.0) % 360.0 - 180.0
        shift, _ctrl, _alt = _mods(ev)
        if shift:
            angle = round(angle / 15.0) * 15.0
        self._angle = angle
        doc = self.core.document
        ids = [i for i in self._drag_ids if doc.has(i)]
        previews = []
        for i in ids:
            try:
                previews.append(base.rotate(doc.get(i), cx, cy, angle))
            except Exception:  # noqa: BLE001
                return
        self.core.scene.set_hidden(ids, True)
        self.core.scene.clear_previews()
        self.core.scene.add_preview(previews, opacity=1.0)
        self.win.show_status(f"{angle:+.1f}°")

    def release(self, ev, p):
        st = self._state
        self._state = None
        scene = self.core.scene
        try:
            if st == "pending":
                # a click on one object of a multi-selection selects just that one
                shift, ctrl = self._press["shift"], self._press["ctrl"]
                hit = self._press.get("hit")
                if hit and not (shift or ctrl) and len(self.core.selection) > 1:
                    self.core.set_selection([hit])
            elif st == "moving":
                ids = [i for i in self._drag_ids if self.core.document.has(i)]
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
                oid = self._drag_ids[0] if self._drag_ids else None
                scene.clear_previews()
                if oid and self.core.document.has(oid):
                    scene.set_hidden([oid], False)
                    if self._changes:
                        self.win.run(self.core.set_params, [oid], self._changes,
                                     label=f"Move point of {oid}")
            elif st == "rotate":
                ids = [i for i in self._drag_ids if self.core.document.has(i)]
                scene.clear_previews()
                scene.set_hidden(ids, False)
                if ids and abs(self._angle) > 1e-9:
                    self.win.run(self.core.rotate, ids, self._angle, self._pivot)
        finally:
            self._reset()
            self.view.viewport().update()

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
        self._drag_ids = []
        self._delta = (0.0, 0.0)
        self._snap_mark = None
        self.win.show_status("")

    def cancel(self):
        scene = self.core.scene
        if self._state == "moving":
            scene.set_offset([i for i in self._drag_ids if self.core.document.has(i)], 0.0, 0.0)
        if self._state in ("handle", "rotate"):
            scene.clear_previews()
            scene.set_hidden([i for i in self._drag_ids if self.core.document.has(i)], False)
        self._state = None
        self._reset()
        self.view.viewport().update()

    def key_press(self, ev):
        key = ev.key()
        if key == Qt.Key_Escape:
            if self._state is not None:
                self.cancel()
            else:
                self.core.set_selection([])
            return True
        arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, 1),
                  Qt.Key_Down: (0, -1)}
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
        if self._state == "moving":
            self._drag_ids = [i for i in self._drag_ids if doc.has(i)]
            if not self._drag_ids:
                self.cancel()
            else:   # rebuilt items start without offset
                self.core.scene.set_offset(self._drag_ids, *self._delta)
        elif self._state in ("handle", "rotate"):
            ids = [i for i in self._drag_ids if doc.has(i)]
            if not ids:
                self.cancel()
            else:
                self.core.scene.set_hidden(ids, True)

    def paint(self, painter, mapper):
        if self._state == "rubber" and self._band:
            a, b = self._band
            overlay.draw_rubber_band(painter, mapper.rect(QRectF(a, b).normalized()))
        if self._state in (None, "pending"):
            hs = self.handles()
            if hs:
                overlay.draw_handles(painter, mapper, [(h[0], h[1], h[2]) for h in hs])
        if self._state == "rotate" and self._pivot:
            p = self._press["p"]
            overlay.draw_guide(painter, mapper, self._pivot, (p.x(), p.y()))
        self.paint_snap(painter, mapper)


# =============================================================================
# Placing elements
# =============================================================================

class PlaceTool(Tool):
    """Place one element type: one click, two clicks / a drag, or a point sequence."""

    cursor = Qt.CrossCursor

    def __init__(self, window, element):
        super().__init__(window)
        self.spec = registry.get_spec(element)
        self.element = self.spec.name
        self.name = f"place:{self.element}"
        self.mode = self.spec.placement           # point, two_points, points
        self._a = None                            # first point
        self._pressed = None                      # press position (device)
        self._points = []                         # for polygon/polyline
        self._cursor_pos = None
        self._second = False                      # waiting for the second click

    def activate(self):
        super().activate()
        lbl = label_of(self.spec)
        if self.mode == "point" and self.element in SPAN_ELEMENTS:
            msg = tr("Drag along the span to place %s (or click). Esc: back to Select.") % lbl
        elif self.mode == "point":
            msg = tr("Click to place %s. Esc: back to Select.") % lbl
        elif self.mode == "two_points":
            msg = tr("Click start point and end point (or drag) of %s. Shift: 15° steps.") % lbl
        else:
            msg = tr("Click the points of %s; double-click or Enter finishes, Backspace "
                     "removes the last point.") % lbl
        self.win.show_status(msg, sticky=True)

    def deactivate(self):
        self.cancel()
        self.win.show_status("", sticky=True)

    def cancel(self):
        self._a = None
        self._pressed = None
        self._points = []
        self._second = False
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
        x, y = self.snap(p, ev=ev, ref=self._a if self._a else
                         (self._points[-1] if self._points else None))
        self._pressed = ev.localPos()
        if self.mode == "points":
            self._points.append((x, y))
            return
        if self.mode == "two_points" and self._a is not None:
            return                      # second click: placed on release
        self._a = (x, y)

    def move(self, ev, p):
        if self.mode == "points":
            ref = self._points[-1] if self._points else None
            x, y = self.snap(p, ev=ev, ref=ref)
            self._cursor_pos = (x, y)
            pts = self._points + [(x, y)]
            if len(pts) >= 2:
                self.core.scene.clear_previews()
                maker = base.make_polygon if self.element == "polygon" else base.make_polyline
                try:
                    obj = maker(pts, linewidth=float(self.win.settings.get("new_linewidth") or 1))
                    self.core.scene.add_preview(obj, opacity=0.5)
                except (ValueError, TypeError):
                    pass
            self.view.viewport().update()
            return
        x, y = self.snap(p, ev=ev, ref=self._a)
        self._cursor_pos = (x, y)
        if self.mode == "point":
            if self._a is not None and ev.buttons() & Qt.LeftButton and \
                    self.element in SIZED_BY_DRAG:
                params = _size_by_drag(self.element, self._params([self._a]), self._a, (x, y))
            else:
                params = self._params([(x, y)])
            self._preview(params)
        else:
            a = self._a if self._a is not None else (x, y)
            b = (x, y) if self._a is not None else (x + 60.0, y)
            if a != b:
                self._preview(self._params([a, b]))
        self.view.viewport().update()

    def release(self, ev, p):
        if self._pressed is None:
            return
        d = ev.localPos() - self._pressed
        dragged = abs(d.x()) + abs(d.y()) >= DRAG_THRESHOLD_PX
        self._pressed = None
        if self.mode == "points":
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
            self._a = None
            self._place(self._params([a, (x, y)]))
        else:
            self._second = True

    def double_click(self, ev, p):
        if self.mode == "points":
            # the double-click's press added a duplicate point
            if len(self._points) >= 2 and self._points[-1] == self._points[-2]:
                self._points.pop()
            self._finish_points()

    def _finish_points(self):
        need = 3 if self.element == "polygon" else 2
        pts = list(self._points)
        self._points = []
        self.core.scene.clear_previews()
        if len(pts) >= need:
            params = {"points": [list(q) for q in pts],
                      "lw": float(self.win.settings.get("new_linewidth") or 1.0)}
            self._place(params)
        self.view.viewport().update()

    def key_press(self, ev):
        key = ev.key()
        if key == Qt.Key_Escape:
            if self._a is not None or self._points:
                self.cancel()
            else:
                self.win.set_tool("select")
            return True
        if self.mode == "points" and key in (Qt.Key_Return, Qt.Key_Enter):
            self._finish_points()
            return True
        if self.mode == "points" and key == Qt.Key_Backspace and self._points:
            self._points.pop()
            self.core.scene.clear_previews()
            self.view.viewport().update()
            return True
        return False

    def wants_key(self, ev):
        if ev.key() == Qt.Key_Escape:
            return True
        return self.mode == "points" and bool(self._points) and ev.key() in (
            Qt.Key_Backspace, Qt.Key_Return, Qt.Key_Enter)

    def leave(self):
        if self._a is None and not self._points:
            self.core.scene.clear_previews()
            self._snap_mark = None
            self.view.viewport().update()

    def paint(self, painter, mapper):
        if self.mode == "two_points" and self._a is not None and self._cursor_pos:
            overlay.draw_guide(painter, mapper, self._a, self._cursor_pos)
        self.paint_snap(painter, mapper)
