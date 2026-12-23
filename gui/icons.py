"""Toolbar icons drawn with QPainter (no image files needed)."""

import math

from .qt import (QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPointF, QPolygonF,
                 QRectF, Qt)

_SIZE = 22
_RATIO = 2
_cache = {}
INK = QColor(45, 55, 72)
ACCENT = QColor(0, 120, 215)


def _canvas():
    pm = QPixmap(_SIZE * _RATIO, _SIZE * _RATIO)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(_RATIO, _RATIO)
    return pm, p


def _pen(color=INK, width=1.6):
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _grid(p, color=QColor(120, 130, 150)):
    p.setPen(_pen(color, 1.0))
    for k in (4, 9, 14, 19):
        p.drawLine(QPointF(k, 3), QPointF(k, 19))
        p.drawLine(QPointF(3, k), QPointF(19, k))


def _arrow_arc(p, ccw):
    p.setPen(_pen(INK, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    rect = QRectF(4, 4, 14, 14)
    path = QPainterPath()
    start, sweep = (300, 270) if ccw else (240, -270)
    path.arcMoveTo(rect, start)
    path.arcTo(rect, start, sweep)
    p.drawPath(path)
    end = path.currentPosition()
    a = math.radians(start + sweep)
    # tangent direction of the arc end (Qt angles: CCW on screen)
    tx, ty = (-math.sin(a), -math.cos(a)) if ccw else (math.sin(a), math.cos(a))
    nx, ny = -ty, tx
    tip = QPointF(end.x() + 2.5 * tx, end.y() + 2.5 * ty)
    b1 = QPointF(end.x() - 2.5 * tx + 3 * nx, end.y() - 2.5 * ty + 3 * ny)
    b2 = QPointF(end.x() - 2.5 * tx - 3 * nx, end.y() - 2.5 * ty - 3 * ny)
    p.setBrush(QBrush(INK))
    p.drawPolygon(QPolygonF([tip, b1, b2]))


def _round_arrow(p, back):
    """Undo and redo: the round green arrows of Qt 5's standard icons (Qt 6 has bare triangles)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(62, 150, 44)))
    p.drawEllipse(QPointF(11, 11), 9, 9)
    if not back:
        p.translate(22, 0)
        p.scale(-1, 1)
    p.setBrush(QBrush(QColor("white")))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in (
        (4.5, 11), (11, 5), (11, 9.2), (17, 9.2), (17, 12.8), (11, 12.8), (11, 17))]))


def icon(name):
    """A QIcon by name: grid, snap_grid, snap_objects, zoom_fit, rotate_ccw, rotate_cw, select,
    undo, redo."""
    if name in _cache:
        return _cache[name]
    pm, p = _canvas()
    if name == "grid":
        _grid(p)
    elif name == "snap_grid":
        _grid(p)
        p.setPen(_pen(ACCENT, 1.2))
        p.setBrush(QBrush(ACCENT))
        p.drawEllipse(QPointF(14, 9), 2.6, 2.6)
    elif name == "snap_objects":
        p.setPen(_pen(INK, 1.6))
        p.drawLine(QPointF(3, 17), QPointF(14, 6))
        p.setPen(_pen(ACCENT, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(11, 3, 6, 6))
        p.drawLine(QPointF(14, 1.5), QPointF(14, 10.5))
        p.drawLine(QPointF(9.5, 6), QPointF(18.5, 6))
    elif name == "zoom_fit":
        p.setPen(_pen(INK, 1.8))
        for (x, y, dx, dy) in ((3, 3, 1, 1), (19, 3, -1, 1), (3, 19, 1, -1), (19, 19, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + 5 * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + 5 * dy))
        p.setPen(_pen(ACCENT, 1.4))
        p.drawRect(QRectF(7.5, 8, 7, 6))
    elif name in ("rotate_ccw", "rotate_cw"):
        _arrow_arc(p, name == "rotate_ccw")
    elif name in ("undo", "redo"):
        _round_arrow(p, name == "undo")
    elif name == "select":
        path = QPainterPath()
        path.moveTo(6, 3)
        path.lineTo(6, 18)
        path.lineTo(9.5, 14.5)
        path.lineTo(12.5, 20)
        path.lineTo(15, 18.8)
        path.lineTo(12, 13.5)
        path.lineTo(17, 13.5)
        path.closeSubpath()
        p.setPen(_pen(INK, 1.3))
        p.setBrush(QBrush(QColor("white")))
        p.drawPath(path)
    p.end()
    pm.setDevicePixelRatio(_RATIO)
    ic = QIcon(pm)
    _cache[name] = ic
    return ic
