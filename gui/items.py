"""Scene item classes: THE renderer of the library.

``qt_renderer.render`` (used by hundreds of exercise scripts), the editor
canvas, the agent pictures and every export draw sketches with these classes.
They were moved here unchanged from ``editor.py`` (library 1.4) with these
differences, all checked against reference renderings:

* Items are pure views of their dict: no mouse handling, no Qt selection
  flags, no writing back into the sketch (the old ``GText`` stored a
  ``render_mode`` into the data, the old items rewrote coordinates on
  release). The editor changes sketches only through ``SketchDocument``.
* ``GArc`` honours ``angle`` for elliptical arcs (the ellipse is rotated;
  before, only the start angle was shifted, which is right for circles only).
* ``GText`` typesets through the cached :mod:`.textrender` (LaTeX falls back
  to matplotlib mathtext instead of printing ``$F$`` literally; Typst gets
  hex colours).
* Every item can be shifted or scaled temporarily (:meth:`set_drag_offset`,
  :meth:`set_drag_scale`) for live dragging, and ``GGroup`` removes its descendants with :meth:`GGroup.detach`.

Coordinates are sketch units with y up; the view (or the export painter)
flips y. Line widths and font sizes are in sketch units as well.
"""

import math

from . import textrender
from .qt import (QT6, QBrush, QColor, QFont, QGraphicsEllipseItem, QGraphicsItem, QGraphicsItemGroup,
                 QGraphicsLineItem, QGraphicsPathItem, QGraphicsPolygonItem, QGraphicsSvgItem,
                 QGraphicsTextItem, QPainterPath, QPen, QPointF, QPolygonF, QRectF, Qt, QTransform)

# --- Scale factors --------------------------------------------------------------
# Sketch coordinates are used directly; font sizes and line widths are sketch
# units as well (non-cosmetic pens: they scale with the zoom like geometry).
GEOMETRY_SCALE = 1.0
FONTSIZE_SCALE = 1.0
LINEWIDTH_SCALE = 1.0


def apply_pen_linestyle(pen, linestyle):
    """Apply a sketch linestyle to a QPen.

    Accepts "solid", "dashed", "dotted", "dashdot" or a dash pattern list
    (on, off, ...) in units of the pen width.
    """
    if isinstance(linestyle, (tuple, list)):
        pen.setDashPattern([float(value) for value in linestyle])
    else:
        linestyle_map = {
            "solid": Qt.PenStyle.SolidLine,
            "dashed": Qt.PenStyle.DashLine,
            "dotted": Qt.PenStyle.DotLine,
            "dashdot": Qt.PenStyle.DashDotLine,
        }
        pen.setStyle(linestyle_map.get(linestyle, Qt.PenStyle.SolidLine))


def _layer(obj):
    try:
        return float(obj.get("l", 0))
    except (TypeError, ValueError):
        return 0.0


def _outline_pen(obj):
    pen = QPen(QColor(obj.get("edgecolor", "black")))
    pen.setWidthF(obj.get("lw", 1.0) * LINEWIDTH_SCALE)
    apply_pen_linestyle(pen, obj.get("linestyle", "solid"))
    return pen


def _fill_brush(obj):
    fc = obj.get("facecolor", "none")
    if fc != "none":
        return QBrush(QColor(fc))
    return QBrush(Qt.BrushStyle.NoBrush)


class SketchItemMixin:
    """Common part of the primitive items: the dict they show and a drag offset.

    Attributes:
        data_obj: The primitive dict (read-only for the item).
        parent_group: The :class:`GGroup` whose child this item is, if any.
        object_id: The document id if this item is an addressable object.
    """

    parent_group = None
    object_id = None

    def __init__(self, data_obj):
        self.data_obj = data_obj
        self._base_pos = QPointF(0, 0)
        self.update_style()
        self.setZValue(_layer(data_obj))

    def update_style(self):
        pass

    def set_drag_offset(self, dx, dy):
        """Show the item shifted by (dx, dy) sketch units (0, 0 = at its data)."""
        self.setPos(self._base_pos.x() + dx, self._base_pos.y() + dy)

    def set_drag_scale(self, factor, cx, cy):
        """Show the item scaled about (cx, cy), line width and text included (1 = its data)."""
        self.setScale(factor)
        self.setPos(cx + factor * (self._base_pos.x() - cx), cy + factor * (self._base_pos.y() - cy))


class GLine(SketchItemMixin, QGraphicsLineItem):
    def __init__(self, data_obj):
        QGraphicsLineItem.__init__(self)
        super().__init__(data_obj)
        self.setLine(data_obj["x"][0], data_obj["y"][0], data_obj["x"][1], data_obj["y"][1])
        self.update_style()

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))


class GCircle(SketchItemMixin, QGraphicsEllipseItem):
    def __init__(self, data_obj):
        QGraphicsEllipseItem.__init__(self)
        super().__init__(data_obj)
        r = data_obj["r"]
        self.setRect(data_obj["x"] - r, data_obj["y"] - r, 2 * r, 2 * r)
        self.update_style()

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))
        self.setBrush(_fill_brush(self.data_obj))


class GPolygon(SketchItemMixin, QGraphicsPolygonItem):
    def __init__(self, data_obj):
        QGraphicsPolygonItem.__init__(self)
        super().__init__(data_obj)
        self.setPolygon(QPolygonF([QPointF(x, y) for x, y in data_obj["points"]]))
        self.update_style()

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))
        self.setBrush(_fill_brush(self.data_obj))


class GArc(SketchItemMixin, QGraphicsPathItem):
    """Arc of an ellipse (full width/height) from theta1 to theta2, rotated by angle."""

    def __init__(self, data_obj):
        QGraphicsPathItem.__init__(self)
        super().__init__(data_obj)
        self.update_path()
        self.update_style()

    def update_path(self):
        d = self.data_obj
        x, y = d["x"], d["y"]
        w, h = d["width"], d["height"]
        theta1, theta2 = d["theta1"], d["theta2"]
        angle = d.get("angle", 0.0) or 0.0
        path = QPainterPath()
        if w == h or not angle:
            # Unchanged since 1.4: the angles are negated to compensate the
            # view's y flip (Qt's arc angles are clockwise in y-up scene units).
            rect = QRectF(x - w / 2, y - h / 2, w, h)
            scene_theta1 = -(theta1 + angle)
            scene_sweep = -(theta2 - theta1)
            path.arcMoveTo(rect, scene_theta1)
            path.arcTo(rect, scene_theta1, scene_sweep)
        else:
            # Elliptical arc of a rotated ellipse: draw it about the origin,
            # then rotate CCW by angle and move to the centre (as GEllipse).
            rect = QRectF(-w / 2, -h / 2, w, h)
            path.arcMoveTo(rect, -theta1)
            path.arcTo(rect, -theta1, -(theta2 - theta1))
            a = math.radians(angle)
            path = QTransform(math.cos(a), math.sin(a), -math.sin(a), math.cos(a), x, y).map(path)
        self.setPath(path)

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))


class GPolyline(SketchItemMixin, QGraphicsPathItem):
    """Open polyline (connected segments, no fill). Dash patterns run
    continuously across segment joints."""

    def __init__(self, data_obj):
        QGraphicsPathItem.__init__(self)
        super().__init__(data_obj)
        self.update_path()
        self.update_style()

    def update_path(self):
        path = QPainterPath()
        points = self.data_obj.get("points", [])
        if points:
            path.moveTo(points[0][0], points[0][1])
            for x, y in points[1:]:
                path.lineTo(x, y)
        self.setPath(path)

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))


class GEllipse(SketchItemMixin, QGraphicsPathItem):
    """Rotatable filled ellipse (semi-axes rx/ry, rotated by 'angle' degrees CCW)."""

    def __init__(self, data_obj):
        QGraphicsPathItem.__init__(self)
        super().__init__(data_obj)
        self.update_path()
        self.update_style()

    def update_path(self):
        x, y = self.data_obj["x"], self.data_obj["y"]
        rx, ry = self.data_obj["rx"], self.data_obj["ry"]
        angle = self.data_obj.get("angle", 0.0)
        path = QPainterPath()
        path.addEllipse(QRectF(-rx, -ry, 2 * rx, 2 * ry))
        # Standard CCW rotation matrix (as base.rotate), then the translation.
        a = math.radians(angle)
        t = QTransform(math.cos(a), math.sin(a), -math.sin(a), math.cos(a), x, y)
        self.setPath(t.map(path))

    def update_style(self):
        self.setPen(_outline_pen(self.data_obj))
        self.setBrush(_fill_brush(self.data_obj))


class GText(SketchItemMixin, QGraphicsItemGroup):
    """A text label: typeset SVG (LaTeX/mathtext/Typst) or Qt text, aligned and rotated.

    ``render_mode`` None and "auto" mean LaTeX if the text contains ``$``,
    else Qt text.
    """

    def __init__(self, data_obj):
        QGraphicsItemGroup.__init__(self)
        self.data_obj = data_obj
        self._base_pos = QPointF(0, 0)
        self.setZValue(_layer(data_obj))
        self.rebuild_content()

    def rebuild_content(self):
        for child in self.childItems():
            self.removeFromGroup(child)
            if self.scene():
                self.scene().removeItem(child)

        text = self.data_obj.get("text", "")
        color = self.data_obj.get("color", "black")
        fontsize = float(max(0.1, self.data_obj.get("fontsize", 20)))
        ha = self.data_obj.get("ha", "center")
        va = self.data_obj.get("va", "center")
        angle = self.data_obj.get("rotation", 0.0)

        render_mode = self.data_obj.get("render_mode") or "auto"
        if render_mode == "auto":
            render_mode = "mpl_latex" if "$" in text else "qt"

        item = None
        w, h = 0, 0
        target_height = fontsize * FONTSIZE_SCALE

        if render_mode in ("mpl_latex", "mpl_mathtext", "typst"):
            result = textrender.typeset_svg(render_mode, text, fontsize, color)
            if result:
                renderer, svg_w, svg_h = result
                item = QGraphicsSvgItem()
                item.setSharedRenderer(renderer)
                item._svg_renderer = renderer          # keep it alive with the item
                scale_factor = target_height / svg_h if svg_h > 0 else 1.0
                item.setTransform(item.transform().scale(scale_factor, -scale_factor))
                w, h = svg_w * scale_factor, svg_h * scale_factor

        if not item:  # Qt native text (or fallback)
            item = QGraphicsTextItem(text)
            item.setDefaultTextColor(QColor("black"))      # not the desktop's (white in dark mode)
            f = item.font()
            math_font = textrender.get_math_font()
            if math_font:
                f.setFamily(math_font)
            f.setPixelSize(textrender.QT_TEXT_PX)     # render big, scale down: quality
            f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            item.setFont(f)
            if QT6:
                textrender.use_qt5_lines(item)
            rect = item.boundingRect()
            actual_px = rect.height()
            scale_factor = target_height / actual_px if actual_px > 0 else 1.0
            item.setTransform(item.transform().scale(scale_factor, -scale_factor))
            w, h = rect.width() * scale_factor, rect.height() * scale_factor

        # Alignment (y flipped: the item hangs below its origin)
        x_shift = 0
        y_shift = 0
        if ha == "center":
            x_shift = -w / 2
        elif ha == "right":
            x_shift = -w
        if va == "center":
            y_shift = h / 2
        elif va == "bottom":
            y_shift = h
        elif va == "baseline":
            y_shift = 0
        item.setPos(x_shift, y_shift)
        self.addToGroup(item)

        self._base_pos = QPointF(self.data_obj.get("x", 0), self.data_obj.get("y", 0))
        self.setPos(self._base_pos)
        self.setRotation(angle)

    def update_style(self):
        self.rebuild_content()


class GGroup(QGraphicsItem):
    """A group (component or plain group) that keeps its children as top-level scene items.

    The children are added directly to the scene (not as Qt children), so
    every primitive keeps its own global z-value (layer) - a component's
    hatching can lie under another component's beam. The group item itself
    draws nothing.
    """

    parent_group = None
    object_id = None

    def __init__(self, data_obj, scene_ref):
        QGraphicsItem.__init__(self)
        self.data_obj = data_obj
        self.scene_ref = scene_ref
        self.child_items = []
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemHasNoContents, True)
        self.rebuild_children()

    def rebuild_children(self):
        self._remove_children()
        for child_obj in self.data_obj.get("objects", []):
            item = self.scene_ref.create_item(child_obj)
            if item is not None:
                item.parent_group = self
                item.setZValue(_layer(child_obj))
                self.scene_ref.addItem(item)
                self.child_items.append(item)

    def _remove_children(self):
        for child in self.child_items:
            if isinstance(child, GGroup):
                child._remove_children()
            if child.scene() is not None:
                child.scene().removeItem(child)
        self.child_items = []

    def detach(self):
        """Remove this group and all its descendants from the scene."""
        self._remove_children()
        if self.scene() is not None:
            self.scene().removeItem(self)

    def descendants(self):
        """All drawing items below this group (depth-first, drawing order)."""
        out = []
        for child in self.child_items:
            if isinstance(child, GGroup):
                out.extend(child.descendants())
            else:
                out.append(child)
        return out

    def set_drag_offset(self, dx, dy):
        self.prepareGeometryChange()
        for child in self.child_items:
            child.set_drag_offset(dx, dy)

    def set_drag_scale(self, factor, cx, cy):
        self.prepareGeometryChange()
        for child in self.child_items:
            child.set_drag_scale(factor, cx, cy)

    def boundingRect(self):
        rect = QRectF()
        for child in self.child_items:
            child_rect = child.sceneBoundingRect()
            rect = child_rect if rect.isEmpty() else rect.united(child_rect)
        return rect

    def shape(self):
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def paint(self, painter, option, widget=None):
        pass


ITEM_CLASSES = {"line": GLine, "circle": GCircle, "polygon": GPolygon, "polyline": GPolyline,
                "arc": GArc, "ellipse": GEllipse, "text": GText}


def create_item(obj, scene):
    """Create the item for one object dict (GGroup adds its children to ``scene``).

    Returns None for unknown types (they are skipped, as before).
    """
    t = obj.get("type") if isinstance(obj, dict) else None
    if t == "group":
        return GGroup(obj, scene)
    cls = ITEM_CLASSES.get(t)
    return cls(obj) if cls is not None else None


def drawing_items(item):
    """The primitive items that draw ``item`` (itself, or a group's descendants)."""
    return item.descendants() if isinstance(item, GGroup) else [item]
