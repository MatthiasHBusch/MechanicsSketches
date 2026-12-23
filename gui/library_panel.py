"""Element library: every registry element and primitive, by category, with icons.

* generated from the registry (``element_names()``), grouped by ``category``;
* search over the name, the English and German labels and the summary;
* a preview icon per element, rendered with the library itself;
* click: placement tool; double-click: place in the middle of the view;
  drag onto the canvas: place at the drop point;
* "Keep tool active": stay in the placement tool after placing.
"""

import logging
import math

from .. import registry
from .i18n import label_of, tr
from .qt import (QT6, QAbstractItemView, QByteArray, QCheckBox, QDrag, QEvent, QIcon, QImage, QLineEdit,
                 QMimeData, QPainter, QPixmap, QRectF, QSize, QStyle, QStyleOptionViewItem, Qt,
                 QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Signal)
from .view import LIBRARY_MIME

log = logging.getLogger("MechanicsSketches.editor")

#: Size of the square icons of the toolbar and the Insert menu (logical pixels).
ICON_SIZE = 22
#: The rows of the library list are this much taller than a row of plain text ...
ROW_SCALE = 1.3
#: ... and the icon leaves this much of the row free above and below (logical pixels).
ICON_MARGIN = 2
#: Icons of the list are wider than high: most elements are, and the row limits the height.
ICON_ASPECT = 1.6
#: Free border inside an icon, width of its main lines and of its thin ones (logical pixels).
_INSET, _MAIN_LINE, _THIN_LINE = 1.0, 1.1, 0.7
_OVERSAMPLING = 4
_icon_cache = {}

#: Parameters that make a recognisable icon: compact geometry with large symbols, because an
#: icon is only about 20 pixels high.
_ICON_PARAMS = {
    "beam": dict(ax=0, ay=0, bx=60, by=0, scale_factor=14),
    "deflected_beam": dict(ax=0, ay=0, bx=60, by=0, scale_factor=11, amplitude=14),
    "truss": dict(ax=0, ay=0, bx=60, by=30, scale_factor=6),
    "rope": dict(ax=0, ay=0, bx=60, by=30, scale_factor=8),
    "spring": dict(ax=0, ay=0, bx=60, by=0, scale_factor=16, coils=4),
    "damper": dict(ax=0, ay=0, bx=60, by=0, scale_factor=20),
    "pendulum_support": dict(ax=0, ay=0, bx=0, by=-32, scale_factor=12),
    "dimension_arrow_pp": dict(ax=0, ay=0, bx=60, by=0, scale_factor=14,
                               helper_line_1_length=10, helper_line_2_length=10),
    "dimension_arrow": dict(cx=0, cy=0, length=60, scale_factor=14,
                            helper_line_1_length=10, helper_line_2_length=10),
    "dimension_thickness": dict(cx=0, cy=0, thickness=16, scale_factor=14),
    "dimension_thickness_pp": dict(ax=0, ay=0, bx=16, by=0, scale_factor=14),
    "center_line": dict(ax=0, ay=0, bx=60, by=0, scale_factor=12, linestyle="dashdot"),
    "break_line": dict(ax=0, ay=-25, bx=0, by=25, scale_factor=14),
    "leader_line": dict(x0=0, y0=0, x1=40, y1=24, scale_factor=14),
    "ground_hatching": dict(cx=0, cy=0, length=50, scale_factor=14),
    "wall_hatching": dict(cx=0, cy=0, length=40, scale_factor=14),
    "distributed_load": dict(cx=0, cy=0, length=60, scale_factor=18, distribution=-0.5,
                             n_arrows=4),
    "shear_distributed_load": dict(cx=0, cy=0, length=60, scale_factor=16, n_arrows=3),
    "arrow": dict(cx=0, cy=0, length=40, scale_factor=16),
    "angle_arc": dict(cx=0, cy=0, radius=40, theta1=0, theta2=70, scale_factor=20),
    "curved_beam": dict(cx=0, cy=0, radius=40, theta1=0, theta2=180, scale_factor=14),
    "line": dict(x0=0, y0=0, x1=40, y1=25, lw=3),
    "rectangle": dict(x0=0, y0=0, x1=40, y1=25, lw=3, facecolor="#e8e8e8"),
    "circle": dict(x=0, y=0, r=20, lw=3),
    "arc": dict(x=0, y=0, width=40, height=40, theta1=0, theta2=240, lw=3),
    "ellipse": dict(x=0, y=0, rx=25, ry=13, angle=20, lw=3),
    "polygon": dict(points=[(0, 0), (40, 0), (20, 30)], lw=3, facecolor="#e8e8e8"),
    "polyline": dict(points=[(0, 0), (12, 25), (25, 0), (40, 25)], lw=3),
    "text": dict(x=0, y=0, text="Aa", fontsize=30, render_mode="qt"),
    "cross_section": dict(cx=0, cy=0, shape="I", b=34, h=40, t=6, tf=8, scale_factor=4),
    "gear_cut": dict(cx=0, cy=0, scale_factor=26),
    "gear_side": dict(cx=0, cy=0, scale_factor=10, n_teeth=10),
    "coordinate_system": dict(cx=0, cy=0, scale_factor=10, abs_length_ax1=26, abs_length_ax2=26),
    "internal_force_diagram": dict(ax=0, ay=0, bx=60, by=0, scale_factor=10, values="1 - 2*t",
                                   scale=16),
}


def _drop_labels(obj):
    """Remove the labels of an element's icon: unreadable at this size, they would only shrink the
    drawing - and a LaTeX run per label would make the start slow."""
    obj["objects"] = [o for o in obj.get("objects", []) if o.get("type") != "text"]
    for child in obj["objects"]:
        if child.get("type") == "group":
            _drop_labels(child)


def _primitives(obj):
    if obj.get("type") == "group":
        for child in obj.get("objects", []) or []:
            yield from _primitives(child)
    else:
        yield obj


def _strengthen(obj, px):
    """Raise the line widths of an icon (``px`` = sketch units per pixel): true to scale, most
    lines would be a third of a pixel wide, i.e. pale grey. Hatching stays thinner than outlines."""
    prims = [p for p in _primitives(obj) if isinstance(p.get("lw"), (int, float)) and p["lw"] > 0]
    widest = max((p["lw"] for p in prims), default=0)
    for p in prims:
        line = _THIN_LINE if p["lw"] < 0.7 * widest else _MAIN_LINE
        p["lw"] = max(p["lw"], line * px)


def element_object(name):
    """An example object of the element for its icon."""
    spec = registry.get_spec(name)
    params = dict(_ICON_PARAMS.get(name, {}))
    if not params:
        from .tools import PLACE_DEFAULTS, PLACE_SIZES
        for p in spec.params:
            if p.required:
                params[p.name] = PLACE_DEFAULTS.get(p.name, 0.0 if p.role in ("x", "y", "angle")
                                                    else 10.0 * PLACE_SIZES.get(p.name, 3.0))
        if "scale_factor" in spec.param_names:
            params["scale_factor"] = 10.0
    return registry.create(name, **params)


def _icon_scene(name, w, h):
    """(scene, bounds of the drawing) of the element, its lines made for a w x h pixel icon."""
    from .scene import SketchScene
    obj = element_object(name)
    if obj.get("type") == "group":
        _drop_labels(obj)
    scene = SketchScene()
    for last in (False, True):
        scene.load_sketch({"name": name, "objects": [obj]})
        bounds = scene.itemsBoundingRect()
        if bounds.width() <= 0 and bounds.height() <= 0:
            raise ValueError(f"the icon of {name} draws nothing")
        if not last:
            _strengthen(obj, max(bounds.width() / (w - 2 * _INSET), bounds.height() / (h - 2 * _INSET)))
    return scene, bounds


def _icon_image(scene, bounds, w, h, ratio):
    """The drawing fitted into a w x h icon at ``ratio`` pixels per logical pixel."""
    pw, ph = round(w * ratio), round(h * ratio)
    line = max(1, round(ratio))            # width of a main line in pixels
    # a line through the middle must cover whole pixels, not two halves (a pale double line)
    iw, ih = pw - (pw - line) % 2, ph - (ph - line) % 2
    inset = _INSET * ratio
    k = min((iw - 2 * inset) / max(bounds.width(), 1e-9), (ih - 2 * inset) / max(bounds.height(), 1e-9))
    f = _OVERSAMPLING                      # Qt draws lines up to 1 px wide at rounded positions
    big = QImage(pw * f, ph * f, QImage.Format.Format_ARGB32_Premultiplied)
    big.fill(Qt.GlobalColor.transparent)
    painter = QPainter(big)
    for hint in (QPainter.RenderHint.Antialiasing, QPainter.RenderHint.TextAntialiasing,
                 QPainter.RenderHint.SmoothPixmapTransform):
        painter.setRenderHint(hint)
    painter.scale(f, -f)
    painter.translate(0, -ph)
    c = bounds.center()
    src = QRectF(c.x() - iw / 2 / k, c.y() - (ph - ih / 2) / k, pw / k, ph / k)
    scene.render(painter, QRectF(0, 0, pw, ph), src, Qt.AspectRatioMode.IgnoreAspectRatio)
    painter.end()
    return big.scaled(pw, ph, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


def _pixel_ratios():
    """Pixels per logical pixel to render icons for: 100, 150 and 200 % and the present screens."""
    from .qt import QGuiApplication
    return sorted({1.0, 1.5, 2.0} | {s.devicePixelRatio() for s in QGuiApplication.screens()})


def element_icon(name, size=ICON_SIZE):
    """A QIcon showing the element (rendered once per size, cached).

    Args:
        name: Element name.
        size: Logical pixels: a number (square) or a QSize. The drawing keeps a margin of one
            pixel. One pixmap is rendered for every usual display scaling, so icons stay
            sharp instead of being resampled.
    """
    w, h = (size.width(), size.height()) if isinstance(size, QSize) else (int(size), int(size))
    key = (name, w, h)
    if key in _icon_cache:
        return _icon_cache[key]
    icon = QIcon()
    try:
        scene, bounds = _icon_scene(name, w, h)
        for ratio in _pixel_ratios():
            icon.addPixmap(QPixmap.fromImage(_icon_image(scene, bounds, w, h, ratio)))
    except Exception:  # noqa: BLE001 - an icon must never break the library
        log.exception("no icon for the element %s", name)
    _icon_cache[key] = icon
    return icon


def _hidden_labels(name):
    """Names of the hidden elements ``name`` stands for ("Bodenschraffur"), for the search."""
    hidden = (registry.get_spec(n) for n in registry.element_names())
    return [text for s in hidden if s.superseded_by == name for text in (s.label_en, s.label_de)]


class _Tree(QTreeWidget):
    """The list: rows a little taller than text, icons drawn completely inside them."""

    def fit_rows(self):
        """Set row height and icon size from the font; returns the icon size.

        The heights are uniform, and Qt takes them from the first row - a category without an
        icon. Without an explicit height, larger icons were cut off at the top and bottom.
        """
        if hasattr(self, "initViewItemOption"):      # Qt 6
            opt = QStyleOptionViewItem()
            self.initViewItemOption(opt)
        else:
            opt = QStyleOptionViewItem(self.viewOptions())
        opt.features |= QStyleOptionViewItem.ViewItemFeature.HasDisplay
        opt.text = "Xg"
        text = self.style().sizeFromContents(QStyle.ContentsType.CT_ItemViewItem, opt, QSize(), self).height()
        self.row_height = math.ceil(ROW_SCALE * text)
        h = self.row_height - 2 * ICON_MARGIN
        size = QSize(round(ICON_ASPECT * h), h)
        self.setIconSize(size)
        for i in range(self.topLevelItemCount()):
            self.topLevelItem(i).setSizeHint(0, QSize(size.width(), self.row_height))
        return size

    def startDrag(self, actions):
        item = self.currentItem()
        name = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not name:
            return
        md = QMimeData()
        md.setData(LIBRARY_MIME, QByteArray(name.encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(md)
        icon = item.icon(0)
        drag.setPixmap(icon.pixmap(self.iconSize(), self.devicePixelRatioF()) if QT6 else
                       icon.pixmap(self.window().windowHandle(), self.iconSize()))
        drag.exec(Qt.DropAction.CopyAction)


class LibraryPanel(QWidget):
    """The Library dock widget.

    Signals:
        elementChosen(name): click - start the placement tool.
        elementActivated(name): double-click - place in the view centre.
    """

    elementChosen = Signal(str)
    elementActivated = Signal(str)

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
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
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
                cat.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cats[spec.category] = cat
            item = QTreeWidgetItem(cat, [label_of(spec)])
            item.setData(0, Qt.ItemDataRole.UserRole, name)
            other = spec.label_de if label_of(spec) == spec.label_en else spec.label_en
            item.setToolTip(0, f"<b>{label_of(spec)}</b> ({other})<br><code>{name}</code><br>"
                               f"{spec.summary}")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                          | Qt.ItemFlag.ItemIsDragEnabled)
            self._items[name] = item
        self.tree.expandAll()
        self._fit_rows()

    def _fit_rows(self):
        size = self.tree.fit_rows()
        for name, item in self._items.items():
            item.setIcon(0, element_icon(name, size))

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) \
                and getattr(self, "_items", None):
            self._fit_rows()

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
        name = item.data(0, Qt.ItemDataRole.UserRole)
        if name:
            self.elementChosen.emit(name)

    def _double_clicked(self, item, _col):
        name = item.data(0, Qt.ItemDataRole.UserRole)
        if name:
            self.elementActivated.emit(name)

    def select_tool(self, name):
        """Highlight the element whose tool is active (None: none)."""
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        if name in self._items:
            self._items[name].setSelected(True)
        self.tree.blockSignals(False)
