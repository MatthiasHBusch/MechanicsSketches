"""Drawing of everything that is NOT part of the sketch.

Selection frames, drag handles, agent marks, id labels, the coordinate grid
with labelled ticks, flashes, snap indicators and the rubber band. Used by
the canvas (:class:`~MechanicsSketches.gui.view.SketchView`, in viewport
pixels) and by agent pictures (:mod:`.picture`, in image pixels) so both look
the same. Never used for exports.

All functions draw in DEVICE pixels; a :class:`Mapper` converts sketch
coordinates (y up) to device coordinates.
"""

import math

from .qt import (QApplication, QBrush, QColor, QFont, QFontMetricsF, QLineF, QPainterPath, QPen,
                 QPointF, QPolygonF, QRectF, Qt, QWidget, lines_cross)

SELECTION_COLOR = QColor(0, 120, 215)
HANDLE_SIZE = 8.0
#: The selection frame runs this far outside the drawing and is at least MIN_FRAME wide and high,
#: so a thin line can still be grabbed inside its frame.
FRAME_GAP = 3.0
MIN_FRAME = 16.0


class Mapper:
    """Sketch -> device mapping of an axis-parallel view (uniform scale, y flipped).

    Args:
        x0, y1: Sketch coordinates shown at the device origin (top left).
        scale: Device pixels per sketch unit.
        ox, oy: Device position of (x0, y1) (default 0, 0).
    """

    def __init__(self, x0, y1, scale, ox=0.0, oy=0.0):
        self.x0, self.y1, self.scale, self.ox, self.oy = x0, y1, scale, ox, oy

    @classmethod
    def from_transform(cls, transform):
        """Mapper of a QGraphicsView ``viewportTransform()`` (scale s, -s)."""
        s = transform.m11()
        # device = s * (x - x0) ... : x0 = -dx/s, y1 = dy/s for (m22 = -s)
        return cls(-transform.dx() / s, transform.dy() / s, s)

    def point(self, x, y):
        return QPointF(self.ox + (x - self.x0) * self.scale, self.oy + (self.y1 - y) * self.scale)

    def rect(self, r):
        """Device rect of a sketch QRectF (normalised)."""
        a = self.point(r.left(), r.top())
        b = self.point(r.right(), r.bottom())
        return QRectF(a, b).normalized()

    def to_sketch(self, px, py):
        return ((px - self.ox) / self.scale + self.x0, self.y1 - (py - self.oy) / self.scale)


def _cosmetic(color, width=1.0, style=Qt.PenStyle.SolidLine):
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setStyle(style)
    pen.setCosmetic(True)
    return pen


def united(rects):
    """The rect around all given rects (at least one)."""
    whole = QRectF(rects[0])
    for r in rects[1:]:
        whole = whole.united(r)
    return whole


def selection_frame(mapper, rects):
    """Device rect of the dashed frame around the sketch rects (drawn and grabbed there)."""
    g = FRAME_GAP if len(rects) == 1 else 2 * FRAME_GAP      # outside the frames of the members
    d = mapper.rect(united(rects)).adjusted(-g, -g, g, g)
    dx, dy = max(0.0, MIN_FRAME - d.width()) / 2, max(0.0, MIN_FRAME - d.height()) / 2
    return d.adjusted(-dx, -dy, dx, dy)


def draw_selection(painter, mapper, rects, color=SELECTION_COLOR):
    """The dashed selection frame around the given sketch rects.

    Several rects: one dashed frame around all of them (the one that can be
    dragged) and a thin faint one around each.
    """
    rects = [r for r in rects if r is not None]
    if not rects:
        return
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if len(rects) > 1:
        faint, g = QColor(color), FRAME_GAP
        faint.setAlpha(110)
        painter.setPen(_cosmetic(faint, 1))
        for r in rects:
            painter.drawRect(mapper.rect(r).adjusted(-g, -g, g, g))
    d = selection_frame(mapper, rects)
    painter.setPen(_cosmetic("white", 3))
    painter.drawRect(d)
    painter.setPen(_cosmetic(color, 1, Qt.PenStyle.DashLine))
    painter.drawRect(d)
    painter.restore()


def draw_handles(painter, mapper, handles, active=None):
    """Drag handles: ``[(kind, x, y)]``.

    Points of the element ("anchor", "end") are white squares, corners of a
    polygon ("point") light blue ones; sizes and angles are yellow diamonds;
    "rotate" is a round knob. The handle with index ``active`` (under the
    mouse or being dragged) is filled blue.
    """
    painter.save()
    s = HANDLE_SIZE
    for i, (kind, x, y) in enumerate(handles):
        p = mapper.point(x, y)
        painter.setPen(_cosmetic(SELECTION_COLOR, 1.5))
        if i == active:
            fill = SELECTION_COLOR
        elif kind in ("size", "angle"):
            fill = QColor(255, 226, 110)
        else:
            fill = QColor(220, 235, 255) if kind == "point" else QColor("white")
        painter.setBrush(QBrush(fill))
        if kind == "rotate":
            painter.drawEllipse(p, s * 0.6, s * 0.6)
            painter.setBrush(QBrush(QColor("white") if i == active else SELECTION_COLOR))
            painter.drawEllipse(p, 2, 2)
        elif kind in ("size", "angle"):
            k = s * 0.68
            painter.drawPolygon(QPolygonF([QPointF(p.x() - k, p.y()), QPointF(p.x(), p.y() - k),
                                           QPointF(p.x() + k, p.y()), QPointF(p.x(), p.y() + k)]))
        else:
            painter.drawRect(QRectF(p.x() - s / 2, p.y() - s / 2, s, s))
    painter.restore()


def draw_fixed_point(painter, mapper, x, y):
    """The point that stays while a selection is resized."""
    p = mapper.point(x, y)
    painter.save()
    painter.setPen(_cosmetic("white", 1.5))
    painter.setBrush(QBrush(SELECTION_COLOR))
    painter.drawEllipse(p, 4, 4)
    painter.restore()


def handle_at(mapper, handles, px, py, radius=HANDLE_SIZE * 0.75):
    """Index of the handle under device point (px, py), or None."""
    best, best_d = None, radius
    for i, (_kind, x, y) in enumerate(handles):
        p = mapper.point(x, y)
        d = math.hypot(p.x() - px, p.y() - py)
        if d <= best_d:
            best, best_d = i, d
    return best


def _device_rect(painter):
    dev = painter.device()
    if dev is None:
        return None
    if isinstance(dev, QWidget):           # its size is in logical pixels already
        return QRectF(dev.rect())
    ratio = dev.devicePixelRatioF() if hasattr(dev, "devicePixelRatioF") else 1.0
    return QRectF(0, 0, dev.width() / (ratio or 1.0), dev.height() / (ratio or 1.0))


def _label_box(painter, anchor, text, color, font, bg=QColor(255, 255, 255, 225),
               align="below-left", bounds=None):
    fm = QFontMetricsF(font)
    w = fm.horizontalAdvance(text) + 8
    h = fm.height() + 4
    if align == "above-left":
        box = QRectF(anchor.x(), anchor.y() - h, w, h)
    else:
        box = QRectF(anchor.x(), anchor.y(), w, h)
    if bounds is not None:                       # keep the label readable at the edges
        dx = min(0.0, bounds.right() - 2 - box.right()) or max(0.0, bounds.left() + 2 - box.left())
        dy = min(0.0, bounds.bottom() - 2 - box.bottom()) or max(0.0, bounds.top() + 2 - box.top())
        box.translate(dx, dy)
    painter.setPen(_cosmetic(color, 1))
    painter.setBrush(QBrush(bg))
    painter.drawRoundedRect(box, 3, 3)
    painter.setPen(QPen(QColor(color)))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    return box


def draw_marks(painter, mapper, marks, rect_of, font=None, with_close=True):
    """Agent marks: frames / circles with an optional note and a close button.

    Args:
        marks: Stored marks (see EditorCore.normalize_marks).
        rect_of: Function mark -> sketch QRectF or None (point marks).
        with_close: Draw the small "x" dismiss button (canvas only).

    Returns:
        ``{mark_id: device QRectF of its close button}`` for hit testing.
    """
    font = font or QFont("Segoe UI", 9)
    painter.save()
    painter.setFont(font)
    closers = {}
    bounds = _device_rect(painter)
    for m in marks:
        color = QColor(m.get("color") or "#ff7a00")
        r = rect_of(m)
        if r is not None:
            d = mapper.rect(r).adjusted(-6, -6, 6, 6)
            painter.setPen(_cosmetic(color, 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(d, 4, 4)
            corner = QPointF(d.left(), d.bottom() + 2)
            close_at = QPointF(d.right(), d.top())
        else:
            p = mapper.point(*m["point"])
            painter.setPen(_cosmetic(color, 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(p, 9, 9)
            painter.drawLine(QLineF(p.x() - 14, p.y(), p.x() - 5, p.y()))
            painter.drawLine(QLineF(p.x() + 5, p.y(), p.x() + 14, p.y()))
            painter.drawLine(QLineF(p.x(), p.y() - 14, p.x(), p.y() - 5))
            painter.drawLine(QLineF(p.x(), p.y() + 5, p.x(), p.y() + 14))
            corner = QPointF(p.x() + 12, p.y() + 12)
            close_at = QPointF(p.x() + 12, p.y() - 12)
        if m.get("text"):
            _label_box(painter, corner, m["text"], color, font, bounds=bounds)
        if with_close:
            c = QRectF(close_at.x() - 7, close_at.y() - 7, 14, 14)
            painter.setPen(_cosmetic(color, 1.2))
            painter.setBrush(QBrush(QColor("white")))
            painter.drawEllipse(c)
            painter.drawLine(QLineF(c.left() + 4, c.top() + 4, c.right() - 4, c.bottom() - 4))
            painter.drawLine(QLineF(c.left() + 4, c.bottom() - 4, c.right() - 4, c.top() + 4))
            closers[m["id"]] = c
    painter.restore()
    return closers


#: Distinct colours for id tags and their object frames (cycled).
ID_COLORS = [QColor(120, 40, 160), QColor(0, 110, 160), QColor(170, 60, 0), QColor(0, 130, 70),
             QColor(190, 0, 110), QColor(90, 90, 20), QColor(40, 70, 200), QColor(150, 20, 20)]


def draw_id_labels(painter, mapper, labelled, font=None, device_rect=None):
    """Id tags for objects: a faint dashed frame around each object and its id
    in the same colour at the frame's top-left corner, so a tag is never read
    as belonging to a neighbour. Tags avoid each other.

    Args:
        labelled: ``[(id, sketch QRectF)]`` in drawing order.
        device_rect: Keep the tags inside this device rect.
    """
    font = font or QFont("Consolas", 8)
    fm = QFontMetricsF(font)
    painter.save()
    painter.setFont(font)
    cell = 64.0
    placed = {}             # grid cell -> tags in it: comparing every tag with every placed one
                            # froze the window for 5 s with 3000 objects

    def cells(b):
        for i in range(int(math.floor(b.left() / cell)), int(math.floor(b.right() / cell)) + 1):
            for j in range(int(math.floor(b.top() / cell)), int(math.floor(b.bottom() / cell)) + 1):
                yield (i, j)

    def taken(b):
        return any(b.intersects(o) for c in cells(b) for o in placed.get(c, ()))
    for k, (oid, r) in enumerate(labelled):
        if r is None:
            continue
        color = ID_COLORS[k % len(ID_COLORS)]
        d = mapper.rect(r).adjusted(-2, -2, 2, 2)
        frame = QColor(color)
        frame.setAlpha(110)
        painter.setPen(_cosmetic(frame, 1, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(d)
        w, h = fm.horizontalAdvance(oid) + 6, fm.height() + 2
        x, y = d.left(), d.top() - h               # on the frame's top-left corner
        if device_rect is not None:
            x = min(max(x, device_rect.left()), device_rect.right() - w)
            y = min(max(y, device_rect.top()), device_rect.bottom() - h)
        box = QRectF(x, y, w, h)
        for step in range(16):                     # slide along the top edge, then down
            if not taken(box):
                break
            if step < 8 and box.right() + w + 1 <= max(d.right(), box.right() + 1):
                box.translate(w + 1, 0)
            else:
                box.translate(0, h + 1)
        for c in cells(box):
            placed.setdefault(c, []).append(box)
        painter.setPen(_cosmetic(color, 1))
        painter.setBrush(QBrush(QColor(255, 255, 255, 225)))
        painter.drawRect(box)
        painter.setPen(QPen(color))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, oid)
    painter.restore()


def nice_step(pixels_per_unit, min_pixels=40.0):
    """Grid step in sketch units: 1, 2 or 5 times a power of ten, >= min_pixels apart."""
    if pixels_per_unit <= 0:
        return 1.0
    raw = min_pixels / pixels_per_unit
    exp = math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        step = m * 10 ** exp
        if step >= raw:
            return float(step)
    return float(10 ** (exp + 1))


def _fmt(v, step):
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    s = f"{v:.{decimals}f}"
    return "0" if s in ("-0", "-0.0", "-0.00") else s


def draw_grid(painter, mapper, sketch_rect, device_rect, labels=True, step=None,
              color=QColor(200, 210, 225), axis_color=QColor(150, 160, 180)):
    """Coordinate grid over ``sketch_rect`` with labelled ticks (sketch units, y up).

    Returns the step used.
    """
    step = step or nice_step(mapper.scale, 45.0)
    painter.save()
    font = QFont("Segoe UI", 8)
    painter.setFont(font)
    fm = QFontMetricsF(font)
    x_start = math.floor(sketch_rect.left() / step) * step
    y_start = math.floor(sketch_rect.top() / step) * step
    xs, ys = [], []
    x = x_start
    while x <= sketch_rect.right() + 1e-9 and len(xs) < 1000:
        xs.append(x)
        x += step
    y = y_start
    while y <= sketch_rect.bottom() + 1e-9 and len(ys) < 1000:
        ys.append(y)
        y += step
    for x in xs:
        p = mapper.point(x, 0)
        painter.setPen(_cosmetic(axis_color if abs(x) < 1e-9 else color, 1))
        painter.drawLine(QLineF(p.x(), device_rect.top(), p.x(), device_rect.bottom()))
    for y in ys:
        p = mapper.point(0, y)
        painter.setPen(_cosmetic(axis_color if abs(y) < 1e-9 else color, 1))
        painter.drawLine(QLineF(device_rect.left(), p.y(), device_rect.right(), p.y()))
    if labels:
        painter.setPen(QPen(QColor(70, 80, 100)))
        for x in xs:
            p = mapper.point(x, 0)
            t = _fmt(x, step)
            w = fm.horizontalAdvance(t)
            if p.x() - w / 2 < device_rect.left() + 2 or p.x() + w / 2 > device_rect.right() - 2:
                continue
            box = QRectF(p.x() - w / 2 - 2, device_rect.bottom() - fm.height() - 2, w + 4,
                         fm.height())
            painter.fillRect(box, QColor(255, 255, 255, 200))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, t)
        for y in ys:
            p = mapper.point(0, y)
            t = _fmt(y, step)
            w = fm.horizontalAdvance(t)
            if p.y() - fm.height() / 2 < device_rect.top() + 2 or \
                    p.y() + fm.height() / 2 > device_rect.bottom() - fm.height() - 4:
                continue
            box = QRectF(device_rect.left() + 2, p.y() - fm.height() / 2, w + 4, fm.height())
            painter.fillRect(box, QColor(255, 255, 255, 200))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, t)
    painter.restore()
    return step


def draw_flash(painter, mapper, rects, alpha):
    """Highlight of objects an agent just changed (alpha 0..1 fades out)."""
    if alpha <= 0:
        return
    painter.save()
    color = QColor(255, 122, 0)
    color.setAlphaF(0.85 * alpha)
    fill = QColor(255, 170, 60)
    fill.setAlphaF(0.18 * alpha)
    painter.setPen(_cosmetic(color, 3))
    painter.setBrush(QBrush(fill))
    for r in rects:
        if r is not None:
            painter.drawRoundedRect(mapper.rect(r).adjusted(-5, -5, 5, 5), 4, 4)
    painter.restore()


def draw_snap(painter, mapper, x, y, kind):
    """Indicator of a snapped point: square (object point) or cross (grid, angle step)."""
    p = mapper.point(x, y)
    painter.save()
    painter.setPen(_cosmetic(QColor(230, 0, 120), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind in ("grid", "angle"):
        painter.drawLine(QLineF(p.x() - 5, p.y(), p.x() + 5, p.y()))
        painter.drawLine(QLineF(p.x(), p.y() - 5, p.x(), p.y() + 5))
    else:
        painter.drawRect(QRectF(p.x() - 5, p.y() - 5, 10, 10))
    painter.restore()


def draw_rubber_band(painter, rect):
    """Selection rectangle in device coordinates."""
    painter.save()
    fill = QColor(SELECTION_COLOR)
    fill.setAlpha(30)
    painter.setBrush(QBrush(fill))
    painter.setPen(_cosmetic(SELECTION_COLOR, 1))
    painter.drawRect(rect)
    painter.restore()


def draw_guide(painter, mapper, a, b):
    """Thin line between two sketch points (rotation arm, placement)."""
    painter.save()
    painter.setPen(_cosmetic(SELECTION_COLOR, 1, Qt.PenStyle.DashLine))
    painter.drawLine(QLineF(mapper.point(*a), mapper.point(*b)))
    painter.restore()


def _hits(box, points):
    """How many segments of the open line through ``points`` (device) run through ``box``."""
    n = 0
    edges = [QLineF(box.topLeft(), box.topRight()), QLineF(box.topRight(), box.bottomRight()),
             QLineF(box.bottomRight(), box.bottomLeft()), QLineF(box.bottomLeft(), box.topLeft())]
    for a, b in zip(points, points[1:]):
        s = QLineF(a, b)
        n += box.contains(a) or box.contains(b) or any(
            lines_cross(s, e) for e in edges)
    return n


def draw_hint(painter, cursor, lines, drawn=(), font=None, bounds=None):
    """A box with short instructions beside the cursor, like a tooltip that stays.

    It sits at the lower right of the cursor; at the edge of the canvas, or where it would lie on
    a line being drawn, it moves to another side of the cursor.

    Args:
        cursor: Device position of the mouse.
        lines: ``[(text, important)]``; important lines are red.
        drawn: Device points of the line being drawn.
        bounds: Device QRectF the box has to stay in (default: the painter's device).

    Returns:
        The device QRectF of the box.
    """
    font = QFont(font) if font is not None else QFont(QApplication.font())
    fm = QFontMetricsF(font)
    w = max(fm.horizontalAdvance(t) for t, _ in lines) + 12
    h = fm.height() * len(lines) + 8
    x, y = cursor.x(), cursor.y()
    bounds = bounds or _device_rect(painter) or QRectF(x - 1e6, y - 1e6, 2e6, 2e6)
    boxes = [QRectF(x + 16, y + 18, w, h), QRectF(x - 14 - w, y + 18, w, h),
             QRectF(x + 16, y - 14 - h, w, h), QRectF(x - 14 - w, y - 14 - h, w, h)]
    boxes = [b for b in boxes if bounds.contains(b)] or boxes[:1]
    box = min(boxes, key=lambda b: _hits(b, list(drawn)))         # the first of the best ones
    painter.save()
    painter.setFont(font)
    painter.setPen(_cosmetic(QColor(150, 150, 150), 1))
    painter.setBrush(QBrush(QColor(255, 255, 240, 235)))
    painter.drawRoundedRect(box, 3, 3)
    for i, (text, important) in enumerate(lines):
        painter.setPen(QPen(QColor(192, 0, 0) if important else QColor(50, 50, 50)))
        painter.drawText(QRectF(box.left() + 6, box.top() + 4 + i * fm.height(), w, fm.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
    painter.restore()
    return box


__all__ = ["Mapper", "united", "selection_frame", "draw_selection", "draw_handles", "draw_fixed_point",
           "handle_at", "draw_marks",
           "draw_id_labels", "draw_grid", "nice_step", "draw_flash", "draw_snap",
           "draw_rubber_band", "draw_guide", "QPainterPath"]
