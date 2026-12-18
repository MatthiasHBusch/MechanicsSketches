# -*- coding: utf-8 -*-
"""codegen: lossless sketch <-> Python round trip, script import styles, run_script."""
import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MechanicsSketches import base, elements, registry  # noqa: E402
from MechanicsSketches.codegen import (ScriptError, format_value, from_python,  # noqa: E402
                                       run_script, to_python)
from MechanicsSketches.document import ConflictError, SketchDocument  # noqa: E402
from test_registry import sample_params  # noqa: E402

COMPONENTS = registry.element_names("component")


def varied_params(spec):
    """A valid, non-default value for every optional parameter."""
    p = sample_params(spec)
    for ps in spec.params:
        if ps.required:
            continue
        d, k = ps.default, ps.kind
        if k == "float":
            v = (1.0 if d is None else float(d)) * 1.5 + 0.25
            if ps.max is not None and v > ps.max:
                v = 0.5 * ((ps.min or 0) + ps.max)
        elif k == "int":
            v = (2 if d is None else d) + 1
        elif k == "bool":
            v = not d
        elif k == "choice":
            v = ps.choices[-1] if d != ps.choices[-1] else ps.choices[0]
        elif k == "text":
            v = r"$\alpha_1$"
        elif k == "str":
            v = "x"
        elif k == "color":
            v = "#cc0000"
        elif k == "linestyle":
            v = "dashed"
        elif k == "expr":
            v = "0.5 - t"
        else:
            continue
        p[ps.name] = v
    overrides = {
        "cross_section": dict(shape="T", b=60.0, h=80.0, t=8.0, tf=10.0),
        "rigid_corner": dict(corner_angle=120.0),
        "torsion_spring_support": dict(turns=2.5),
        "pendulum_support": dict(ground="a"),
        "spring": dict(linewidth=0.8, layer=6),
    }
    p.update(overrides.get(spec.name, {}))
    return p


def comparable(sketch):
    """JSON form without ids and without automatic component names.

    Components are regenerated from their c_params: a component is defined by
    its parameters (a callable distribution is stored sampled, so the drawing
    of the original call may differ from the stored form by ~1e-4).
    """
    def clean(obj):
        obj = {k: v for k, v in obj.items() if k != "id"}
        if registry.object_kind(obj) == "component":
            obj = json.loads(json.dumps(registry.regenerate(json.loads(json.dumps(obj)))))
            if obj.get("name") == registry.default_name(obj["c_type"], obj["c_params"]):
                obj.pop("name")
        if obj.get("type") == "group":
            obj["objects"] = [clean(o) for o in obj["objects"]]
        return obj
    s = json.loads(json.dumps(sketch))
    return {"name": s.get("name"), "parameters": s.get("parameters", {}),
            "objects": [clean(o) for o in s["objects"]]}


def assert_close(a, b, path="$"):
    if isinstance(a, bool) or isinstance(b, bool):
        assert a is b, path
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9), f"{path}: {a} != {b}"
    elif isinstance(a, dict):
        assert set(a) == set(b), f"{path}: keys {sorted(a)} != {sorted(b)}"
        for k in a:
            assert_close(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            assert_close(x, y, f"{path}[{i}]")
    else:
        assert a == b, f"{path}: {a!r} != {b!r}"


def roundtrip(sketch):
    code = to_python(sketch)
    compile(code, "<generated>", "exec")
    back = from_python(code)
    assert_close(comparable(sketch), comparable(back))
    return code


@pytest.mark.parametrize("c_type", COMPONENTS)
@pytest.mark.parametrize("variant", ["defaults", "varied"])
def test_roundtrip_every_element(c_type, variant):
    spec = registry.get_spec(c_type)
    params = sample_params(spec) if variant == "defaults" else varied_params(spec)
    sketch = base.create_sketch(f"rt {c_type}")
    base.add_to_sketch(sketch, registry.create(c_type, **params))
    code = roundtrip(sketch)
    if variant == "defaults":
        optional = [p.name for p in spec.params if not p.required and
                    p.name not in {n for a in spec.anchors for n in a}]
        assert not any(f"{n}=" in code.split(spec.add_name, 1)[1] for n in optional
                       if n not in params), "defaults must not be written"


def test_roundtrip_mixed_sketch():
    s = base.create_sketch("Gemischt äöü", parameters={"S": 30.0, "note": "x"})
    elements.add_beam(s, 0, 0, 0.1 + 0.2, 0, scale_factor=13.5, name="Träger \"A\"")
    elements.add_distributed_load(s, 150, 0, 300, scale_factor=13.5,
                                  distribution=lambda t: math.sin(math.pi * t))
    elements.add_text(s, 0, 50, r"$\alpha$", fontsize=20, name="lbl")
    elements.add_text(s, 0, 80, "plain", fontsize=12, rotation=30)
    base.add_to_sketch(s, base.make_text(1, 2, "B", fontsize=20, ha="left", render_mode="auto"))
    base.add_to_sketch(s, base.make_line(0, 0, 1, 1, linewidth=0.5, linestyle=[6, 4]))
    base.add_to_sketch(s, base.make_circle(0, 0, 3, facecolor="none", edgecolor="gray"))
    base.add_to_sketch(s, base.make_arc(0, 0, 4, 2, 10, 200, angle=15))
    base.add_to_sketch(s, base.make_polygon([(0, 0), (1, 0), (0, 1)], facecolor="lightgray"))
    base.add_to_sketch(s, base.make_rectangle(0, 0, 2, 1, layer=1))
    base.add_to_sketch(s, base.make_polyline([(0, 0), (1, 1), (2, 0)], linestyle="dotted"))
    base.add_to_sketch(s, base.make_ellipse(0, 0, 2, 1, angle_deg=30))
    named = base.make_line(5, 5, 6, 6)
    named["name"] = "Hilfslinie"
    named["custom key"] = [1, 2]
    inner = base.make_group([base.make_circle(1, 1, 1)], "innen")
    g = base.make_group([named, inner], "aussen")
    elements.add_hinge(g, 3, 3, scale_factor=10)
    base.add_to_sketch(s, g)
    unknown = base.make_group([base.make_line(0, 0, 2, 2)], "neu")
    unknown.update(c_type="future_thing", c_params={"q": 1})
    base.add_to_sketch(s, unknown)
    code = roundtrip(s)
    assert "0.30000000000000004" not in code and "bx=0.3" in code
    assert "make_rectangle" not in code           # rectangles are stored as polygons


def test_roundtrip_document_with_ids():
    doc = SketchDocument(name="Doc")
    doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    doc.add("force", {"cx": 150, "cy": 0, "scale_factor": 13.5, "annotation": "$F$"})
    code = to_python(doc, output="out.svg")
    assert code.rstrip().endswith('render(sketch, "out.svg")')
    assert '"id"' not in code
    assert_close(comparable(doc.to_sketch()), comparable(from_python(code)))


def test_format_value():
    assert format_value(0.1 + 0.2) == "0.3"
    assert format_value(1e-5) == "1e-05"
    assert format_value(-0.0) == "0.0"
    assert format_value(3) == "3" and format_value(3.0) == "3.0"
    assert format_value(r"$\tau$") == 'r"$\\tau$"'
    assert format_value('a"b\\c') == '"a\\"b\\\\c"'
    assert format_value([(0, 1.5)]) == "[(0, 1.5)]"
    for v in ["a\\", "x\ny", 'q"\\']:
        assert eval(format_value(v)) == v       # noqa: S307 - test of generated literals


IMPORT_STYLES = {
    "star": """
from MechanicsSketches import *
sketch = create_sketch("A")
add_beam(sketch, 0, 0, 100, 0, 10)
render(sketch, figsize=(10, 8), filename="never_written.pdf", dpi=300)
""",
    "module_alias": """
import math
import numpy as np
import MechanicsSketches as ms
s = ms.create_sketch("A")
for x in np.linspace(0, 100, 3):
    ms.add_hinge(s, float(x), math.sin(0))
ms.render(s, "never_written.pdf")
""",
    "submodules": """
import os, sys
sys.path.append("c:/does/not/exist")
from MechanicsSketches.base import create_sketch, add_to_sketch, make_line, save_sketch
from MechanicsSketches.elements import add_force
from MechanicsSketches.qt_renderer import render
def build():
    sk = create_sketch("A")
    add_force(sk, 1, 2, scale_factor=10)
    add_to_sketch(sk, make_line(0, 0, 1, 1))
    return sk
if __name__ == "__main__":
    sk = build()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    save_sketch(sk, os.path.join(script_dir, "never_written.json"))
""",
    "no_import_snippet": """
sketch = create_sketch("A")
add_point(sketch, 1, 1)
""",
}


@pytest.mark.parametrize("style", list(IMPORT_STYLES))
def test_from_python_import_styles(style, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path_before = list(sys.path)
    sk = from_python(IMPORT_STYLES[style], filename=str(tmp_path / "script.py"))
    assert sk["objects"] and sk["name"] == "A"
    assert not list(tmp_path.iterdir()), "render/save_sketch must be neutralised"
    assert sys.path == path_before


def test_from_python_errors_have_line_numbers():
    with pytest.raises(ScriptError) as exc:
        from_python("from MechanicsSketches import *\nsketch = create_sketch()\n"
                    "add_force(sketch, cx=0, cY=1)\n")
    assert exc.value.lineno == 3 and "line 3" in str(exc.value) and "cY" in str(exc.value)
    with pytest.raises(ScriptError) as exc:
        from_python("x = (\n")
    assert exc.value.error == "SyntaxError"
    with pytest.raises(ScriptError, match="no sketch found"):
        from_python("a = create_sketch('1')\nb = create_sketch('2')\n")


def test_run_script_preserves_ids_and_is_one_undo_step():
    doc = SketchDocument(name="R")
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    f = doc.add("force", {"cx": 150, "cy": 0, "scale_factor": 13.5})
    h = doc.add("hinge", {"cx": 100})
    events = []
    doc.subscribe(events.append)
    code = """
f = doc.find(type="force")[0]
doc.update(f, {"angle_deg": 45})
sketch["objects"] = [o for o in sketch["objects"] if o.get("c_type") != "hinge"]
add_moment(sketch, 300, 0, scale_factor=13.5, annotation="$M$")
for o in sketch["objects"]:
    if o.get("c_type") == "beam":
        o["c_params"]["scale_factor"] = 20      # direct edit -> regenerated
render(sketch, "no.pdf")
"""
    result = run_script(doc, code, author="agent", label="Agent-Skript")
    ev = events[-1]
    assert doc.undo_stack_labels()[-1] == {"label": "Agent-Skript", "author": "agent",
                                           "revision": result.revision}
    assert ev.removed == [h] and set(ev.changed) == {b, f} and ev.added == ["e4"]
    assert doc.get(f)["c_params"]["angle_deg"] == 45
    beam = doc.get(b)
    fresh = registry.create("beam", ax=0, ay=0, bx=300, by=0, scale_factor=20)
    assert json.dumps(beam["objects"]) == json.dumps(fresh["objects"])
    doc.undo()
    assert doc.has(h) and doc.get(f)["c_params"]["angle_deg"] == 0.0


def test_run_script_error_changes_nothing():
    doc = SketchDocument()
    doc.add("hinge")
    rev = doc.revision
    with pytest.raises(ScriptError) as exc:
        run_script(doc, "add_hinge(sketch, 1, 1)\nadd_hinge(sketch, 2, 2)\nraise RuntimeError('x')")
    assert exc.value.lineno == 3
    assert doc.revision == rev and doc.ids() == ["e1"]
    with pytest.raises(ScriptError, match="not a sketch dict"):
        run_script(doc, "sketch = 5")
    with pytest.raises(ConflictError):
        run_script(doc, "pass", expect_revision=rev + 7)


def test_run_script_endless_loop_is_stopped_by_the_time_limit():
    """The editor runs scripts on its window's thread: an endless loop froze it for good."""
    import time
    doc = SketchDocument()
    doc.add("hinge")
    rev = doc.revision
    t0 = time.monotonic()
    with pytest.raises(ScriptError, match="longer than 0.5 s") as exc:
        run_script(doc, "add_hinge(sketch, 5, 5)\nwhile True:\n    pass\n", timeout=0.5)
    assert time.monotonic() - t0 < 5
    assert exc.value.error == "Timeout" and exc.value.lineno in (2, 3)
    assert doc.revision == rev and doc.ids() == ["e1"]
    # "except Exception" in the script does not swallow it
    code = "while True:\n    try:\n        sum(range(1000))\n    except Exception:\n        pass\n"
    with pytest.raises(ScriptError, match="longer than"):
        run_script(doc, code, timeout=0.5)
    with pytest.raises(ScriptError, match="longer than"):
        from_python("sketch = create_sketch('x')\nwhile 1: pass\n", timeout=0.5)
    # a script that ends in time works, and nothing fires later in this thread
    r = run_script(doc, "add_hinge(sketch, 1, 1)", timeout=0.5)
    assert r.event is not None
    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.5:
        sum(range(1000))


def test_run_script_noop_creates_no_undo_step():
    doc = SketchDocument()
    doc.add("hinge")
    n = len(doc.undo_stack_labels())
    r = run_script(doc, "x = 1")
    assert r.event is None and len(doc.undo_stack_labels()) == n


def test_run_script_doc_sees_objects_added_through_the_sketch_dict():
    # add_*(sketch, ...) and doc.* can be mixed in one script (used to raise KeyError: 'id')
    doc = SketchDocument()
    beam = doc.add("beam", {"ax": 0, "ay": 0, "bx": 100, "by": 0})
    code = ("add_hinge(sketch, 50, 0)\n"
            "hinges = doc.find(type='hinge')\n"
            "assert len(hinges) == 1 and doc.get(hinges[0])['c_params']['cx'] == 50\n"
            "doc.update(hinges[0], {'cx': 70})\n"
            "add_to_sketch(sketch, make_group([make_line(0, 0, 1, 1)], name='G'))\n"
            "assert len(doc.ids(nested=True)) == 4\n"
            "assert doc.find(type='beam') == ['" + beam + "']\n")
    r = run_script(doc, code)
    assert len(r.event.added) >= 2 and doc.ids()[0] == beam
    hinge = doc.find(type="hinge")
    assert len(hinge) == 1 and doc.get(hinge[0])["c_params"]["cx"] == 70
    assert len(set(doc.ids(nested=True))) == 4
    doc.undo()
    assert doc.ids() == [beam]
