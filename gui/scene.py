"""SketchScene: the QGraphicsScene that shows a sketch.

Two ways to fill it:

* ``load_sketch(sketch)`` - draw a sketch dict once (``qt_renderer.render``,
  library 1.4 behaviour);
* ``set_document(doc)`` - follow a :class:`~MechanicsSketches.SketchDocument`:
  :meth:`sync` rebuilds exactly the top-level objects whose dict changed
  (the document replaces the dicts of changed objects, so identity tells
  what changed) and restores the drawing order.

Drawing order: every primitive gets ``z = layer + k * 1e-7`` where ``k`` is
its position in a depth-first walk of the sketch. That is the stacking a
fresh build produces (Qt stacks equal z by insertion order), so an
incrementally updated scene always looks exactly like a freshly loaded one.

No item is the source of truth: items are views of the document's dicts.
Hit testing maps any item back to the id of its object.
"""

from .items import GGroup, GText, create_item, drawing_items, _layer
from .qt import QGraphicsScene, QRectF, Qt
from .qtutil import ensure_qapp

Z_EPS = 1e-7
PREVIEW_Z = 1.0e4


class SketchScene(QGraphicsScene):
    """Scene of one sketch; see the module docstring.

    Attributes:
        document: The followed SketchDocument or None (static use).
        sketch_data: The sketch dict shown (``load_sketch``) - compatibility.
    """

    def __init__(self, parent=None):
        ensure_qapp()
        super().__init__(parent)
        # NoIndex: correct z-ordering (the BSP index interferes) and cheap rebuilds
        self.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        self.sketch_data = None
        self.item_map = {}           # id(item) -> object dict (library 1.4 compatibility)
        self.defaults = {"linewidth": 1.0, "color": "black", "fontsize": 10, "scale": 10,
                         "text_render_mode": "auto"}
        self.document = None
        self._unsubscribe = None
        self._top_items = []         # top-level object items in drawing order
        self._by_id = {}             # id -> item of every addressable object
        self._previews = []

    # ------------------------------------------------------------- building
    def create_item(self, obj):
        """Create (but do not add) the item of one object; groups add their children."""
        item = create_item(obj, self)
        if item is not None:
            self.item_map[id(item)] = obj
        return item

    def add_sketch_object(self, obj):
        """Create an object's item and add it to the scene (compatibility helper)."""
        item = self.create_item(obj)
        if item is not None:
            self.addItem(item)
            self._top_items.append(item)
            self._index_item(item)
            self._restack()
        return item

    def load_sketch(self, sketch):
        """Draw a sketch dict (replaces everything; not tied to a document)."""
        self._detach_document()
        self._clear_all()
        self.sketch_data = sketch
        for obj in sketch.get("objects", []) if isinstance(sketch, dict) else []:
            item = self._build(obj)
            if item is not None:
                self._top_items.append(item)
        self._reindex()
        self._restack()

    def set_document(self, document, subscribe=True):
        """Follow ``document``: build everything now and (optionally) on every change.

        Args:
            document: A SketchDocument.
            subscribe: Subscribe to its change events (True); False when the
                owner calls :meth:`sync` itself (the editor does, to order
                the updates of scene, selection and panels).
        """
        self._detach_document()
        self._clear_all()
        self.document = document
        self.sketch_data = document.sketch
        if subscribe:
            self._unsubscribe = document.subscribe(lambda _event: self.sync())
        self.sync()

    def _detach_document(self):
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self.document = None

    def _clear_all(self):
        self.clear_previews()
        self.clear()
        self.item_map = {}
        self._top_items = []
        self._by_id = {}

    def _build(self, obj):
        item = self.create_item(obj)
        if item is None:
            return None
        self.addItem(item)
        return item

    def _remove(self, item):
        if isinstance(item, GGroup):
            for d in item.descendants():
                self.item_map.pop(id(d), None)
            item.detach()
        elif item.scene() is self:
            self.removeItem(item)
        self.item_map.pop(id(item), None)

    def sync(self):
        """Bring the items in line with the document; returns True if anything changed."""
        doc = self.document
        if doc is None:
            return False
        objects = doc.objects()
        old = {}
        for it in self._top_items:
            old[it.data_obj.get("id")] = it
        new_items = []
        changed = False
        kept = set()
        for obj in objects:
            it = old.get(obj.get("id"))
            if it is not None and it.data_obj is obj:
                kept.add(obj.get("id"))
                new_items.append(it)
            else:
                new_items.append(None)
        for oid, it in old.items():
            if oid not in kept:
                self._remove(it)
                changed = True
        for i, obj in enumerate(objects):
            if new_items[i] is None:
                new_items[i] = self._build(obj)
                changed = True
        new_items = [it for it in new_items if it is not None]
        if not changed and [id(i) for i in new_items] == [id(i) for i in self._top_items]:
            return False
        self._top_items = new_items
        self._reindex()
        self._restack()
        return True

    def _index_item(self, item):
        oid = item.data_obj.get("id") if isinstance(item.data_obj, dict) else None
        if oid is not None:
            item.object_id = oid
            self._by_id[oid] = item
        if isinstance(item, GGroup):
            for child in item.child_items:
                self._index_item(child)

    def _reindex(self):
        self._by_id = {}
        for it in self._top_items:
            self._index_item(it)

    def _restack(self):
        k = 0
        for top in self._top_items:
            for it in drawing_items(top):
                it.setZValue(_layer(it.data_obj) + k * Z_EPS)
                k += 1

    # -------------------------------------------------------------- previews
    def add_preview(self, objects, opacity=0.5):
        """Show object dicts as a translucent preview on top (not part of the sketch)."""
        if isinstance(objects, dict):
            objects = [objects]
        k = 0
        for obj in objects:
            item = self.create_item(obj)
            if item is None:
                continue
            self.addItem(item)
            for it in [item] + (item.descendants() if isinstance(item, GGroup) else []):
                it._preview = True
            for it in drawing_items(item):
                it.setZValue(PREVIEW_Z + _layer(it.data_obj) + k * Z_EPS)
                it.setOpacity(opacity)
                k += 1
            self._previews.append(item)

    def clear_previews(self):
        """Remove all preview items."""
        for item in self._previews:
            self._remove(item)
        self._previews = []

    def preview_rects(self):
        """Bounding rect of each preview object (sketch units)."""
        out = []
        for item in self._previews:
            rect = None
            for it in drawing_items(item):
                r = it.sceneBoundingRect()
                rect = r if rect is None else rect.united(r)
            if rect is not None:
                out.append(rect)
        return out

    # --------------------------------------------------------------- queries
    def top_items(self):
        """Top-level object items in drawing order."""
        return list(self._top_items)

    def item_for(self, oid):
        """The item of an addressable object id (top level or inside plain groups), or None."""
        return self._by_id.get(oid)

    def ids(self):
        """All addressable ids that have items."""
        return list(self._by_id)

    @staticmethod
    def _chain(item):
        """Object items from ``item`` up to its top-level object item."""
        it = item
        while it.parentItem() is not None:       # GText's inner text/svg item
            it = it.parentItem()
        chain = [it]
        while getattr(it, "parent_group", None) is not None:
            it = it.parent_group
            chain.append(it)
        return chain

    def owner_id(self, item, deep=False):
        """Id of the object an item belongs to.

        Args:
            item: Any item of the scene.
            deep: False - the top-level object; True - the innermost
                addressable object (a child of a plain group).
        """
        chain = self._chain(item)
        if deep:
            for it in chain:
                oid = getattr(it, "object_id", None)
                if oid is not None:
                    return oid
            return None
        return getattr(chain[-1], "object_id", None)

    def _pickable(self, item):
        if isinstance(item, GGroup) or not item.isVisible():
            return False
        top = self._chain(item)[0]
        return not getattr(top, "_preview", False) and top.isVisible()

    def object_at(self, pos, tolerance=0.0, deep=False, exclude=()):
        """Id of the topmost object drawn at ``pos`` (within ``tolerance`` units), or None."""
        t = max(float(tolerance), 1e-9)
        rect = QRectF(pos.x() - t, pos.y() - t, 2 * t, 2 * t)
        for it in self.items(rect, Qt.ItemSelectionMode.IntersectsItemShape,
                             Qt.SortOrder.DescendingOrder):
            if not self._pickable(it):
                continue
            oid = self.owner_id(it, deep)
            if oid is not None and oid not in exclude:
                return oid
        return None

    def objects_in_rect(self, rect, contained=False):
        """Top-level ids drawn inside (``contained``) or touching ``rect``, drawing order."""
        mode = (Qt.ItemSelectionMode.ContainsItemShape if contained else
                Qt.ItemSelectionMode.IntersectsItemShape)
        found = set()
        for it in self.items(rect, mode):
            if self._pickable(it):
                oid = self.owner_id(it)
                if oid is not None:
                    found.add(oid)
        if contained:   # every drawing item of the object must be inside
            found = {oid for oid in found
                     if rect.contains(self.visual_rect([oid]) or QRectF())}
        return [it.object_id for it in self._top_items if it.object_id in found]

    def visual_rect(self, ids=None):
        """Bounding rect (sketch units) of what is drawn for the ids (None: everything).

        Returns a QRectF or None if nothing is drawn.
        """
        items = []
        if ids is None:
            for top in self._top_items:
                items.extend(drawing_items(top))
        else:
            for oid in ids:
                it = self._by_id.get(oid)
                if it is not None:
                    items.extend(drawing_items(it))
        rect = None
        for it in items:
            if not it.isVisible():
                continue
            r = it.sceneBoundingRect()
            rect = r if rect is None else rect.united(r)
        return rect

    def set_offset(self, ids, dx, dy):
        """Show the objects shifted by (dx, dy) (live dragging); (0, 0) resets."""
        for oid in ids:
            it = self._by_id.get(oid)
            if it is not None:
                it.set_drag_offset(dx, dy)

    def set_scaling(self, ids, factor, cx, cy):
        """Show the objects scaled about (cx, cy) (live resizing); factor 1 resets.

        The items are transformed, not rebuilt: a label at a new size would be typeset
        by LaTeX again at every mouse move.
        """
        for oid in ids:
            it = self._by_id.get(oid)
            if it is not None:
                it.set_drag_scale(factor, cx, cy)

    def set_hidden(self, ids, hidden):
        """Hide or show the drawing of objects (while a preview replaces them)."""
        for oid in ids:
            it = self._by_id.get(oid)
            if it is not None:
                for d in drawing_items(it):
                    d.setVisible(not hidden)


__all__ = ["SketchScene", "GText", "GGroup"]
