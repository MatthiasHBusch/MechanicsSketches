# -*- coding: utf-8 -*-
"""The editor as a program and as a module: ``python -m MechanicsSketches.app
--smoke-test``, the compatibility module ``editor``, no QApplication at
import, labels without LaTeX/Typst on the PATH."""
import json
import os
import subprocess
import sys
import textwrap

import pytest

from gui_helpers import HOME, gui_guard  # noqa: F401

TESTS = os.path.dirname(os.path.abspath(__file__))
PKG_PARENT = os.path.dirname(os.path.dirname(TESTS))


def _env(**extra):
    env = dict(os.environ)
    env["PYTHONPATH"] = PKG_PARENT
    env["MECHANICSSKETCHES_HOME"] = HOME
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("QT_QPA_PLATFORM", None)
    env.update(extra)
    return env


def _run(code, timeout=180, **env):
    p = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], capture_output=True,
                       text=True, env=_env(**env), timeout=timeout, cwd=HOME)
    assert p.returncode == 0, p.stdout + p.stderr
    return p


@pytest.mark.parametrize("ext", [".pdf", ".png", ".svg"])
def test_smoke_test(tmp_path, ext):
    from MechanicsSketches.document import SketchDocument
    doc = SketchDocument(name="Rauch")
    doc.add("beam", {"ax": 0, "ay": 0, "bx": 100, "by": 0, "scale_factor": 13.5})
    doc.add("force", {"cx": 50, "cy": 0, "scale_factor": 13.5, "annotation": "F"})
    src = doc.save(str(tmp_path / "rauch.msketch"))
    out = str(tmp_path / ("rauch" + ext))
    p = subprocess.run([sys.executable, "-m", "MechanicsSketches.app", src, "--smoke-test", out],
                       capture_output=True, text=True, env=_env(), timeout=180, cwd=str(tmp_path))
    assert p.returncode == 0, p.stdout + p.stderr
    assert os.path.getsize(out) > 500
    assert "QPainter" not in p.stderr and "Warning" not in p.stderr, p.stderr


def test_smoke_test_python_and_errors(tmp_path):
    py = tmp_path / "s.py"
    py.write_text("from MechanicsSketches import *\nsketch = create_sketch('p')\n"
                  "add_hinge(sketch, 0, 0)\nrender(sketch, 's.pdf')\n", encoding="utf-8")
    out = str(tmp_path / "p.pdf")
    p = subprocess.run([sys.executable, "-m", "MechanicsSketches.app", str(py), "--smoke-test", out],
                       capture_output=True, text=True, env=_env(), timeout=180, cwd=str(tmp_path))
    assert p.returncode == 0, p.stderr
    assert os.path.getsize(out) > 500 and not os.path.exists(tmp_path / "s.pdf")
    p = subprocess.run([sys.executable, "-m", "MechanicsSketches.app", str(tmp_path / "fehlt.msketch"),
                        "--smoke-test", out], capture_output=True, text=True, env=_env(), timeout=180)
    assert p.returncode != 0 and "fehlt.msketch" in (p.stderr + p.stdout)


def test_imports_create_no_qapplication():
    p = _run("""
        import sys
        import MechanicsSketches
        assert "PyQt5" not in sys.modules and "matplotlib" not in sys.modules, sorted(
            m for m in sys.modules if m.startswith(("PyQt5", "matplotlib")))
        import MechanicsSketches.qt_renderer, MechanicsSketches.editor, MechanicsSketches.gui.mainwindow
        from PyQt5.QtWidgets import QApplication
        assert QApplication.instance() is None
        from MechanicsSketches.editor import SketchScene, MainWindow, COMPONENT_FACTORIES
        from MechanicsSketches import registry
        assert len(COMPONENT_FACTORIES) == len(registry.element_names("component")) >= 51
        from MechanicsSketches import create_sketch, add_beam, render
        s = create_sketch("x")
        add_beam(s, 0, 0, 100, 0, scale_factor=13.5)
        render(s, "lib.png")
        from PyQt5.QtGui import QGuiApplication
        print(QGuiApplication.platformName())
        """)
    assert p.stdout.strip().splitlines()[-1] == "offscreen"
    assert os.path.getsize(os.path.join(HOME, "lib.png")) > 500


def test_editor_compat_module():
    import MechanicsSketches.editor as ed
    from MechanicsSketches import base, elements
    s = base.create_sketch("c")
    elements.add_force(s, 10, 0, scale_factor=13.5)
    b = ed.calculate_sketch_bounds(s)
    assert b[0] < 10 < b[2]
    code = ed.generate_python_script(s)
    assert "add_force(sketch" in code and "figsize" not in code
    assert set(ed.COMPONENT_ADD_FUNCTIONS) == set(ed.COMPONENT_FACTORIES)


def test_exception_in_a_slot_does_not_end_the_editor(tmp_path):
    """PyQt5 aborts the process on an exception that escapes a slot, unless
    sys.excepthook is replaced: the editor installs a hook that logs it and
    shows it in the status bar, so the user keeps the window (and the sketch)."""
    home = str(tmp_path / "home")
    p = subprocess.run([sys.executable, "-c", textwrap.dedent("""
        import os
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from MechanicsSketches import app
        from MechanicsSketches.gui.qtutil import ensure_qapp
        from PyQt5.QtCore import QTimer
        qapp = ensure_qapp()
        path = app.setup_logging()
        shown = []
        app.install_error_handler(status=shown.append)
        def boom():
            raise RuntimeError("slot exploded")
        QTimer.singleShot(0, boom)
        QTimer.singleShot(50, qapp.quit)
        qapp.exec_()
        print("alive", len(shown), shown[0][:60] if shown else "")
        import logging; logging.shutdown()
        print("logged", "slot exploded" in open(path, encoding="utf-8").read())
        """)], capture_output=True, text=True, env=_env(MECHANICSSKETCHES_HOME=home), timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    lines = p.stdout.strip().splitlines()
    assert lines[-2].startswith("alive 1 Internal error: RuntimeError: slot exploded"), p.stdout
    assert lines[-1] == "logged True", p.stdout
    assert os.path.isfile(os.path.join(home, "logs", "editor.log"))


_FONT_PROBE = """
    import json, re, shutil, sys
    if sys.argv[-1] == "with-renderer":
        import MechanicsSketches.renderer      # sets serif Computer Modern globally (as 1.1 did at import)
    from MechanicsSketches.gui.qtutil import ensure_qapp
    ensure_qapp()
    from MechanicsSketches.gui import textrender as t
    out = {"has_latex": bool(shutil.which("latex"))}
    for mode, kw in (("latex", dict(use_latex=True)), ("fallback", dict(use_latex=False, fontset="cm")),
                     ("mathtext", dict(use_latex=False))):
        r = t.render_mpl_svg("Lager $A$", 20, **kw)
        svg = r[0].decode("utf-8", "replace") if r else ""
        out[mode] = [round(r[1], 2), round(r[2], 2), sorted(set(re.findall(r'id="([A-Za-z0-9]+)-', svg)))] \\
            if r else None
    print(json.dumps(out))
    """


@pytest.mark.parametrize("path", ["full", "system32"])
def test_label_fonts_do_not_depend_on_import_order(tmp_path, path):
    """Release 1.1 imported renderer.py with the package (serif Computer Modern for good). With the lazy
    import, "Lager $A$" came out sans-serif (CMSS) unless something had imported renderer.py first."""
    env = {"MPLCONFIGDIR": str(tmp_path / "mpl")}
    if path == "system32":
        env["PATH"] = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    results = []
    for arg in ("plain", "with-renderer"):
        p = subprocess.run([sys.executable, "-c", textwrap.dedent(_FONT_PROBE), arg], capture_output=True,
                           text=True, env=_env(QT_QPA_PLATFORM="offscreen", **env), timeout=180, cwd=HOME)
        assert p.returncode == 0, p.stderr
        results.append(json.loads(p.stdout.strip().splitlines()[-1]))
    assert results[0] == results[1], results
    res = results[0]
    if res["has_latex"]:                    # with LaTeX: serif Computer Modern, as release 1.1 drew it
        assert "CMR17" in res["latex"][2] and not any(f.startswith("CMSS") for f in res["latex"][2]), res
    assert "DejaVuSerif" in res["fallback"][2], res
    assert "DejaVuSans" in res["mathtext"][2], res


def test_labels_without_latex_and_typst(tmp_path):
    """With only System32 on the PATH: $...$ labels fall back to mathtext (Computer Modern)
    instead of showing the dollar signs."""
    system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    p = _run("""
        import json, shutil
        from MechanicsSketches.gui.qtutil import ensure_qapp
        ensure_qapp()
        from MechanicsSketches.gui import textrender as t
        out = {"which_latex": shutil.which("latex"), "which_typst": shutil.which("typst")}
        for mode in ("mpl_latex", "typst"):
            r = t.typeset_svg(mode, "$F_1$", 20, "red")
            out[mode] = None if r is None else [r[1], r[2]]
        print(json.dumps(out))
        """, PATH=system32, MPLCONFIGDIR=str(tmp_path / "mpl"))
    res = json.loads(p.stdout.strip().splitlines()[-1])
    assert res["which_latex"] is None and res["which_typst"] is None
    for mode in ("mpl_latex", "typst"):
        assert res[mode] and res[mode][0] > 5 and res[mode][1] > 5, res
