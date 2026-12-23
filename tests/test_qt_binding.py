# -*- coding: utf-8 -*-
"""gui/qt.py chooses the binding, and a sketch looks the same whichever it is.

The numbers in the drawing tests are those of Qt 5 (PyQt5 5.15): the figures drawn so far. Under
PySide6 they hold only because the renderer makes up for what Qt 6 does differently.
"""
import os
import pathlib
import re
import subprocess
import sys
import zlib

import pytest

from gui_helpers import APP, gui_guard  # noqa: F401

from MechanicsSketches import base, qt_renderer
from MechanicsSketches.gui import qt, textrender
from MechanicsSketches.gui.items import GText
from MechanicsSketches.gui.scene import SketchScene

PACKAGE = pathlib.Path(__file__).resolve().parent.parent


# =============================================================================
# the choice
# =============================================================================

WORKING = {
    "PyQt5": "def qVersion(): return '5.15.2'\nPYQT_VERSION_STR = '5.15.11'\npyqtSignal = pyqtSlot = object()\n",
    "PySide6": "def qVersion(): return '6.12.1'\n__version__ = '6.12.1'\nSignal = Slot = object()\n"}
BROKEN = "raise ImportError('DLL load failed while importing QtCore')\n"


def choice(tmp_path, pyqt5, pyside6, env="", before=""):
    """(binding, stderr) a fresh process takes when the two packages are as given."""
    for name, code in (("PyQt5", pyqt5), ("PySide6", pyside6)):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "__init__.py").write_text("")
        (folder / "QtCore.py").write_text(code)
    r = subprocess.run(
        [sys.executable, "-c", f"{before}\nfrom MechanicsSketches.gui import qt\nprint(qt.API)"],
        capture_output=True, text=True, cwd=tmp_path, timeout=120,
        env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), str(PACKAGE.parent)]),
                 MECHANICSSKETCHES_QT=env))
    return r.stdout.strip(), r.stderr


@pytest.mark.parametrize("pyqt5, pyside6, env, before, expected", [
    (WORKING["PyQt5"], WORKING["PySide6"], "", "", "PyQt5"),           # scripts stay with Qt 5
    (WORKING["PyQt5"], BROKEN, "", "", "PyQt5"),                       # Anaconda with a broken PySide6
    (BROKEN, WORKING["PySide6"], "", "", "PySide6"),
    (WORKING["PyQt5"], WORKING["PySide6"], "PySide6", "", "PySide6"),
    (WORKING["PyQt5"], WORKING["PySide6"], "pyqt5", "", "PyQt5"),
    (WORKING["PyQt5"], WORKING["PySide6"], "", "import PySide6.QtCore", "PySide6"),     # loaded already
])
def test_choice(tmp_path, pyqt5, pyside6, env, before, expected):
    api, err = choice(tmp_path, pyqt5, pyside6, env, before)
    assert api == expected, err


@pytest.mark.parametrize("pyqt5, pyside6, env, message", [
    (WORKING["PyQt5"], BROKEN, "pyside6", "PySide6: DLL load failed"),       # asked for: no other one instead
    (WORKING["PyQt5"], WORKING["PySide6"], "pyqt6", "MECHANICSSKETCHES_QT='pyqt6': use one of pyqt5, pyside6"),
    (BROKEN, BROKEN, "", "no working Qt binding"),
])
def test_no_choice(tmp_path, pyqt5, pyside6, env, message):
    api, err = choice(tmp_path, pyqt5, pyside6, env)
    assert api == "" and "ImportError" in err and message in err


def test_only_one_module_imports_a_binding():
    direct = re.compile(r"^\s*(from|import)\s+(PyQt5|PyQt6|PySide2|PySide6|sip|shiboken6)\b", re.M)
    files = [f for f in PACKAGE.rglob("*.py") if "installer" not in f.parts]
    found = [str(f.relative_to(PACKAGE)) for f in files if direct.search(f.read_text(encoding="utf-8"))]
    # render_fingerprints.py also reads old releases, which have no gui/qt.py
    assert [f for f in found if f != os.path.join("tests", "render_fingerprints.py")] == []


def test_names():
    assert qt.QPainter is qt.QtGui.QPainter
    with pytest.raises(ImportError):
        exec("from MechanicsSketches.gui.qt import QNoSuchClass", {})


# =============================================================================
# the drawings
# =============================================================================

def pdf_operators(objects, path):
    """The operators that paint paths in the PDF of a sketch, in their order, and the page's content."""
    sketch = base.create_sketch("t")
    sketch["objects"] = objects
    scene = SketchScene()
    scene.load_sketch(sketch)
    qt_renderer.render_scene(scene, str(path))
    streams = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", path.read_bytes(), re.S):
        try:
            streams.append(zlib.decompress(m.group(1)))
        except zlib.error:
            pass
    page = next(s for s in streams if s.startswith(b"/GSa gs"))
    return [op.decode() for op in re.findall(rb"(?:^|\s)(f\*?|F|S|s|B\*?|b\*?)(?=\s)", page)], page


times = pytest.mark.skipif(textrender.get_math_font() != "Times New Roman",
                           reason="the numbers are those of Times New Roman")


@times
@pytest.mark.parametrize("text, width, height", [("Kraft Fg", 692, 238), ("a\nb\nc", 108, 698)])
def test_size_and_baseline_of_a_plain_label(text, width, height):
    """The line height is the font size. Qt 6 leaves out the font's line gap: labels 4 % too large."""
    label = GText(base.make_text(0, 0, text, fontsize=height / 10, render_mode="qt"))
    rect = label.boundingRect()
    assert (rect.width(), rect.height()) == pytest.approx((width / 10, height / 10))
    layout = label.childItems()[0].document().firstBlock().layout()
    assert layout.position().y() + layout.lineAt(0).ascent() == pytest.approx(183)


def test_plain_label_is_black_on_a_dark_desktop():
    palette = APP.palette()
    try:
        dark = qt.QPalette(palette)
        dark.setColor(qt.QPalette.ColorRole.Text, qt.QColor("white"))
        APP.setPalette(dark)
        label = GText(base.make_text(0, 0, "Kraft", render_mode="qt"))
        assert label.childItems()[0].defaultTextColor() == qt.QColor("black")
    finally:
        APP.setPalette(palette)


def test_typeset_label_has_no_frame_in_a_pdf(tmp_path):
    """Qt 6.11 and 6.12 stroke what SVGs only fill: a black box around every larger label in a PDF."""
    ops, _page = pdf_operators([base.make_text(0, 0, "Lager", fontsize=60, render_mode="mpl_mathtext")],
                               tmp_path / "label.pdf")
    assert ops == ["f"] * 5


def test_surface_without_outline_has_none_in_a_pdf(tmp_path):
    """linewidth=0: Qt 6 writes a stroke of width 0, which browsers show as a black line."""
    sketch = [base.make_polygon([[0, 0], [90, 0], [90, 50]], linewidth=0, facecolor="lightgray"),
              base.make_circle(150, 20, 20, linewidth=0), base.make_line(0, 60, 90, 60, linewidth=0),
              base.make_arc(150, 80, 30, 30, 0, 90, linewidth=0)]
    ops, _page = pdf_operators(sketch, tmp_path / "surface.pdf")
    assert [op.strip("*") for op in ops] == ["f"] * 6    # two surfaces, four outlines without area


def test_zero_width_lines_are_restored_after_the_export(tmp_path):
    scene = SketchScene()
    scene.load_sketch({"objects": [base.make_line(0, 0, 90, 50, linewidth=0)]})
    qt_renderer.render_scene(scene, str(tmp_path / "a.pdf"))
    (item,) = scene.items()
    assert item.pen().style() == qt.Qt.PenStyle.SolidLine and item.pen().widthF() == 0


def test_page_size_in_pixels_is_rounded(tmp_path):
    """Qt 6 cuts 66.67 to 66 pixels; the drawing would shrink by 1.5 % (of a page 4 pt wide)."""
    _ops, page = pdf_operators([base.make_circle(0, 0, 1.5, linewidth=0.3)], tmp_path / "small.pdf")
    assert re.search(rb"\b67 67 l\b", page), page[:300]
