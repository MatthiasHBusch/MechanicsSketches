"""SketchView: the canvas widget (QGraphicsView) of the editor window.

* y points up (the view transform is ``scale(s, -s)``); s = pixels per unit;
* Ctrl+wheel zooms about the cursor, the wheel scrolls (Shift: sideways);
  right or middle button drag pans, so does Space + left drag; a right click
  without dragging goes to the active tool (it finishes a polygon) or opens
  the context menu;
* the background shows an optional grid; the foreground shows everything
  that is not part of the sketch (selection, handles, agent marks, flashes,
  rubber band, snap indicator) through :mod:`.overlay`;
* mouse and key events go to the active tool (:mod:`.tools`);
* files and library elements can be dropped onto it.

No scene item is moved by Qt itself (no ItemIsMovable): tools show live
changes with offsets/previews and commit document operations.
"""

import math
import time

from . import overlay
from .qt import (QColor, QEvent, QGraphicsView, QPainter, QPen, QPointF, QRectF, Qt, QTimer,
                 QTransform, Signal, event_global_pos, event_pos)

LIBRARY_MIME = "application/x-mechanicssketches-element"
MIN_SCALE, MAX_SCALE = 0.002, 500.0
FLASH_SECONDS = 1.6
RIGHT_CLICK_PX = 6        # a right button press that moves less is a click, not a pan
SCENE_LIMIT = 1.0e6


class SketchView(QGraphicsView):
    """Canvas; see the module docstring.

    Signals:
        cursorMoved(x, y): cursor position in sketch units.
        zoomChanged(scale): pixels per sketch unit.
        contextMenuRequested(QPointF scene_pos, QPoint global_pos)
        fileDropped(path) - emitted inside the drop: open the file later, the source waits
        elementDropped(name, x, y)
    """

    cursorMoved = Signal(float, float)
    zoomChanged = Signal(float)
    contextMenuRequested = Signal(QPointF, object)
    fileDropped = Signal(str)
    elementDropped = Signal(str, float, float)

    def __init__(self, core, settings, parent=None):
        super().__init__(core.scene, parent)
        self.core = core
        self.settings = settings
        self.tool = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setSceneRect(QRectF(-SCENE_LIMIT, -SCENE_LIMIT, 2 * SCENE_LIMIT, 2 * SCENE_LIMIT))
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self._scale = 2.0
        self._pan_last = None
        self._pan_start = None
        self._pan_button = None
        self._panning = False
        self._space = False
        self._mark_closers = {}
        self._flashes = {}               # id -> start time
        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(40)
        self._flash_timer.timeout.connect(self._flash_tick)
        self.setTransform(QTransform.fromScale(self._scale, -self._scale))
        self.centerOn(0, 0)
        core.selectionChanged.connect(self.viewport().update)
        core.marksChanged.connect(self.viewport().update)
        core.documentChanged.connect(self._on_document_changed)

    def _on_document_changed(self, _event):
        self.viewport().update()

    # ------------------------------------------------------------- geometry
    @property
    def scale_factor(self):
        """Pixels per sketch unit."""
        return self._scale

    def mapper(self):
        return overlay.Mapper.from_transform(self.viewportTransform())

    def to_scene(self, pos):
        """Viewport position (QPoint/QPointF) -> scene QPointF (float precise)."""
        inv, _ok = self.viewportTransform().inverted()
        return inv.map(QPointF(pos))

    def center(self):
        return self.to_scene(QPointF(self.viewport().width() / 2.0, self.viewport().height() / 2.0))

    def visible_rect(self):
        """(x0, y0, x1, y1) in sketch units of the viewport."""
        w, h = self.viewport().width(), self.viewport().height()
        a = self.to_scene(QPointF(0, 0))
        b = self.to_scene(QPointF(w, h))
        return (min(a.x(), b.x()), min(a.y(), b.y()), max(a.x(), b.x()), max(a.y(), b.y()))

    def set_scale(self, scale, center=None):
        """Set the zoom (pixels per unit) keeping ``center`` (default: current centre) in the middle."""
        center = center if center is not None else self.center()
        self._scale = max(MIN_SCALE, min(MAX_SCALE, float(scale)))
        self.setTransform(QTransform.fromScale(self._scale, -self._scale))
        self.centerOn(center)
        self.zoomChanged.emit(self._scale)
        self.viewport().update()

    def zoom_at(self, factor, viewport_pos=None):
        """Zoom by ``factor`` keeping the scene point under ``viewport_pos`` fixed."""
        if viewport_pos is None:
            viewport_pos = QPointF(self.viewport().width() / 2.0, self.viewport().height() / 2.0)
        before = self.to_scene(viewport_pos)
        c = self.center()
        new = max(MIN_SCALE, min(MAX_SCALE, self._scale * factor))
        f = self._scale / new
        # keep 'before' fixed: new centre = before + (c - before) * old/new
        nc = QPointF(before.x() + (c.x() - before.x()) * f, before.y() + (c.y() - before.y()) * f)
        self.set_scale(new, nc)

    def show_rect(self, rect, margin_px=0):
        """Fit (x0, y0, x1, y1) into the viewport."""
        x0, y0, x1, y1 = rect
        w = max(self.viewport().width() - 2 * margin_px, 20)
        h = max(self.viewport().height() - 2 * margin_px, 20)
        s = min(w / max(x1 - x0, 1e-9), h / max(y1 - y0, 1e-9))
        self.set_scale(s, QPointF(0.5 * (x0 + x1), 0.5 * (y0 + y1)))

    # --------------------------------------------------------------- painting
    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor("white"))
        if not self.settings.get("show_grid"):
            return
        s = self._scale
        step = float(self.settings.get("grid_step") or 10.0)
        if step <= 0:
            return
        while step * s < 8:          # keep the lines at least 8 px apart
            step *= 5
        x0 =math.floor(rect.left() / step) * step
        y0 = math.floor(rect.top() / step) * step
        minor_pen = QPen(QColor(236, 239, 244))
        minor_pen.setCosmetic(True)
        major_pen = QPen(QColor(214, 220, 230))
        major_pen.setCosmetic(True)
        axis_pen = QPen(QColor(176, 186, 204))
        axis_pen.setCosmetic(True)
        n = 0
        x = x0
        while x <= rect.right() and n < 2000:
            k = round(x / step)
            painter.setPen(axis_pen if k == 0 else major_pen if k % 5 == 0 else minor_pen)
            painter.drawLine(QPointF(k * step, rect.top()), QPointF(k * step, rect.bottom()))
            x += step
            n += 1
        y = y0
        while y <= rect.bottom() and n < 4000:
            k = round(y / step)
            painter.setPen(axis_pen if k == 0 else major_pen if k % 5 == 0 else minor_pen)
            painter.drawLine(QPointF(rect.left(), k * step), QPointF(rect.right(), k * step))
            y += step
            n += 1

    def drawForeground(self, painter, rect):
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = self.mapper()
        core = self.core
        if self._flashes:
            now = time.monotonic()
            for oid, t0 in list(self._flashes.items()):
                alpha = 1.0 - (now - t0) / FLASH_SECONDS
                if alpha > 0 and core.document.has(oid):
                    overlay.draw_flash(painter, m, [core.object_rect(oid)], alpha)
        if core.selection:
            rects = self.tool.frame_rects() if self.tool is not None else None
            overlay.draw_selection(painter, m, rects if rects is not None else
                                   [core.object_rect(i) for i in core.selection])
        if self.tool is not None:
            self.tool.paint(painter, m)
        if core.marks:
            self._mark_closers = overlay.draw_marks(painter, m, core.marks, core.mark_rect)
        else:
            self._mark_closers = {}
        painter.restore()

    # ---------------------------------------------------------------- flashes
    def flash(self, ids):
        """Highlight objects briefly (an agent changed them)."""
        now = time.monotonic()
        for i in ids:
            self._flashes[i] = now
        if not self._flash_timer.isActive():
            self._flash_timer.start()
        self.viewport().update()

    def _flash_tick(self):
        now = time.monotonic()
        self._flashes = {i: t for i, t in self._flashes.items() if now - t < FLASH_SECONDS}
        if not self._flashes:
            self._flash_timer.stop()
        self.viewport().update()

    # ------------------------------------------------------------------ mouse
    def _start_pan(self, ev, button):
        self._pan_last = self._pan_start = event_pos(ev).toPoint()
        self._pan_button = button
        self._panning = button != Qt.MouseButton.RightButton       # the right button may become a click
        if self._panning:
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)

    def mousePressEvent(self, ev):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if self._pan_button is not None:
            ev.accept()
            return
        if ev.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) or (
                ev.button() == Qt.MouseButton.LeftButton and self._space):
            self._start_pan(ev, ev.button())
            ev.accept()
            return
        if ev.button() == Qt.MouseButton.LeftButton:
            p = event_pos(ev)
            for mid, r in self._mark_closers.items():
                if r.contains(p):
                    self.core.dismiss_mark(mid)
                    ev.accept()
                    return
            if self.tool is not None:
                self.tool.press(ev, self.to_scene(p))
        ev.accept()

    def mouseMoveEvent(self, ev):
        p = self.to_scene(event_pos(ev))
        self.cursorMoved.emit(p.x(), p.y())
        if self._pan_last is not None:
            pos = event_pos(ev).toPoint()
            if not self._panning:
                if (pos - self._pan_start).manhattanLength() < RIGHT_CLICK_PX:
                    ev.accept()
                    return
                self._panning = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            delta = pos - self._pan_last
            self._pan_last = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            ev.accept()
            return
        if self.tool is not None:
            self.tool.move(ev, p)
        ev.accept()

    def mouseReleaseEvent(self, ev):
        if self._pan_button is not None and ev.button() == self._pan_button:
            clicked = not self._panning
            self._pan_last = self._pan_start = None
            self._pan_button = None
            self._panning = False
            self.viewport().setCursor(self.tool.cursor if self.tool else Qt.CursorShape.ArrowCursor)
            if clicked:
                p = self.to_scene(event_pos(ev))
                right_click = getattr(self.tool, "right_click", None)
                if right_click is None or not right_click(ev, p):
                    self.contextMenuRequested.emit(p, event_global_pos(ev))
            ev.accept()
            return
        if ev.button() == Qt.MouseButton.LeftButton and self.tool is not None:
            self.tool.release(ev, self.to_scene(event_pos(ev)))
        ev.accept()

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.tool is not None:
            self.tool.double_click(ev, self.to_scene(event_pos(ev)))
        ev.accept()

    def wheelEvent(self, ev):
        delta = ev.angleDelta()
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = delta.y() / 120.0
            if steps:
                self.zoom_at(1.15 ** steps, event_pos(ev))
            ev.accept()
            return
        dx, dy = delta.x(), delta.y()
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier and not dx:
            dx, dy = dy, 0
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(dx / 2))
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(dy / 2))
        ev.accept()

    def leaveEvent(self, ev):
        if self.tool is not None:
            self.tool.leave()
        super().leaveEvent(ev)

    # ------------------------------------------------------------------- keys
    def event(self, ev):
        # Keys the tool needs (Esc, Enter, Backspace while placing points) must
        # not trigger window shortcuts such as Delete = Backspace.
        if ev.type() == QEvent.Type.ShortcutOverride and self.tool is not None and \
                self.tool.wants_key(ev):
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            ev.accept()
            return
        if self.tool is not None and self.tool.key_press(ev):
            ev.accept()
            return
        super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space = False
            self.viewport().setCursor(self.tool.cursor if self.tool else Qt.CursorShape.ArrowCursor)
            ev.accept()
            return
        super().keyReleaseEvent(ev)

    def focusOutEvent(self, ev):
        self._space = False
        super().focusOutEvent(ev)

    # ------------------------------------------------------------ drag & drop
    def dragEnterEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(LIBRARY_MIME) or md.hasUrls():
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        self.dragEnterEvent(ev)

    def dropEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(LIBRARY_MIME):
            name = bytes(md.data(LIBRARY_MIME)).decode("utf-8")
            p = self.to_scene(event_pos(ev))
            self.elementDropped.emit(name, p.x(), p.y())
            ev.acceptProposedAction()
            return
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    self.fileDropped.emit(url.toLocalFile())
                    break
            ev.acceptProposedAction()
            return
        ev.ignore()
