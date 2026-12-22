# -*- coding: utf-8 -*-
"""Uniform scaling: ``registry.scale_params`` / ``scale_component`` and the ``scale`` operation.

For EVERY registered element, with every optional parameter set to a
non-default value, with every choice and with every None: the drawing of the
scaled element (regenerated from its parameters) equals the geometrically
scaled drawing of the original, text heights and line widths included.
"""
import json
import math

import pytest

from MechanicsSketches import base, registry
from MechanicsSketches.document import OperationError, SketchDocument
from test_codegen import assert_close, varied_params
from test_registry import sample_params

ALL = registry.element_names()
PIVOT = (3.0, -7.0)


def _j(value):
    return json.loads(json.dumps(value))


def variants(spec):
    """(label, params): defaults, everything non-default, and each choice / None / bool on top."""
    varied = varied_params(spec)
    small = dict(sample_params(spec))
    if "scale_factor" in spec.param_names:
        small["scale_factor"] = 13.5
    out = [("defaults", small), ("varied", varied)]
    for p in spec.params:
        if p.kind == "choice":
            out += [(f"{p.name}={c}", dict(varied, **{p.name: c})) for c in p.choices]
        if p.optional:
            out.append((f"{p.name}=None", dict(varied, **{p.name: None})))
        if p.kind == "bool":
            out.append((f"{p.name} other", dict(varied, **{p.name: not varied.get(p.name)})))
    return out


def test_varied_params_cover_every_scaled_parameter():
    """The proof below is only as good as its parameters: every value that scaling must change is
    set, and not to its default."""
    for name in ALL:
        spec = registry.get_spec(name)
        v = varied_params(spec)
        for p in spec.params:
            if p.scaling and not p.required:
                assert v.get(p.name) is not None and v[p.name] != p.default, (name, p.name)


@pytest.mark.parametrize("name", ALL)
@pytest.mark.parametrize("factor", [0.37, 1.7])
def test_scaled_element_draws_the_scaled_drawing(name, factor):
    spec = registry.get_spec(name)
    checked = 0
    for label, params in variants(spec):
        try:
            obj = registry.create(name, **params)
        except ValueError:
            assert name == "cross_section", (name, label)      # e.g. b=None with a thick web
            continue
        doc = SketchDocument()
        oid = doc.add(name, params)
        doc.scale(oid, factor, *PIVOT)
        got = doc.get(oid)
        prims = obj["objects"] if spec.kind == "component" else [obj]
        want = _j(base.scale(prims, *PIVOT, factor, scale_linewidth=True))
        if spec.kind == "component":
            assert got["c_type"] == name
            assert_close(want, _j(got["objects"]), f"{name} {label}: stored drawing")
            again = registry.regenerate(_j(got))
            assert_close(want, again["objects"], f"{name} {label}: drawing from the parameters")
            assert got["name"] == registry.default_name(name, got["c_params"])
            slow = registry.scale_component(obj, factor, *PIVOT)
            assert_close(_j(slow["c_params"]), _j(got["c_params"]))
        else:
            assert_close(want[0], {k: v for k, v in _j(got).items() if k != "id"})
        checked += 1
    assert checked >= 2


def test_values_that_must_not_scale():
    """Multiples of scale_factor, fractions, angles and counts stay (they would scale twice)."""
    def changed(name, **params):
        p = registry.get_params(registry.create(name, **params))
        return registry.scale_params(name, p, 2.0)
    assert set(changed("force")) == {"cx", "cy", "scale_factor", "offsetx", "offsety"}
    assert "spring_length" not in changed("spring_support")
    assert "length" not in changed("fixed_support")
    assert changed("fixed_support", abs_length=30)["abs_length"] == 60
    assert "radius" not in changed("moment") and changed("pulley", radius=20)["radius"] == 40
    assert "width" not in changed("spring", ax=0, ay=0, bx=9, by=0)
    assert changed("spring", ax=0, ay=0, bx=9, by=0, linewidth=0.5)["linewidth"] == 1.0
    assert changed("mass", width=20)["width"] == 40 and "height" not in changed("mass", width=20)
    assert changed("circle", x=1, y=2, r=3) == {"x": 2, "y": 4, "r": 6, "lw": 2}


def test_ratios_to_the_scale_factor_survive_exactly():
    """75/30 = 2.5 units of span draw 2 load arrows; 2.5000000000000004 would draw 3."""
    p = registry.get_params(registry.create("distributed_load", length=75, scale_factor=30))
    n = len(registry.create("distributed_load", **p)["objects"])
    kept = 0
    for k in range(20, 300):
        ch = registry.scale_params("distributed_load", p, k / 100)
        kept += ch["length"] / ch["scale_factor"] == 2.5
        q = dict(p, **ch)
        assert len(registry.create("distributed_load", **q)["objects"]) == n, k
    assert kept == 280
    assert registry.scale_params("force", registry.get_params(registry.create(
        "force", scale_factor=13.5)), 1.15)["scale_factor"] == 15.525         # no 15.524999999999999


def test_scale_operation_groups_multi_selection_undo_and_default_pivot():
    doc = SketchDocument()
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 100, "by": 0, "scale_factor": 10})
    c = doc.add("circle", {"x": 200, "y": 0, "r": 10, "lw": 2})
    h = doc.add("hinge", {"cx": 50, "cy": 50, "scale_factor": 10})
    t = doc.add("text", {"x": 60, "y": 50, "text": "A", "fontsize": 12})
    g = doc.group([h, t], name="G")
    before = {i: _j(doc.get(i)) for i in (b, c, g)}
    n = len(doc.undo_stack_labels())
    r = doc.apply({"op": "scale", "ids": [b, c, g], "factor": 2, "cx": 0, "cy": 0})
    assert r.event.changed and set(r.event.changed) == {b, c, g, h, t}
    assert len(doc.undo_stack_labels()) == n + 1
    assert doc.undo_stack_labels()[-1]["label"] == "Scale 3 objects"
    assert doc.get(b)["c_params"]["bx"] == 200 and doc.get(b)["c_params"]["scale_factor"] == 20
    assert (doc.get(c)["x"], doc.get(c)["r"], doc.get(c)["lw"]) == (400, 20, 4)
    assert doc.get(h)["c_params"]["cx"] == 100 and doc.get(t)["fontsize"] == 24
    doc.undo()
    assert {i: _j(doc.get(i)) for i in (b, c, g)} == before
    x0, y0, x1, y1 = doc.bounds([c])
    doc.scale(c, 3)                                             # default: about the centre
    assert doc.bounds([c]) == pytest.approx((200 - 30, -30, 200 + 30, 30))
    assert (x0, x1) == (190, 210)


def test_scale_keeps_unknown_components_names_and_extra_parameters():
    unknown = {"type": "group", "name": "neu", "c_type": "future_thing", "c_params": {"q": 1},
               "objects": [base.make_line(0, 0, 2, 2)]}
    named = registry.create("force", name="F1", cx=1, cy=0, scale_factor=3)
    named["c_params"]["from_the_future"] = 7
    doc = SketchDocument({"name": "s", "objects": [unknown, named]})
    u, f = doc.ids()
    doc.scale([u, f], 2, 0, 0)
    assert doc.get(u)["c_type"] == "future_thing" and doc.get(u)["objects"][0]["x"] == [0, 4]
    assert doc.get(f)["name"] == "F1" and doc.get(f)["c_params"]["from_the_future"] == 7
    bare = {"type": "line", "x": [0.0, 1.0], "y": [0.0, 0.0]}            # an old file without lw
    doc = SketchDocument({"name": "s", "objects": [bare]})
    doc.scale(doc.ids(), 2, 0, 0)
    assert doc.get(doc.ids()[0])["lw"] == 2.0


@pytest.mark.parametrize("op, message", [
    ({"factor": 0}, "must be > 0"), ({"factor": -2}, "must be > 0"), ({}, "'factor' is missing"),
    ({"factor": math.inf}, "finite"), ({"factor": "2"}, "finite number"),
    ({"factor": 1e308}, "finite"), ({"factor": 2, "angle_deg": 3}, "unknown key")])
def test_scale_operation_refuses_nonsense(op, message):
    doc = SketchDocument()
    i = doc.add("force", {"cx": 1e3, "scale_factor": 30})
    rev = doc.revision
    with pytest.raises(OperationError, match=message):
        doc.apply(dict(op, op="scale", ids=[i]))
    assert doc.revision == rev


def test_agents_are_told_about_scale():
    from MechanicsSketches import mcp_server
    from MechanicsSketches.document import _OP_KEYS
    assert set(mcp_server.OPS) == set(_OP_KEYS)
    page = mcp_server.help_page("operations")
    assert "| scale |" in page and "factor" in page
    assert '"scale"' in next(t for t in mcp_server._tools() if t.name == "ms_edit").description
