# -*- coding: utf-8 -*-
"""The matplotlib renderer keeps LaTeX to itself and works without LaTeX."""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PARENT)

SCRIPT = r"""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
before = matplotlib.rcParams["text.usetex"]
from MechanicsSketches import *          # loads the renderer (as the old scripts do)
from MechanicsSketches import renderer
sketch = create_sketch("t")
add_beam(sketch, 0, 0, 300, 0, scale_factor=13.5)
add_force(sketch, 150, 5.4, scale_factor=13.5, annotation="$F_1$")
add_text(sketch, 150, -40, r"Länge $\ell$", fontsize=20)
out = sys.argv[1]
mpl_render(sketch, figsize=(4, 2), filename=out, dpi=60)
import matplotlib.pyplot as plt
fig, ax = plt.subplots()                 # a figure of the user, after mpl_render
ax.set_title("x = $a_1$")
fig.savefig(out + ".user.png")
print(json.dumps({"before": before, "after": matplotlib.rcParams["text.usetex"],
                  "latex": renderer.latex_available(), "size": os.path.getsize(out)}))
"""


def _run(tmp_path, path_env):
    env = dict(os.environ, PYTHONPATH=PARENT, PATH=path_env,
               MPLCONFIGDIR=str(tmp_path / "mpl"), PYTHONDONTWRITEBYTECODE="1")
    out = tmp_path / "s.png"
    proc = subprocess.run([sys.executable, "-c", SCRIPT, str(out)], env=env, cwd=str(tmp_path),
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_import_does_not_switch_user_figures_to_latex(tmp_path):
    res = _run(tmp_path, os.environ.get("PATH", ""))
    assert res["before"] is False and res["after"] is False
    assert res["size"] > 0


def test_works_without_latex(tmp_path):
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep)
                           if p and not shutil.which("latex", path=p))
    res = _run(tmp_path, path)
    assert res["latex"] is False and res["size"] > 0


def test_text_settings():
    from MechanicsSketches import renderer
    assert renderer.text_rc(True) == {"text.usetex": True, "font.family": "serif",
                                      "font.serif": ["Computer Modern Roman"]}
    assert renderer.text_rc(False)["text.usetex"] is False


def test_mathtext_render_in_process(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    from MechanicsSketches import add_text, create_sketch, renderer
    sketch = create_sketch("t")
    add_text(sketch, 0, 0, r"$\sigma_x$", fontsize=20)
    out = tmp_path / "m.png"
    renderer.mpl_render(sketch, figsize=(2, 1), filename=str(out), dpi=50, usetex=False)
    assert out.stat().st_size > 0
    assert matplotlib.rcParams["text.usetex"] is False
