"""Object tree: the sketch's objects in drawing order, plain groups nested.

* rebuilt from the document after every change (expansion state kept);
* selection follows the canvas and the other way round (by id);
* double-click on a name (or F2) renames the object;
* drag an object above/below a sibling to change the drawing order
  (only within the same group: ``reorder``).

The generated primitives of an element are not listed (they are not
addressable); explode the element to edit them individually.
"""

from .. import registry
from .i18n import label_of, tr
from .qt import (QAbstractItemView, QHeaderView, QItemSelection, QItemSelectionModel, Qt,
                 QTreeWidget, QTreeWidgetItem, Signal, event_pos)


def _type_text(obj):
    spec = registry.spec_for(obj)
    if spec is not None:
        return label_of(spec)
    if registry.object_kind(obj) == "unknown_component":
        return f"? {obj.get('c_type')}"
    return tr("Plain group")


class ObjectTree(QTreeWidget):
    """The Objects dock widget.

    Signals:
        contextMenuRequested(global_pos)
    """

    contextMenuRequested = Signal(object)

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        self.setColumnCount(3)
        self.setHeaderLabels([tr("Name"), tr("Type"), "Id"])
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                             | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.contextMenuRequested.emit(self.viewport().mapToGlobal(pos)))
        self._items = {}
        self._syncing = False
        self._collapsed = set()
        self.itemSelectionChanged.connect(self._selection_from_tree)
        self.itemChanged.connect(self._renamed)
        role = Qt.ItemDataRole.UserRole
        self.itemExpanded.connect(lambda it: self._collapsed.discard(it.data(0, role)))
        self.itemCollapsed.connect(lambda it: self._collapsed.add(it.data(0, role)))
        core.documentChanged.connect(self._on_document_changed)
        core.documentReplaced.connect(self._replaced)
        core.selectionChanged.connect(self.sync_selection)
        self.rebuild()

    def _on_document_changed(self, _event):
        self.rebuild()

    def _replaced(self):
        self._collapsed = set()
        self.rebuild()

    def rebuild(self):
        self._syncing = True
        scroll = self.verticalScrollBar().value()
        self.clear()
        self._items = {}

        def add(parent, obj):
            oid = obj.get("id")
            name = obj.get("name") or ""
            item = QTreeWidgetItem(parent, [name or _type_text(obj), _type_text(obj), oid or ""])
            item.setData(0, Qt.ItemDataRole.UserRole, oid)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                          | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled
                          | Qt.ItemFlag.ItemIsDropEnabled)
            if not name:
                f = item.font(0)
                f.setItalic(True)
                item.setFont(0, f)
            self._items[oid] = item
            if obj.get("type") == "group" and registry.object_kind(obj) != "component":
                for child in obj.get("objects", []):
                    if child.get("id"):
                        add(item, child)
                item.setExpanded(oid not in self._collapsed)

        for obj in self.core.document.objects():
            add(self, obj)
        self.verticalScrollBar().setValue(scroll)
        self._syncing = False
        self.sync_selection()

    def item_for(self, oid):
        return self._items.get(oid)

    def sync_selection(self):
        # one selection change for all rows: setSelected per item cost 2 s for 3000 objects
        self._syncing = True
        try:
            selection = QItemSelection()
            first = None
            for oid in self.core.selection:
                it = self._items.get(oid)
                if it is not None:
                    index = self.indexFromItem(it)
                    selection.select(index, index)
                    p = it.parent()
                    while p is not None:
                        p.setExpanded(True)
                        p = p.parent()
                    first = first or it
            self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                         | QItemSelectionModel.SelectionFlag.Rows)
            if first is not None:
                self.scrollToItem(first)
        finally:
            self._syncing = False

    def _selection_from_tree(self):
        if self._syncing:
            return
        ids = [it.data(0, Qt.ItemDataRole.UserRole) for it in self.selectedItems()]
        # keep the order of the existing selection where possible
        order = [i for i in self.core.selection if i in ids] + \
                [i for i in ids if i not in self.core.selection]
        self._syncing = True
        try:
            self.core.set_selection([i for i in order if i])
        finally:
            self._syncing = False

    def _renamed(self, item, column):
        if self._syncing or column != 0:
            return
        oid = item.data(0, Qt.ItemDataRole.UserRole)
        if not oid or not self.core.document.has(oid):
            return
        new = item.text(0).strip()
        obj = self.core.document.get(oid)
        if new == (obj.get("name") or "") or (not obj.get("name") and new == _type_text(obj)):
            return
        try:
            self.core.rename(oid, new)
        except ValueError:
            self.rebuild()

    def dropEvent(self, ev):
        """Reorder within the same parent instead of letting Qt move the items."""
        target = self.itemAt(event_pos(ev).toPoint())
        moving = [it.data(0, Qt.ItemDataRole.UserRole) for it in self.selectedItems()]
        ev.setDropAction(Qt.DropAction.IgnoreAction)
        ev.accept()
        if not moving:
            return
        doc = self.core.document
        parents = {doc.parent_of(i) for i in moving}
        if len(parents) != 1:
            return
        parent = parents.pop()
        siblings = ([o["id"] for o in doc.get(parent)["objects"]] if parent else doc.ids())
        rest = [i for i in siblings if i not in moving]
        pos = self.dropIndicatorPosition()
        if target is None or pos == QAbstractItemView.DropIndicatorPosition.OnViewport:
            index = len(rest)
        else:
            tid = target.data(0, Qt.ItemDataRole.UserRole)
            if tid in moving or doc.parent_of(tid) != parent:
                return
            index = rest.index(tid)
            if pos in (QAbstractItemView.DropIndicatorPosition.BelowItem,
                       QAbstractItemView.DropIndicatorPosition.OnItem):
                index += 1
        moved = [i for i in siblings if i in moving]
        if rest[:index] + moved + rest[index:] == siblings:
            return
        try:
            self.core.document.reorder(moving, index, label="Change drawing order")
        except ValueError:
            pass
        self.rebuild()
