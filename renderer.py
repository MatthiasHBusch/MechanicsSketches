"""Matplotlib renderer (the original renderer, kept for old scripts).

``mpl_render`` draws a sketch with matplotlib. Line widths (``lw``) are taken
as points and text sizes (``fontsize``) as points, so the look depends on
``figsize`` (the Qt renderer ``render`` scales everything with the drawing).

Text is typeset with LaTeX (Computer Modern) when a ``latex`` executable is
found, exactly as before 1.5; without LaTeX the renderer falls back to
matplotlib's mathtext with Computer Modern math, so ``$F_1$`` labels still
work. ``text.usetex`` is set only inside ``mpl_render`` (a
``matplotlib.rc_context``): importing this module no longer switches the
user's own matplotlib figures to LaTeX (before 1.5 it did, and every figure
of the process failed without LaTeX).

One global setting remains on purpose: the serif font family with Computer
Modern Roman first. The editor's text typesetter (``gui/textrender.py``)
reads it when it typesets a LaTeX label for ``render``; without it a label
such as ``"Lager $A$"`` comes out in a sans-serif text font, unlike every
drawing made by ``from MechanicsSketches import *`` scripts so far. Plain
matplotlib text of the user's figures falls back to DejaVu Serif (no
warnings).
"""
import shutil
import warnings

import matplotlib
import matplotlib.pyplot as plt
import matplotlib.patches as patches

#: Global font settings kept from the pre-1.5 import (see the module docstring).
SERIF_RC = {
    "font.family": "serif",
    "font.serif": ["Computer Modern Roman"] + [
        f for f in matplotlib.rcParams["font.serif"] if f != "Computer Modern Roman"],
}
matplotlib.rcParams.update(SERIF_RC)

#: rcParams used while drawing when LaTeX is available (the pre-1.5 global settings).
LATEX_RC = {
    "text.usetex": True,
    "font.family": "serif",
    "font.serif": ["Computer Modern Roman"],
}
#: rcParams used without LaTeX: mathtext with Computer Modern math, DejaVu Serif text.
MATHTEXT_RC = {
    "text.usetex": False,
    "mathtext.fontset": "cm",
    "font.family": "serif",
    "font.serif": ["DejaVu Serif"],     # has the German umlauts (cmr10 has not)
}

# Predefined string linestyles → matplotlib codes (the matplotlib shorthands
# themselves are accepted too, e.g. from files written before 1.2)
_LINESTYLE_MAP = {
    "solid": "-",
    "dashed": "--",
    "dotted": ":",
    "dashdot": "-.",
    "-": "-", "--": "--", ":": ":", "-.": "-.",
}


def latex_available():
    """True if a ``latex`` executable is on the PATH (needed for ``text.usetex``).

    Returns:
        bool.

    Example:
        >>> isinstance(latex_available(), bool)
        True
    """
    return shutil.which("latex") is not None


def text_rc(usetex=None):
    """The rcParams ``mpl_render`` uses for text.

    Args:
        usetex: True = LaTeX settings, False = mathtext settings, None
            (default) = LaTeX if :func:`latex_available`.

    Returns:
        A dict of rcParams (a copy of :data:`LATEX_RC` or :data:`MATHTEXT_RC`).

    Example:
        >>> text_rc(False)["text.usetex"]
        False
    """
    if usetex is None:
        usetex = latex_available()
    return dict(LATEX_RC if usetex else MATHTEXT_RC)


def _mpl_linestyle(linestyle):
    """Convert a sketch linestyle to a matplotlib linestyle value.

    Accepts predefined strings ("solid", "dashed", "dotted", "dashdot")
    or a custom dash pattern tuple/list (on, off, ...), which is converted
    to matplotlib's (offset, (on, off, ...)) form. Works for both patches
    and Line2D.
    """
    if isinstance(linestyle, (tuple, list)):
        return (0, tuple(float(v) for v in linestyle))
    return _LINESTYLE_MAP.get(linestyle, "-")


def _draw_sketch(ax, sketch):
    """Add every primitive of ``sketch`` (recursively through groups) to ``ax``."""

    def _plot_lines(xs, ys, obj):
        """Plot a line/polyline with linestyle support (string or custom dashes)."""
        linestyle = obj.get("linestyle", "solid")
        if isinstance(linestyle, (tuple, list)):
            # Custom dash pattern: pass directly to dashes parameter
            ax.plot(
                xs, ys,
                color=obj.get("edgecolor", "black"),
                linewidth=obj.get("lw", 1.0),
                dashes=[float(v) for v in linestyle],  # Custom pattern
                zorder=obj.get("l", 1)
            )
        else:
            ax.plot(
                xs, ys,
                color=obj.get("edgecolor", "black"),
                linewidth=obj.get("lw", 1.0),
                linestyle=_LINESTYLE_MAP.get(linestyle, "-"),
                zorder=obj.get("l", 1)
            )

    def _draw(obj_list):
        for obj in obj_list:
            # Group
            if "objects" in obj:
                _draw(obj["objects"])
            else:
                if obj["type"] == "line":
                    _plot_lines(obj["x"], obj["y"], obj)
                elif obj["type"] == "polyline":
                    xs = [p[0] for p in obj["points"]]
                    ys = [p[1] for p in obj["points"]]
                    _plot_lines(xs, ys, obj)
                elif obj["type"] == "circle":
                    facecolor = obj.get("facecolor", "white")
                    fill = True if facecolor != "none" else False
                    c = plt.Circle(
                        (obj["x"], obj["y"]),
                        obj["r"],
                        fill=fill,
                        facecolor=facecolor,
                        edgecolor=obj.get("edgecolor", "black"),
                        linewidth=obj.get("lw", 1.0),
                        linestyle=_mpl_linestyle(obj.get("linestyle", "solid")),
                        zorder=obj.get("l", 2)
                    )
                    ax.add_patch(c)
                elif obj["type"] == "ellipse":
                    facecolor = obj.get("facecolor", "white")
                    fill = True if facecolor != "none" else False
                    e = patches.Ellipse(
                        (obj["x"], obj["y"]),
                        2 * obj["rx"],
                        2 * obj["ry"],
                        angle=obj.get("angle", 0.0),
                        fill=fill,
                        facecolor=facecolor,
                        edgecolor=obj.get("edgecolor", "black"),
                        linewidth=obj.get("lw", 1.0),
                        linestyle=_mpl_linestyle(obj.get("linestyle", "solid")),
                        zorder=obj.get("l", 2)
                    )
                    ax.add_patch(e)
                elif obj["type"] == "polygon":
                    facecolor = obj.get("facecolor", "white")
                    fill = True if facecolor != "none" else False
                    poly = plt.Polygon(
                        obj["points"],
                        closed=True,
                        fill=fill,
                        facecolor=facecolor,
                        edgecolor=obj.get("edgecolor", "black"),
                        linewidth=obj.get("lw", 1.0),
                        linestyle=_mpl_linestyle(obj.get("linestyle", "solid")),
                        zorder=obj.get("l", 2)
                    )
                    ax.add_patch(poly)
                elif obj["type"] == "arc":
                    arc = patches.Arc(
                        (obj["x"], obj["y"]),
                        obj["width"],
                        obj["height"],
                        angle=obj.get("angle", 0.0),
                        theta1=obj["theta1"],
                        theta2=obj["theta2"],
                        color=obj.get("edgecolor", "black"),
                        linewidth=obj.get("lw", 1.0),
                        linestyle=_mpl_linestyle(obj.get("linestyle", "solid")),
                        zorder=obj.get("l", 2)
                    )
                    ax.add_patch(arc)
                elif obj["type"] == "text":
                    ax.text(
                        obj["x"],
                        obj["y"],
                        obj["text"],
                        fontsize=obj.get("fontsize", 20),
                        ha=obj.get("ha", "center"),
                        va=obj.get("va", "center"),
                        rotation=obj.get("rotation", 0.0),
                        zorder=obj.get("l", 10),
                        color=obj.get("color", "black")
                    )

    _draw(sketch["objects"])


def _render_once(sketch, figsize, filename, dpi, rc):
    with matplotlib.rc_context(rc):
        fig, ax = plt.subplots(figsize=figsize)
        try:
            _draw_sketch(ax, sketch)
            ax.set_aspect("equal")
            ax.axis("off")
            if filename:
                fig.savefig(filename, dpi=dpi, bbox_inches="tight")
            else:
                plt.show()
        finally:
            if filename:
                plt.close(fig)  # Close to free memory


def mpl_render(sketch, figsize=(5, 5), filename=None, dpi=300, usetex=None):
    """Render a sketch with matplotlib (deprecated; use ``render``, the Qt renderer).

    Text is typeset with LaTeX if it is installed (the look of all versions
    before 1.5) and with matplotlib's mathtext otherwise; if LaTeX is found
    but fails on a label, the drawing is repeated with mathtext and a
    warning names the problem. The text settings are applied only while
    this function runs, so the caller's own matplotlib figures are not
    affected.

    Args:
        sketch: The sketch dict (``create_sketch``).
        figsize: Figure size in inches (default (5, 5)); line widths and
            font sizes are points, so this sets the visual weight.
        filename: Output file (.pdf, .png, .svg ...); None shows a window.
        dpi: Raster resolution (default 300).
        usetex: None (default) = LaTeX if available, True = always LaTeX,
            False = always mathtext.

    Returns:
        None.

    Example:
        >>> mpl_render(sketch, filename="beam.pdf")  # doctest: +SKIP
    """
    rc = text_rc(usetex)
    if not rc["text.usetex"] or not filename:
        _render_once(sketch, figsize, filename, dpi, rc)
        return
    try:
        _render_once(sketch, figsize, filename, dpi, rc)
    except Exception as exc:  # LaTeX installed but broken / a label it cannot typeset
        if usetex:
            raise
        warnings.warn(f"mpl_render: LaTeX failed ({type(exc).__name__}: {str(exc)[:200]}); "
                      f"drawn with mathtext instead", RuntimeWarning, stacklevel=2)
        _render_once(sketch, figsize, filename, dpi, text_rc(False))
