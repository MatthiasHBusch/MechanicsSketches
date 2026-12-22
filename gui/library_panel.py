"""Element library: every registry element and primitive, by category, with icons.

* generated from the registry (``element_names()``), grouped by ``category``;
* search over the name, the English and German labels and the summary;
* a preview icon per element, rendered with the library itself;
* click: placement tool; double-click: place in the middle of the view;
  drag onto the canvas: place at the drop point;
* "Keep tool active": stay in the placement tool after placing.
"""

from PyQt5.QtCore import QByteArray, QMimeData, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QDrag, QIcon, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QLineEdit, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import registry
from .i18n import label_of, tr
from .view import LIBRARY_MIME

ICON_SIZE = 40
_icon_cache = {}

#: Parameters that make a recognisable icon (scale 10, compact geometry).
_ICON_PARAMS = {
    "beam": dict(ax=0, ay=0, bx=60, by=0, scale_factor=8),
    "deflected_beam": dict(ax=0, ay=0, bx=60, by=0, scale_factor=6, amplitude=10),
    "truss": dict(ax=0, ay=0, bx=60, by=30, scale_factor=6),
    "rope": dict(ax=0, ay=0, bx=60, by=30, scale_factor=8),
    "spring": dict(ax=0, ay=0, bx=0, by=-60, scale_factor=10),
    "damper": dict(ax=0, ay=0, bx=0, by=-60, scale_factor=10),
    "pendulum_support": dict(ax=0, ay=0, bx=0, by=-50, scale_factor=10),
    "dimension_arrow_pp": dict(ax=0, ay=0, bx=60, by=0, scale_factor=8, annotation="a"),
    "dimension_thickness_pp": dict(ax=0, ay=0, bx=20, by=0, scale_factor=8),
    "center_line": dict(ax=0, ay=0, bx=60, by=0, scale_factor=8),
    "break_line": dict(ax=0, ay=-25, bx=0, by=25, scale_factor=8),
    "leader_line": dict(x0=0, y0=0, x1=50, y1=30, scale_factor=8),
    "ground_hatching": dict(cx=0, cy=0, length=50, scale_factor=10),
    "wall_hatching": dict(cx=0, cy=0, length=50, scale_factor=10),
    "distributed_load": dict(cx=0, cy=0, length=60, scale_factor=10),
    "shear_distributed_load": dict(cx=0, cy=0, length=60, scale_factor=10),
    "dimension_arrow": dict(cx=0, cy=0, length=60, scale_factor=8),
    "arrow": dict(cx=0, cy=0, length=50, scale_factor=8),
    "angle_arc": dict(cx=0, cy=0, radius=40, theta1=0, theta2=60, scale_factor=8),
    "curved_beam": dict(cx=0, cy=0, radius=40, theta1=0, theta2=180, scale_factor=8),
    "line": dict(x0=0, y0=0, x1=40, y1=25, lw=3),
    "rectangle": dict(x0=0, y0=0, x1=40, y1=25, lw=3, facecolor="#e8e8e8"),
    "circle": dict(x=0, y=0, r=20, lw=3),
    "arc": dict(x=0, y=0, width=40, height=40, theta1=0, theta2=240, lw=3),
    "ellipse": dict(x=0, y=0, rx=25, ry=13, angle=20, lw=3),
    "polygon": dict(points=[(0, 0), (40, 0), (20, 30)], lw=3, facecolor="#e8e8e8"),
    "polyline": dict(points=[(0, 0), (12, 25), (25, 0), (40, 25)], lw=3),
    "text": dict(x=0, y=0, text="Aa", fontsize=30, render_mode="qt"),
    "cross_section": dict(cx=0, cy=0, shape="I", b=30, h=40, t=4, tf=6, scale_factor=4),
    "gear_cut": dict(cx=0, cy=0, scale_factor=10),
    "gear_side": dict(cx=0, cy=0, scale_factor=10),
}


def _plain_texts(obj):
    """Icons never start LaTeX (a LaTeX run per label would make the start slow):
    labels are drawn as plain Qt text without the $ signs."""
    import re
    if obj.get("type") == "text":
        t = re.sub(r"\\[a-zA-Z]+", "", str(obj.get("text", "")))
        obj["text"] = re.sub(r"[${}^_\\]", "", t) or " "
        obj["render_mode"] = "qt"
    for child in obj.get("objects", []) or []:
        _plain_texts(child)
    return obj


def element_object(name):
    """An example object of the element for its icon."""
    spec = registry.get_spec(name)
    params = dict(_ICON_PARAMS.get(name, {}))
    if not params:
        from .tools import PLACE_DEFAULTS
        for p in spec.params:
            if p.required:
                params[p.name] = PLACE_DEFAULTS.get(p.name, 0.0 if p.role in ("x", "y", "angle")
                                                    else 30.0)
        if "scale_factor" in spec.param_names:
            params["scale_factor"] = 10.0
    return registry.create(name, **params)


def element_icon(name, size=ICON_SIZE):
    """A QIcon showing the element (rendered once, cached)."""
    key = (name, size)
    if key in _icon_cache:
        return _icon_cache[key]
    from .scene import SketchScene
    ratio = 2                      # render at 2x for high-dpi screens
    px = size * ratio
    image = QImage(px, px, QImage.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    try:
        scene = SketchScene()
        scene.load_sketch({"name": name, "objects": [_plain_texts(element_object(name))]})
        bounds = scene.itemsBoundingRect()
        if bounds.width() <= 0 or bounds.height() <= 0:
            raise ValueError("empty")
        side = max(bounds.width(), bounds.height()) * 1.08
        src = QRectF(bounds.center().x() - side / 2, bounds.center().y() - side / 2, side, side)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.translate(0, px)
        painter.scale(1, -1)
        scene.render(painter, QRectF(0, 0, px, px), src, Qt.KeepAspectRatio)
        painter.end()
    except Exception:  # noqa: BLE001 - an icon must never break the library
        image.fill(QColor(0, 0, 0, 0))
    pm = QPixmap.fromImage(image)
    pm.setDevicePixelRatio(ratio)
    icon = QIcon(pm)
    _icon_cache[key] = icon
    return icon


def _hidden_labels(name):
    """Names of the hidden elements ``name`` stands for ("Bodenschraffur"), for the search."""
    hidden = (registry.get_spec(n) for n in registry.element_names())
    return [text for s in hidden if s.superseded_by == name for text in (s.label_en, s.label_de)]


class _Tree(QTreeWidget):
    def startDrag(self, actions):
        item = self.currentItem()
        name = item.data(0, Qt.UserRole) if item else None
        if not name:
            return
        md = QMimeData()
        md.setData(LIBRARY_MIME, QByteArray(name.encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(item.icon(0).pixmap(ICON_SIZE, ICON_SIZE))
        drag.exec_(Qt.CopyAction)


class LibraryPanel(QWidget):
    """The Library dock widget.

    Signals:
        elementChosen(name): click - start the placement tool.
        elementActivated(name): double-click - place in the view centre.
    """

    elementChosen = pyqtSignal(str)
    elementActivated = pyqtSignal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search elements..."))
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.tree = _Tree()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragOnly)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(10)
        self.tree.setUniformRowHeights(True)
        self.tree.setToolTip(tr("Click to place, drag onto the canvas, or double-click to place "
                                "in the middle."))
        lay.addWidget(self.tree, 1)
        self.keep = QCheckBox(tr("Keep Tool Active"))
        self.keep.setChecked(bool(settings.get("keep_tool")))
        self.keep.toggled.connect(lambda on: settings.set("keep_tool", bool(on)))
        lay.addWidget(self.keep)
        self._items = {}
        self._populate()
        self.search.textChanged.connect(self._filter)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemDoubleClicked.connect(self._double_clicked)

    def _populate(self):
        cats = {}
        for name in registry.element_names(library=True):
            spec = registry.get_spec(name)
            cat = cats.get(spec.category)
            if cat is None:
                cat = QTreeWidgetItem(self.tree, [tr(spec.category)])
                f = cat.font(0)
                f.setBold(True)
                cat.setFont(0, f)
                cat.setFlags(Qt.ItemIsEnabled)
                cats[spec.category] = cat
            item = QTreeWidgetItem(cat, [label_of(spec)])
            item.setData(0, Qt.UserRole, name)
            item.setIcon(0, element_icon(name))
            other = spec.label_de if label_of(spec) == spec.label_en else spec.label_en
            item.setToolTip(0, f"<b>{label_of(spec)}</b> ({other})<br><code>{name}</code><br>"
                               f"{spec.summary}")
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
            self._items[name] = item
        self.tree.expandAll()

    def names(self):
        """Element names in the library (the registry entries with ``in_library``)."""
        return list(self._items)

    def _filter(self, text):
        words = text.lower().split()
        for name, item in self._items.items():
            spec = registry.get_spec(name)
            hay = " ".join([name, spec.label_en, spec.label_de, spec.summary,
                            spec.category] + _hidden_labels(name)).lower()
            item.setHidden(not all(w in hay for w in words))
        for i in range(self.tree.topLevelItemCount()):
            cat = self.tree.topLevelItem(i)
            visible = any(not cat.child(k).isHidden() for k in range(cat.childCount()))
            cat.setHidden(not visible)
            if visible and words:
                cat.setExpanded(True)

    def visible_names(self):
        return [n for n, it in self._items.items() if not it.isHidden()]

    def _clicked(self, item, _col):
        name = item.data(0, Qt.UserRole)
        if name:
            self.elementChosen.emit(name)

    def _double_clicked(self, item, _col):
        name = item.data(0, Qt.UserRole)
        if name:
            self.elementActivated.emit(name)

    def select_tool(self, name):
        """Highlight the element whose tool is active (None: none)."""
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        if name in self._items:
            self._items[name].setSelected(True)
        self.tree.blockSignals(False)
