# -*- coding: utf-8 -*-
"""Safe expression evaluator, serialisable distributions and the base.py fixes."""
import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import base, elements, registry  # noqa: E402
from MechanicsSketches.expressions import (as_function, compile_expr, to_serialisable,  # noqa: E402
                                            validate_expr)


# --- expressions ---------------------------------------------------------------------

@pytest.mark.parametrize("src,t,expected", [
    ("1 - t", 0.25, 0.75), ("0.5*sin(pi*t)", 0.5, 0.5), ("-t**2", 0.5, -0.25),
    ("max(t, 0.3)", 0.1, 0.3), ("(1-t)*2 % 1.5", 0.0, 0.5), ("e**0", 0.9, 1.0),
    ("sqrt(abs(t - 1))", 0.0, 1.0), ("atan2(1, 1)*4", 0.0, math.pi),
])
def test_expression_values(src, t, expected):
    assert math.isclose(compile_expr(src)(t), expected)


@pytest.mark.parametrize("src,fragment", [
    ("__import__('os')", "unknown function"),
    ("t.real", "Attribute"),
    ("[1, 2][0]", "Subscript"),
    ("x + 1", "unknown name 'x'"),
    ("sinn(t)", "did you mean 'sin'"),
    ("lambda: 1", "Lambda"),
    ("sin", "is a function"),
    ("log(t)", "cannot be evaluated at t=0.0"),
    ("1 +", "syntax error"),
    ("'a' * 3", "only numbers"),
    ("t if t else 1", "IfExp"),
    ("sin(x=t)", "keyword"),
])
def test_expression_rejects(src, fragment):
    with pytest.raises(ValueError, match=fragment.replace("(", r"\(").replace("[", r"\[")):
        compile_expr(src)


def test_huge_power_fails_fast():
    with pytest.raises(ValueError):
        compile_expr("10**10**10")


def test_as_function_forms():
    assert as_function(None) is None
    assert as_function(0.3)(0.7) == 0.3
    f = as_function([0, 2, 0])
    assert (f(0), f(0.25), f(0.5), f(1)) == (0.0, 1.0, 2.0, 0.0)
    assert as_function([5])(0.4) == 5.0
    g = lambda t: t  # noqa: E731
    assert as_function(g) is g
    with pytest.raises(ValueError):
        as_function({"a": 1})


def test_to_serialisable_compresses():
    assert to_serialisable(lambda t: -0.5) == -0.5
    assert to_serialisable(lambda t: 2 * t - 1) == [-1.0, 1.0]
    s = to_serialisable(lambda t: math.sin(math.pi * t))
    assert isinstance(s, list) and len(s) == 101
    assert to_serialisable("1 - t") == "1 - t"
    assert to_serialisable((1, 2)) == [1, 2]
    assert to_serialisable(as_function([1, 3])) == [1.0, 3.0]
    with pytest.raises(ValueError):
        to_serialisable(lambda t: 1 / (t - 0.5) if t != 0.5 else float("inf"))
    validate_expr(None)


def test_distribution_is_stored_and_regenerates_identically():
    sketch = base.create_sketch()
    g = elements.add_distributed_load(sketch, 0, 0, length=150, scale_factor=30,
                                      distribution=lambda t: math.sin(math.pi * t))
    assert isinstance(g["c_params"]["distribution"], list)
    before = json.loads(json.dumps(g["objects"]))
    loaded = json.loads(json.dumps(g))
    registry.regenerate(loaded)
    after = loaded["objects"]
    assert len(after) == len(before)
    for a, b in zip(after, before):
        for key in ("x", "y"):
            if key in a and isinstance(a[key], list):
                # sampling error <= ~1.3e-4 of the arrow amplitude (126 units here)
                assert all(abs(u - v) < 0.03 for u, v in zip(a[key], b[key]))
    # expression strings and constants work directly
    g2 = elements.add_distributed_load(sketch, 0, 0, length=150, scale_factor=30,
                                       distribution="1 - t")
    assert g2["c_params"]["distribution"] == "1 - t"
    triangle = elements.make_distributed_load(0, 0, 150, scale_factor=30, distribution=lambda t: 1 - t)
    assert json.loads(json.dumps(g2["objects"])) == json.loads(json.dumps(triangle))


def test_shear_load_with_zero_distribution_does_not_crash():
    prims = elements.make_shear_distributed_load(0, 0, 150, scale_factor=30, distribution=0)
    assert isinstance(prims, list)


def test_force_stores_arrow_length():
    g = elements.add_force(base.create_sketch(), 0, 0, scale_factor=30, arrow_length=4.0)
    assert g["c_params"]["arrow_length"] == 4.0
    g = elements.add_force_pull(base.create_sketch(), 0, 0, scale_factor=30, arrow_length=2.0)
    assert g["c_params"]["arrow_length"] == 2.0


def test_add_text_stores_name_and_returns_object():
    sketch = base.create_sketch()
    obj = elements.add_text(sketch, 1, 2, "$A$", fontsize=20, name="label_A")
    assert sketch["objects"] == [obj] and obj["name"] == "label_A"
    assert "name" not in elements.add_text(sketch, 1, 2, "$B$")


# --- base.py -------------------------------------------------------------------------------

def test_rotate_passes_ignore_text_into_groups():
    g = base.make_group([base.make_text(1, 0, "a")], "g")
    r = base.rotate(g, 0, 0, 90, ignore_text=True)
    assert r["objects"][0]["rotation"] == 0.0
    r = base.rotate(g, 0, 0, 90)
    assert r["objects"][0]["rotation"] == 90.0


def test_transforms_do_not_share_mutable_values():
    line = base.make_line(0, 0, 1, 0, linestyle=[4, 2])
    moved = base.translate(line, 1, 1)
    moved["linestyle"].append(9)
    assert line["linestyle"] == [4, 2]
    poly = base.make_polygon([(0, 0), (1, 0), (0, 1)])
    s = base.scale(poly, 0, 0, 2)
    assert poly["points"][1] == (1.0, 0.0) and s["points"][1] == (2.0, 0.0)


def test_transforms_accept_tuples_and_json_lists():
    prims = (base.make_line(0, 0, 1, 0), base.make_circle(0, 0, 1))
    out = base.translate(prims, 1, 0)
    assert isinstance(out, list) and len(out) == 2
    loaded = json.loads(json.dumps(base.make_polygon([(0, 0), (1, 0), (1, 1)])))
    assert base.rotate(loaded, 0, 0, 90)["points"][1][1] == pytest.approx(1.0)


def test_scale_text_without_fontsize():
    t = {"type": "text", "x": 1.0, "y": 1.0, "text": "a"}
    assert base.scale(t, 0, 0, 2)["fontsize"] == 40


def test_elliptical_arc_rotation_rotates_the_ellipse():
    arc = base.make_arc(0, 0, 4, 2, 0, 90)
    r = base.rotate(arc, 0, 0, 30)
    assert (r["theta1"], r["theta2"], r["angle"]) == (0.0, 90.0, 30.0)
    circ = base.rotate(base.make_arc(0, 0, 4, 4, 0, 90), 0, 0, 30)
    assert (circ["theta1"], circ["theta2"], circ["angle"]) == (30.0, 120.0, 0.0)


def test_transforms_of_components_keep_c_params_consistent():
    sketch = base.create_sketch()
    f = elements.add_force(sketch, 10, 0, scale_factor=30)
    moved = base.translate(f, 5, 5)
    assert (moved["c_params"]["cx"], moved["c_params"]["cy"]) == (15, 5)
    turned = base.rotate(f, 0, 0, 90)
    assert turned["c_params"]["angle_deg"] == 90
    regenerated = registry.regenerate(json.loads(json.dumps(turned)))
    assert json.loads(json.dumps(regenerated["objects"])) == json.loads(json.dumps(turned["objects"]))
    scaled = base.scale(f, 0, 0, 2)
    assert "c_type" not in scaled and "c_params" not in scaled


def test_add_to_sketch_checks_input():
    sketch = base.create_sketch()
    base.add_to_sketch(sketch, (base.make_line(0, 0, 1, 1), base.make_circle(0, 0, 1)))
    assert len(sketch["objects"]) == 2
    with pytest.raises(TypeError):
        base.add_to_sketch(sketch, None)


def test_matplotlib_linestyle_shorthands_are_normalised():
    assert base.make_line(0, 0, 1, 1, linestyle="--")["linestyle"] == "dashed"
    assert base.make_circle(0, 0, 1, linestyle=":")["linestyle"] == "dotted"
    assert base.make_polyline([(0, 0), (1, 1)], linestyle="-.")["linestyle"] == "dashdot"
    assert base.make_rectangle(0, 0, 1, 1, linestyle=(4, 2))["linestyle"] == (4, 2)
    assert registry.validate_params("line", {"linestyle": "--"}, partial=True) == \
        {"linestyle": "dashed"}
    from MechanicsSketches.document import SketchDocument
    sk = base.create_sketch()
    sk["objects"].append({"type": "line", "x": [0, 1], "y": [0, 0], "linestyle": "--"})
    doc = SketchDocument(sk)
    assert doc.objects()[0]["linestyle"] == "dashed" and "linestyle" in doc.load_report[0]


def test_save_load_utf8(tmp_path):
    sketch = base.create_sketch("Träger")
    elements.add_pinned_support(sketch, 0, 0)
    path = tmp_path / "s.json"
    base.save_sketch(sketch, str(path))
    assert base.load_sketch(str(path))["name"] == "Träger"
