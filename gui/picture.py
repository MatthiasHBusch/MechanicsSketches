"""Pictures for agents (``EditorHost.picture``) and exports of a document.

``render_picture`` renders the editor's scene for a rectangle in sketch
units into a PNG of a requested width - the drawing exactly as the user sees
it, optionally with a labelled coordinate grid, id tags, selection frames
and agent marks (drawn by :mod:`.overlay`). The returned ``rect`` is the
sketch rectangle covered, so pixel <-> sketch conversion is exact::

    x = rect.x0 + px / width * (rect.x1 - rect.x0)
    y = rect.y1 - py / height * (rect.y1 - rect.y0)

``export_document`` writes PDF/SVG/PNG/JPG through ``qt_renderer`` from a
fresh scene, so exports never contain selection, grid, marks or previews.
"""

import math
import os

from . import overlay
from .qt import QColor, QImage, QPainter, QRectF, Qt
from .qtutil import png_bytes

MIN_WIDTH, MAX_WIDTH, MAX_HEIGHT = 200, 3000, 3000
EXPORT_EXTENSIONS = (".pdf", ".svg", ".png", ".jpg", ".jpeg")


def check_rect(rect, what="rect"):
    """Validate ``(x0, y0, x1, y1)``; returns it normalised with a non-zero size."""
    if not isinstance(rect, (list, tuple)) or len(rect) != 4 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in rect):
        raise ValueError(f"{what} must be (x0, y0, x1, y1) with four finite numbers in sketch "
                         f"units, got {rect!r}")
    x0, y0, x1, y1 = (float(v) for v in rect)
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    if x1 - x0 < 1e-9 and y1 - y0 < 1e-9:
        x0, x1, y0, y1 = x0 - 10, x1 + 10, y0 - 10, y1 + 10
    elif x1 - x0 < 1e-9:
        h = y1 - y0
        x0, x1 = x0 - h / 2, x1 + h / 2
    elif y1 - y0 < 1e-9:
        w = x1 - x0
        y0, y1 = y0 - w / 2, y1 + w / 2
    return (x0, y0, x1, y1)


#: What a view of an empty sketch shows: room for a beam of 6 to 12 scale factors (of 30, the
#: default for new elements) with its supports, loads and dimensions.
EMPTY_RECT = (-200.0, -150.0, 600.0, 450.0)


def sketch_rect(core, margin=0.05):
    """The whole drawing (as drawn) plus a margin; a default rect for an empty sketch."""
    r = core.visual_rect()
    if r is None:
        return EMPTY_RECT
    m = margin * max(r.width(), r.height(), 1.0)
    return check_rect((r.left() - m, r.top() - m, r.right() + m, r.bottom() + m))


def render_picture(core, rect, width=1200, show_ids=False, show_grid=False,
                   show_selection=True, show_marks=True, flash_ids=()):
    """Render ``rect`` (sketch units) of the editor scene; see the module docstring.

    Returns:
        ``{"png": bytes, "width": int, "height": int, "rect": {"x0","y0","x1","y1"}}``.
    """
    x0, y0, x1, y1 = check_rect(rect)
    try:
        width = int(width)
    except (TypeError, ValueError):
        raise ValueError(f"width must be a number of pixels, got {width!r}") from None
    width = max(MIN_WIDTH, min(MAX_WIDTH, width))
    w_units, h_units = x1 - x0, y1 - y0
    height = max(1, int(round(width * h_units / w_units)))
    if height > MAX_HEIGHT:                    # very tall: keep the aspect, limit the height
        width = max(1, int(round(width * MAX_HEIGHT / height)))
        height = MAX_HEIGHT
    scale = width / w_units
    # the image covers exactly width x height pixels: adjust y1 to the rounding
    y1 = y0 + height / scale

    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    mapper = overlay.Mapper(x0, y1, scale)
    device = QRectF(0, 0, width, height)
    sk = QRectF(x0, y0, x1 - x0, y1 - y0)
    if show_grid:
        overlay.draw_grid(painter, mapper, sk, device, labels=False)
    painter.save()
    painter.translate(0, height)
    painter.scale(1, -1)
    core.scene.render(painter, QRectF(0, 0, width, height), sk, Qt.AspectRatioMode.IgnoreAspectRatio)
    painter.restore()
    if show_grid:      # labels on top of the drawing (small, on white boxes)
        overlay.draw_grid(painter, mapper, sk, device, labels=True,
                          color=QColor(0, 0, 0, 0), axis_color=QColor(0, 0, 0, 0))
    if flash_ids:
        overlay.draw_flash(painter, mapper, [core.object_rect(i) for i in flash_ids], 1.0)
    if show_selection and core.selection:
        overlay.draw_selection(painter, mapper, [core.object_rect(i) for i in core.selection])
    if show_marks and core.marks:
        overlay.draw_marks(painter, mapper, core.marks, core.mark_rect, with_close=False)
    if show_ids:
        labelled = [(it.object_id, core.object_rect(it.object_id))
                    for it in core.scene.top_items() if it.object_id]
        overlay.draw_id_labels(painter, mapper, labelled, device_rect=device)
    painter.end()
    return {"png": png_bytes(image), "width": width, "height": height,
            "rect": {"x0": x0, "y0": y0, "x1": x1, "y1": y1}}


def export_document(document, path, dpi=300):
    """Export a document to PDF, SVG, PNG or JPG (by extension), as File > Export does.

    Returns:
        The absolute path written.

    Raises:
        ValueError: Unsupported extension, bad dpi, or the file could not be written.
    """
    from .. import qt_renderer
    from .scene import SketchScene
    path = os.path.abspath(str(path))
    ext = os.path.splitext(path)[1].lower()
    if ext not in EXPORT_EXTENSIONS:
        raise ValueError(f"cannot export to {ext or 'a file without extension'!r}: use .pdf, "
                         f".svg, .png or .jpg")
    if not isinstance(dpi, (int, float)) or isinstance(dpi, bool) or not 10 <= dpi <= 2400:
        raise ValueError(f"dpi must be a number between 10 and 2400, got {dpi!r}")
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise ValueError(f"cannot export to {path}: the folder does not exist")
    scene = SketchScene()
    scene.load_sketch(document.to_sketch())
    try:
        qt_renderer.render_scene(scene, path, dpi=dpi)
    except Exception as exc:  # RenderError and Qt failures
        raise ValueError(f"export to {path} failed: {exc}") from exc
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        raise ValueError(f"export to {path} failed: no file was written (is it open in "
                         f"another program?)")
    return path
