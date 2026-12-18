# -*- coding: utf-8 -*-
"""The registry cannot drift from elements.py (and behaves as documented)."""
import inspect
import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import elements, registry  # noqa: E402
from MechanicsSketches.registry import KINDS, GROUPS, CATEGORIES  # noqa: E402

COMPONENTS = registry.element_names("component")
PRIMITIVES = registry.element_names("primitive")

# add_* functions that are documented mappings onto something else
ADD_MAPPINGS = {"add_text": "text"}


def sample_params(spec):
    """Values for the required parameters of an element (for create/add calls)."""
    out = {}
    for p in spec.params:
        if not p.required:
            continue
        if p.kind == "points":
            out[p.name] = [(0, 0), (40, 0), (40, 30)]
        elif p.kind == "text":
            out[p.name] = "$F$"
        elif p.role == "x":
            out[p.name] = 120.0 if p.name.startswith(("b", "x1")) else 0.0
        elif p.role == "y":
            out[p.name] = 30.0 if p.name.startswith(("b", "y1")) else 0.0
        elif p.role == "angle":
            out[p.name] = 60.0 if p.name.endswith("2") else 0.0
        else:
            out[p.name] = 60.0
    return out


def public_functions(module, prefix):
    return sorted(n for n, f in vars(module).items()
                  if n.startswith(prefix) and callable(f) and getattr(f, "__module__", "") == module.__name__)


def test_every_make_and_add_is_registered():
    for name in public_functions(elements, "make_"):
        spec = registry.get_spec(name[len("make_"):])
        assert spec.kind == "component" and spec.make is getattr(elements, name), name
    for name in public_functions(elements, "add_"):
        if name in ADD_MAPPINGS:
            assert registry.get_spec(ADD_MAPPINGS[name]).kind == "primitive"
            continue
        spec = registry.get_spec(name[len("add_"):])
        assert spec.add is getattr(elements, name), name
    for c in COMPONENTS:
        assert hasattr(elements, f"make_{c}") and hasattr(elements, f"add_{c}"), c


@pytest.mark.parametrize("c_type", COMPONENTS)
def test_signatures_match_specs(c_type):
    spec = registry.get_spec(c_type)
    make_sig = inspect.signature(spec.make).parameters
    add_sig = inspect.signature(spec.add).parameters
    assert list(make_sig) == spec.param_names, "ParamSpecs must follow the make_* signature order"
    assert list(add_sig)[0] == "sketch" and "name" in add_sig
    add_params = {k: v for k, v in add_sig.items() if k not in ("sketch", "name")}
    assert set(add_params) == set(make_sig), f"add_{c_type} and make_{c_type} differ"
    assert add_sig["name"].default == ""
    for p in spec.params:
        mdef = make_sig[p.name].default
        adef = add_params[p.name].default
        if p.required:
            assert mdef is inspect.Parameter.empty and adef is inspect.Parameter.empty, p.name
        else:
            assert mdef == p.default and type(mdef) is type(p.default), (c_type, p.name)
            assert adef == mdef, f"add_{c_type}.{p.name} default {adef!r} != make default {mdef!r}"


@pytest.mark.parametrize("c_type", COMPONENTS + PRIMITIVES)
def test_param_specs_are_complete(c_type):
    spec = registry.get_spec(c_type)
    assert spec.label_en and spec.label_de and spec.summary
    assert spec.category in CATEGORIES
    for p in spec.params:
        assert p.kind in KINDS, (c_type, p.name, p.kind)
        assert p.group in GROUPS, (c_type, p.name, p.group)
        assert p.doc and p.doc.endswith("."), (c_type, p.name, p.doc)
        if p.kind == "choice":
            assert p.choices and (p.required or p.default in p.choices or
                                  (p.optional and p.default is None)), (c_type, p.name)
        if not p.required and p.default is not None:
            value, problem = p.check(p.default)
            assert problem is None, (c_type, p.name, problem)
    json.dumps(spec.to_dict(compact=False))


@pytest.mark.parametrize("c_type", COMPONENTS)
def test_add_stores_full_parameter_set(c_type):
    spec = registry.get_spec(c_type)
    sketch = {"objects": []}
    group = spec.add(sketch, **sample_params(spec))
    assert sketch["objects"] == [group]
    assert group["c_type"] == c_type
    assert list(group["c_params"]) == spec.param_names
    json.dumps(group)  # c_params and primitives are JSON-serialisable


@pytest.mark.parametrize("c_type", COMPONENTS)
def test_create_and_regenerate_are_consistent(c_type):
    spec = registry.get_spec(c_type)
    obj = registry.create(c_type, **sample_params(spec))
    before = json.loads(json.dumps(obj["objects"]))
    obj["objects"] = []
    registry.regenerate(obj)
    assert json.loads(json.dumps(obj["objects"])) == before
    loaded = json.loads(json.dumps(obj))           # through a file
    registry.regenerate(loaded)
    assert json.loads(json.dumps(loaded["objects"])) == before


@pytest.mark.parametrize("c_type", PRIMITIVES)
def test_primitive_create_and_params(c_type):
    spec = registry.get_spec(c_type)
    obj = registry.create(c_type, **sample_params(spec))
    assert obj["type"] == spec.stored_type
    params = registry.get_params(obj)
    back = registry.spec_for(obj)
    assert set(params) == set(back.param_names)


def test_validation_lists_all_problems():
    with pytest.raises(ValueError) as exc:
        registry.validate_params("force", {"cX": 1, "scale_factor": 0, "color": "blakc",
                                           "annotation": 3, "angle_deg": "x", "sense": "cw"})
    msg = str(exc.value)
    assert "6 invalid parameters" in msg
    assert "did you mean 'cx'" in msg and "did you mean 'black'" in msg
    assert "scale_factor" in msg and "annotation" in msg and "angle_deg" in msg
    with pytest.raises(ValueError, match="required parameter is missing"):
        registry.validate_params("beam", {"ax": 0})
    with pytest.raises(ValueError, match="did you mean 'zigzag'"):
        registry.validate_params("spring", {"ax": 0, "ay": 0, "bx": 1, "by": 1, "style": "zigzg"})
    with pytest.raises(KeyError, match="Did you mean"):
        registry.get_spec("pinned_suport")


def test_validation_normalises():
    p = registry.validate_params("spring", {"ax": 0, "ay": 0, "bx": 1, "by": 1, "coils": 7.0})
    assert p["coils"] == 7 and isinstance(p["coils"], int)
    p = registry.validate_params("distributed_load", {"distribution": lambda t: 1 - t})
    assert p["distribution"] == [1.0, 0.0]
    p = registry.validate_params("polygon", {"points": [[0, 0], [1, 2]]})
    assert p["points"] == [(0.0, 0.0), (1.0, 2.0)]
    assert registry.get_spec("Festlager").name == "pinned_support"


def test_get_set_params_primitives():
    line = registry.create("line", x0=0, y0=0, x1=3, y1=4, edgecolor="red")
    assert registry.get_params(line)["x1"] == 3.0
    moved = registry.set_params(line, {"x1": 6, "lw": 2})
    assert moved["x"] == [0.0, 6.0] and moved["lw"] == 2 and line["x"] == [0.0, 3.0]
    with pytest.raises(ValueError, match="plain groups"):
        registry.set_params({"type": "group", "name": "g", "objects": []}, {"x": 1})


def test_set_params_component_updates_auto_name_only():
    f = registry.create("force", cx=0, cy=0, scale_factor=30)
    g = registry.set_params(f, {"cx": 50})
    assert g["name"] == registry.default_name("force", g["c_params"])
    named = registry.create("force", name="F1", cx=0, cy=0)
    assert registry.set_params(named, {"cx": 5})["name"] == "F1"


def test_translate_and_rotate_components():
    beam = registry.create("beam", ax=0, ay=0, bx=100, by=0, scale_factor=10)
    moved = registry.translate_component(beam, 5, 7)
    assert registry.anchor_points(moved) == [(5, 7), (105, 7)]
    f = registry.create("force", cx=10, cy=0, scale_factor=10)
    r = registry.rotate_component(f, 90, 0, 0)
    assert math.isclose(r["c_params"]["cy"], 10) and abs(r["c_params"]["cx"]) < 1e-9
    assert r["c_params"]["angle_deg"] == 90
    arc = registry.create("angle_arc", cx=0, cy=0, radius=30, theta1=0, theta2=45)
    r = registry.rotate_component(arc, 30, 0, 0)
    assert (r["c_params"]["theta1"], r["c_params"]["theta2"]) == (30, 75)


def test_catalogue_is_json_and_compact():
    cat = registry.catalogue()
    text = json.dumps(cat)
    names = [e["name"] for e in cat["elements"]]
    assert set(names) == set(COMPONENTS + PRIMITIVES)
    for e in cat["elements"]:
        assert len(json.dumps(e)) < 6000, f"{e['name']} is too verbose for an LLM"
    index = registry.catalogue(summary_only=True)
    assert "params" not in index["elements"][0]
    assert len(text) > len(json.dumps(index))


@pytest.mark.parametrize("c_type", COMPONENTS + PRIMITIVES)
def test_every_parameter_has_form_labels(c_type):
    """English and German form labels: present, short, not the raw name of a long parameter."""
    spec = registry.get_spec(c_type)
    for p in spec.params:
        for text in (p.label, p.label_de):
            assert text and len(text) <= 40, (c_type, p.name, text)
        if "_" in p.name:                       # e.g. angle_deg, scale_factor: needs a real label
            assert p.label != p.name and p.label_de != p.name, (c_type, p.name)
        assert p.label_for("de") == p.label_de and p.label_for("en") == p.label
        d = p.to_dict(compact=False)
        assert d["label"] == p.label and d["label_de"] == p.label_de
    assert "label" not in spec.to_dict()["params"][0]          # compact catalogue stays small
