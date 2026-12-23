"""
Qt-based renderer for MechanicsSketches.

This module provides PDF, PNG, and SVG export using Qt's native rendering.
All rendering logic is centralized here and shared by both:
  - The editor GUI (via render_scene)
  - Headless scripting (via render)

Usage:
    from MechanicsSketches import qt_render
    
    sketch = create_sketch("My Sketch")
    add_beam(sketch, 0, 0, 10, 0)
    qt_render(sketch, filename="output.pdf")

Requires: PyQt5 or PySide6 (see gui/qt.py)
"""

import sys
import os

# For headless rendering support:
# Set offscreen platform BEFORE importing Qt.
# This is needed because Qt reads the platform at DLL load time.
#
# This file (qt_renderer) is imported when users do `from MechanicsSketches import render`.
# The editor imports Qt BEFORE this file, so when the editor runs standalone, Qt is
# already loaded with normal display.
#
# User can override by setting QT_QPA_PLATFORM before importing.

def _setup_offscreen_platform():
    """Set offscreen Qt platform for headless rendering if not already configured."""
    # User explicitly set platform - respect their choice
    if 'QT_QPA_PLATFORM' in os.environ:
        return
    
    # Check if Qt is already loaded (e.g., editor already running)
    # If so, don't try to change the platform
    if 'PyQt5.QtWidgets' in sys.modules or 'PySide6.QtWidgets' in sys.modules:
        return
    
    # Set offscreen platform for headless rendering
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    
    # Fix font loading for offscreen platform on Windows
    # Qt's offscreen plugin can't find fonts without this
    if sys.platform == 'win32' and 'QT_QPA_FONTDIR' not in os.environ:
        # Use Windows system fonts directory
        windir = os.environ.get('WINDIR', 'C:\\Windows')
        fontdir = os.path.join(windir, 'Fonts')
        if os.path.isdir(fontdir):
            os.environ['QT_QPA_FONTDIR'] = fontdir

_setup_offscreen_platform()


def _setup_font_directory():
    """Set font directory for offscreen Qt platform on Windows."""
    # Only needed for offscreen platform
    if os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
        return
    
    # Don't override if user already set it
    if 'QT_QPA_FONTDIR' in os.environ:
        return
    
    # On Windows, point to system fonts
    if sys.platform == 'win32':
        windir = os.environ.get('WINDIR', 'C:\\Windows')
        fontdir = os.path.join(windir, 'Fonts')
        if os.path.isdir(fontdir):
            os.environ['QT_QPA_FONTDIR'] = fontdir

_setup_font_directory()


# Qt is optional - allows package to be imported even without it
_qt_problem = None
try:
    from .gui.qt import (QT6, QApplication, QGraphicsPathItem, QImage, QMarginsF, QPageSize, QPainter,
                         QPainterPath, QPainterPathStroker, QPen, QPrinter, QRectF, QSizeF,
                         QSvgGenerator, Qt)
    # No QApplication is created at import: it would bind the whole process to
    # the "offscreen" platform, and the editor (``python -m
    # MechanicsSketches.app``) would never show a window. render() and the
    # scene create one on demand (_ensure_qapp).
except ImportError as exc:
    _qt_problem = str(exc)


class RenderError(Exception):
    """Raised when rendering fails. Contains actionable error message."""
    pass


def _check_qt():
    """Raise ImportError with helpful message if no Qt binding is available."""
    if _qt_problem is not None:
        raise ImportError(
            f"Qt is required for qt_render(): {_qt_problem}\n"
            "Alternatively, use the matplotlib renderer: render(sketch, filename=...)"
        )

# Import SketchScene for creating scenes from sketch data
# This import is delayed to avoid circular imports
_SketchScene = None

def _get_sketch_scene_class():
    """Lazily import SketchScene to avoid circular imports.
    
    CRITICAL: Import MUST happen after QApplication exists because
    some Qt operations fail without an app. We ensure QApp exists
    before importing.
    """
    global _SketchScene
    if _SketchScene is None:
        _ensure_qapp()
        # The scene lives in the editor package; only the scene module (and
        # the item classes) are imported, not the editor window.
        from .gui.scene import SketchScene
        _SketchScene = SketchScene
    return _SketchScene


def _ensure_qapp():
    """Ensure a QApplication exists (needed for headless rendering).

    Without an application, an offscreen one is created (and kept alive for
    the rest of the process); see ``gui.qtutil.ensure_qapp``.
    """
    try:
        from .gui.qtutil import ensure_qapp
        return ensure_qapp()
    except Exception as e:
        raise RenderError(
            f"Failed to create Qt application for headless rendering: {e}. "
            f"Try setting QT_QPA_PLATFORM=offscreen environment variable."
        ) from e



def _get_scene_bounds(scene, margin=0.05):
    """Get the bounding rect of scene contents with margin."""
    bounds = scene.itemsBoundingRect()
    if bounds.isEmpty():
        bounds = QRectF(0, 0, 100, 100)
    
    # calculate bounds relative to scene width and height
    return bounds.adjusted(
        -margin * bounds.width(),
        -margin * bounds.height(),
        margin * bounds.width(),
        margin * bounds.height()
    )


# =============================================================================
# Core Rendering Functions (shared by editor and headless API)
# =============================================================================

class _Qt5Hairlines:
    """Lines of width 0 in PDFs as Qt 5 writes them, while a scene is painted with Qt 6.

    Qt 5 writes the outline of the line as a filled shape practically without area; Qt 6 writes a
    stroke of width 0, which PDF defines as the thinnest line of the device. Chrome, Edge and other
    viewers show the first as nothing or as a faint line and the second as a black one - around
    every surface drawn with ``linewidth=0``, where no outline was wanted.
    """
    WIDTH = 0.004        # sketch units, what Qt 5 comes to

    def __init__(self, scene):
        self.scene = scene
        self.changed = []

    def __enter__(self):
        for item in self.scene.items() if QT6 else ():
            if not hasattr(item, "pen") or item.pen().widthF() > 0:
                continue
            pen, path = item.pen(), QPainterPath()
            if hasattr(item, "line"):
                path.moveTo(item.line().p1())
                path.lineTo(item.line().p2())
            elif hasattr(item, "polygon"):
                path.addPolygon(item.polygon())
                path.closeSubpath()
            elif hasattr(item, "path"):
                path = item.path()
            else:
                path.addEllipse(item.rect())
            stroker = QPainterPathStroker(pen)
            stroker.setWidth(self.WIDTH)
            outline = QGraphicsPathItem(stroker.createStroke(path))
            outline.setPen(QPen(Qt.PenStyle.NoPen))
            outline.setBrush(pen.brush())
            outline.setTransform(item.sceneTransform())
            outline.setOpacity(item.opacity())
            outline.setVisible(item.isVisible())
            outline.setZValue(item.zValue() + 5e-8)          # between it and the next item (gui.scene.Z_EPS)
            self.scene.addItem(outline)
            item.setPen(QPen(Qt.PenStyle.NoPen))
            self.changed.append((item, pen, outline))

    def __exit__(self, *exc):
        for item, pen, outline in self.changed:
            self.scene.removeItem(outline)
            item.setPen(pen)


def render_scene_to_pdf(scene, filename, margin=0.05):
    """
    Render a QGraphicsScene to vector PDF.
    
    Args:
        scene: QGraphicsScene instance
        filename: Output PDF path
        margin: Border margin in scene units
    """
    bounds = _get_scene_bounds(scene, margin)
    
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(filename)
    
    # Set page size to match content bounds (convert scene units to millimeters)
    # Scene units are roughly points, 1 point = 0.3528 mm
    width_mm = bounds.width() * 0.3528
    height_mm = bounds.height() * 0.3528
    page_size = QPageSize(QSizeF(width_mm, height_mm), QPageSize.Unit.Millimeter)
    printer.setPageSize(page_size)
    
    # Handle different PyQt5 signatures for setPageMargins
    try:
        from .gui.qt import QPageLayout
        printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    except (TypeError, ImportError):
        # Fallback for older PyQt5 versions
        printer.setPageMargins(0, 0, 0, 0, QPrinter.Unit.Millimeter)
    
    painter = QPainter(printer)
    if not painter.isActive():
        raise RenderError(
            f"Failed to create PDF painter for '{filename}'. "
            f"Check that the path is writable and not in use."
        )
    
    # The page in device pixels. Not printer.pageRect(): Qt 5 rounds there, Qt 6 cuts off, and
    # the drawing would get another size (by up to one pixel of 1/1200 inch).
    points = printer.pageLayout().pageSize().sizePoints()
    k = printer.resolution() / 72.0
    page_rect = QRectF(0, 0, int(points.width() * k + 0.5), int(points.height() * k + 0.5))
    
    # Apply Y-flip transformation to match editor view orientation
    painter.translate(0, page_rect.height())
    painter.scale(1, -1)
    
    # Define target rectangle (full page) and render
    target_rect = QRectF(0, 0, page_rect.width(), page_rect.height())
    with _Qt5Hairlines(scene):
        scene.render(painter, target_rect, bounds)
    painter.end()


def _save_with_pillow(image, filename):
    """Fallback for formats this Qt cannot write (a Qt build without the JPEG
    plugin): encode as PNG in memory and let Pillow (a matplotlib dependency)
    write the file. Returns True on success."""
    try:
        from io import BytesIO
        from PIL import Image
        from .gui.qt import QBuffer, QByteArray, QIODevice
    except ImportError:
        return False
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = image.save(buf, "PNG")
    buf.close()
    if not ok:
        return False
    try:
        with Image.open(BytesIO(bytes(data))) as im:
            im.convert("RGB").save(filename, quality=95)
        return True
    except (OSError, ValueError):
        return False


def render_scene_to_image(scene, filename, dpi=300, margin=0.05):
    """
    Render a QGraphicsScene to raster image (PNG, JPG).
    
    Args:
        scene: QGraphicsScene instance
        filename: Output image path
        dpi: Dots per inch for output resolution
        margin: Border margin in scene units
    """
    bounds = _get_scene_bounds(scene, margin)
    
    # Calculate pixel dimensions from scene size and DPI
    # Assuming scene units are roughly points (1/72 inch)
    scale = dpi / 72.0
    width = int(bounds.width() * scale)
    height = int(bounds.height() * scale)
    
    # Ensure minimum size
    width = max(width, 1)
    height = max(height, 1)
    
    # Create image with white background
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    
    # Apply Y-flip transformation to match editor view orientation
    painter.translate(0, height)
    painter.scale(1, -1)
    
    # Define target rectangle (full image)
    target_rect = QRectF(0, 0, width, height)
    
    # Render scene - let Qt handle the mapping from source to target
    scene.render(painter, target_rect, bounds)
    painter.end()
    
    if not image.save(filename) and not _save_with_pillow(image, filename):
        raise RenderError(
            f"Failed to save image to '{filename}'. "
            f"Check that the path is writable and the format is supported."
        )


def render_scene_to_svg(scene, filename, margin=0.05):
    """
    Render a QGraphicsScene to vector SVG.
    
    Args:
        scene: QGraphicsScene instance
        filename: Output SVG path
        margin: Border margin in scene units
    """
    bounds = _get_scene_bounds(scene, margin)
    
    generator = QSvgGenerator()
    generator.setFileName(filename)
    generator.setSize(bounds.size().toSize())
    generator.setViewBox(QRectF(0, 0, bounds.width(), bounds.height()))
    generator.setTitle("MechanicsSketches Export")
    
    painter = QPainter(generator)
    
    # Apply Y-flip transformation to match editor view orientation
    painter.translate(0, bounds.height())
    painter.scale(1, -1)
    
    # Define target rectangle (full SVG)
    target_rect = QRectF(0, 0, bounds.width(), bounds.height())
    
    # Render scene - let Qt handle the mapping from source to target
    scene.render(painter, target_rect, bounds)
    painter.end()


def render_scene(scene, filename, dpi=300, margin=0.05):
    """
    Unified export function - determines format from filename extension.
    
    This is the main function called by both:
    - The editor's Export dialog
    - The headless render() API (after creating a scene)
    
    Args:
        scene: QGraphicsScene instance (e.g., SketchScene)
        filename: Output path. Format determined by extension:
                  - .pdf → Vector PDF
                  - .png/.jpg/.jpeg → Raster image at specified DPI
                  - .svg → Vector SVG
        dpi: Dots per inch for raster output (default 300)
        margin: Border margin in scene units (default 10)
    
    Raises:
        ValueError: If file extension is not supported
    """
    ext = os.path.splitext(filename)[1].lower()
    
    if ext == '.pdf':
        render_scene_to_pdf(scene, filename, margin)
    elif ext in ['.png', '.jpg', '.jpeg']:
        render_scene_to_image(scene, filename, dpi, margin)
    elif ext == '.svg':
        render_scene_to_svg(scene, filename, margin)
    else:
        raise ValueError(
            f"Unsupported export format: '{ext}'. "
            f"Supported formats: .pdf, .png, .jpg, .svg"
        )


# =============================================================================
# Public API for Headless Rendering
# =============================================================================

def render(sketch, filename=None, dpi=300, margin=0.05, figsize=None):
    """
    Render a sketch dictionary to file without opening a GUI.

    This creates a temporary SketchScene, loads the sketch, and uses
    the same render_scene() function as the editor for consistent output.

    Args:
        sketch: Sketch dictionary from base.create_sketch()
        filename: Output path. Format determined by extension:
                  - .pdf → Vector PDF
                  - .png/.jpg/.jpeg → Raster image
                  - .svg → Vector SVG
                  If None, raises ValueError
        dpi: Dots per inch for raster output (default 300)
        margin: Border margin as a fraction of the content size (default 0.05)
        figsize: Ignored. Accepted only so that scripts written for the
                 matplotlib renderer (and scripts exported by editor
                 versions <= 1.4, which wrote ``render(sketch, figsize=...)``)
                 keep working; the page size follows the content.

    Returns:
        None (saves to file)

    Raises:
        ValueError: If filename is None or format not supported
        RenderError: If rendering or writing the file fails

    Example:
        from MechanicsSketches import render, create_sketch, add_beam

        sketch = create_sketch("Test")
        add_beam(sketch, 0, 0, 10, 0)

        render(sketch, "output.pdf")   # Vector PDF
        render(sketch, "output.png")   # Raster PNG
    """
    if filename is None:
        raise ValueError("filename is required for qt_render()")
    
    # Check Qt is available
    _check_qt()
    
    # Ensure QApplication exists
    _ensure_qapp()
    
    # Create a temporary scene and load the sketch
    SketchScene = _get_sketch_scene_class()
    scene = SketchScene(None)
    scene.load_sketch(sketch)
    
    # Use the shared rendering function
    try:
        render_scene(scene, filename, dpi, margin)
    except RenderError:
        raise  # Re-raise our own errors as-is
    except Exception as e:
        raise RenderError(f"Rendering failed: {e}") from e
    
    # Validate output file was created
    if not os.path.exists(filename):
        raise RenderError(f"Output file was not created: '{filename}'")
    
    file_size = os.path.getsize(filename)
    if file_size == 0:
        raise RenderError(f"Output file is empty: '{filename}'")
    
    print(f"Exported to {filename} ({file_size} bytes)")
