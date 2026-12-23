"""Typesetting of text labels as SVG (LaTeX, matplotlib mathtext, Typst) with a cache.

Used by :class:`~MechanicsSketches.gui.items.GText`. The output of these
functions IS the look of every label in every exported sketch, so their
behaviour is kept exactly as in library version 1.4 except for the fallbacks:

* ``mpl_latex`` needs a LaTeX installation. If LaTeX fails (not installed, or
  the label is not valid LaTeX) the label is typeset with matplotlib's own
  mathtext in the Computer Modern font set (:func:`render_math_fallback`),
  so ``$F$`` never comes out as literal dollar signs.
* Typst gets colours as ``#rrggbb`` (it rejects CSS names like "black").

Typesetting is slow (a LaTeX run per label), and the editor rebuilds a
component's items on every parameter change, so results are cached by
(engine, text, font size, colour).
"""

import logging
import math
import re
import struct
from collections import OrderedDict
from io import BytesIO

from .qt import (QByteArray, QFontMetricsF, QGuiApplication, QRawFont, QSvgRenderer, QTextBlockFormat,
                 QTextCursor, font_families)

log = logging.getLogger(__name__)

# Font priority for Qt native text rendering
MATH_FONTS = ["CMU Serif", "Computer Modern", "Latin Modern Roman", "STIX Two Text", "Times New Roman"]
_cached_math_font = None

_CACHE_SIZE = 4000
_svg_cache = OrderedDict()   # key -> (QSvgRenderer, width, height) or None (failed)


def _matplotlib():
    try:
        import matplotlib
        from matplotlib.figure import Figure
        return matplotlib, Figure
    except ImportError:
        return None, None


def render_mpl_svg(text, fontsize, color="black", use_latex=True, fontset=None):
    """Typeset ``text`` with matplotlib (LaTeX or mathtext) into SVG.

    Args:
        text: The label, ``$...$`` for math.
        fontsize: Font size in points passed to matplotlib (only the aspect of
            the result matters; the caller scales it to the target height).
        color: Text colour.
        use_latex: True: ``text.usetex`` (needs LaTeX); False: mathtext.
        fontset: Optional ``mathtext.fontset`` (e.g. "cm"); None keeps the
            matplotlib default.

    Returns:
        ``(svg_bytes, width, height)`` or None if typesetting failed.
    """
    matplotlib, Figure = _matplotlib()
    if matplotlib is None:
        return None
    try:
        # The fonts are set here, not left to the global matplotlib state: release 1.4 imported
        # renderer.py with the package, which set serif Computer Modern for good; since the
        # import is lazy, "Lager $A$" came out in a sans-serif font unless something had
        # imported renderer.py first. LaTeX: exactly what renderer.py sets. The Computer Modern
        # fallback without LaTeX (fontset "cm"): serif text, DejaVu Serif (ships with
        # matplotlib, has the umlauts). render_mode "mpl_mathtext": DejaVu Sans, what 1.4 drew
        # (its global "Computer Modern Roman" is no TrueType font and fell back to it).
        if use_latex:
            rc = {"text.usetex": True, "font.family": "serif", "font.serif": ["Computer Modern Roman"]}
        elif fontset == "cm":
            rc = {"text.usetex": False, "font.family": "serif", "font.serif": ["DejaVu Serif"]}
        else:
            rc = {"text.usetex": False, "font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"]}
        if fontset:
            rc["mathtext.fontset"] = fontset
        with matplotlib.rc_context(rc):
            # A bare Figure (no pyplot): no GUI backend, no global figure list.
            fig = Figure(facecolor="none", edgecolor="none")
            fig.text(0, 0, text, color=color, fontsize=fontsize)
            buf = BytesIO()
            fig.savefig(buf, format="svg", transparent=True, bbox_inches="tight", pad_inches=0.05)
        svg_data = buf.getvalue()
        # viewBoxF keeps float precision (defaultSize() truncates and can clip text)
        renderer = QSvgRenderer(QByteArray(svg_data))
        if not renderer.isValid():
            return None
        box = renderer.viewBoxF()
        return svg_data, box.width(), box.height()
    except Exception as exc:  # noqa: BLE001 - any failure means "use the fallback"
        log.info("matplotlib could not typeset %r (usetex=%s): %s", text, use_latex, exc)
        return None


def _hex_color(color):
    from .qt import QColor
    c = QColor(str(color))
    return c.name() if c.isValid() else "#000000"


def render_typst(text, fontsize, color="black"):
    """Typeset ``text`` with the ``typst`` command line tool into SVG.

    Returns:
        ``(svg_bytes, width, height)`` or None (typst missing or failed).
    """
    import os
    import subprocess
    import tempfile
    typ_path = svg_path = None
    try:
        # typst rejects CSS colour names in rgb(): pass #rrggbb; no page fill
        typ_content = (f'#set page(width: auto, height: auto, margin: 2pt, fill: none)\n'
                       f'#set text(size: {fontsize}pt, fill: rgb("{_hex_color(color)}"))\n{text}')
        with tempfile.NamedTemporaryFile(mode="w", suffix=".typ", delete=False,
                                         encoding="utf-8") as f:
            f.write(typ_content)
            typ_path = f.name
        svg_path = typ_path[:-4] + ".svg"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(["typst", "compile", "--format", "svg", typ_path, svg_path],
                                capture_output=True, text=True, timeout=10, creationflags=flags)
        if result.returncode != 0:
            log.info("typst failed for %r: %s", text, result.stderr.strip())
            return None
        with open(svg_path, "rb") as f:
            svg_data = f.read()
        # Typst draws glyphs as <symbol>s referenced by <use>; Qt's SVG Tiny
        # renderer ignores <symbol>, so the glyphs become plain groups.
        svg_data = re.sub(rb"<symbol\b([^>]*?)\s*overflow=\"visible\"", rb"<g\1", svg_data)
        svg_data = svg_data.replace(b"<symbol", b"<g").replace(b"</symbol>", b"</g>")
        renderer = QSvgRenderer(QByteArray(svg_data))
        if not renderer.isValid():
            return None
        box = renderer.viewBoxF()
        return svg_data, box.width(), box.height()
    except FileNotFoundError:
        log.info("typst is not installed")
        return None
    except Exception as exc:  # noqa: BLE001
        log.info("typst could not typeset %r: %s", text, exc)
        return None
    finally:
        for p in (typ_path, svg_path):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass


def get_math_font():
    """The best available serif font for Qt-rendered text (cached)."""
    global _cached_math_font
    if _cached_math_font is not None:
        return _cached_math_font
    available = font_families()
    for font_name in MATH_FONTS:
        if font_name in available:
            _cached_math_font = font_name
            return font_name
    _cached_math_font = ""
    return ""


#: Pixel size plain labels are laid out in (GText then scales them down).
QT_TEXT_PX = 200
#: (ascent, descent, line gap) of Times New Roman at that size on a Windows display: Windows takes
#: them from a table of its own (VDMX) there, which the general rule below does not know.
_TIMES_ON_WINDOWS = (180, 45, 8)


def _qt5_line(font):
    """(ascent, descent, line gap) of a font in the whole pixels Qt 5 works with, or None.

    Qt 5 asks Windows on a real display and FreeType on the offscreen platform; both derive the
    numbers from the tables "hhea" and "OS/2" of the font file, each with its own rounding.
    """
    windows = QGuiApplication.platformName() == "windows"
    if windows and font.family() == "Times New Roman" and font.pixelSize() == QT_TEXT_PX:
        return _TIMES_ON_WINDOWS
    raw = QRawFont.fromFont(font)
    hhea, os2 = bytes(raw.fontTable("hhea")), bytes(raw.fontTable("OS/2"))
    if len(hhea) < 10 or len(os2) < 78:
        return None
    k = font.pixelSize() / raw.unitsPerEm()
    ascent, descent, gap = struct.unpack(">hhh", hhea[4:10])
    if windows:
        up, down = struct.unpack(">HH", os2[74:78])
        gap -= up + down - (ascent - descent)
        return tuple(max(0, math.floor(k * v + 0.5)) for v in (up, down, gap))
    up, down = math.ceil(k * ascent), math.ceil(-k * descent)
    return up, down, math.floor(k * (ascent - descent + gap) + 0.5) - up - down


def use_qt5_lines(item):
    """Give the lines of a QGraphicsTextItem under Qt 6 the height they have under Qt 5.

    The line height of a plain label is its font size in the sketch, and Qt 6 measures lines without
    the font's line gap: Times New Roman of 200 pixels is 230 high in Qt 5 and 221 in Qt 6. Every
    plain label would come out 4 % larger and a little higher than in the sketches drawn so far.
    """
    line = _qt5_line(item.font())
    if line is None:
        return
    now = QFontMetricsF(item.font())
    missing = line[0] + line[1] + max(line[2], 0) - math.ceil(now.height() + max(now.leading(), 0))
    block = QTextBlockFormat()
    block.setLineHeight(missing, QTextBlockFormat.LineHeightTypes.LineDistanceHeight.value)
    cursor = QTextCursor(item.document())
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.mergeBlockFormat(block)
    # the same border around the text, but the baseline as far down as in Qt 5
    frame = item.document().rootFrame()
    border, lower = frame.frameFormat(), line[0] - now.ascent()
    border.setTopMargin(border.topMargin() + lower)
    border.setBottomMargin(border.bottomMargin() - lower)
    frame.setFrameFormat(border)


def _typeset(mode, text, fontsize, color):
    if mode == "mpl_latex":
        result = render_mpl_svg(text, fontsize, color, use_latex=True)
        if result is None:
            # no working LaTeX: matplotlib's own mathtext in Computer Modern
            result = render_mpl_svg(text, fontsize, color, use_latex=False, fontset="cm")
        return result
    if mode == "mpl_mathtext":
        return render_mpl_svg(text, fontsize, color, use_latex=False)
    if mode == "typst":
        result = render_typst(text, fontsize, color)
        if result is None and "$" in str(text):
            # no Typst: simple math ($F_1$) reads the same in mathtext
            result = render_mpl_svg(text, fontsize, color, use_latex=False, fontset="cm")
        return result
    return None


def typeset_svg(mode, text, fontsize, color):
    """Cached typesetting for a label.

    Args:
        mode: "mpl_latex", "mpl_mathtext" or "typst".
        text, fontsize, color: As stored in the text object.

    Returns:
        ``(QSvgRenderer, width, height)`` - the renderer may be shared by
        several items - or None if the engine failed (the caller then draws
        the text with Qt).
    """
    key = (mode, str(text), float(fontsize), str(color))
    if key in _svg_cache:
        _svg_cache.move_to_end(key)
        return _svg_cache[key]
    result = _typeset(mode, text, fontsize, color)
    entry = None
    if result:
        svg_data, w, h = result
        # Glyphs are filled, not stroked. Qt 6.11 and 6.12 stroke them all the same in PDFs - also
        # matplotlib's invisible page background, a black frame around the label - unless the
        # inherited line width is 0. (Elements that have a stroke state its width themselves.)
        svg_data = svg_data.replace(b"<svg ", b'<svg stroke-width="0" ', 1)
        entry = (QSvgRenderer(QByteArray(svg_data)), w, h)
    _svg_cache[key] = entry
    while len(_svg_cache) > _CACHE_SIZE:
        _svg_cache.popitem(last=False)
    return entry


def clear_cache():
    """Forget all typeset labels (e.g. after installing LaTeX)."""
    _svg_cache.clear()
