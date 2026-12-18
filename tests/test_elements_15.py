# -*- coding: utf-8 -*-
"""Behaviour of the elements and parameters reworked in the second 1.5 pass."""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import elements as el  # noqa: E402
from MechanicsSketches import registry  # noqa: E402

SF = 13.5


def _texts(prims):
    return [p for p in prims if p["type"] == "text"]


def _xs_ys(prims, types=("line", "polyline", "polygon", "circle")):
    xs, ys = [], []
    for p in prims:
        if p["type"] not in types:
            continue
        if p["type"] == "line":
            xs += p["x"]
            ys += p["y"]
        elif p["type"] == "circle":
            xs += [p["x"] - p["r"], p["x"] + p["r"]]
            ys += [p["y"] - p["r"], p["y"] + p["r"]]
        else:
            xs += [q[0] for q in p["points"]]
            ys += [q[1] for q in p["points"]]
    return xs, ys


# --- internal_force_diagram ------------------------------------------------------------

def test_diagram_positive_values_right_of_axis():
    prims = el.make_internal_force_diagram(0, 0, 300, 0, values=1.0, scale=40, scale_factor=SF,
                                           signs=False)
    curve = [p for p in prims if p["type"] == "polyline"][0]
    assert all(math.isclose(y, -40) for _, y in curve["points"])      # below a left-to-right axis
    left = el.make_internal_force_diagram(0, 0, 300, 0, values=1.0, scale=40, scale_factor=SF,
                                          side="left", signs=False)
    curve = [p for p in left if p["type"] == "polyline"][0]
    assert all(math.isclose(y, 40) for _, y in curve["points"])


def test_diagram_default_scale_and_list_breakpoints():
    prims = el.make_internal_force_diagram(0, 0, 300, 0, values=[0, 1, 0], scale_factor=SF)
    curve = [p for p in prims if p["type"] == "polyline"][0]
    assert any(math.isclose(x, 150) and math.isclose(y, -2 * SF) for x, y in curve["points"])


def test_diagram_signs_for_each_area():
    def signs(values):
        prims = el.make_internal_force_diagram(0, 0, 300, 0, values=values, scale=40,
                                               scale_factor=SF)
        circles = [p for p in prims if p["type"] == "circle"]
        plus = 0
        for c in circles:   # a "+" has a vertical stroke through the centre
            plus += any(p["type"] == "line" and p["l"] == 8 and math.isclose(p["x"][0], c["x"])
                        and math.isclose(p["x"][1], c["x"]) for p in prims)
        return len(circles), plus
    assert signs("4*t*(1-t)") == (1, 1)
    assert signs("1 - 2*t") == (2, 1)
    assert signs(-1) == (1, 0)


def test_diagram_signs_stay_upright():
    prims = el.make_internal_force_diagram(0, 0, 200, -150, values=1, scale=40, scale_factor=SF)
    strokes = [p for p in prims if p["type"] == "line" and p["l"] == 8]
    assert strokes and all(math.isclose(p["x"][0], p["x"][1]) or math.isclose(p["y"][0], p["y"][1])
                           for p in strokes)


def test_diagram_fields_side_by_side_show_jump():
    a = el.make_internal_force_diagram(0, 0, 100, 0, values=0.5, scale=40, scale_factor=SF)
    b = el.make_internal_force_diagram(100, 0, 200, 0, values=-0.5, scale=40, scale_factor=SF)
    ends = [p for p in a + b if p["type"] == "line" and p["l"] == 7 and
            math.isclose(p["x"][0], 100) and math.isclose(p["x"][1], 100)]
    assert sorted(round(p["y"][1]) for p in ends) == [-20, 20]


def test_diagram_labels_and_fill_modes():
    prims = el.make_internal_force_diagram(0, 0, 300, 0, values="1 - 2*t", scale=40,
                                           scale_factor=SF, label_start="$a$", label_end="$b$",
                                           label_extremum="$c$", annotation="$Q$", fontsize=20)
    t = {p["text"]: p for p in _texts(prims)}
    assert t["$Q$"]["ha"] == "right" and t["$Q$"]["x"] < 0                # name before A
    assert t["$a$"]["va"] == "top" and t["$a$"]["y"] < -40               # below the start ordinate
    assert t["$b$"]["va"] == "bottom" and t["$b$"]["y"] > 40
    for fill in ("solid", "arrows", "none"):
        assert el.make_internal_force_diagram(0, 0, 300, 0, fill=fill, scale_factor=SF)
    arrows = el.make_internal_force_diagram(0, 0, 300, 0, fill="arrows", scale_factor=SF)
    assert any(p["type"] == "polygon" and p["facecolor"] == "black" for p in arrows)
    axis = el.make_internal_force_diagram(0, 0, 300, 0, baseline="arrow", scale_factor=SF)
    assert max(_xs_ys(axis)[0]) > 300
    for bad in (dict(side="up"), dict(fill="dots"), dict(baseline="dashed")):
        with pytest.raises(ValueError):
            el.make_internal_force_diagram(0, 0, 300, 0, **bad)
    assert el.make_internal_force_diagram(5, 5, 5, 5) == []


def test_diagram_registered_and_round_trips():
    obj = registry.create("internal_force_diagram", ax=0, ay=0, bx=300, by=0,
                          values=lambda t: 1 - t, scale_factor=SF)
    assert obj["c_params"]["values"] == [1.0, 0.0]
    again = registry.set_params(obj, {"fill": "solid"})
    assert again["c_params"]["fill"] == "solid"


# --- labels that keep clear of the symbol --------------------------------------------------

@pytest.mark.parametrize("angle", [0, 30, 90, 180, 270])
def test_label_alignment_follows_direction(angle):
    prims = el.make_shear_hinge(0, 0, angle_deg=angle, scale_factor=SF, annotation="$G$",
                                fontsize=40)
    t = _texts(prims)[0]
    d = (t["x"] ** 2 + t["y"] ** 2) ** 0.5
    assert d > 0.4 * SF + 0.35 * SF                     # beyond the strokes, whatever the size
    a = math.radians(angle + 90)                        # label side: left of the beam axis
    ux, uy = math.cos(a), math.sin(a)
    assert (t["ha"] == "left") == (ux > 0.35) and (t["ha"] == "right") == (ux < -0.35)
    assert (t["va"] == "bottom") == (uy > 0.35) and (t["va"] == "top") == (uy < -0.35)


# --- cut_forces sign convention ----------------------------------------------------------------

def _moment_head_tip(prims):
    heads = [p for p in prims if p["type"] == "polygon"]
    arc = [p for p in prims if p["type"] == "arc"][0]
    # the head belonging to the arc is the polygon whose tip lies on the arc circle
    for h in heads:
        x, y = h["points"][0]
        if math.isclose(math.hypot(x - arc["x"], y - arc["y"]), arc["width"] / 2, rel_tol=1e-6):
            return x, y
    raise AssertionError("no moment head")


def test_cut_forces_moment_sense_reverses_at_negative_face():
    pos = el.make_cut_forces(0, 0, scale_factor=1.0, n_label="", q_label="")
    neg = el.make_cut_forces(0, 0, scale_factor=1.0, face="negative", n_label="", q_label="")
    (xp, yp), (xn, yn) = _moment_head_tip(pos), _moment_head_tip(neg)
    assert xp > 0 and yp > 0          # positive face, z down: CCW, head at the top right
    assert xn < 0 and yn > 0          # negative face: CW, arc on the left with the head on top


# --- damper, break line, stress element -----------------------------------------------------------

def test_damper_cylinder_follows_length():
    def cylinder_length(by, cylinder=0.4):
        prims = el.make_damper(0, 0, 0, by, scale_factor=10, cylinder=cylinder)
        cyl = [p for p in prims if p["type"] == "polyline"][0]
        ys = [q[1] for q in cyl["points"]]
        return max(ys) - min(ys)
    assert math.isclose(cylinder_length(-300), 120)
    assert math.isclose(cylinder_length(-300, 0.6), 180)
    assert math.isclose(cylinder_length(-30), 1.2 * 1.2 * 10)    # at least 1.2 x width
    assert math.isclose(cylinder_length(-12), 0.8 * 12)          # never longer than 80 %


def test_break_line_kink_scales_and_double_masks():
    def kink(length, sf):
        line = el.make_break_line(0, 0, 0, length, scale_factor=sf)[0]
        return max(abs(x) for x, _ in line["points"])
    assert math.isclose(kink(100, 5), kink(100, 30))              # independent of scale_factor
    assert math.isclose(kink(200, 10), 2 * kink(100, 10))
    double = el.make_break_line(0, 0, 0, 100, scale_factor=10, double=True)
    assert [p["type"] for p in double] == ["polygon", "polyline", "polyline"]
    assert double[0]["facecolor"] == "white"


def test_stress_element_negative_face_labels():
    prims = el.make_stress_element(0, 0, scale_factor=10, label_sigma_x_neg="$a$",
                                   label_sigma_y_neg="$b$", label_tau_neg="$c$")
    t = {p["text"]: p for p in _texts(prims)}
    assert t["$a$"]["x"] < 0 and t["$a$"]["ha"] == "right"
    assert t["$b$"]["y"] < 0 and t["$b$"]["va"] == "top"
    assert t["$c$"]["y"] < 0
    plain = el.make_stress_element(0, 0, scale_factor=10)
    assert len(_texts(plain)) == 3


# --- new parameters of old elements keep the old drawing by default ----------------------------

def test_new_parameters_of_old_elements():
    assert el.make_moment(scale_factor=10) == el.make_moment(scale_factor=10, radius=2.0)
    assert el.make_moment_arrow(scale_factor=10) == el.make_moment_arrow(scale_factor=10,
                                                                         arrow_length=3.0)
    big = el.make_moment(scale_factor=10, radius=3.0)
    arc = [p for p in big if p["type"] == "arc"][0]
    assert math.isclose(arc["width"], 60)
    longer = el.make_moment_arrow(scale_factor=10, arrow_length=5.0)
    assert max(_xs_ys(longer)[1]) > max(_xs_ys(el.make_moment_arrow(scale_factor=10))[1])
    load = el.make_distributed_load(length=100, scale_factor=10, distribution=[-0.2, -0.6],
                                    label_start="$q_0$", label_end="$q_1$")
    t = {p["text"]: p for p in _texts(load)}
    assert t["$q_0$"]["x"] < t["$q_1$"]["x"] and t["$q_0$"]["y"] < t["$q_1$"]["y"]
