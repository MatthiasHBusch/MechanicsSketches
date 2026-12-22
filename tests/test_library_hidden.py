# -*- coding: utf-8 -*-
"""One entry for fixed support, ground and wall: the two hatchings left the library, not the program."""
import inspect
import json

import pytest

from MechanicsSketches import elements, from_python, registry, to_python
from MechanicsSketches.document import SketchDocument
from test_codegen import assert_close

HIDDEN = ("ground_hatching", "wall_hatching")
SF = 10.0


def _strokes(prims):
    """Lines as a sorted list of end point pairs, independent of the drawing order."""
    def r(v):
        return round(v, 6) + 0.0
    return sorted([sorted([r(x), r(y)] for x, y in zip(o["x"], o["y"])) + [r(o["lw"])]
                   for o in prims])


def test_only_the_two_hatchings_are_hidden():
    shown = registry.element_names(library=True)
    assert set(registry.element_names()) - set(shown) == set(HIDDEN)
    assert "fixed_support" in shown
    for n in HIDDEN:
        spec = registry.get_spec(n)
        assert not spec.in_library and spec.superseded_by == "fixed_support"
        assert spec.to_dict(compact=False)["in_library"] is False
        assert n in [e["name"] for e in registry.catalogue()["elements"]]        # agents still see it
    assert registry.get_spec("beam").in_library


@pytest.mark.parametrize("angle", [0.0, 35.0])
def test_fixed_support_draws_every_hatching(angle):
    """Length a multiple of the stroke spacing: exactly the same strokes. (Otherwise the row of
    strokes starts at the other end of the line; the picture is equivalent, not identical.)"""
    length = 9 * 0.6 * SF
    common = dict(cx=5, cy=-3, scale_factor=SF)

    def fixed(a, side):
        return _strokes(elements.make_fixed_support(angle_deg=a, abs_length=length, side=side,
                                                    **common))
    for up, side in ((False, "left"), (True, "right")):
        ground = elements.make_ground_hatching(length=length, angle_deg=angle, up=up, **common)
        assert_close(_strokes(ground), fixed(angle + 90, side))
    for side in ("left", "right"):
        wall = elements.make_wall_hatching(length=length, angle_deg=angle, side=side, **common)
        assert_close(_strokes(wall), fixed(angle, side))


def test_side_is_neutral_by_default_and_checked():
    sig = inspect.signature(elements.make_fixed_support).parameters
    assert list(sig)[-1] == "side" and sig["side"].default == "left"       # old positional calls work
    a = elements.make_fixed_support(annotation="$A$", scale_factor=SF)
    b = elements.make_fixed_support(annotation="$A$", scale_factor=SF, side="right")
    xs = [o["x"] for o in a if o["type"] == "text"] + [o["x"] for o in b if o["type"] == "text"]
    assert xs[0] == -xs[1] < 0                                    # the label stays on the material
    with pytest.raises(ValueError, match="side must be"):
        elements.make_fixed_support(side="up")


@pytest.mark.parametrize("name", HIDDEN)
def test_hidden_elements_stay_usable(name):
    """Scripts, files, the code panel's round trip, agents' operations, handles."""
    doc = SketchDocument()
    i = doc.apply({"op": "add", "type": name, "params": {"cx": 0, "cy": 0, "length": 60,
                                                         "scale_factor": SF}}, author="agent").ids[0]
    doc.update(i, registry.drag_handle(doc.get(i), "end", 40, 40))
    code = to_python(doc)
    assert f"add_{name}(" in code
    back = from_python(code)["objects"][0]
    assert_close(json.loads(json.dumps(back["c_params"])),
                 json.loads(json.dumps(doc.get(i)["c_params"])))
