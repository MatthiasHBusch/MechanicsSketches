"""EditorCore: what one editor (window or headless host) holds besides its widgets.

* the :class:`~MechanicsSketches.SketchDocument` and the :class:`SketchScene`
  that follows it;
* the selection (ids in selection order), the agent's marks and notes;
* the edit commands of the Edit/Arrange menus, all of them as document
  operations (one undo step each, author "user" unless stated otherwise).

The core is the ONE subscriber of the document: on every change it first
updates the scene, then prunes selection and marks, then emits
``documentChanged`` for the panels. Nothing here needs a window or an event
loop; signals are delivered directly.
"""

import copy
import datetime
import math

from PyQt5.QtCore import QObject, QRectF, pyqtSignal

from .. import registry
from ..document import SketchDocument, _walk
from .scene import SketchScene

#: Default colour of agent marks: an orange no sketch uses.
MARK_COLOR = "#ff7a00"
#: MIME type of copied objects on the clipboard.
CLIPBOARD_MIME = "application/x-mechanicssketches-objects"
_MARK_KEYS = {"id", "target", "point", "rect", "text", "color"}


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _plural(n, word="object"):
    return f"{n} {word}{'s' if n != 1 else ''}"


def _what(document, ids):
    """Undo-label text for objects: the element name of one ("Force"), else "3 objects"."""
    if len(ids) == 1 and document.has(ids[0]):
        spec = registry.spec_for(document.get(ids[0]))
        return spec.label_en if spec is not None else "group"
    return _plural(len(ids))


class EditorCore(QObject):
    """Document, scene, selection, marks and notes of one editor.

    Signals:
        documentReplaced(): a different document is shown (open/new).
        documentChanged(event): the document changed (ChangeEvent).
        selectionChanged(): the selection list changed.
        marksChanged(): the agent marks changed.
        notesChanged(): the agent notes changed.
        agentEdited(ids): an agent's change touched these ids (for flashing).
    """

    documentReplaced = pyqtSignal()
    documentChanged = pyqtSignal(object)
    selectionChanged = pyqtSignal()
    marksChanged = pyqtSignal()
    notesChanged = pyqtSignal()
    agentEdited = pyqtSignal(list)

    def __init__(self, document=None, parent=None):
        super().__init__(parent)
        self.scene = SketchScene()
        self.document = None
        self.selection = []
        self.marks = []
        self.notes = []
        self._unsubscribe = None
        self._mark_counter = 0
        self._note_counter = 0
        self.set_document(document if document is not None else SketchDocument(name="Sketch"))

    # --------------------------------------------------------------- document
    def set_document(self, document):
        """Show another document (selection, marks are cleared; notes stay)."""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self.document = document
        self.scene.set_document(document, subscribe=False)
        self._unsubscribe = document.subscribe(self._on_change)
        self.selection = []
        self.marks = []
        self.documentReplaced.emit()
        self.selectionChanged.emit()
        self.marksChanged.emit()

    def close(self):
        """Stop following the document."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _on_change(self, event):
        if event.kind != "save":
            self.scene.sync()
            doc = self.document
            sel = [i for i in self.selection if doc.has(i)]
            if sel != self.selection:
                self.selection = sel
                self.selectionChanged.emit()
            marks = [m for m in self.marks if "target" not in m or doc.has(m["target"])]
            if len(marks) != len(self.marks):
                self.marks = marks
                self.marksChanged.emit()
        self.documentChanged.emit(event)
        if event.author == "agent" and event.kind in ("apply", "undo", "redo"):
            ids = [i for i in list(event.added) + list(event.changed) if self.document.has(i)]
            if ids:
                self.agentEdited.emit(ids)

    # -------------------------------------------------------------- selection
    def set_selection(self, ids):
        """Select exactly ``ids`` (order kept, duplicates dropped).

        Raises:
            ValueError: For an unknown id (the message names it).
        """
        out = []
        for i in ids:
            if not isinstance(i, str) or not self.document.has(i):
                raise ValueError(f"no object with id {i!r}; the ids are listed by "
                                 f"document.describe() (or state()['selection'])")
            if i not in out:
                out.append(i)
        if out != self.selection:
            self.selection = out
            self.selectionChanged.emit()

    def select_toggle(self, oid):
        """Add ``oid`` to the selection or remove it."""
        sel = list(self.selection)
        if oid in sel:
            sel.remove(oid)
        else:
            sel.append(oid)
        self.set_selection(sel)

    def select_all(self):
        """Select every top-level object."""
        self.set_selection(self.document.ids())

    def top_level(self, ids):
        """The ids reduced to those not inside another given id's group."""
        ids = list(ids)
        out = []
        for i in ids:
            p = self.document.parent_of(i)
            inside = False
            while p is not None:
                if p in ids:
                    inside = True
                    break
                p = self.document.parent_of(p)
            if not inside:
                out.append(i)
        return out

    # ----------------------------------------------------------------- bounds
    def visual_rect(self, ids=None):
        """QRectF of what is drawn for ``ids`` (None: everything) or None."""
        return self.scene.visual_rect(ids)

    def object_rect(self, oid):
        """Drawn bounds of one object; falls back to its geometric bounds."""
        r = self.scene.visual_rect([oid])
        if r is None:
            b = self.document.bounds([oid])
            if b is None:
                return None
            r = QRectF(b[0], b[1], b[2] - b[0], b[3] - b[1])
        return r

    # ----------------------------------------------------------------- marks
    def normalize_marks(self, marks):
        """Validate agent marks and return them as stored (see EditorHost.set_marks)."""
        if not isinstance(marks, (list, tuple)):
            raise ValueError("marks must be a list of dicts (an empty list clears them)")
        out, seen = [], set()
        for i, m in enumerate(marks):
            if not isinstance(m, dict):
                raise ValueError(f"mark {i}: expected a dict with 'target', 'point' or 'rect'")
            unknown = set(m) - _MARK_KEYS
            if unknown:
                raise ValueError(f"mark {i}: unknown key(s) {', '.join(sorted(unknown))}; allowed: "
                                 f"{', '.join(sorted(_MARK_KEYS))}")
            where = [k for k in ("target", "point", "rect") if m.get(k) is not None]
            if len(where) != 1:
                raise ValueError(f"mark {i}: give exactly one of 'target' (an object id), "
                                 f"'point' [x, y] or 'rect' [x0, y0, x1, y1]")
            mark = {}
            mid = m.get("id")
            if mid is None:
                self._mark_counter += 1
                mid = f"m{self._mark_counter}"
                while mid in seen:
                    self._mark_counter += 1
                    mid = f"m{self._mark_counter}"
            elif not isinstance(mid, str) or not mid:
                raise ValueError(f"mark {i}: 'id' must be a non-empty string")
            if mid in seen:
                raise ValueError(f"mark {i}: the id {mid!r} is used twice")
            seen.add(mid)
            mark["id"] = mid
            key = where[0]
            v = m[key]
            if key == "target":
                if not isinstance(v, str) or not self.document.has(v):
                    raise ValueError(f"mark {i}: no object with id {v!r}; the ids are listed by "
                                     f"document.describe()")
                mark["target"] = v
            elif key == "point":
                if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(map(_finite, v))):
                    raise ValueError(f"mark {i}: 'point' must be [x, y] with two finite numbers")
                mark["point"] = [float(v[0]), float(v[1])]
            else:
                if not (isinstance(v, (list, tuple)) and len(v) == 4 and all(map(_finite, v))):
                    raise ValueError(f"mark {i}: 'rect' must be [x0, y0, x1, y1] with four finite "
                                     f"numbers")
                x0, y0, x1, y1 = (float(c) for c in v)
                mark["rect"] = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
            text = m.get("text")
            if text is not None:
                if not isinstance(text, str):
                    raise ValueError(f"mark {i}: 'text' must be a string")
                mark["text"] = text[:300]
            color = m.get("color")
            if color is not None:
                from PyQt5.QtGui import QColor
                if not isinstance(color, str) or not QColor(color).isValid():
                    raise ValueError(f"mark {i}: unknown colour {color!r}; use a CSS name or "
                                     f"'#rrggbb'")
                mark["color"] = color
            else:
                mark["color"] = MARK_COLOR
            out.append(mark)
        return out

    def set_marks(self, marks):
        """Replace the marks (validated); returns them as stored."""
        self.marks = self.normalize_marks(marks)
        self.marksChanged.emit()
        return copy.deepcopy(self.marks)

    def dismiss_mark(self, mark_id):
        """Remove one mark (the user's dismiss)."""
        marks = [m for m in self.marks if m["id"] != mark_id]
        if len(marks) != len(self.marks):
            self.marks = marks
            self.marksChanged.emit()

    def clear_marks(self):
        """Remove all marks."""
        if self.marks:
            self.marks = []
            self.marksChanged.emit()

    def mark_rect(self, mark):
        """QRectF (sketch units) a mark points at, or None (point marks: None)."""
        if "target" in mark:
            return self.object_rect(mark["target"])
        if "rect" in mark:
            x0, y0, x1, y1 = mark["rect"]
            return QRectF(x0, y0, x1 - x0, y1 - y0)
        return None

    # ----------------------------------------------------------------- notes
    def add_note(self, text):
        """Store an agent note; returns ``{"id", "time", "text"}``."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("show_note: text must be a non-empty string")
        self._note_counter += 1
        note = {"id": f"n{self._note_counter}",
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
                "text": text.strip()[:2000]}
        self.notes.append(note)
        del self.notes[:-100]
        self.notesChanged.emit()
        return note

    def dismiss_note(self, note_id=None):
        """Remove one note (None: all)."""
        before = len(self.notes)
        self.notes = [] if note_id is None else [n for n in self.notes if n["id"] != note_id]
        if len(self.notes) != before:
            self.notesChanged.emit()

    # --------------------------------------------------------- edit commands
    def _ids(self, ids):
        ids = list(self.selection if ids is None else ids)
        if not ids:
            raise ValueError("nothing selected")
        return ids

    def add_element(self, type_name, params=None, name="", select=True, author="user"):
        """Add a new element or primitive; returns its id (and selects it)."""
        spec = registry.get_spec(type_name)
        label = f"Add {spec.label_en}"
        oid = self.document.add(type_name, params or {}, name=name, label=label, author=author)
        if select:
            self.set_selection([oid])
        return oid

    def delete(self, ids=None):
        """Delete objects (default: the selection)."""
        ids = self.top_level(self._ids(ids))
        self.document.remove(ids, label=f"Delete {_what(self.document, ids)}")

    def duplicate(self, ids=None, dx=0.0, dy=0.0):
        """Duplicate objects (offset by dx, dy) and select the copies."""
        ids = self.top_level(self._ids(ids))
        new = self.document.duplicate(ids, dx, dy, label=f"Duplicate {_what(self.document, ids)}")
        self.set_selection(new)
        return new

    def move(self, ids=None, dx=0.0, dy=0.0, label=None):
        """Move objects by (dx, dy)."""
        ids = self.top_level(self._ids(ids))
        if not (dx or dy):
            return
        self.document.move(ids, dx, dy, label=label or f"Move {_what(self.document, ids)}")

    def rotation_pivot(self, ids):
        """Pivot used for rotating ``ids``: the anchor of a single one-anchor
        element (a force turns about its point), else the centre of the bounds."""
        if len(ids) == 1:
            obj = self.document.get(ids[0])
            spec = registry.spec_for(obj)
            if spec is not None and len(spec.anchors) == 1:
                return registry.anchor_points(obj)[0]
        b = self.document.bounds(ids)
        if b is None:
            return (0.0, 0.0)
        return (0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3]))

    def rotate(self, ids=None, angle_deg=90.0, pivot=None):
        """Rotate objects CCW by ``angle_deg`` about ``pivot`` (default: rotation_pivot)."""
        ids = self.top_level(self._ids(ids))
        cx, cy = pivot if pivot is not None else self.rotation_pivot(ids)
        self.document.rotate(ids, angle_deg, cx, cy,
                             label=f"Rotate {_what(self.document, ids)} by {angle_deg:g}°")

    def scale(self, ids=None, factor=1.0, pivot=None):
        """Scale objects uniformly about ``pivot`` (default: rotation_pivot)."""
        ids = self.top_level(self._ids(ids))
        cx, cy = pivot if pivot is not None else self.rotation_pivot(ids)
        self.document.scale(ids, factor, cx, cy,
                            label=f"Scale {_what(self.document, ids)} by {factor:.4g}")

    def drag_handle(self, oid, handle, changes):
        """Commit a drag of a :class:`~MechanicsSketches.handles.Handle`: one undo step."""
        what = _what(self.document, [oid])
        if handle.kind in ("size", "angle"):
            spec = registry.spec_for(self.document.get(oid))
            name = handle.label[0] if handle.label else spec.param(handle.params[0]).label
            label = f"Change {name.replace(' (°)', '').lower()} of {what}"
        elif handle.kind == "end":
            label = f"Drag end of {what}"
        else:
            label = f"Move point of {oid}"
        self.set_params([oid], changes, label=label)

    def group(self, ids=None, name="Group"):
        """Group objects of the same parent; selects and returns the group id."""
        ids = self.top_level(self._ids(ids))
        gid = self.document.group(ids, name=name, label=f"Group {_plural(len(ids))}")
        self.set_selection([gid])
        return gid

    def ungroup(self, ids=None, explode=False):
        """Dissolve plain groups (or explode components); selects the former children."""
        ids = self.top_level(self._ids(ids))
        new = []
        label = "Explode component" if explode else "Ungroup"
        with self.document.transaction(label):
            for i in ids:
                obj = self.document.get(i)
                kind = registry.object_kind(obj)
                if kind == "component" and not explode:
                    continue
                if obj.get("type") != "group":
                    continue
                new.extend(self.document.ungroup(i, explode=explode))
        if new:
            self.set_selection(new)
        return new

    def reorder(self, ids=None, to="front"):
        """Change the drawing order (within the same parent): front/back/up/down."""
        ids = self.top_level(self._ids(ids))
        names = {"front": "Bring to front", "back": "Send to back", "up": "Bring forward",
                 "down": "Send backward"}
        self.document.reorder(ids, to, label=names.get(to, "Change drawing order"))

    def align(self, ids=None, how="left"):
        """Align the drawn bounds: left, right, hcenter, top, bottom, vcenter."""
        ids = self.top_level(self._ids(ids))
        if len(ids) < 2:
            raise ValueError("select at least two objects to align")
        rects = {i: self.object_rect(i) for i in ids}
        rects = {i: r for i, r in rects.items() if r is not None}
        if not rects:
            return
        if how == "left":
            ref = min(r.left() for r in rects.values())
            moves = {i: (ref - r.left(), 0.0) for i, r in rects.items()}
        elif how == "right":
            ref = max(r.right() for r in rects.values())
            moves = {i: (ref - r.right(), 0.0) for i, r in rects.items()}
        elif how == "hcenter":
            u = _united(rects.values())
            ref = u.center().x()
            moves = {i: (ref - r.center().x(), 0.0) for i, r in rects.items()}
        elif how == "bottom":       # y up: bottom = smallest y
            ref = min(r.top() for r in rects.values())
            moves = {i: (0.0, ref - r.top()) for i, r in rects.items()}
        elif how == "top":
            ref = max(r.bottom() for r in rects.values())
            moves = {i: (0.0, ref - r.bottom()) for i, r in rects.items()}
        elif how == "vcenter":
            u = _united(rects.values())
            ref = u.center().y()
            moves = {i: (0.0, ref - r.center().y()) for i, r in rects.items()}
        else:
            raise ValueError(f"unknown alignment {how!r}")
        self._apply_moves(moves, f"Align {how}")

    def distribute(self, ids=None, axis="x"):
        """Space the objects' centres evenly between the outermost ones (axis x or y)."""
        ids = self.top_level(self._ids(ids))
        if len(ids) < 3:
            raise ValueError("select at least three objects to distribute")
        rects = {i: self.object_rect(i) for i in ids}
        rects = {i: r for i, r in rects.items() if r is not None}
        key = (lambda r: r.center().x()) if axis == "x" else (lambda r: r.center().y())
        order = sorted(rects, key=lambda i: key(rects[i]))
        first, last = key(rects[order[0]]), key(rects[order[-1]])
        step = (last - first) / (len(order) - 1)
        moves = {}
        for k, i in enumerate(order):
            d = first + k * step - key(rects[i])
            moves[i] = (d, 0.0) if axis == "x" else (0.0, d)
        self._apply_moves(moves, "Distribute horizontally" if axis == "x" else
                          "Distribute vertically")

    def _apply_moves(self, moves, label):
        moves = {i: m for i, m in moves.items() if abs(m[0]) > 1e-12 or abs(m[1]) > 1e-12}
        if not moves:
            return
        self.document.apply([{"op": "move", "ids": [i], "dx": dx, "dy": dy}
                             for i, (dx, dy) in moves.items()], label=label)

    def set_params(self, ids, changes, label=None):
        """Change parameters of one or more objects in ONE undo step."""
        ids = list(ids)
        if not ids:
            return
        names = ", ".join(sorted(changes))
        label = label or (f"Edit {names}" if len(ids) == 1 else
                          f"Edit {names} ({_plural(len(ids))})")
        if len(ids) == 1:
            self.document.update(ids[0], dict(changes), label=label)
            return
        self.document.apply([{"op": "update", "id": i, "params": dict(changes)} for i in ids],
                            label=label)

    def rename(self, oid, name):
        """Set the display name of an object."""
        if self.document.get(oid).get("name", "") == name:
            return
        self.document.rename(oid, name, label=f"Rename {oid}")

    # -------------------------------------------------------------- clipboard
    def copy_objects(self, ids=None):
        """Deep copies of the objects (without ids) for the clipboard."""
        ids = self.top_level(self._ids(ids))
        out = []
        for i in ids:
            obj = copy.deepcopy(self.document.get(i))
            for o, _p, _path in _walk([obj]):
                o.pop("id", None)
            out.append(obj)
        return out

    def paste_objects(self, objects, dx=0.0, dy=0.0):
        """Add copies of object dicts (moved by dx, dy) as one step; selects them."""
        from .. import base
        new = []
        with self.document.transaction(f"Paste {_plural(len(objects))}"):
            for obj in objects:
                o = base.translate(copy.deepcopy(obj), dx, dy) if (dx or dy) else obj
                new.append(self.document.add_object(o))
        self.set_selection(new)
        return new

    # ----------------------------------------------------------------- snapping
    def snap_points(self, exclude=()):
        """Characteristic points of all objects (connection points, bbox centres, mid points).

        Returns:
            List of ``(x, y, kind)`` with kind "anchor", "center" or "mid".
        """
        excl = set(exclude)
        pts = []
        for obj, parent, _path in _walk(self.document.objects()):
            oid = obj.get("id")
            if parent in excl:
                excl.add(oid)          # depth-first: parents come first
            if oid in excl:
                continue
            try:
                anchors = registry.connection_points(obj)
            except Exception:  # noqa: BLE001 - odd objects of old files
                anchors = []
            for x, y in anchors:
                pts.append((float(x), float(y), "anchor"))
            if len(anchors) == 2:
                (ax, ay), (bx, by) = anchors
                pts.append((0.5 * (ax + bx), 0.5 * (ay + by), "mid"))
            spec = registry.spec_for(obj)
            if obj.get("type") == "line":
                pass
            elif spec is None or spec.placement != "point":
                from ..document import object_bounds
                b = object_bounds(obj)
                if b is not None:
                    pts.append((0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3]), "center"))
        return pts


def _united(rects):
    rects = list(rects)
    u = QRectF(rects[0])
    for r in rects[1:]:
        u = u.united(r)
    return u
