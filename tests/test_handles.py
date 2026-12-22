# -*- coding: utf-8 -*-
"""Drag handles in pure Python (``registry.handles`` / ``registry.drag_handle``).

For every element with default, with non-default (rotated, resized) parameters
and with every choice: the handles are declared consistently, lie on the
drawing, do nothing when dragged onto their own place, follow a drag, and
leave the fixed point where it is.
"""
import json
import math

import pytest

from MechanicsSketches import registry
from MechanicsSketches.handles import KINDS
from test_scale import variants

ALL = registry.element_names()

#: (element, handle) that lies beside the drawing on purpose, and how far (in scale factors).
BESIDE = {("force", "point"): 0.5, ("moment_arrow", "point"): 0.5,       # the gap before the tip
          ("distributed_load", "start"): 0.5, ("distributed_load", "end"): 0.5,     # beam axis
          ("shear_distributed_load", "start"): 0.5, ("shear_distributed_load", "end"): 0.5,
          ("dimension_arrow", "start"): 0.7, ("dimension_arrow", "end"): 0.7,       # measured point
          ("dimension_thickness", "start"): 0.06, ("dimension_thickness", "end"): 0.06,
          ("curved_beam", "radius"): 0.55, ("deflected_beam", "amplitude"): 0.45,    # beam axis
          ("gear_side", "outer"): 0.03}                                 # flat tooth tip


def objects_of(name):
    spec = registry.get_spec(name)
    for label, params in variants(spec):
        for p, least in (("length", 60.0), ("thickness", 30.0)):
            if p in spec.param_names and name != "fixed_support":      # there it is a factor
                params = dict(params, **{p: max(params.get(p, 0.0), least)})
        try:
            yield label, registry.create(name, **params)
        except ValueError:
            assert name == "cross_section", (name, label)


def _segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def distance_to_drawing(p, obj):
    """Distance of a point from the nearest drawn line."""
    best = math.inf
    for o in obj.get("objects", [obj]):
        t = o["type"]
        if t == "line":
            pts = list(zip(o["x"], o["y"]))
        elif t in ("polygon", "polyline"):
            pts = [tuple(q) for q in o["points"]]
            pts += pts[:1] if t == "polygon" else []
        elif t == "circle":
            best = min(best, abs(math.hypot(p[0] - o["x"], p[1] - o["y"]) - o["r"]))
            continue
        elif t in ("arc", "ellipse"):
            a, b = (o["width"] / 2, o["height"] / 2) if t == "arc" else (o["rx"], o["ry"])
            t1, t2 = (o["theta1"], o["theta2"]) if t == "arc" else (0, 360)
            c, s = math.cos(math.radians(o["angle"])), math.sin(math.radians(o["angle"]))
            pts = []
            for k in range(721):
                w = math.radians(t1 + (t2 - t1) * k / 720)
                x, y = a * math.cos(w), b * math.sin(w)
                pts.append((o["x"] + x * c - y * s, o["y"] + x * s + y * c))
        else:
            continue
        for q, r in zip(pts, pts[1:]):
            best = min(best, _segment(p, q, r))
    return best


def _pos(obj, name):
    h = {h.name: h for h in registry.handles(obj)}[name]
    return h.x, h.y


def _close(a, b, tol=1e-4):
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= tol


@pytest.mark.parametrize("name", ALL)
def test_handles_are_declared_consistently_and_lie_on_the_drawing(name):
    spec = registry.get_spec(name)
    for label, obj in objects_of(name):
        real = registry.spec_for(obj)
        hs = registry.handles(obj)
        where = f"{name} {label}"
        assert hs, where
        assert len({h.name for h in hs}) == len(hs), where
        size = real.param_names and registry.get_params(obj).get("scale_factor") or 1.0
        for h in hs:
            assert h.kind in KINDS and h.params, where
            assert set(h.params) <= set(real.param_names), (where, h.name)
            assert (h.value is not None) == (h.kind in ("size", "angle")), (where, h.name)
            if h.axis is not None:
                assert math.hypot(*h.axis) == pytest.approx(1.0), (where, h.name)
            if h.kind == "anchor":
                assert (h.x, h.y) in [tuple(q) for q in registry.anchor_points(obj)], where
            else:
                far = BESIDE.get((name, h.name), 0.0) * size
                d = distance_to_drawing((h.x, h.y), obj)
                assert d <= far + 1e-3 * max(size, 1.0), (where, h.name, d)
    kinds = [h.kind for h in registry.handles(obj)]
    if len(spec.anchors) == 2 and name != "rectangle":
        assert kinds[:2] == ["anchor", "anchor"]
    assert kinds.count("end") in (0, 2)


@pytest.mark.parametrize("name", ALL)
def test_dragging_a_handle_onto_itself_changes_nothing(name):
    """The inverse of the position: the strongest check of every formula, for every variant."""
    for label, obj in objects_of(name):
        old = registry.get_params(obj)
        for h in registry.handles(obj):
            changes = registry.drag_handle(obj, h.name, h.x, h.y)
            assert set(changes) <= set(h.params), (name, h.name)
            new = registry.set_params(obj, changes)
            for k in registry.handles(new):
                was = next(q for q in registry.handles(obj) if q.name == k.name)
                assert _close((k.x, k.y), (was.x, was.y)), (name, label, h.name, k.name)
            now = registry.get_params(new)
            for key, value in changes.items():
                if isinstance(old[key], (int, float)) and not key.startswith("theta"):
                    assert now[key] == pytest.approx(old[key], abs=1e-5), (name, label, h.name, key)


@pytest.mark.parametrize("name", ALL)
def test_dragged_handles_follow_and_the_fixed_point_stays(name):
    for label, obj in objects_of(name):
        for h in registry.handles(obj):
            reach = 25.0 if h.value is None else 0.3 * max(abs(h.value), 1.0)
            for ux, uy in ((1.0, 0.3), (-0.2, 1.0), (0.6, -0.8)):
                if h.axis is not None:                     # sizes: outwards along their axis
                    if (ux, uy) != (1.0, 0.3):
                        continue
                    ux, uy = h.axis
                if h.kind == "angle":
                    reach = 0.2 * math.hypot(h.x - h.fixed[0], h.y - h.fixed[1])
                x, y = h.x + reach * ux, h.y + reach * uy
                changes = registry.drag_handle(obj, h.name, x, y)
                try:
                    new = registry.set_params(obj, changes)
                except ValueError as exc:
                    raise AssertionError(f"{name} {label} {h.name}: {exc}") from None
                nx, ny = _pos(new, h.name)
                where = (name, label, h.name)
                if h.kind in ("anchor", "end", "point"):
                    if h.kind != "end" or math.hypot(x - h.fixed[0], y - h.fixed[1]) > 3 * \
                            registry.get_params(obj)["scale_factor"]:
                        assert _close((nx, ny), (x, y)), where
                    if h.kind == "end":
                        other = next(k.name for k in registry.handles(obj)
                                     if k.kind == "end" and k.name != h.name)
                        assert _close(_pos(new, other), h.fixed), where
                    if h.kind == "anchor" and h.fixed:
                        assert any(_close((k.x, k.y), h.fixed) for k in registry.handles(new)), where
                elif h.kind == "size":
                    k = next(k for k in registry.handles(new) if k.name == h.name)
                    if (h.fixed and k.fixed and name in ("mass", "cross_section", "rectangle")
                            and "cx" in h.params):
                        assert _close(k.fixed, h.fixed), where            # the opposite edge
                    assert k.value != pytest.approx(h.value, abs=1e-9), where
                else:
                    c = h.fixed
                    a = math.degrees(math.atan2(ny - c[1], nx - c[0]))
                    b = math.degrees(math.atan2(y - c[1], x - c[0]))
                    assert abs((a - b + 180) % 360 - 180) < 1e-3, where


@pytest.mark.parametrize("name", ALL)
def test_absurd_drags_give_valid_parameters(name):
    """Onto the fixed point, through it, far away: the parameters stay valid and the element
    can still be built and dragged back."""
    for label, obj in objects_of(name):
        for h in registry.handles(obj):
            c = h.fixed or (h.x, h.y)
            for x, y in (c, (2 * c[0] - h.x, 2 * c[1] - h.y), (c[0] + 1e-9, c[1]), (3e3, -3e3)):
                changes = registry.drag_handle(obj, h.name, x, y)
                json.dumps(changes)
                new = registry.set_params(obj, changes)
                if h.kind == "end":
                    other = next(k.name for k in registry.handles(obj)
                                 if k.kind == "end" and k.name != h.name)
                    assert _close(_pos(new, other), h.fixed, 2e-4), (name, label, h.name)


def test_the_two_reference_points_of_a_thickness_are_the_arrow_tips():
    d = registry.create("dimension_thickness", cx=0, cy=0, thickness=40, scale_factor=10)
    tips = [o["points"][0] for o in d["objects"] if o["type"] == "polygon"]
    ends = [(h.x, h.y) for h in registry.handles(d)]
    assert ends == [(-20, 0), (20, 0)]
    for e, t in zip(sorted(ends), sorted(tips)):
        assert math.hypot(e[0] - t[0], e[1] - t[1]) <= 0.051 * 10
    new = registry.set_params(d, registry.drag_handle(d, "end", 20, 30))
    p = new["c_params"]
    assert (p["cx"], p["cy"], p["thickness"]) == (0, 15, 50)
    assert p["angle_deg"] == pytest.approx(math.degrees(math.atan2(3, 4)))


def test_ends_of_forces_and_arrows():
    f = registry.create("force", cx=100, cy=0, scale_factor=20, arrow_length=3)
    assert [(h.name, h.x, h.y) for h in registry.handles(f)] == [("point", 100, 0), ("tail", 100, 70)]
    p = registry.drag_handle(f, "tail", 100 + 110, 0)                 # to the right of the point
    assert p == {"cx": 100, "cy": 0, "arrow_length": 5.0, "angle_deg": -90}
    p = registry.drag_handle(f, "point", 100, -30)                    # the tail stays
    assert p == {"cx": 100, "cy": -30, "arrow_length": 4.5, "angle_deg": 0}
    both = registry.create("arrow", cx=0, cy=0, length=80, scale_factor=20, heads="both")
    assert [(h.x, h.y) for h in registry.handles(both)] == [(-10, 0), (90, 0)]     # the tips
    p = registry.drag_handle(both, "tail", -30, 0)
    assert p == {"cx": -20, "cy": 0, "length": 100, "angle_deg": 0}
    turned = registry.create("arrow", cx=0, cy=0, length=80, angle_deg=350, scale_factor=20)
    assert registry.drag_handle(turned, "tip", 90, 0)["angle_deg"] == 360      # no jump to 0
    with pytest.raises(ValueError, match="no handle 'end'.*tail, tip"):
        registry.drag_handle(turned, "end", 0, 0)


def test_gear_sizes_are_independent():
    g = registry.create("gear_cut", r_i=12, r_a=45, b=30, scale_factor=13.5)
    assert [h.name for h in registry.handles(g)] == ["position", "inner", "outer", "width"]
    assert registry.drag_handle(g, "inner", 5, 20) == {"r_i": 20}
    assert registry.drag_handle(g, "width", 25, 0) == {"b": 50}
    assert set(registry.drag_handle(g, "outer", 0, 80)) == {"r_a"}
    assert registry.drag_handle(g, "inner", 0, 500)["r_i"] < 45 * (1 - 0.15 / 2)     # in the body
    assert registry.drag_handle(g, "outer", 0, 1)["r_a"] * (1 - 0.15 / 2) > 12       # around the bore
    side = registry.create("gear_side", r_i=12, r_a=45, scale_factor=13.5)
    assert [h.name for h in registry.handles(side)] == ["position", "inner", "outer"]


def test_arcs_keep_their_sense():
    a = registry.create("angle_arc", cx=0, cy=0, radius=50, theta1=0, theta2=60)
    end = lambda deg: (50 * math.cos(math.radians(deg)), 50 * math.sin(math.radians(deg)))
    assert registry.drag_handle(a, "end", *end(200)) == {"theta2": 200}        # not -160
    assert registry.drag_handle(a, "start", *end(-30)) == {"theta1": -30}
    assert registry.drag_handle(a, "start", *end(90)) == {"theta1": -270}      # past the end: around
    step = lambda v: 15 * round(v / 15)
    h = [h for h in registry.handles(a) if h.name == "end"][0]
    assert h.drag(*end(52), snap=step) == {"theta2": 45}
    back = registry.create("angle_arc", cx=0, cy=0, radius=50, theta1=60, theta2=0)      # clockwise
    assert registry.drag_handle(back, "end", *end(-40)) == {"theta2": -40}
    assert registry.drag_handle(back, "end", *end(90)) == {"theta2": -270}


def test_a_rectangle_stays_a_rectangle_other_polygons_move_one_corner():
    r = registry.create("rectangle", x0=0, y0=0, x1=100, y1=50)
    assert [h.name for h in registry.handles(r)] == [f"corner{i}" for i in (1, 2, 3, 4)] + [
        f"edge{i}" for i in (1, 2, 3, 4)]
    assert registry.drag_handle(r, "corner3", 120, 80)["points"] == [(0, 0), (120, 0), (120, 80),
                                                                    (0, 80)]
    assert registry.drag_handle(r, "corner1", 10, -20)["points"] == [(10, -20), (100, -20),
                                                                     (100, 50), (10, 50)]
    assert registry.drag_handle(r, "edge2", 130, 999)["points"] == [(0, 0), (130, 0), (130, 50),
                                                                    (0, 50)]
    assert registry.drag_handle(r, "edge1", 0, 10)["points"] == [(0, 10), (100, 10), (100, 50),
                                                                 (0, 50)]
    down = registry.create("rectangle", x0=0, y0=50, x1=100, y1=0)           # drawn downwards
    assert registry.drag_handle(down, "edge3", 0, -10)["points"] == [(0, 50), (100, 50),
                                                                     (100, -10), (0, -10)]
    from MechanicsSketches import base
    turned = base.rotate(r, 0, 0, 30)
    new = registry.drag_handle(turned, "corner3", 0, 200)["points"]
    u, v = [(new[1][i] - new[0][i]) for i in (0, 1)], [(new[3][i] - new[0][i]) for i in (0, 1)]
    assert abs(u[0] * v[0] + u[1] * v[1]) < 1e-2 and _close(new[2], (0, 200))
    assert _close(new[0], (0, 0))
    tri = registry.create("polygon", points=[(0, 0), (100, 0), (50, 80)])
    assert registry.drag_handle(tri, "point3", 60, 120)["points"] == [(0, 0), (100, 0), (60, 120)]


def test_unusable_parameters_and_groups_have_no_handles():
    assert registry.handles({"type": "group", "name": "g", "objects": []}) == []
    broken = registry.create("force", cx=0, cy=0)
    broken["c_params"]["scale_factor"] = "thick"
    assert registry.handles(broken) == []
    with pytest.raises(ValueError, match="none"):
        registry.drag_handle(broken, "tail", 0, 0)
