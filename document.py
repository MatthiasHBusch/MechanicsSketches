"""SketchDocument: the one API through which GUI, code panel and MCP server change a sketch.

Pure Python (no Qt). A :class:`SketchDocument` wraps a sketch dict
``{"name", "parameters", "objects"}`` and adds

* stable string ids (``"e7"``) on every object, including the children of
  plain groups (children *generated* by a component are not addressable);
  ids are persisted in the file and never reused within a document;
* operations - as Python methods for the GUI and as JSON dicts for the MCP
  server (``{"op": "update", "id": "e7", "params": {"angle_deg": 90}}``) -
  applied atomically as ONE undo step with a label and an author
  (``"user"``, ``"agent"``, ``"script"``); if any operation of a batch fails,
  nothing changes and the error lists every problem with its index;
* a ``revision`` counter (+1 per applied change, undo and redo) for optimistic
  concurrency (``apply(..., expect_revision=n)``);
* undo/redo with labels and authors, and a clean/dirty state;
* synchronous change notifications (:meth:`SketchDocument.subscribe`);
* queries (``get``, ``find``, ``objects``, ``describe``, ``bounds``) and
  atomic file I/O (``.msketch``, JSON inside; ``.json`` accepted).

Selection and view state are deliberately NOT part of the document.

Rule for callers: the dicts returned by :meth:`get` / :meth:`objects` are the
document's own and must be treated as read-only. Change them only through
operations; every operation replaces the affected dicts with new ones, which
is what makes undo snapshots cheap and change events exact.

Operation reference (JSON form; every op may also be called as a method)::

    {"op": "add", "type": "force", "params": {...}, "name": "", "index": 3,
     "parent": "e2", "ref": "f"}                     -> creates 1 id
    {"op": "add", "object": {<object dict>}, ...}       -> creates ids
    {"op": "update", "id": "e7", "params": {...}, "name": "..."}
    {"op": "remove", "ids": ["e7", "e8"]}
    {"op": "move", "ids": [...], "dx": 10, "dy": 0}
    {"op": "rotate", "ids": [...], "angle_deg": 90, "cx": 0, "cy": 0}
    {"op": "scale", "ids": [...], "factor": 1.5, "cx": 0, "cy": 0}
    {"op": "duplicate", "ids": [...], "dx": 30, "dy": 0} -> creates ids
    {"op": "reorder", "ids": [...], "to": "front" | "back" | "up" | "down" | <int>}
    {"op": "group", "ids": [...], "name": "Lager A"}   -> creates 1 id
    {"op": "ungroup", "id": "e9", "explode": false}     -> returns the child ids
    {"op": "rename", "id": "e7", "name": "F1"}
    {"op": "set_sketch", "name": "...", "parameters": {...}}
    {"op": "replace", "sketch": {<sketch dict>}}

Inside one batch, ``"ref": "f"`` on an add/duplicate/group lets later
operations refer to the new object as ``"@f"``.

Example:
    >>> doc = SketchDocument(name="Kragarm")
    >>> beam = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    >>> with doc.transaction("Lager", author="agent"):
    ...     a = doc.add("fixed_support", {"scale_factor": 13.5})
    ...     doc.update(a, {"annotation": "$A$"})
    >>> doc.undo_stack_labels()[-1]
    {'label': 'Lager', 'author': 'agent', 'revision': 2}
    >>> doc.apply([{"op": "move", "ids": [beam], "dx": 0, "dy": 30}], author="agent").revision
    3
"""

import contextlib
import copy
import json
import math
import os
import re
import sys
import tempfile
import warnings
from dataclasses import dataclass, field

from . import base as _base
from . import registry as _registry
from .platform_util import SKETCH_EXTENSION

__all__ = ["SketchDocument", "ChangeEvent", "ApplyResult", "DocumentError", "OperationError",
           "ConflictError", "UnknownIdError", "object_bounds", "FORMAT_VERSION", "AUTHORS"]

#: Version of the file format written by :meth:`SketchDocument.save`
#: (1 = files without ids, written by library versions <= 1.4).
FORMAT_VERSION = 2
#: Allowed authors of an operation.
AUTHORS = ("user", "agent", "script")
_UNDO_LIMIT = 500
_ID_RE = re.compile(r"^e(\d+)$")
#: Deepest nesting of groups a file may have (deeper files are refused: the
#: recursive drawing, bounds and code generation would exceed Python's stack).
MAX_NESTING = 100


def _nesting(objects):
    """Depth of the deepest group nesting in ``objects`` (0: no groups); iterative."""
    deepest = 0
    stack = [(objects, 1)]
    while stack:
        objs, depth = stack.pop()
        for o in objs:
            if isinstance(o, dict) and isinstance(o.get("objects"), list):
                deepest = max(deepest, depth)
                if depth <= MAX_NESTING:
                    stack.append((o["objects"], depth + 1))
    return deepest


# =============================================================================
# Errors and result types
# =============================================================================

class DocumentError(ValueError):
    """Base class of all document errors (a ValueError)."""


class OperationError(DocumentError):
    """One or more operations of a batch failed; nothing was applied.

    Attributes:
        problems: List of ``(index, message)`` - index of the operation in the
            batch (0-based) and what is wrong with it.
    """

    def __init__(self, problems):
        self.problems = list(problems)
        lines = [f"  - operation {i}: {msg}" for i, msg in self.problems]
        super().__init__(f"{len(self.problems)} operation(s) failed, nothing was changed:\n"
                         + "\n".join(lines))


class ConflictError(DocumentError):
    """The document has moved on since the caller read it (``expect_revision`` mismatch).

    Attributes:
        revision: The current revision of the document.
        expected: The revision the caller expected.
    """

    def __init__(self, revision, expected):
        self.revision, self.expected = revision, expected
        super().__init__(f"the document is at revision {revision}, but revision {expected} was "
                         f"expected: someone else changed it in the meantime. Read it again "
                         f"(describe()) and retry with expect_revision={revision}.")


class UnknownIdError(DocumentError, KeyError):
    """No object with the given id exists (a ValueError and a KeyError)."""

    def __str__(self):
        return str(self.args[0]) if self.args else ""


@dataclass
class ChangeEvent:
    """What changed in one notification (passed to subscribers).

    Attributes:
        revision: Revision after the change.
        kind: "apply" (operations), "undo", "redo" or "save" (only the
            clean/dirty state changed; no ids).
        label: Undo label of the change (e.g. "Move 2 objects").
        author: "user", "agent" or "script".
        added: Ids that exist now but did not before.
        removed: Ids that existed before but not now.
        changed: Ids whose object was replaced (parameters, geometry, name,
            children); a group whose child changed is listed as well.
        order_changed: True if the drawing order of surviving objects changed
            (in any list, top level or inside a group).
        sketch_changed: True if the sketch name or parameters changed.
        dirty: Dirty state after the change.
    """

    revision: int
    kind: str
    label: str
    author: str
    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    changed: list = field(default_factory=list)
    order_changed: bool = False
    sketch_changed: bool = False
    dirty: bool = True

    def to_dict(self):
        """JSON-serialisable form."""
        return dict(self.__dict__)


@dataclass
class ApplyResult:
    """Result of :meth:`SketchDocument.apply`.

    Attributes:
        revision: Revision after the batch (unchanged if nothing changed).
        created: One list per operation with the ids it created (add,
            duplicate, group) or returned (ungroup: the former children).
        event: The ChangeEvent that was sent, or None if nothing changed.
    """

    revision: int
    created: list
    event: object = None

    @property
    def ids(self):
        """All created ids of the batch, flattened."""
        return [i for lst in self.created for i in lst]

    def to_dict(self):
        """JSON-serialisable form."""
        return {"revision": self.revision, "created": self.created,
                "event": self.event.to_dict() if self.event else None}


# =============================================================================
# Geometry: bounds of objects
# =============================================================================

def _text_box(obj):
    fs = float(obj.get("fontsize", 20) or 20)
    text = str(obj.get("text", ""))
    visible = re.sub(r"\\[a-zA-Z]+", "X", text)
    visible = re.sub(r"[${}_^\\]", "", visible)
    w = fs * (0.55 * max(len(visible), 1) + 0.3)
    h = fs
    ha, va = obj.get("ha", "center"), obj.get("va", "center")
    x0 = {"left": 0.0, "right": -w}.get(ha, -w / 2)
    y0 = {"top": -h, "bottom": 0.0, "baseline": -0.2 * h}.get(va, -h / 2)
    corners = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
    a = math.radians(float(obj.get("rotation", 0.0) or 0.0))
    ca, sa = math.cos(a), math.sin(a)
    x, y = float(obj.get("x", 0.0)), float(obj.get("y", 0.0))
    return [(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in corners]


def _arc_points(obj):
    x, y = float(obj["x"]), float(obj["y"])
    a, b = 0.5 * float(obj["width"]), 0.5 * float(obj["height"])
    phi = math.radians(float(obj.get("angle", 0.0)))
    t1, t2 = float(obj["theta1"]), float(obj["theta2"])
    span = (t2 - t1) % 360.0
    if span == 0.0 and t2 != t1:
        span = 360.0
    cands = [t1, t1 + span]
    for base_t in (math.degrees(math.atan2(-b * math.sin(phi), a * math.cos(phi))),
                   math.degrees(math.atan2(b * math.cos(phi), a * math.sin(phi)))):
        for k in range(-2, 3):
            t = base_t + 180.0 * k
            if t1 <= t <= t1 + span or t1 <= t + 360 <= t1 + span:
                cands.append(t)
    pts = []
    for t in cands:
        tr = math.radians(t)
        px, py = a * math.cos(tr), b * math.sin(tr)
        pts.append((x + px * math.cos(phi) - py * math.sin(phi),
                    y + px * math.sin(phi) + py * math.cos(phi)))
    return pts


def _points_of(obj):
    t = obj.get("type")
    if t == "line":
        return list(zip(obj["x"], obj["y"]))
    if t in ("polygon", "polyline"):
        return [tuple(p) for p in obj.get("points", [])]
    if t == "circle":
        x, y, r = obj["x"], obj["y"], obj["r"]
        return [(x - r, y - r), (x + r, y + r)]
    if t == "ellipse":
        x, y, rx, ry = obj["x"], obj["y"], obj["rx"], obj["ry"]
        a = math.radians(obj.get("angle", 0.0))
        ex = math.hypot(rx * math.cos(a), ry * math.sin(a))
        ey = math.hypot(rx * math.sin(a), ry * math.cos(a))
        return [(x - ex, y - ey), (x + ex, y + ey)]
    if t == "arc":
        return _arc_points(obj)
    if t == "text":
        return _text_box(obj)
    if t == "group" or "objects" in obj:
        pts = []
        for child in obj.get("objects", []):
            pts.extend(_points_of(child))
        return pts
    return []


def object_bounds(obj):
    """Geometric bounding box of one object (primitive, component or group).

    Exact for lines, polygons, polylines, circles, rotated ellipses and arcs
    (including the extremes of rotated elliptical arcs); texts use an
    estimate (height = fontsize, width ~ 0.55*fontsize per visible character,
    LaTeX commands counted as one character), honouring ha/va and rotation.
    Line widths are not included.

    Args:
        obj: An object dict.

    Returns:
        ``(xmin, ymin, xmax, ymax)`` in sketch units, or None if the object
        has no geometry (e.g. an empty group).

    Example:
        >>> object_bounds(_base.make_circle(1, 2, 3))
        (-2.0, -1.0, 4.0, 5.0)
    """
    pts = _points_of(obj)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)))


def _union(boxes):
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


# =============================================================================
# Helpers
# =============================================================================

def _norm(value):
    """JSON-normalised copy (tuples -> lists) for comparisons."""
    return json.loads(json.dumps(value, default=str))


def _same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _addressable_children(obj):
    """Children that carry ids: those of plain groups and unknown components."""
    if obj.get("type") == "group" and _registry.object_kind(obj) != "component":
        return obj.get("objects", [])
    return []


def _walk(objects, parent=None, path=()):
    """Yield (obj, parent_id, path) depth-first in drawing order."""
    for i, obj in enumerate(objects):
        p = path + (i,)
        yield obj, parent, p
        yield from _walk(_addressable_children(obj), obj.get("id"), p)


def _type_of(obj):
    kind = _registry.object_kind(obj)
    if kind in ("component", "unknown_component"):
        return obj.get("c_type")
    return obj.get("type")


_NAME_CACHE = {}
_NAME_CACHE_SIZE = 20000


def cached_default_name(c_type, params):
    """``registry.default_name`` with a cache keyed by the parameters (None if the element
    cannot be built with them).

    default_name builds the whole element to learn its name; moving or
    writing 1000 components (code panel, move) spent seconds in it.
    """
    try:
        key = (c_type, json.dumps(params, sort_keys=True, default=repr))
    except (TypeError, ValueError):
        key = None
    if key is not None and key in _NAME_CACHE:
        return _NAME_CACHE[key]
    try:
        name = _registry.default_name(c_type, params)
    except Exception:  # noqa: BLE001 - parameters the element cannot be built with
        name = None
    if key is not None:
        if len(_NAME_CACHE) >= _NAME_CACHE_SIZE:
            _NAME_CACHE.clear()
        _NAME_CACHE[key] = name
    return name


def _translated(obj, dx, dy):
    """``base.translate`` of one object; components without regenerating them.

    Moving a component shifts its anchor parameters and every primitive it
    is drawn with; that gives exactly what regenerating from the shifted
    anchors gives (checked for every element), at a fraction of the cost
    (base.translate regenerates each component and builds it twice more for
    its automatic name: 6 s for moving 1000 objects).
    """
    kind = _registry.object_kind(obj)
    if kind == "group" and isinstance(obj.get("objects"), list):
        out = dict(obj)
        out["objects"] = [_translated(o, dx, dy) for o in obj["objects"]]
        return out
    if kind != "component":
        return _base.translate(obj, dx, dy)
    spec = _registry.get_spec(obj["c_type"])
    old = obj.get("c_params") or {}
    anchors = [n for pair in spec.anchors for n in pair]
    if not all(isinstance(old.get(n), (int, float)) and not isinstance(old.get(n), bool)
               and math.isfinite(old.get(n)) for n in anchors) or not obj.get("objects"):
        return _base.translate(obj, dx, dy)
    new_params = dict(old)
    for a, b in spec.anchors:
        new_params[a] = old[a] + dx
        new_params[b] = old[b] + dy
    out = dict(obj)
    out["c_params"] = new_params
    out["objects"] = [_base.translate(o, dx, dy) for o in obj["objects"]]
    name = obj.get("name", "")
    if name in ("", cached_default_name(spec.name, old)):
        auto = cached_default_name(spec.name, new_params)
        if auto is None:                       # cannot be built: the slow path reports why
            return _base.translate(obj, dx, dy)
        out["name"] = auto
    return out


def _scaled(obj, factor, cx, cy):
    """One object scaled uniformly about (cx, cy), line widths and text sizes included.

    Components stay components: their parameters are scaled
    (``registry.scale_params``) and their drawing is scaled with them, which
    gives what regenerating gives (checked for every element) without
    building each element. Groups are scaled through their children.
    """
    kind = _registry.object_kind(obj)
    if kind in ("group", "unknown_component") and isinstance(obj.get("objects"), list):
        out = dict(obj)
        out["objects"] = [_scaled(o, factor, cx, cy) for o in obj["objects"]]
        return out
    if kind != "component":
        return _base.scale(obj, cx, cy, factor, scale_linewidth=True)
    c_type, old = obj["c_type"], _registry.get_params(obj)
    try:
        changes = _registry.scale_params(c_type, old, factor, cx, cy)
    except TypeError:                          # a stored value is no number
        raise ValueError(f"scale: {obj.get('id')} ({c_type}) has unusable parameters; correct "
                         f"them first") from None
    if not obj.get("objects"):
        return _registry.set_params(obj, changes)
    new = dict(old, **changes)
    out = dict(obj)
    out["c_params"] = dict(obj.get("c_params") or {}, **new)
    out["objects"] = _base.scale(obj["objects"], cx, cy, factor, scale_linewidth=True)
    if obj.get("name", "") in ("", cached_default_name(c_type, old)):
        auto = cached_default_name(c_type, new)
        if auto is None:                       # cannot be built: the slow path reports why
            return _registry.set_params(obj, changes)
        out["name"] = auto
    return out


def _display(type_name):
    """The English display name of an element type for undo labels ("Pinned support"),
    as the editor's own steps name it; the type itself if it is unknown."""
    try:
        return _registry.get_spec(type_name).label_en
    except (KeyError, TypeError):
        return str(type_name)


def _round(v, nd=3):
    if isinstance(v, float):
        r = round(v, nd)
        return 0.0 if r == 0 else r
    if isinstance(v, (list, tuple)):
        return [_round(x, nd) for x in v]
    if isinstance(v, dict):
        return {k: _round(x, nd) for k, x in v.items()}
    return v


# =============================================================================
# Working state of a batch / transaction
# =============================================================================

class _Working:
    """Copy-on-write working state of one batch (objects, name, parameters)."""

    def __init__(self, doc):
        self.doc = doc
        if doc._adopt_untracked:
            doc._track_untracked()
        self._objects = list(doc._sketch["objects"])
        self._paths = None          # id -> path, rebuilt after structural changes
        self.name = doc._sketch.get("name", "Sketch")
        self.parameters = doc._sketch.get("parameters", {})
        self.refs = {}

    @property
    def objects(self):
        return self._objects

    @objects.setter
    def objects(self, value):
        self._objects = value
        self._paths = None

    # -- lookup ---------------------------------------------------------------
    def resolve(self, ident):
        if isinstance(ident, str) and ident.startswith("@"):
            if ident[1:] not in self.refs:
                raise UnknownIdError(f"unknown reference {ident!r} (define it with \"ref\" on an "
                                     f"earlier operation of this batch)")
            return self.refs[ident[1:]]
        return ident

    def path_of(self, ident):
        # a dict built once per structure: a walk per id made moving n objects O(n^2)
        ident = self.resolve(ident)
        if self._paths is None:
            paths = {}
            for obj, _parent, path in _walk(self._objects):
                paths.setdefault(obj.get("id"), path)
            self._paths = paths
        path = self._paths.get(ident) if isinstance(ident, str) else None
        if path is None:
            raise UnknownIdError(self.doc._unknown_id_message(ident, self._objects))
        return path

    def get_path(self, path):
        lst = self.objects
        obj = None
        for i in path:
            obj = lst[i]
            lst = obj.get("objects", [])
        return obj

    def list_at(self, parent_path):
        return self.objects if not parent_path else self.get_path(parent_path)["objects"]

    # -- copy-on-write edits -----------------------------------------------------
    def _replace_list(self, parent_path, new_list, keeps_paths=False):
        paths = self._paths if keeps_paths else None
        if not parent_path:
            self.objects = new_list
        else:
            parent = dict(self.get_path(parent_path))
            parent["objects"] = new_list
            self.set_at(parent_path, parent, keeps_paths=True)
        self._paths = paths

    def set_at(self, path, new_obj, keeps_paths=None):
        lst = list(self.list_at(path[:-1]))
        old = lst[path[-1]]
        lst[path[-1]] = new_obj
        if keeps_paths is None:      # the same object, no addressable children: the paths stay valid
            keeps_paths = (isinstance(old, dict) and isinstance(new_obj, dict)
                           and old.get("id") == new_obj.get("id")
                           and not _addressable_children(old) and not _addressable_children(new_obj))
        self._replace_list(path[:-1], lst, keeps_paths)

    def remove_at(self, path):
        lst = list(self.list_at(path[:-1]))
        obj = lst.pop(path[-1])
        self._replace_list(path[:-1], lst)
        return obj

    def insert_at(self, parent_path, index, obj):
        lst = list(self.list_at(parent_path))
        if index is None:
            index = len(lst)
        index = max(0, min(int(index), len(lst))) if index >= 0 else max(0, len(lst) + 1 + index)
        lst.insert(index, obj)
        self._replace_list(parent_path, lst)
        return parent_path + (index,)

    def all_ids(self):
        return {o.get("id") for o, _p, _path in _walk(self.objects)}


# =============================================================================
# The document
# =============================================================================

class SketchDocument:
    """An editable sketch with ids, operations, undo/redo, revisions and notifications.

    Args:
        sketch: Optional sketch dict to wrap (e.g. from ``create_sketch`` or
            ``load_sketch``); it is repaired like a loaded file (ids added,
            incomplete components completed, see :attr:`load_report`). The
            dict is taken over, not copied; ``objects`` lists are replaced
            on every change.
        name: Name of a new empty sketch (ignored if ``sketch`` is given).
        path: File path associated with the document (for :meth:`save`).

    Attributes:
        load_report: List of strings describing repairs done while loading.
        path: Current file path or None.

    Example:
        >>> doc = SketchDocument(name="Test")
        >>> f = doc.add("force", {"cx": 150, "cy": 0, "scale_factor": 13.5, "annotation": "$F$"})
        >>> doc.get(f)["c_type"], doc.revision, doc.dirty
        ('force', 1, True)
    """

    def __init__(self, sketch=None, name="Sketch", path=None):
        if sketch is None:
            sketch = _base.create_sketch(name)
        self.path = path
        self.load_report = []
        self._sketch = sketch
        self._next_id = 1
        self._repair(sketch)
        self.revision = 0
        self._undo = []
        self._redo = []
        self._token = 0
        self._token_counter = 0
        self._saved_token = 0
        self._subscribers = []
        self._tx = None
        self._index_key = None
        self._index_map = {}

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path):
        """Open a sketch file (``.msketch`` or ``.json``, also files of version <= 1.4).

        Old files are repaired: ids are added, components with incomplete
        ``c_params`` are completed from the registry defaults, components
        without primitives are regenerated, unknown component types are kept
        as plain groups (never dropped). ``doc.load_report`` lists what was
        repaired.

        Args:
            path: File path.

        Returns:
            A clean SketchDocument (revision 0).

        Raises:
            OSError: If the file cannot be read.
            DocumentError: If the file is not a sketch (not JSON or no object list).

        Example:
            >>> doc = SketchDocument.load("beam.msketch")  # doctest: +SKIP
        """
        # utf-8-sig: a file saved by an editor or PowerShell may start with a byte order mark
        with open(path, encoding="utf-8-sig") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as exc:
                raise DocumentError(f"{path}: not a sketch file (invalid JSON at line "
                                    f"{exc.lineno}: {exc.msg})") from None
            except RecursionError:
                raise DocumentError(f"{path}: not a sketch file (nested too deeply)") from None
            except UnicodeDecodeError as exc:
                raise DocumentError(f"{path}: not a sketch file (not UTF-8 text: {exc.reason})") \
                    from None
        if not isinstance(data, dict) or not isinstance(data.get("objects", []), list):
            raise DocumentError(f"{path}: not a sketch file (expected an object with an "
                                f"'objects' list)")
        return cls(data, path=os.path.abspath(path))

    @classmethod
    def from_sketch(cls, sketch):
        """Wrap a deep copy of a sketch dict (the original stays untouched).

        Example:
            >>> doc = SketchDocument.from_sketch(_base.create_sketch("A"))
            >>> doc.name
            'A'
        """
        return cls(copy.deepcopy(sketch))

    def _repair(self, sketch):
        """Normalise a loaded sketch in place and fill :attr:`load_report`."""
        rep = self.load_report
        fmt = sketch.get("format", 1)
        if isinstance(fmt, int) and fmt > FORMAT_VERSION:
            rep.append(f"file format {fmt} is newer than this version ({FORMAT_VERSION}); "
                       f"unknown data is kept but may not be shown")
        if not isinstance(sketch.get("name"), str):
            sketch["name"] = "Sketch"
        if not isinstance(sketch.get("parameters"), dict):
            sketch["parameters"] = {}
        if not isinstance(sketch.get("objects"), list):
            sketch["objects"] = []
        depth = _nesting(sketch["objects"])
        if depth > MAX_NESTING:
            raise DocumentError(f"groups are nested {depth} levels deep; at most {MAX_NESTING} are "
                                f"supported")
        sketch["objects"] = self._repair_list(sketch["objects"], "objects")
        used = set()
        max_n = 0
        for obj, _p, _path in _walk(sketch["objects"]):
            m = _ID_RE.match(str(obj.get("id", "")))
            if m:
                max_n = max(max_n, int(m.group(1)))
        stored_next = sketch.get("next_id")
        self._next_id = max(max_n + 1, stored_next if isinstance(stored_next, int) else 1)
        missing = 0
        for obj, _p, _path in _walk(sketch["objects"]):
            oid = obj.get("id")
            if not isinstance(oid, str) or not _ID_RE.match(oid) or oid in used:
                if oid is not None:
                    rep.append(f"duplicate or invalid id {oid!r} replaced")
                obj["id"] = self._new_id()
                missing += 1
            used.add(obj["id"])
        if missing and fmt == 1:
            rep.append(f"added ids to {missing} objects (file of version <= 1.4)")
        sketch.pop("format", None)
        sketch.pop("next_id", None)

    def _repair_list(self, objects, where):
        out = []
        for i, obj in enumerate(objects):
            if not isinstance(obj, dict):
                self.load_report.append(f"{where}[{i}]: dropped a non-object entry {obj!r:.40}")
                continue
            if "type" not in obj:
                if isinstance(obj.get("objects"), list):
                    obj["type"] = "group"
                    self.load_report.append(f"{where}[{i}]: missing type, treated as group")
                else:
                    self.load_report.append(f"{where}[{i}]: dropped an object without type")
                    continue
            ls = obj.get("linestyle")
            if isinstance(ls, str) and ls in _base.LINESTYLE_ALIASES:
                obj["linestyle"] = _base.LINESTYLE_ALIASES[ls]
                self.load_report.append(f"{where}[{i}]: linestyle {ls!r} written as "
                                        f"{obj['linestyle']!r} (the renderers draw it now)")
            if obj["type"] == "group":
                obj.setdefault("name", "Group")
                if not isinstance(obj.get("objects"), list):
                    obj["objects"] = []
                kind = _registry.object_kind(obj)
                label = f"{where}[{i}] {obj.get('name', '')!r}"
                if kind == "component":
                    self._repair_component(obj, label)
                elif kind == "unknown_component":
                    self.load_report.append(f"{label}: unknown component type "
                                            f"{obj.get('c_type')!r} kept as a plain group")
                if kind != "component":
                    obj["objects"] = self._repair_list(obj["objects"], f"{label}.objects")
            elif not self._repair_primitive(obj, f"{where}[{i}]"):
                continue
            out.append(obj)
        return out

    def _repair_primitive(self, obj, label):
        """Check a loaded primitive (line, circle, text, ...); False if it must be dropped.

        A primitive whose geometry cannot be read (missing or non-numeric
        coordinates) would break drawing, bounds and export, so it is dropped.
        Optional numbers that are not finite numbers (``"lw": "thick"``) are
        replaced by their defaults. Other values (colour names the checks do
        not know, e.g. matplotlib's ``'k'``) are kept as they are. Types this
        version does not know are kept unchanged.
        """
        spec = _registry.spec_for(obj)
        if spec is None or spec.kind != "primitive":
            return True
        kind = obj.get("type")
        try:
            params = _registry.get_params(obj)
        except Exception as exc:  # noqa: BLE001 - any malformed data
            self.load_report.append(f"{label}: dropped a {kind} whose data cannot be read "
                                    f"({type(exc).__name__}: {exc})")
            return False
        fixed = []
        for p in spec.params:
            value = params.get(p.name)
            _v, problem = p.check(value)
            if problem is None:
                continue
            if p.required:
                self.load_report.append(f"{label}: dropped a {kind}: {problem}")
                return False
            numeric = p.kind in ("float", "int")
            broken = (not isinstance(value, (int, float)) or isinstance(value, bool)
                      or not math.isfinite(value)) if numeric else False
            if broken and p.name in obj:
                obj[p.name] = p.default
                fixed.append(f"{problem} - replaced by the default {p.default!r}")
        if fixed:
            self.load_report.append(f"{label} ({kind}): " + "; ".join(fixed))
        return True

    def _repair_component(self, obj, label):
        spec = _registry.get_spec(obj["c_type"])
        params = obj.get("c_params")
        if not isinstance(params, dict):
            params = obj["c_params"] = {}
        missing = [p.name for p in spec.params if p.name not in params]
        unknown = [k for k in params if k not in spec.param_names]
        if unknown:
            self.load_report.append(f"{label}: unknown parameters kept but ignored: "
                                    f"{', '.join(unknown)}")
        need_regen = bool(missing) or not obj["objects"]
        req = [m for m in missing if spec.param(m).required]
        if req:
            self.load_report.append(f"{label}: required parameters {', '.join(req)} are missing; "
                                    f"the stored drawing is kept")
            return
        if missing:
            self.load_report.append(f"{label}: filled {len(missing)} missing parameter(s) with "
                                    f"defaults: {', '.join(missing)}")
        # Values the element cannot be drawn with (a text where a number belongs, NaN, a
        # negative size) break drawing, the code panel and every later change of the object.
        bad_required = []
        for p in spec.params:
            if p.name not in params:
                continue
            _v, problem = p.check(params[p.name])
            if problem is None:
                continue
            if p.required:
                bad_required.append(problem)
                continue
            params[p.name] = copy.deepcopy(p.default)
            need_regen = True
            self.load_report.append(f"{label}: {problem} - replaced by the default {p.default!r}")
        if bad_required:
            self.load_report.append(f"{label}: {'; '.join(bad_required)} - the stored drawing is "
                                    f"kept; correct it in the properties")
            return
        if need_regen:
            try:
                _registry.regenerate(obj)
            except Exception as exc:  # noqa: BLE001 - keep the stored drawing
                self.load_report.append(f"{label}: could not regenerate ({exc}); stored drawing "
                                        f"kept")

    def _new_id(self):
        oid = f"e{self._next_id}"
        self._next_id += 1
        return oid

    def _assign_new_ids(self, obj):
        """Give obj and its addressable descendants fresh ids (in place, obj is a fresh copy)."""
        obj["id"] = self._new_id()
        for child in _addressable_children(obj):
            self._assign_new_ids(child)
        if _registry.object_kind(obj) == "component":
            for child in obj.get("objects", []):
                child.pop("id", None)
        return obj

    # --------------------------------------------------------------- properties
    @property
    def sketch(self):
        """The live sketch dict (read-only by convention; ids included)."""
        return self._sketch

    @property
    def name(self):
        """Name of the sketch."""
        return self._sketch.get("name", "Sketch")

    @property
    def parameters(self):
        """Free user parameters of the sketch (dict, read-only by convention)."""
        return self._sketch.get("parameters", {})

    @property
    def dirty(self):
        """True if the content differs from the last save/load."""
        return self._token != self._saved_token

    @property
    def can_undo(self):
        """True if there is a change to undo."""
        return bool(self._undo)

    @property
    def can_redo(self):
        """True if there is an undone change to redo."""
        return bool(self._redo)

    def undo_stack_labels(self):
        """History for an undo view, oldest first: ``[{"label", "author", "revision"}]``.

        ``revision`` is the revision the change produced.
        """
        return [{"label": e["label"], "author": e["author"], "revision": e["revision"]}
                for e in self._undo]

    def redo_stack_labels(self):
        """Undone changes that can be redone, next first: ``[{"label", "author", "revision"}]``."""
        return [{"label": e["label"], "author": e["author"], "revision": e["revision"]}
                for e in reversed(self._redo)]

    # ----------------------------------------------------------------- queries
    #: Set by ``codegen.run_script`` on the script's working document: there the
    #: script may append objects to ``sketch["objects"]`` directly
    #: (``add_force(sketch, ...)``); they get an id as soon as the document is
    #: asked or changed, so ``doc.find``/``doc.get``/``doc.update`` see them.
    _adopt_untracked = False

    def _track_untracked(self, objects=None):
        """Give ids to objects that were put into the live sketch dict directly."""
        for obj in (self._sketch["objects"] if objects is None else objects):
            if not isinstance(obj, dict):
                continue
            if not isinstance(obj.get("id"), str):
                obj["id"] = self._new_id()
            if (obj.get("type") == "group" and isinstance(obj.get("objects"), list)
                    and _registry.object_kind(obj) != "component"):
                self._track_untracked(obj["objects"])

    def _current_objects(self):
        if self._tx is not None:
            return self._tx.objects
        if self._adopt_untracked:
            self._track_untracked()
        return self._sketch["objects"]

    def _unknown_id_message(self, ident, objects):
        ids = [o.get("id") for o, _p, _path in _walk(objects)]
        shown = ", ".join(ids[:30]) + (" ..." if len(ids) > 30 else "")
        return f"no object with id {ident!r} (existing ids: {shown or 'none'})"

    def _index(self):
        """``{id: (obj, parent_id)}`` of the committed state, or None inside a transaction.

        get/has/parent_of were a walk through the whole tree; the editor calls
        them for every selected object, so selecting 3000 objects took 47 s.
        Every change, undo and redo installs a new top-level list and a new
        revision, which is the key of the cache.
        """
        if self._tx is not None or self._adopt_untracked:
            return None
        objects = self._sketch["objects"]
        key = (id(objects), len(objects), self.revision)
        if key != self._index_key:
            index = {}
            for obj, parent, _path in _walk(objects):
                oid = obj.get("id")
                if oid is not None and oid not in index:
                    index[oid] = (obj, parent)
            self._index_map, self._index_key = index, key
        return self._index_map

    def get(self, ident):
        """The object dict with this id (live - treat as read-only).

        Raises:
            UnknownIdError: If no object has this id (the message lists the ids).

        Example:
            >>> doc = SketchDocument(); i = doc.add("hinge")
            >>> doc.get(i)["c_type"]
            'hinge'
        """
        index = self._index()
        if index is not None:
            hit = index.get(ident) if isinstance(ident, str) else None
            if hit is not None:
                return hit[0]
        else:
            for obj, _p, _path in _walk(self._current_objects()):
                if obj.get("id") == ident:
                    return obj
        raise UnknownIdError(self._unknown_id_message(ident, self._current_objects()))

    def has(self, ident):
        """True if an object with this id exists."""
        index = self._index()
        if index is not None:
            return isinstance(ident, str) and ident in index
        return any(o.get("id") == ident for o, _p, _path in _walk(self._current_objects()))

    def objects(self):
        """Top-level objects in drawing order (a new list of live dicts; read-only)."""
        return list(self._current_objects())

    def ids(self, nested=False):
        """Ids in drawing order: top level only, or all addressable ids (depth-first)."""
        if nested:
            return [o["id"] for o, _p, _path in _walk(self._current_objects())]
        return [o["id"] for o in self._current_objects()]

    def parent_of(self, ident):
        """Id of the plain group containing the object, or None at top level."""
        index = self._index()
        if index is not None:
            hit = index.get(ident) if isinstance(ident, str) else None
            if hit is not None:
                return hit[1]
        else:
            for obj, parent, _path in _walk(self._current_objects()):
                if obj.get("id") == ident:
                    return parent
        raise UnknownIdError(self._unknown_id_message(ident, self._current_objects()))

    def find(self, type=None, name=None, kind=None, nested=True, predicate=None):
        """Ids of objects matching all given criteria, in drawing order.

        Args:
            type: Element type: a ``c_type`` ("force"), a primitive type
                ("line") or "group".
            name: Case-insensitive substring of the display name.
            kind: "component", "primitive", "group" or "unknown_component".
            nested: Also search inside plain groups (default True).
            predicate: Optional callable ``f(obj) -> bool``.

        Returns:
            List of ids.

        Example:
            >>> doc = SketchDocument(); _ = doc.add("force"); _ = doc.add("hinge")
            >>> doc.find(type="force")
            ['e1']
        """
        out = []
        items = (_walk(self._current_objects()) if nested else
                 ((o, None, (i,)) for i, o in enumerate(self._current_objects())))
        for obj, _p, _path in items:
            if type is not None and _type_of(obj) != type:
                continue
            if name is not None and name.lower() not in str(obj.get("name", "")).lower():
                continue
            if kind is not None and _registry.object_kind(obj) != kind:
                continue
            if predicate is not None and not predicate(obj):
                continue
            out.append(obj["id"])
        return out

    def bounds(self, ids=None):
        """Bounding box of the whole sketch or of the given ids.

        Args:
            ids: None (everything) or an iterable of ids.

        Returns:
            ``(xmin, ymin, xmax, ymax)`` in sketch units, or None if empty.

        Raises:
            UnknownIdError: For an unknown id.

        Example:
            >>> doc = SketchDocument(); i = doc.add("line", {"x0": 0, "y0": 0, "x1": 3, "y1": 4})
            >>> doc.bounds()
            (0.0, 0.0, 3.0, 4.0)
        """
        if ids is None:
            return _union(object_bounds(o) for o in self._current_objects())
        return _union(object_bounds(self.get(i)) for i in ids)

    def _describe_obj(self, obj, verbose):
        kind = _registry.object_kind(obj)
        d = {"id": obj.get("id"), "kind": kind, "type": _type_of(obj)}
        if obj.get("name"):
            d["name"] = obj["name"]
        if kind in ("component", "primitive"):
            spec = _registry.spec_for(obj)
            params = _registry.get_params(obj)
            keep = {n for pair in spec.anchors for n in pair} | set(spec.rotation)
            if not verbose:
                params = {k: v for k, v in params.items()
                          if k in keep or not _same(_norm(v), _norm(spec.param(k).default))}
            d["params"] = _round(_norm(params))
        b = object_bounds(obj)
        if b is not None:
            d["bbox"] = _round(list(b), 2)
        children = _addressable_children(obj)
        if children or kind == "group":
            d["children"] = [self._describe_obj(c, verbose) for c in children]
        return d

    def describe(self, ids=None, verbose=False):
        """Compact JSON-serialisable listing of the sketch for an LLM.

        Args:
            ids: None (all top-level objects) or the ids to describe.
            verbose: Include parameters that have their default value (by
                default only anchors, rotation and non-default parameters).

        Returns:
            ``{"name", "revision", "parameters", "bounds", "objects": [{"id",
            "kind", "type", "name", "params", "bbox", "children"}]}``; numbers
            rounded to 3 decimals, bbox to 2.

        Example:
            >>> doc = SketchDocument(name="T"); _ = doc.add("hinge", {"cx": 10})
            >>> doc.describe()["objects"][0]["params"]
            {'cx': 10, 'cy': 0.0}
        """
        objs = self._current_objects() if ids is None else [self.get(i) for i in ids]
        b = self.bounds()
        return {"name": self.name, "revision": self.revision, "parameters": _norm(self.parameters),
                "bounds": _round(list(b), 2) if b else None,
                "objects": [self._describe_obj(o, verbose) for o in objs]}

    def to_sketch(self):
        """A deep copy of the sketch as stored in a file (with ``format`` and ``next_id``).

        Example:
            >>> SketchDocument(name="A").to_sketch()["format"]
            2
        """
        data = copy.deepcopy({"name": self.name, "parameters": self.parameters,
                              "objects": self._sketch["objects"]})
        data["format"] = FORMAT_VERSION
        data["next_id"] = self._next_id
        return data

    # --------------------------------------------------------------------- I/O
    def save(self, path=None):
        """Save atomically (temporary file + replace) as JSON.

        Args:
            path: Target file; None = :attr:`path`. Without an extension
                ``.msketch`` is appended. ``.json`` is accepted as well.

        Returns:
            The absolute path written.

        Raises:
            DocumentError: If no path is known.
            OSError: If writing fails (the previous file stays intact).

        Example:
            >>> SketchDocument(name="A").save("a.msketch")  # doctest: +SKIP
        """
        path = path or self.path
        if not path:
            raise DocumentError("no file name: call save(path) once")
        if not os.path.splitext(path)[1]:
            path += SKETCH_EXTENSION
        path = os.path.abspath(path)
        data = json.dumps(self.to_sketch(), indent=1)
        folder = os.path.dirname(path) or "."
        fd, tmp = tempfile.mkstemp(prefix=".msketch-", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self.path = path
        was_dirty = self.dirty
        self._saved_token = self._token
        if was_dirty:
            self._notify(ChangeEvent(self.revision, "save", "Save", "user", dirty=False))
        return path

    # ----------------------------------------------------------- notifications
    def subscribe(self, callback):
        """Call ``callback(event: ChangeEvent)`` after every change (synchronously).

        The callback runs after the change is complete (the document is
        consistent). Exceptions raised by a callback are reported as warnings
        and do not affect the change or the other subscribers.

        Returns:
            A function that unsubscribes the callback.

        Example:
            >>> doc = SketchDocument(); seen = []
            >>> off = doc.subscribe(seen.append); _ = doc.add("hinge"); off()
            >>> seen[0].added
            ['e1']
        """
        self._subscribers.append(callback)

        def unsubscribe():
            with contextlib.suppress(ValueError):
                self._subscribers.remove(callback)
        return unsubscribe

    def _notify(self, event):
        for cb in list(self._subscribers):
            try:
                cb(event)
            except Exception as exc:  # noqa: BLE001
                warnings.warn(f"SketchDocument subscriber {cb!r} raised {exc!r}", RuntimeWarning,
                              stacklevel=2)

    # ------------------------------------------------------------- snapshots
    def _snapshot(self):
        return {"objects": tuple(self._sketch["objects"]), "name": self.name,
                "parameters": self.parameters, "token": self._token}

    def _restore(self, snap):
        self._sketch["objects"] = list(snap["objects"])
        self._sketch["name"] = snap["name"]
        self._sketch["parameters"] = snap["parameters"]
        self._token = snap["token"]

    @staticmethod
    def _diff(before, after):
        def index(objects):
            ids, lists = {}, {}
            for obj, parent, _path in _walk(objects):
                ids[obj["id"]] = obj
                lists.setdefault(parent, []).append(obj["id"])
            return ids, lists
        b_ids, b_lists = index(before["objects"])
        a_ids, a_lists = index(after["objects"])
        added = [i for i in a_ids if i not in b_ids]
        removed = [i for i in b_ids if i not in a_ids]
        changed = [i for i in a_ids if i in b_ids and a_ids[i] is not b_ids[i]]
        order = False
        for parent in set(a_lists) | set(b_lists):
            a = [i for i in a_lists.get(parent, []) if i in b_ids]
            b = [i for i in b_lists.get(parent, []) if i in a_ids]
            if a != b:
                order = True
                break
        sk = before["name"] != after["name"] or before["parameters"] is not after["parameters"]
        return added, removed, changed, order, sk

    def _event(self, kind, label, author, before, after):
        added, removed, changed, order, sk = self._diff(before, after)
        return ChangeEvent(self.revision, kind, label, author, added, removed, changed, order, sk,
                           self.dirty)

    # --------------------------------------------------------------- applying
    def _check_author(self, author):
        if author not in AUTHORS:
            raise DocumentError(f"author must be one of {', '.join(AUTHORS)}, got {author!r}")

    def _check_revision(self, expect_revision):
        if expect_revision is not None and expect_revision != self.revision:
            raise ConflictError(self.revision, expect_revision)

    def apply(self, ops, label=None, author="user", expect_revision=None):
        """Apply a batch of JSON operations atomically as ONE undo step.

        Args:
            ops: A list of operation dicts (see the module docstring), or one dict.
            label: Undo label; default derived from the operations ("Move 2
                objects", "3 operations").
            author: "user" (default), "agent" or "script".
            expect_revision: If given, refuse with ConflictError unless the
                document is still at this revision.

        Returns:
            :class:`ApplyResult` (``revision``, ``created`` ids per op, ``event``).
            A batch that changes nothing does not create an undo step.

        Raises:
            OperationError: If any operation is invalid; lists every problem
                with the operation's index; the document is unchanged.
            ConflictError: On an ``expect_revision`` mismatch.
            DocumentError: For an invalid author, or when called inside a
                transaction (use the methods there).

        Example:
            >>> doc = SketchDocument()
            >>> r = doc.apply([{"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0,
            ...                 "bx": 300, "by": 0}, "ref": "b"},
            ...                {"op": "rename", "id": "@b", "name": "Träger"}], author="agent")
            >>> r.created, doc.get("e1")["name"]
            ([['e1'], []], 'Träger')
        """
        self._check_author(author)
        if self._tx is not None:
            raise DocumentError("apply() inside a transaction: call the methods (add, update, "
                                "...) instead, or apply after the transaction")
        self._check_revision(expect_revision)
        if isinstance(ops, dict):
            ops = [ops]
        if not isinstance(ops, (list, tuple)):
            raise DocumentError("ops must be a list of operation dicts")
        work = _Working(self)
        next_id_before = self._next_id
        created, problems = [], []
        for i, op in enumerate(ops):
            try:
                created.append(self._apply_one(work, op))
            except (DocumentError, ValueError, KeyError, TypeError) as exc:
                problems.append((i, _err_text(exc)))
                created.append([])
        if problems:
            self._next_id = next_id_before
            raise OperationError(problems)
        event = self._commit(work, label or _default_label(ops), author)
        return ApplyResult(self.revision, created, event)

    def _commit(self, work, label, author):
        before = self._snapshot()
        same = (len(work.objects) == len(before["objects"]) and
                all(a is b for a, b in zip(work.objects, before["objects"])) and
                work.name == before["name"] and work.parameters is before["parameters"])
        if same:
            return None
        self._sketch["objects"] = work.objects
        self._sketch["name"] = work.name
        self._sketch["parameters"] = work.parameters
        self._token_counter += 1
        self._token = self._token_counter
        self.revision += 1
        after = self._snapshot()
        self._undo.append({"label": label, "author": author, "before": before, "after": after,
                           "revision": self.revision})
        del self._undo[:-_UNDO_LIMIT]
        self._redo.clear()
        event = self._event("apply", label, author, before, after)
        self._notify(event)
        return event

    @contextlib.contextmanager
    def transaction(self, label="Edit", author="user", expect_revision=None):
        """Group several method calls into ONE undo step (all or nothing).

        Inside the block the methods (add, update, move ...) act on a working
        copy and return ids immediately; queries see the working state. On a
        normal exit the changes are committed and subscribers are notified
        once; if the block raises, nothing is changed.

        Args:
            label: Undo label (default "Edit").
            author: "user" (default), "agent" or "script".
            expect_revision: Optional optimistic-concurrency check.

        Raises:
            DocumentError: Nested transactions or invalid author.
            ConflictError: On an ``expect_revision`` mismatch.

        Example:
            >>> doc = SketchDocument()
            >>> with doc.transaction("Zwei Lager"):
            ...     _ = doc.add("pinned_support"); _ = doc.add("roller_support", {"cx": 300})
            >>> len(doc.undo_stack_labels())
            1
        """
        self._check_author(author)
        if self._tx is not None:
            raise DocumentError("transactions cannot be nested")
        self._check_revision(expect_revision)
        self._tx = _Working(self)
        next_id_before = self._next_id
        try:
            yield self
        except BaseException:
            self._tx = None
            self._next_id = next_id_before
            raise
        work, self._tx = self._tx, None
        self._commit(work, label, author)

    def _run(self, op, label, author, expect_revision):
        """Execute one op: inside a transaction directly, else as a one-op batch."""
        if self._tx is not None:
            return self._apply_one(self._tx, op)
        try:
            result = self.apply([op], label=label, author=author, expect_revision=expect_revision)
        except OperationError as exc:
            # a single operation: re-raise with the plain message (no index)
            raise OperationError([(0, exc.problems[0][1])]) from None
        return result.created[0]

    # ------------------------------------------------------------ undo / redo
    def undo(self, author="user", expect_revision=None):
        """Undo the last change (whoever made it).

        Args:
            author: Who triggers the undo (reported in the event).
            expect_revision: Optional optimistic-concurrency check.

        Returns:
            The ChangeEvent, or None if there is nothing to undo.

        Example:
            >>> doc = SketchDocument(); _ = doc.add("hinge"); _ = doc.undo()
            >>> doc.ids(), doc.revision
            ([], 2)
        """
        self._check_author(author)
        if self._tx is not None:
            raise DocumentError("undo inside a transaction")
        self._check_revision(expect_revision)
        if not self._undo:
            return None
        entry = self._undo.pop()
        current = self._snapshot()
        self._restore(entry["before"])
        self.revision += 1
        self._redo.append(entry)
        event = self._event("undo", entry["label"], author, current, self._snapshot())
        self._notify(event)
        return event

    def redo(self, author="user", expect_revision=None):
        """Redo the last undone change.

        Returns:
            The ChangeEvent, or None if there is nothing to redo.
        """
        self._check_author(author)
        if self._tx is not None:
            raise DocumentError("redo inside a transaction")
        self._check_revision(expect_revision)
        if not self._redo:
            return None
        entry = self._redo.pop()
        current = self._snapshot()
        self._restore(entry["after"])
        self.revision += 1
        self._undo.append(entry)
        event = self._event("redo", entry["label"], author, current, self._snapshot())
        self._notify(event)
        return event

    # ------------------------------------------------------------- operations
    def _apply_one(self, w, op):
        if not isinstance(op, dict) or "op" not in op:
            raise DocumentError(f"an operation must be a dict with an 'op' key, got {op!r:.60}")
        name = op["op"]
        handler = getattr(self, f"_op_{name}", None)
        if handler is None:
            known = sorted(n[4:] for n in dir(self) if n.startswith("_op_"))
            close = _registry._closest(name, known)
            hint = f" (did you mean {close[0]!r}?)" if close else ""
            raise DocumentError(f"unknown operation {name!r}{hint}; known: {', '.join(known)}")
        allowed = _OP_KEYS[name] | {"op"}
        extra = set(op) - allowed
        if extra:
            raise DocumentError(f"{name}: unknown key(s) {', '.join(sorted(extra))}; allowed: "
                                f"{', '.join(sorted(allowed))}")
        return handler(w, op)

    @staticmethod
    def _ids_arg(w, op):
        ids = op.get("ids", [op["id"]] if "id" in op else None)
        if not ids or not isinstance(ids, (list, tuple)):
            raise DocumentError(f"{op['op']}: give 'ids' (a non-empty list of ids)")
        return [w.resolve(i) for i in ids]

    def _remember(self, w, op, new_id):
        ref = op.get("ref")
        if ref:
            w.refs[str(ref)] = new_id

    def _parent_path(self, w, parent):
        if parent is None:
            return ()
        path = w.path_of(parent)
        obj = w.get_path(path)
        if obj.get("type") != "group" or _registry.object_kind(obj) == "component":
            raise DocumentError(f"parent {parent!r} is not a plain group")
        return path

    def _op_add(self, w, op):
        if ("type" in op) == ("object" in op):
            raise DocumentError("add: give either 'type' (+ 'params') or 'object'")
        if "type" in op:
            params = op.get("params") or {}
            if not isinstance(params, dict):
                raise DocumentError("add: 'params' must be a dict")
            if op["type"] == "group":
                if params:
                    raise DocumentError("add: a plain group has no params; use 'object' or 'group'")
                obj = _base.make_group([], op.get("name") or "Group")
            else:
                obj = _registry.create(op["type"], name=op.get("name") or "", **params)
        else:
            obj = op["object"]
            if not isinstance(obj, dict) or "type" not in obj:
                raise DocumentError("add: 'object' must be an object dict with a 'type'")
            obj = copy.deepcopy(obj)
            kind = _registry.object_kind(obj)
            if kind == "unknown":
                raise DocumentError(f"add: unknown object type {obj.get('type')!r}")
            if kind == "component":
                _registry.validate_params(obj["c_type"], obj.get("c_params") or {}, partial=True)
                if not obj.get("objects"):
                    _registry.regenerate(obj)
            if op.get("name"):
                obj["name"] = op["name"]
        self._assign_new_ids(obj)
        w.insert_at(self._parent_path(w, op.get("parent")), op.get("index"), obj)
        self._remember(w, op, obj["id"])
        return [obj["id"]]

    def _op_update(self, w, op):
        if "id" not in op:
            raise DocumentError("update: 'id' is missing")
        path = w.path_of(op["id"])
        obj = w.get_path(path)
        new = obj
        params = op.get("params") or {}
        if params:
            new = _registry.set_params(obj, params)
        if "name" in op:
            new = dict(new)
            new["name"] = str(op["name"])
        if not params and "name" not in op:
            raise DocumentError("update: give 'params' and/or 'name'")
        w.set_at(path, new)
        return []

    def _op_remove(self, w, op):
        # all paths first, then removal from the back: path_of after every removal (the
        # structure changed) made deleting 3000 objects take 22 s
        ids = self._ids_arg(w, op)
        removed = set()
        for i in ids:
            path = w.path_of(i)
            if any(path[:k] in removed for k in range(1, len(path) + 1)):
                # already removed (twice in the list, or inside a group removed before)
                raise UnknownIdError(self._unknown_id_message(w.resolve(i), w.objects))
            removed.add(path)
        for path in sorted(removed, reverse=True):
            w.remove_at(path)
        return []

    def _op_move(self, w, op):
        ids = self._ids_arg(w, op)
        dx, dy = _num(op, "dx", 0.0), _num(op, "dy", 0.0)
        for i in ids:
            path = w.path_of(i)
            w.set_at(path, _translated(w.get_path(path), dx, dy))
        return []

    def _op_rotate(self, w, op):
        ids = self._ids_arg(w, op)
        angle = _num(op, "angle_deg", None)
        if "cx" in op or "cy" in op:
            cx, cy = _num(op, "cx", 0.0), _num(op, "cy", 0.0)
        else:
            b = _union(object_bounds(w.get_path(w.path_of(i))) for i in ids)
            if b is None:
                raise DocumentError("rotate: the objects have no extent; give cx and cy")
            cx, cy = 0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3])
        for i in ids:
            path = w.path_of(i)
            w.set_at(path, _base.rotate(w.get_path(path), cx, cy, angle))
        return []

    def _op_scale(self, w, op):
        ids = self._ids_arg(w, op)
        factor = _num(op, "factor", None)
        if factor <= 0:
            raise DocumentError(f"scale: 'factor' must be > 0, got {factor!r}")
        if "cx" in op or "cy" in op:
            cx, cy = _num(op, "cx", 0.0), _num(op, "cy", 0.0)
        else:
            b = _union(object_bounds(w.get_path(w.path_of(i))) for i in ids)
            if b is None:
                raise DocumentError("scale: the objects have no extent; give cx and cy")
            cx, cy = 0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3])
        for i in ids:
            path = w.path_of(i)
            w.set_at(path, _scaled(w.get_path(path), factor, cx, cy))
        return []

    def _op_duplicate(self, w, op):
        ids = self._ids_arg(w, op)
        dx, dy = _num(op, "dx", 0.0), _num(op, "dy", 0.0)
        out = []
        for i in ids:
            path = w.path_of(i)
            copy_ = copy.deepcopy(w.get_path(path))
            if dx or dy:
                copy_ = _base.translate(copy_, dx, dy)
            self._assign_new_ids(copy_)
            w.insert_at(path[:-1], path[-1] + 1, copy_)
            out.append(copy_["id"])
        if out:
            self._remember(w, op, out[0])
        return out

    def _op_reorder(self, w, op):
        ids = self._ids_arg(w, op)
        to = op.get("to")
        if not (to in ("front", "back", "up", "down") or
                (isinstance(to, int) and not isinstance(to, bool))):
            raise DocumentError("reorder: 'to' must be 'front', 'back', 'up', 'down' or an index")
        paths = [w.path_of(i) for i in ids]
        parents = {p[:-1] for p in paths}
        if len(parents) != 1:
            raise DocumentError("reorder: all objects must be in the same group (or top level)")
        parent = parents.pop()
        lst = list(w.list_at(parent))
        moving = [lst[p[-1]] for p in sorted(paths)]
        moving_ids = {id(o) for o in moving}
        rest = [o for o in lst if id(o) not in moving_ids]
        first = min(p[-1] for p in paths)
        if to == "front":
            new = rest + moving
        elif to == "back":
            new = moving + rest
        elif to == "up":
            last = max(p[-1] for p in paths)
            pos = len([o for o in lst[:last + 2] if id(o) not in moving_ids])
            new = rest[:pos] + moving + rest[pos:]
        elif to == "down":
            pos = max(0, len([o for o in lst[:first] if id(o) not in moving_ids]) - 1)
            new = rest[:pos] + moving + rest[pos:]
        else:
            pos = max(0, min(int(to), len(rest)))
            new = rest[:pos] + moving + rest[pos:]
        w._replace_list(parent, new)
        return []

    def _op_group(self, w, op):
        ids = self._ids_arg(w, op)
        paths = sorted(w.path_of(i) for i in ids)
        parents = {p[:-1] for p in paths}
        if len(parents) != 1:
            raise DocumentError("group: all objects must be in the same group (or top level)")
        parent = parents.pop()
        members = [w.get_path(p) for p in paths]
        for p in reversed(paths):
            w.remove_at(p)
        group = _base.make_group(members, op.get("name") or "Gruppe")
        group["id"] = self._new_id()
        w.insert_at(parent, paths[0][-1], group)
        self._remember(w, op, group["id"])
        return [group["id"]]

    def _op_ungroup(self, w, op):
        if "id" not in op:
            raise DocumentError("ungroup: 'id' is missing")
        path = w.path_of(op["id"])
        obj = w.get_path(path)
        kind = _registry.object_kind(obj)
        if obj.get("type") != "group":
            raise DocumentError(f"ungroup: {op['id']!r} is not a group")
        if kind == "component" and not op.get("explode"):
            raise DocumentError(f"ungroup: {op['id']!r} is a component ({obj['c_type']}); pass "
                                f"\"explode\": true to turn its primitives into plain objects "
                                f"(they can no longer be edited as {obj['c_type']})")
        children = obj.get("objects", [])
        if kind == "component":
            children = [self._assign_new_ids(copy.deepcopy(c)) for c in children]
        w.remove_at(path)
        for k, child in enumerate(children):
            w.insert_at(path[:-1], path[-1] + k, child)
        return [c["id"] for c in children]

    def _op_rename(self, w, op):
        if "id" not in op or not isinstance(op.get("name"), str):
            raise DocumentError("rename: give 'id' and 'name' (a string)")
        path = w.path_of(op["id"])
        new = dict(w.get_path(path))
        new["name"] = op["name"]
        w.set_at(path, new)
        return []

    def _op_set_sketch(self, w, op):
        if "name" not in op and "parameters" not in op:
            raise DocumentError("set_sketch: give 'name' and/or 'parameters'")
        if "name" in op:
            if not isinstance(op["name"], str):
                raise DocumentError("set_sketch: 'name' must be a string")
            w.name = op["name"]
        if "parameters" in op:
            if not isinstance(op["parameters"], dict):
                raise DocumentError("set_sketch: 'parameters' must be a dict")
            w.parameters = copy.deepcopy(op["parameters"])
        return []

    def _op_replace(self, w, op):
        sketch = op.get("sketch")
        if not isinstance(sketch, dict) or not isinstance(sketch.get("objects"), list):
            raise DocumentError("replace: 'sketch' must be a sketch dict with an 'objects' list")
        incoming = copy.deepcopy(sketch)
        probe = SketchDocument.__new__(SketchDocument)
        probe.load_report = []
        probe._next_id = 1
        incoming["objects"] = probe._repair_list(incoming["objects"], "objects")
        current = {o["id"]: o for o, _p, _path in _walk(w.objects)}
        new_objects = self._adopt(incoming["objects"], current, set())
        w.objects = new_objects
        if isinstance(incoming.get("name"), str) and incoming["name"] != w.name:
            w.name = incoming["name"]
        params = incoming.get("parameters")
        if isinstance(params, dict) and _norm(params) != _norm(w.parameters):
            w.parameters = params
        return []

    def _adopt(self, objects, current, seen):
        """Ids for incoming objects: keep an id only if it exists now (and once).

        An incoming object equal to the current object of the same id is
        replaced by the current dict itself (so it is reported unchanged); a
        component whose c_params changed is regenerated.
        """
        out = []
        for obj in objects:
            oid = obj.get("id")
            keep = isinstance(oid, str) and oid in current and oid not in seen
            if keep:
                seen.add(oid)
            else:
                obj["id"] = self._new_id()
            kind = _registry.object_kind(obj)
            if kind == "component":
                for child in obj.get("objects", []):
                    child.pop("id", None)
                if not obj.get("objects") or (
                        keep and _norm(obj.get("c_params")) != _norm(current[oid].get("c_params"))):
                    _registry.regenerate(obj)
            elif obj.get("type") == "group":
                # children keep their ids too (e.g. existing objects wrapped into a new group)
                obj["objects"] = self._adopt(obj.get("objects", []), current, seen)
            if keep and _norm(obj) == _norm(current[oid]):
                out.append(current[oid])
            else:
                out.append(obj)
        return out

    # ---------------------------------------------------- method API (GUI)
    def add(self, type, params=None, name="", index=None, parent=None, label=None, author="user",
            expect_revision=None):
        """Add a new element or primitive; returns its id.

        Args:
            type: Element or primitive name ("beam", "force", "line", "rectangle", ...).
            params: Parameters (validated; defaults for the rest).
            name: Display name ("" = automatic for components).
            index: Position in the drawing order (default: on top / end).
            parent: Id of a plain group to add into (default top level).
            label, author, expect_revision: As in :meth:`apply`.

        Returns:
            The new id.

        Raises:
            OperationError: Invalid type or parameters (all problems listed).

        Example:
            >>> doc = SketchDocument()
            >>> doc.add("roller_support", {"cx": 300, "scale_factor": 13.5})
            'e1'
        """
        op = {"op": "add", "type": type, "params": params or {}}
        if name:
            op["name"] = name
        if index is not None:
            op["index"] = index
        if parent is not None:
            op["parent"] = parent
        return self._run(op, label or f"Add {_display(type)}", author, expect_revision)[0]

    def add_object(self, obj, index=None, parent=None, label=None, author="user",
                   expect_revision=None):
        """Add a copy of an existing object dict (e.g. from ``create`` or the clipboard).

        Ids inside ``obj`` are ignored; fresh ids are assigned.

        Returns:
            The new id.
        """
        op = {"op": "add", "object": obj}
        if index is not None:
            op["index"] = index
        if parent is not None:
            op["parent"] = parent
        return self._run(op, label or f"Add {_display(_type_of(obj))}", author, expect_revision)[0]

    def update(self, id, params=None, name=None, label=None, author="user", expect_revision=None):
        """Change parameters (partial) and/or the name of an object.

        Components are validated and regenerated; primitives take their stored
        keys (a line also x0, y0, x1, y1).

        Example:
            >>> doc = SketchDocument(); f = doc.add("force")
            >>> doc.update(f, {"angle_deg": 90, "annotation": "$F$"})
            >>> doc.get(f)["c_params"]["angle_deg"]
            90
        """
        op = {"op": "update", "id": id}
        if params:
            op["params"] = params
        if name is not None:
            op["name"] = name
        self._run(op, label or "Edit parameters", author, expect_revision)

    def remove(self, ids, label=None, author="user", expect_revision=None):
        """Remove objects (one id or a list of ids)."""
        ids = [ids] if isinstance(ids, str) else list(ids)
        self._run({"op": "remove", "ids": ids}, label or _plural("Delete", ids), author,
                  expect_revision)

    def move(self, ids, dx, dy, label=None, author="user", expect_revision=None):
        """Move objects by (dx, dy) sketch units (components through their anchors)."""
        ids = [ids] if isinstance(ids, str) else list(ids)
        self._run({"op": "move", "ids": ids, "dx": dx, "dy": dy}, label or _plural("Move", ids),
                  author, expect_revision)

    def rotate(self, ids, angle_deg, cx=None, cy=None, label=None, author="user",
               expect_revision=None):
        """Rotate objects by ``angle_deg`` (CCW) about (cx, cy) (default: centre of their bounds)."""
        ids = [ids] if isinstance(ids, str) else list(ids)
        op = {"op": "rotate", "ids": ids, "angle_deg": angle_deg}
        if cx is not None or cy is not None:
            op.update(cx=cx or 0.0, cy=cy or 0.0)
        self._run(op, label or _plural("Rotate", ids), author, expect_revision)

    def scale(self, ids, factor, cx=None, cy=None, label=None, author="user",
              expect_revision=None):
        """Scale objects uniformly by ``factor`` about (cx, cy) (default: centre of their bounds).

        Everything the objects draw is scaled: positions, sizes, text heights
        and line widths. Elements stay elements: ``scale_factor`` and every
        parameter in sketch units are multiplied, multiples of
        ``scale_factor`` and angles stay. Groups are scaled with their content.

        Example:
            >>> doc = SketchDocument(); f = doc.add("force", {"cx": 10, "scale_factor": 20})
            >>> doc.scale(f, 1.5, 10, 0)
            >>> doc.get(f)["c_params"]["cx"], doc.get(f)["c_params"]["scale_factor"]
            (10.0, 30.0)
        """
        ids = [ids] if isinstance(ids, str) else list(ids)
        op = {"op": "scale", "ids": ids, "factor": factor}
        if cx is not None or cy is not None:
            op.update(cx=cx or 0.0, cy=cy or 0.0)
        self._run(op, label or _plural("Scale", ids), author, expect_revision)

    def duplicate(self, ids, dx=0.0, dy=0.0, label=None, author="user", expect_revision=None):
        """Duplicate objects (each copy is placed right after its original); returns the new ids."""
        ids = [ids] if isinstance(ids, str) else list(ids)
        return self._run({"op": "duplicate", "ids": ids, "dx": dx, "dy": dy},
                         label or _plural("Duplicate", ids), author, expect_revision)

    def reorder(self, ids, to, label=None, author="user", expect_revision=None):
        """Change the drawing order: ``to`` = "front", "back", "up", "down" or an index."""
        ids = [ids] if isinstance(ids, str) else list(ids)
        self._run({"op": "reorder", "ids": ids, "to": to}, label or "Change drawing order", author,
                  expect_revision)

    def group(self, ids, name="Gruppe", label=None, author="user", expect_revision=None):
        """Group objects of the same parent into a plain group; returns the group id."""
        return self._run({"op": "group", "ids": list(ids), "name": name}, label or "Group",
                         author, expect_revision)[0]

    def ungroup(self, id, explode=False, label=None, author="user", expect_revision=None):
        """Dissolve a plain group (or, with explode=True, a component); returns the child ids."""
        return self._run({"op": "ungroup", "id": id, "explode": explode}, label or "Ungroup",
                         author, expect_revision)

    def rename(self, id, name, label=None, author="user", expect_revision=None):
        """Set the display name of an object."""
        self._run({"op": "rename", "id": id, "name": name}, label or "Rename", author,
                  expect_revision)

    def set_sketch(self, name=None, parameters=None, label=None, author="user",
                   expect_revision=None):
        """Set the sketch name and/or its free parameters dict."""
        op = {"op": "set_sketch"}
        if name is not None:
            op["name"] = name
        if parameters is not None:
            op["parameters"] = parameters
        self._run(op, label or "Sketch properties", author, expect_revision)

    def replace(self, sketch, label=None, author="user", expect_revision=None):
        """Replace the whole content by another sketch dict (one undo step).

        Ids of incoming objects are kept if they exist in the document now;
        unchanged objects keep their identity (not reported as changed).
        """
        self._run({"op": "replace", "sketch": sketch}, label or "Replace sketch", author,
                  expect_revision)


_OP_KEYS = {
    "add": {"type", "params", "object", "name", "index", "parent", "ref"},
    "update": {"id", "params", "name"},
    "remove": {"id", "ids"},
    "move": {"id", "ids", "dx", "dy"},
    "rotate": {"id", "ids", "angle_deg", "cx", "cy"},
    "scale": {"id", "ids", "factor", "cx", "cy"},
    "duplicate": {"id", "ids", "dx", "dy", "ref"},
    "reorder": {"id", "ids", "to"},
    "group": {"ids", "name", "ref"},
    "ungroup": {"id", "explode"},
    "rename": {"id", "name"},
    "set_sketch": {"name", "parameters"},
    "replace": {"sketch"},
}


def _num(op, key, default):
    if key not in op:
        if default is None:
            raise DocumentError(f"{op['op']}: '{key}' is missing")
        return default
    v = op[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise DocumentError(f"{op['op']}: '{key}' must be a finite number, got {v!r}")
    return v


def _err_text(exc):
    if isinstance(exc, KeyError) and not isinstance(exc, UnknownIdError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def _plural(verb, ids):
    return f"{verb} {len(ids)} objects" if len(ids) != 1 else f"{verb} {ids[0]}"


def _default_label(ops):
    if not ops:
        return "No change"
    if len(ops) == 1 and isinstance(ops[0], dict):
        op = ops[0]
        kind = op.get("op", "?")
        if kind == "add":
            return f"Add {_display(op.get('type') or _type_of(op.get('object') or {}))}"
        ids = op.get("ids") or ([op["id"]] if "id" in op else [])
        verb = {"update": "Edit", "remove": "Delete", "move": "Move", "rotate": "Rotate",
                "scale": "Scale", "duplicate": "Duplicate", "reorder": "Reorder", "group": "Group",
                "ungroup": "Ungroup", "rename": "Rename", "set_sketch": "Sketch properties",
                "replace": "Replace sketch"}.get(kind, kind)
        return _plural(verb, ids) if ids and kind not in ("set_sketch", "replace") else verb
    return f"{len(ops)} operations"
