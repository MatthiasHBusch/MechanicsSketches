"""The MCP server's process must not load Qt or matplotlib, and must print nothing on stdout.

``python -m MechanicsSketches.mcp_server`` imports the package first. Before the
renderers became lazy (``__init__.py``), that import loaded matplotlib and Qt
and created an offscreen QApplication - in the MCP server, and in the editor
(where ``app.main`` then found that offscreen application). These tests run a
fresh interpreter each, with the environment set explicitly.
"""
import json
import os
import subprocess
import sys

import pytest

PKG_PARENT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_python(code, tmp_path, timeout=120):
    env = dict(os.environ)
    env["PYTHONPATH"] = PKG_PARENT
    env["MECHANICSSKETCHES_HOME"] = str(tmp_path / "home")
    env.pop("QT_QPA_PLATFORM", None)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                          cwd=str(tmp_path), timeout=timeout)


HEAVY = ("PyQt5", "PySide6", "shiboken6", "matplotlib")
PROBE = ("import sys, json\n"
         "heavy = sorted({m.split('.')[0] for m in sys.modules if m.split('.')[0] in %r})\n"
         "sys.stderr.write('HEAVY=' + json.dumps(heavy) + '\\n')\n" % (HEAVY,))


@pytest.mark.parametrize("module", ["MechanicsSketches", "MechanicsSketches.platform_util",
                                    "MechanicsSketches.document", "MechanicsSketches.codegen",
                                    "MechanicsSketches.agent_common", "MechanicsSketches.agent_bridge",
                                    "MechanicsSketches.mcp_server"])
def test_package_import_loads_no_gui_stack(module, tmp_path):
    r = run_python(f"import {module}\n" + PROBE, tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
    heavy = json.loads(r.stderr.split("HEAVY=")[1].splitlines()[0])
    assert heavy == [], f"importing {module} loaded {heavy}"


def test_renderers_still_reachable(tmp_path):
    """Attribute access, ``from ... import`` and the star import still give the renderers."""
    code = ("import MechanicsSketches as ms\n"
            "assert callable(ms.render) and callable(ms.mpl_render)\n"
            "assert issubclass(ms.RenderError, Exception)\n"
            "from MechanicsSketches import render, RenderError, mpl_render, qt_renderer, renderer\n"
            "ns = {}\n"
            "exec('from MechanicsSketches import *', ns)\n"
            "missing = [n for n in ('render', 'mpl_render', 'RenderError', 'create_sketch', 'add_beam',\n"
            "                       'SketchDocument', 'to_python', 'registry') if n not in ns]\n"
            "assert not missing, missing\n"
            "print('ok')\n")
    r = run_python(code, tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


def test_scripts_cannot_render_even_with_lazy_renderers(tmp_path):
    """codegen neutralises render() also through `from MechanicsSketches.qt_renderer import render` in a fresh
    process, where the renderers are not loaded yet (its probe of the package's render loads them first)."""
    code = ("import os\n"
            "from MechanicsSketches import codegen\n"
            "src = ('from MechanicsSketches.qt_renderer import render\\n'\n"
            "       'import MechanicsSketches as ms\\n'\n"
            "       'sketch = create_sketch(\"a\")\\nadd_hinge(sketch, 0, 0)\\n'\n"
            "       'render(sketch, \"a.pdf\")\\nms.render(sketch, \"b.pdf\")\\nmpl_render(sketch, filename=\"c.png\")\\n')\n"
            "codegen.from_python(src)\n"
            "print(sorted(f for f in os.listdir('.') if f[0] in 'abc'))\n")
    r = run_python(code, tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "[]"


def test_unknown_attribute_still_raises(tmp_path):
    r = run_python("import MechanicsSketches as ms\n"
                   "try:\n    ms.no_such_name\nexcept AttributeError as e:\n    print('AttributeError', e)\n",
                   tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("AttributeError") and "no_such_name" in r.stdout
