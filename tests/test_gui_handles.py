# -*- coding: utf-8 -*-
"""Direct manipulation on the canvas with real mouse events.

* every handle of every element is dragged: the handle follows the mouse, the
  fixed point stays, one undo step, undo restores the parameters exactly;
* dragging the selection frame scales one object or several;
* angles and sizes snap while snapping is on, Alt suspends it, Shift forces
  angle steps;
* what is shown on small objects, cursors, hints, clicks without a drag.
"""
import copy
import json
import math

import pytest
from MechanicsSketches.gui.qt import QPointF, Qt

from gui_helpers import (assert_scene_matches, click, close_window, drag, gui_guard,  # noqa: F401
                         key, make_window, mouse, mouse_px, process, to_view)
from MechanicsSketches import registry, to_python
from MechanicsSketches.document import SketchDocument
from MechanicsSketches.gui import overlay, tools

ALL = registry.element_names()
SF = 20.0
ALT, SHIFT = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def win():
    w = make_window()
    w.view.set_scale(3.0, QPointF(100, 0))
    yield w
    close_window(w)


def params_of(win, oid):
    return registry.get_params(win.document.get(oid))


def shown(win):
    return {h[3].name if h[3] else "rotate": h for h in win.tool.handles()}


def add(win, name, **params):
    oid = win.document.add(name, params)
    win.core.set_selection([oid])
    process()
    return oid


def text(win):
    return win.msg_label.text()


def example(name):
    """An element of ordinary size: every handle has room at 3 to 10 pixels per unit."""
    params = {"scale_factor": SF}
    spec = registry.get_spec(name)
    if name in ("line", "leader_line", "rectangle"):
        params = dict(x0=0, y0=0, x1=120, y1=60)
    elif spec.placement == "two_points":
        params.update(ax=0, ay=0, bx=150, by=40)
    more = {"arrow": dict(length=80, angle_deg=20), "distributed_load": dict(length=120, angle_deg=10),
            "shear_distributed_load": dict(length=120), "ground_hatching": dict(cx=0, cy=0, length=80),
            "wall_hatching": dict(cx=0, cy=0, length=80, angle_deg=30),
            "fixed_support": dict(angle_deg=90),
            "dimension_arrow": dict(length=90, angle_deg=45, helper_line_1_length=20,
                                    helper_line_2_length=20),
            "dimension_thickness": dict(thickness=50), "force": dict(cx=10, cy=5, angle_deg=30),
            "angle_arc": dict(cx=0, cy=0, radius=60, theta1=10, theta2=80),
            "right_angle_marker": dict(cx=0, cy=0), "torsion_spring": dict(cx=0, cy=0),
            "curved_beam": dict(theta1=20, theta2=130),
            "cross_section": dict(shape="I", b=80, h=100, t=12, tf=16, angle_deg=15),
            "mass": dict(angle_deg=15), "gear_cut": dict(r_i=15, r_a=60, b=40, angle_deg=10),
            "circle": dict(x=0, y=0, r=40), "ellipse": dict(x=0, y=0, rx=50, ry=30, angle=25),
            "arc": dict(x=0, y=0, width=80, height=80, theta1=10, theta2=120),
            "text": dict(x=0, y=0, text="Text", fontsize=20),
            "leader_line": dict(style="bezier", scale_factor=SF),
            "polygon": dict(points=[(0, 0), (80, 0), (40, 60)]),
            "polyline": dict(points=[(0, 0), (80, 0), (40, 60), (90, 90)])}
    if spec.kind == "primitive" and name not in ("line", "rectangle"):
        params = {}
    params.update(more.get(name, {}))
    return params


def zoom_until_shown(win, name):
    for s in (3.0, 5.0, 8.0, 14.0):
        if name in shown(win):
            return
        win.view.set_scale(s, QPointF(40, 10))
    assert name in shown(win), (name, list(shown(win)))


@pytest.mark.parametrize("name", ALL)
def test_drag_every_handle_of_every_element(win, name):
    """Alt: without snapping, so the handle must follow the mouse to the pixel."""
    oid = add(win, name, **example(name))
    doc = win.document
    declared = registry.handles(doc.get(oid))
    assert declared
    start = copy.deepcopy(registry.get_params(doc.get(oid)))
    for h in declared:
        zoom_until_shown(win, h.name)
        s = win.view.scale_factor
        d = 40.0 / s
        ux, uy = h.axis or (0.6, 0.8)
        end = (h.x + d * ux, h.y + d * uy)
        n = len(doc.undo_stack_labels())
        mouse(win.view, "press", h.x, h.y)
        for k in (0.25, 0.5, 0.75, 1.0):
            mouse(win.view, "move", h.x + k * d * ux, h.y + k * d * uy, buttons=Qt.MouseButton.LeftButton,
                  mods=ALT)
            assert len(doc.undo_stack_labels()) == n                    # only a preview so far
            assert len(win.core.scene._previews) == 1
        assert text(win), h.name                                         # the values
        win.view.grab()                                                  # paints the drag state
        mouse(win.view, "release", *end, mods=ALT)
        where = (name, h.name)
        assert len(doc.undo_stack_labels()) == n + 1, where
        now = registry.get_params(doc.get(oid))
        changed = {k for k in now if json.dumps(now[k]) != json.dumps(start[k])}
        assert changed and changed <= set(h.params), (where, changed)
        new = {q.name: q for q in registry.handles(doc.get(oid))}
        px = 1.6 / s                                                     # the event is on a pixel
        if h.kind in ("anchor", "end", "point"):
            assert math.hypot(new[h.name].x - end[0], new[h.name].y - end[1]) <= px, where
        elif h.kind == "size":
            assert new[h.name].value != pytest.approx(h.value, abs=1e-6), where
            along = (new[h.name].x - h.x) * ux + (new[h.name].y - h.y) * uy
            assert along > 0.4 * d, (where, along)                       # it moves with the mouse
        else:
            a = math.atan2(end[1] - h.fixed[1], end[0] - h.fixed[0])
            b = math.atan2(new[h.name].y - h.fixed[1], new[h.name].x - h.fixed[0])
            assert math.degrees(abs((a - b + math.pi) % (2 * math.pi) - math.pi)) < 1.5, where
        if h.kind == "end" or (h.kind == "anchor" and h.fixed):          # the other end stays
            other = next(q for q in declared if q.kind == h.kind and q.name != h.name)
            assert math.hypot(new[other.name].x - other.x, new[other.name].y - other.y) < 1e-4, where
        assert not win.core.scene._previews and win.tool._state is None
        assert_scene_matches(win.core.scene, doc)
        doc.undo()
        assert json.dumps(registry.get_params(doc.get(oid))) == json.dumps(start), where
        process()


@pytest.mark.parametrize("name", ["force", "gear_side", "cross_section", "rectangle", "arc"])
def test_escape_cancels_a_handle_drag(win, name):
    oid = add(win, name, **example(name))
    rev = win.document.revision
    for h in registry.handles(win.document.get(oid)):
        zoom_until_shown(win, h.name)
        drag(win.view, (h.x, h.y), (h.x + 20, h.y + 20), release=False)
        assert win.core.scene._previews
        key(win.view, Qt.Key.Key_Escape)
        assert not win.core.scene._previews and win.core.selection == [oid]
        mouse(win.view, "release", h.x + 20, h.y + 20)
    assert win.document.revision == rev
    assert_scene_matches(win.core.scene, win.document)


# =============================================================================
# snapping
# =============================================================================

def test_the_end_of_an_arrow_snaps_to_angle_steps_and_round_lengths(win):
    f = add(win, "force", cx=100, cy=0, scale_factor=SF)              # tail at (100, 70)
    drag(win.view, (100, 70), (172, 61))                             # about 40 degrees
    p = params_of(win, f)
    assert p["angle_deg"] == -45 and (p["cx"], p["cy"]) == (100, 0)
    tail = shown(win)["tail"]
    assert math.hypot(tail[1] - 100, tail[2]) == pytest.approx(90, abs=1e-4)
    drag(win.view, (tail[1], tail[2]), (103, 88))                    # upright: onto a grid line
    assert params_of(win, f)["angle_deg"] == 0 and shown(win)["tail"][2] == pytest.approx(90)
    drag(win.view, (100, 90), (172, 61), mods=ALT)                   # Alt: free
    assert abs(params_of(win, f)["angle_deg"] + 49.7) < 1
    win.document.undo()
    win.settings.set("snap_grid", False)
    drag(win.view, (100, 90), (172, 61))                             # snapping off: free
    assert abs(params_of(win, f)["angle_deg"] + 49.7) < 1
    win.document.undo()
    drag(win.view, (100, 90), (172, 61), mods=SHIFT)                 # Shift asks for the steps
    assert params_of(win, f)["angle_deg"] == -45


def test_an_end_lands_on_the_grid_although_the_other_does_not_lie_on_it(win):
    f = add(win, "force", cx=100, cy=0, scale_factor=13.5)            # tail at y = 47.25
    drag(win.view, (100, 0), (101, -28))
    p = params_of(win, f)
    assert (p["cx"], p["cy"], p["angle_deg"]) == (100, -30, 0)
    assert shown(win)["tail"][2] == pytest.approx(47.25, abs=1e-5)


def test_object_points_win_over_angle_steps(win):
    win.document.add("hinge", {"cx": 151, "cy": 53, "scale_factor": SF})
    a = add(win, "arrow", cx=0, cy=0, length=80, scale_factor=SF)     # tip at (90, 0)
    drag(win.view, (90, 0), (150, 52))
    tip = shown(win)["tip"]
    assert (tip[1], tip[2]) == pytest.approx((151, 53), abs=1e-4)
    assert params_of(win, a)["angle_deg"] == pytest.approx(math.degrees(math.atan2(53, 151)))


@pytest.mark.parametrize("name", ["dimension_arrow", "dimension_arrow_pp"])
def test_dimension_placed_dragged_and_moved(win, name):
    """From placing to editing: the clicked points stay the points one drags."""
    v = win.view
    b = win.document.add("beam", {"ax": 0, "ay": 0, "bx": 203, "by": 0, "scale_factor": 30})
    win.set_tool("place:" + name)
    for x, y in ((0, 0), (203, 0), (100, 60)):
        mouse(v, "move", x, y)
        click(v, x, y)
    d = win.core.selection[0]
    feet = lambda: [q for h in registry.handles(win.document.get(d)) if h.kind == "end"
                    for q in (h.x, h.y)]
    assert feet() == pytest.approx([0, 0, 203, 0])
    gap = params_of(win, d)["helper_line_1_length"]
    drag(v, (0, 0), (52, 3))                                # to the grid point (50, 0) ...
    # ... but (203, 0) is off the grid: the direction stays horizontal
    assert feet() == pytest.approx([50, 0, 203, 0])
    assert params_of(win, d)["helper_line_1_length"] == gap
    n = len(win.document.undo_stack_labels())
    h = shown(win)["distance"]
    drag(v, (h[1], h[2]), (h[1], h[2] + 33))
    assert params_of(win, d)["helper_line_1_length"] == params_of(win, d)["helper_line_2_length"] == \
        pytest.approx(gap + 35)                              # steps of 5 at this zoom
    assert feet() == pytest.approx([50, 0, 203, 0])
    assert len(win.document.undo_stack_labels()) == n + 1
    assert win.document.undo_stack_labels()[-1]["label"].startswith("Change extension lines of")
    h = shown(win)["distance"]
    drag(v, (h[1], h[2]), (h[1], -80.25))                    # across the beam: to the other side
    assert sorted(feet()) == pytest.approx(sorted([50, 0, 203, 0]))
    assert shown(win)["distance"][2] == pytest.approx(-(60 + 0.675 * 30))
    drag(v, (h[1] - 40, -80.25), (h[1] - 40 - 48, -78))      # moved as a whole: the near foot snaps
    assert min(feet()[0], feet()[2]) == pytest.approx(0) and b
    assert_scene_matches(win.core.scene, win.document)


def test_a_dimension_foot_takes_grid_points_from_a_grid_point(win):
    add(win, "dimension_arrow", cx=50, cy=0, length=100, scale_factor=SF)
    drag(win.view, (100, 0), (131, 42))
    h = shown(win)["end"]
    assert (h[1], h[2]) == pytest.approx((130, 40), abs=1e-4)
    drag(win.view, (h[1], h[2]), (131, 42), mods=SHIFT)
    assert params_of(win, win.core.selection[0])["angle_deg"] == pytest.approx(15)


def test_beam_ends_still_take_grid_points(win):
    """A beam is stored by two points: they belong on the grid, whatever the angle."""
    b = add(win, "beam", ax=0, ay=0, bx=100, by=0, scale_factor=SF)
    drag(win.view, (100, 0), (171, 32))
    p = params_of(win, b)
    assert (p["bx"], p["by"]) == (170, 30)
    drag(win.view, (170, 30), (171, 32), mods=SHIFT)
    p = params_of(win, b)
    assert math.degrees(math.atan2(p["by"], p["bx"])) == pytest.approx(15)


def test_sizes_snap_to_round_values(win):
    c = add(win, "circle", x=3, y=0, r=41)
    drag(win.view, (44, 0), (62, 9))                                  # 59.7 from the centre
    assert params_of(win, c)["r"] == 60
    drag(win.view, (63, 0), (75.7, 0), mods=ALT)
    assert params_of(win, c)["r"] == pytest.approx(72.7, abs=0.4)
    g = add(win, "gear_cut", cx=0, cy=0, r_i=12, r_a=45, b=30, scale_factor=SF)
    h = shown(win)["inner"]
    drag(win.view, (h[1], h[2]), (h[1] + 4, 21.3))
    p = params_of(win, g)
    assert (p["r_i"], p["r_a"], p["b"]) == (20, 45, 30)
    win.view.set_scale(30.0, QPointF(0, 20))                          # zoomed in: finer steps
    process()
    h = shown(win)["inner"]
    drag(win.view, (h[1], h[2]), (h[1], 21.3))
    assert params_of(win, g)["r_i"] == 21.5                           # steps of 0.5 = 10 / 20


def test_arc_angles_snap(win):
    a = add(win, "angle_arc", cx=0, cy=0, radius=60, theta1=0, theta2=50, scale_factor=SF)
    h = shown(win)["end"]
    drag(win.view, (h[1], h[2]), (-12, 58))                           # 101.7 degrees
    assert params_of(win, a)["theta2"] == 105
    h = shown(win)["end"]
    drag(win.view, (h[1], h[2]), (-12, 58), mods=ALT)
    assert params_of(win, a)["theta2"] == pytest.approx(101.7, abs=0.5)


def _turn(win, oid, degrees, mods=Qt.KeyboardModifier.NoModifier):
    """Drag the rotate handle by about ``degrees`` around the pivot."""
    r = shown(win)["rotate"]
    cx, cy = win.core.rotation_pivot([oid])
    a = math.atan2(r[2] - cy, r[1] - cx) + math.radians(degrees)
    d = math.hypot(r[1] - cx, r[2] - cy)
    drag(win.view, (r[1], r[2]), (cx + d * math.cos(a), cy + d * math.sin(a)), mods=mods)


def test_rotating_snaps_the_resulting_angle(win):
    f = add(win, "force", cx=100, cy=0, scale_factor=SF, angle_deg=10)
    _turn(win, f, 33)
    assert params_of(win, f)["angle_deg"] == pytest.approx(45)          # 43 -> 45, not 10 + 30
    _turn(win, f, 20, mods=ALT)
    assert params_of(win, f)["angle_deg"] == pytest.approx(65, abs=1)
    win.settings.set("snap_grid", False)
    _turn(win, f, 20)
    assert params_of(win, f)["angle_deg"] == pytest.approx(85, abs=1)
    _turn(win, f, 20, mods=SHIFT)
    assert params_of(win, f)["angle_deg"] == pytest.approx(105)
    win.settings.set("snap_grid", True)
    b = add(win, "beam", ax=0, ay=-50, bx=100, by=-41, scale_factor=SF)
    _turn(win, b, 22)                                                  # 5.1 + 22 degrees
    p = params_of(win, b)
    assert math.degrees(math.atan2(p["by"] - p["ay"], p["bx"] - p["ax"])) == pytest.approx(30)
    win.document.undo()
    win.core.set_selection([f, b])                                     # several: steps of the turn
    process()
    n = len(win.document.undo_stack_labels())
    r = shown(win)["rotate"]
    c = win.core.rotation_pivot([f, b])
    d = math.hypot(r[1] - c[0], r[2] - c[1])
    a0 = math.atan2(r[2] - c[1], r[1] - c[0])
    drag(win.view, (r[1], r[2]), (c[0] + d * math.cos(a0 + 0.5), c[1] + d * math.sin(a0 + 0.5)))
    assert len(win.document.undo_stack_labels()) == n + 1
    assert params_of(win, f)["angle_deg"] == pytest.approx(135)


# =============================================================================
# scaling at the frame
# =============================================================================

def frame(win):
    """(left, bottom, right, top) of the dashed frame in sketch units."""
    m = win.view.mapper()
    d = overlay.selection_frame(m, win.tool._selection_rects())
    x0, y1 = m.to_sketch(d.left(), d.top())
    x1, y0 = m.to_sketch(d.right(), d.bottom())
    return x0, y0, x1, y1


def test_drag_the_frame_scales_about_the_opposite_corner(win):
    """Here with Shift: a mass hangs on one point, see test_a_support_stays_on_its_beam_end."""
    m = add(win, "mass", cx=50, cy=20, width=80, height=40, scale_factor=SF, annotation="m")
    x0, y0, x1, y1 = frame(win)
    before = win.core.visual_rect([m])
    vp = win.view.viewport()
    mouse(win.view, "move", x1, y1 - 3)
    assert vp.cursor().shape() == Qt.CursorShape.SizeBDiagCursor and "resize" in text(win) and vp.toolTip()
    mouse(win.view, "move", x0, y1 - 3)
    assert vp.cursor().shape() == Qt.CursorShape.SizeFDiagCursor
    mouse(win.view, "move", 50, 32)                                    # inside: moves it
    assert vp.cursor().shape() == Qt.CursorShape.ArrowCursor and not vp.toolTip()
    n = len(win.document.undo_stack_labels())
    start = json.dumps(params_of(win, m))
    k = 0.5                                                            # half the diagonal further
    end = (x1 + k * (x1 - x0), y1 + k * (y1 - y0))
    drag(win.view, (x1, y1), end, mods=SHIFT, release=False)
    live = win.core.visual_rect([m])                                   # the preview: same items
    assert len(win.document.undo_stack_labels()) == n and "1.5" in text(win)
    label = registry.get_spec("mass").param("scale_factor").label
    assert f"{label} = 30" in text(win)
    win.view.grab()
    mouse(win.view, "release", *end, mods=SHIFT)
    p = params_of(win, m)
    assert (p["width"], p["height"], p["scale_factor"]) == (120, 60, 30)      # ratio kept
    after = win.core.visual_rect([m])
    assert after.left() == pytest.approx(before.left(), abs=0.05)      # the fixed corner
    assert after.top() == pytest.approx(before.top(), abs=0.05)
    for a, b in ((live.right(), after.right()), (live.bottom(), after.bottom())):
        assert a == pytest.approx(b, abs=0.3)                          # preview = result
    assert win.document.undo_stack_labels()[-1]["label"] == "Scale Mass (block) by 1.5"
    assert len(win.document.undo_stack_labels()) == n + 1
    assert_scene_matches(win.core.scene, win.document)
    win.document.undo()
    assert json.dumps(params_of(win, m)) == start


@pytest.mark.parametrize("corner", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_every_corner_shrinks_towards_its_opposite(win, corner):
    add(win, "rectangle", x0=0, y0=0, x1=100, y1=60, lw=1)
    oid = win.core.selection[0]
    x0, y0, x1, y1 = frame(win)
    grab = (x1 if corner[0] else x0, y1 if corner[1] else y0)
    away = (x0 if corner[0] else x1, y0 if corner[1] else y1)
    before = win.core.visual_rect([oid])
    drag(win.view, grab, (0.5 * (grab[0] + away[0]), 0.5 * (grab[1] + away[1])), mods=ALT)
    after = win.core.visual_rect([oid])
    assert after.width() == pytest.approx(0.5 * before.width(), rel=0.03)
    assert after.width() / after.height() == pytest.approx(before.width() / before.height(), rel=1e-6)
    fixed = lambda r: (r.left() if corner[0] else r.right(), r.top() if corner[1] else r.bottom())
    assert fixed(after) == pytest.approx(fixed(before), abs=1e-6)


def test_scale_several_objects_in_one_step(win):
    doc = win.document
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 120, "by": 0, "scale_factor": SF})
    f = doc.add("force", {"cx": 60, "cy": 0, "scale_factor": SF, "annotation": "F"})
    g = doc.group([doc.add("circle", {"x": 150, "y": 10, "r": 10})], name="G")
    win.core.set_selection([b, f, g])
    process()
    start = json.dumps(doc.to_sketch()["objects"])
    x0, y0, x1, y1 = frame(win)
    n = len(doc.undo_stack_labels())
    drag(win.view, (x1, y1), (x1 + 0.2 * (x1 - x0), y1 + 0.2 * (y1 - y0)))
    assert len(doc.undo_stack_labels()) == n + 1
    assert doc.undo_stack_labels()[-1]["label"] == "Scale 3 objects by 1.2"
    pb, pf = params_of(win, b), params_of(win, f)
    assert pb["bx"] - pb["ax"] == pytest.approx(144) and pf["scale_factor"] == 24
    assert pf["cx"] - pb["ax"] == pytest.approx(72) and pf["cy"] == pytest.approx(pb["ay"])
    assert doc.get(g)["objects"][0]["r"] == pytest.approx(12)
    assert_scene_matches(win.core.scene, doc)
    doc.undo()
    assert json.dumps(doc.to_sketch()["objects"]) == start


def test_a_support_stays_on_its_beam_end(win):
    """The frame of a single support resizes it about its hinge; Shift: about the opposite corner."""
    win.document.add("beam", {"ax": 100, "ay": 0, "bx": 200, "by": 0, "scale_factor": SF})
    s = add(win, "pinned_support", cx=100, cy=0, scale_factor=SF, annotation="A")
    x0, y0, x1, y1 = frame(win)
    mouse(win.view, "move", x1, y0)
    assert "Fixed: reference point (Shift: opposite corner)" in text(win)
    assert win.view.viewport().toolTip() == text(win)
    end = (100 + 1.5 * (x1 - 100), 1.5 * y0)              # 1.5 times as far from the hinge
    n = len(win.document.undo_stack_labels())
    drag(win.view, (x1, y0), end, release=False)
    assert "Size × 1.5 " in text(win) and "Fixed: reference point" in text(win)
    live, dashed = win.core.visual_rect([s]), frame(win)
    assert win.tool._scale_pivot == (100, 0)
    win.view.grab()
    mouse(win.view, "release", *end)
    p = params_of(win, s)
    assert (p["cx"], p["cy"], p["scale_factor"]) == (100, 0, 1.5 * SF)
    after = win.core.visual_rect([s])                     # what the preview and its frame showed
    for side in ("left", "right", "top", "bottom"):
        assert getattr(live, side)() == pytest.approx(getattr(after, side)(), abs=0.3), side
    assert dashed == pytest.approx(frame(win), abs=0.3)
    assert len(win.document.undo_stack_labels()) == n + 1
    assert_scene_matches(win.core.scene, win.document)
    win.document.undo()
    before = win.core.visual_rect([s])
    end = (x1 + 0.5 * (x1 - x0), y0 - 0.5 * (y1 - y0))
    drag(win.view, (x1, y0), end, mods=SHIFT, release=False)
    assert "Size × 1.5 " in text(win) and "Fixed: opposite corner" in text(win)
    mouse(win.view, "release", *end, mods=SHIFT)
    after = win.core.visual_rect([s])
    assert (after.left(), after.bottom()) == pytest.approx((before.left(), before.bottom()), abs=0.3)
    p = params_of(win, s)
    assert p["scale_factor"] == 1.5 * SF and (p["cx"], p["cy"]) != (100, 0)


@pytest.mark.parametrize("corner", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_a_force_stays_on_the_point_it_acts_on(win, corner):
    f = add(win, "force", cx=60, cy=10, scale_factor=SF, angle_deg=0, annotation="F")
    x0, y0, x1, y1 = frame(win)
    grab = (x1 if corner[0] else x0, y1 if corner[1] else y0)
    far = (60 + 1.6 * (grab[0] - 60), 10 + 1.6 * (grab[1] - 10))
    drag(win.view, grab, far)
    p = params_of(win, f)
    assert (p["cx"], p["cy"]) == (60, 10)
    if corner[1]:
        assert p["scale_factor"] == pytest.approx(1.6 * SF)
    else:                                                 # 24 px beside the point: less sensitive
        assert 1.3 * SF < p["scale_factor"] < 1.6 * SF
    point = next(h for h in registry.handles(win.document.get(f)) if h.name == "point")
    assert (point.x, point.y) == (60, 10)
    x0, y0, x1, y1 = frame(win)
    grab = (x1 if corner[0] else x0, y1 if corner[1] else y0)
    sf = p["scale_factor"]
    drag(win.view, grab, (0.5 * (grab[0] + 60), 0.5 * (grab[1] + 10)))
    p = params_of(win, f)
    assert (p["cx"], p["cy"]) == (60, 10) and p["scale_factor"] < sf


def test_what_stays_when_the_frame_is_dragged(win):
    """One reference point: that; two points, dimensions, primitives, several objects: the corner."""
    doc = win.document
    ids = {n: doc.add(n, example(n)) for n in ("hinge", "gear_cut", "distributed_load", "beam", "circle",
                                               "text", "dimension_arrow", "dimension_arrow_pp")}
    ids["group"] = doc.group([doc.add("force", {"scale_factor": SF})], name="G")
    fixed = {}
    for name, oid in ids.items():
        win.core.set_selection([oid])
        fixed[name] = [f[1] for f in win.tool._fixed_points()]
    point, corner, centre = "reference point", "opposite corner", "centre"
    assert fixed == {"hinge": [point, corner], "gear_cut": [point, corner],
                     "distributed_load": [point, corner], "beam": [corner, centre],
                     "circle": [corner, point], "text": [corner, point],
                     "dimension_arrow": [corner, point], "dimension_arrow_pp": [corner, centre],
                     "group": [corner, centre]}
    win.core.set_selection([ids["hinge"], ids["gear_cut"]])
    assert [f[1] for f in win.tool._fixed_points()] == [corner, centre]


def test_frame_drag_escape_shift_alt_and_limits(win):
    s = add(win, "pinned_support", cx=100, cy=0, scale_factor=SF)
    rev = win.document.revision
    x0, y0, x1, y1 = frame(win)
    drag(win.view, (x1, y0), (x1 + 30, y0 - 30), release=False)
    key(win.view, Qt.Key.Key_Escape)
    mouse(win.view, "release", x1 + 30, y0 - 30)
    assert win.document.revision == rev and win.core.selection == [s]
    assert_scene_matches(win.core.scene, win.document)
    drag(win.view, (x1, y0), (x1 + 30, y0 - 30))
    p = params_of(win, s)
    assert p["scale_factor"] > 25 and round(p["scale_factor"] / SF * 50, 6) % 1 == 0    # tidy factors
    win.document.undo()
    drag(win.view, (x1, y0), (x1 + 7.3, y0 - 4.1), mods=ALT)
    assert round(params_of(win, s)["scale_factor"] / SF * 50, 3) % 1 != 0      # free
    win.document.undo()
    for mods in (Qt.KeyboardModifier.NoModifier, SHIFT):                                # through the fixed point
        drag(win.view, (x1, y0), (x0 - 500, y1 + 500), mods=mods)
        assert 0 < params_of(win, s)["scale_factor"] < 0.5 * SF
        r = win.core.visual_rect([s])
        assert max(r.width(), r.height()) * win.view.scale_factor > 5  # still visible
        win.document.undo()
    x0, y0, x1, y1 = frame(win)
    drag(win.view, (100, y1), (100, y1 + 3), mods=ALT)                 # 9 px, right above the hinge
    assert SF < params_of(win, s)["scale_factor"] < 1.5 * SF           # not too sensitive there


def test_right_button_during_a_drag(win):
    """A right click cancels the drag; a right drag only moves the view."""
    c = add(win, "circle", x=0, y=0, r=30)
    rev = win.document.revision
    x0, y0, x1, y1 = frame(win)
    for start in ((x1, y1), (30, 0), (0, 30)):           # frame, radius handle, the circle's line
        drag(win.view, start, (start[0] + 20, start[1] + 20), release=False)
        assert win.tool._state in ("scale", "handle", "moving")
        click(win.view, start[0] + 20, start[1] + 20, button=Qt.MouseButton.RightButton)
        assert win.tool._state is None and getattr(win, "_last_menu", None) is None
        mouse(win.view, "release", start[0] + 20, start[1] + 20)
        assert win.document.revision == rev and win.core.selection == [c]
    assert_scene_matches(win.core.scene, win.document)
    drag(win.view, (30, 0), (50, 0), release=False)
    before, q = win.view.center().x(), to_view(win.view, 50, 0)
    mouse_px(win.view, "press", q.x(), q.y(), button=Qt.MouseButton.RightButton)
    for k in range(1, 7):
        mouse_px(win.view, "move", q.x() + 15 * k, q.y(), buttons=Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton)
    mouse_px(win.view, "release", q.x() + 90, q.y(), button=Qt.MouseButton.RightButton)
    assert win.view.center().x() == pytest.approx(before - 30, abs=1)
    mouse(win.view, "move", 50, 0, buttons=Qt.MouseButton.LeftButton)
    mouse(win.view, "release", 50, 0)
    assert params_of(win, c)["r"] == 50 and win.document.revision == rev + 1


def test_hovering_and_scaling_many_objects_stays_fast(win):
    import time
    win.document.apply([{"op": "add", "type": "force", "params": {
        "cx": 30 * (k % 40), "cy": 90 * (k // 40), "scale_factor": SF, "annotation": "F"}}
        for k in range(600)])
    win.core.select_all()
    process()
    x0, y0, x1, y1 = frame(win)
    t0 = time.monotonic()
    for k in range(50):
        mouse(win.view, "move", x1 - k, y1)
    t_hover = time.monotonic() - t0
    t0 = time.monotonic()
    drag(win.view, (x1, y1), (x1 + 100, y1 + 100), steps=10)
    t_scale = time.monotonic() - t0
    assert t_hover < 2 and t_scale < 8, (t_hover, t_scale)


def test_an_agent_edits_during_a_frame_drag(win):
    c = add(win, "circle", x=0, y=0, r=30)
    x0, y0, x1, y1 = frame(win)
    drag(win.view, (x1, y1), (x1 + (x1 - x0), y1 + (y1 - y0)), release=False)
    win.document.apply([{"op": "update", "id": c, "params": {"edgecolor": "red"}}], author="agent")
    assert win.core.visual_rect([c]).width() == pytest.approx(122, abs=2)       # still previewed
    mouse(win.view, "release", x1 + (x1 - x0), y1 + (y1 - y0))
    p = params_of(win, c)
    assert p["r"] == pytest.approx(60, abs=2) and p["edgecolor"] == "red"
    x0, y0, x1, y1 = frame(win)
    drag(win.view, (x1, y1), (x1 + 20, y1 + 20), release=False)
    win.document.apply([{"op": "remove", "ids": [c]}], author="agent")
    mouse(win.view, "release", x1 + 20, y1 + 20)
    assert not win.document.ids() and win.tool._state is None
    assert_scene_matches(win.core.scene, win.document)


# =============================================================================
# small objects, hovering, clicks
# =============================================================================

def test_small_objects_show_no_crowded_handles(win):
    g = add(win, "gear_cut", cx=0, cy=0, r_i=12, r_a=45, b=30, scale_factor=SF)
    v = win.view
    assert set(shown(win)) == {"position", "inner", "outer", "width", "rotate"}
    v.set_scale(0.6, QPointF(0, 0))                 # 29 x 58 px: some handles would overlap
    names = set(shown(win))
    hs = [h for h in win.tool.handles()]
    assert "position" in names and "inner" not in names
    for i, a in enumerate(hs):
        for b in hs[i + 1:]:
            assert math.hypot(a[1] - b[1], a[2] - b[2]) * 0.6 >= tools.HANDLE_SPACING_PX
    v.set_scale(0.2, QPointF(0, 0))                 # 10 x 19 px: only the knob to rotate
    assert set(shown(win)) == {"rotate"}
    drag(v, (0, 25), (100, 25))                     # the object itself can still be dragged
    assert params_of(win, g)["cx"] == 100
    line = add(win, "line", x0=0, y0=200, x1=100, y1=200, lw=1)
    v.set_scale(1.0, QPointF(50, 200))
    drag(v, (50, 201), (50, 240))                   # a thin line inside its frame: moves, too
    p = params_of(win, line)
    assert (p["x0"], p["y0"], p["x1"], p["y1"]) == (0, 240, 100, 240)
    short = add(win, "arrow", cx=0, cy=100, length=8, scale_factor=8)      # 12 px long
    v.set_scale(1.0, QPointF(0, 100))
    assert set(shown(win)) == {"rotate"}
    v.set_scale(4.0, QPointF(0, 100))
    assert set(shown(win)) == {"tail", "tip", "rotate"} and short


def test_rotate_knob_keeps_clear_of_a_point_above_the_drawing(win):
    add(win, "force", cx=0, cy=0, scale_factor=30, angle_deg=180)          # points up, tip below cy
    hs = shown(win)
    d = math.hypot(hs["rotate"][1] - hs["point"][1], hs["rotate"][2] - hs["point"][2])
    assert d * win.view.scale_factor >= 20


def test_hover_names_the_parameter_and_highlights_the_handle(win):
    add(win, "gear_cut", cx=0, cy=0, r_i=12, r_a=45, b=30, scale_factor=SF)
    vp = win.view.viewport()
    cursors = {"inner": Qt.CursorShape.SizeVerCursor, "outer": Qt.CursorShape.SizeVerCursor, "width": Qt.CursorShape.SizeHorCursor,
               "position": Qt.CursorShape.SizeAllCursor, "rotate": Qt.CursorShape.CrossCursor}
    words = {"inner": "Bore radius = 12", "outer": "Pitch radius = 45", "width": "Gear width = 30",
             "position": "move the point", "rotate": "rotate"}
    for name, h in shown(win).items():
        mouse(win.view, "move", h[1], h[2])
        assert vp.cursor().shape() == cursors[name], name
        assert words[name] in text(win) and vp.toolTip() == text(win), name
        assert list(shown(win))[win.tool._hover[1]] == name               # drawn filled
        win.view.grab()
    mouse(win.view, "move", 0, -300)
    assert vp.cursor().shape() == Qt.CursorShape.ArrowCursor and text(win) == "" and not vp.toolTip()
    from MechanicsSketches.gui import i18n
    i18n.set_language("de")
    try:
        h = shown(win)["inner"]
        mouse(win.view, "move", h[1], h[2])
        assert text(win) == "Ziehen ändert: Bohrungsradius = 12"
    finally:
        i18n.set_language("en")


def test_a_click_on_a_handle_or_the_frame_selects_what_lies_there(win):
    doc = win.document
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 120, "by": 0, "scale_factor": SF})
    h = doc.add("hinge", {"cx": 120, "cy": 0, "scale_factor": SF})
    win.core.set_selection([b])
    process()
    rev = doc.revision
    click(win.view, 120, 0)
    assert win.core.selection == [h] and doc.revision == rev
    win.core.set_selection([b])
    x0, y0, x1, y1 = frame(win)
    click(win.view, 60, y1)                                      # nothing else there
    assert win.core.selection == [b] and doc.revision == rev


def test_a_jittering_click_on_a_handle_changes_nothing(win):
    f = add(win, "force", cx=101.3, cy=2.7, scale_factor=SF)
    rev = win.document.revision
    mouse(win.view, "press", 101.3, 2.7)
    mouse(win.view, "move", 101.9, 2.7, buttons=Qt.MouseButton.LeftButton)
    mouse(win.view, "release", 101.9, 2.7)
    assert win.document.revision == rev and win.core.selection == [f]


def test_moving_an_arrow_by_its_shaft_snaps_its_point(win):
    """The end handles took the place of the anchor handle that moved the force; grabbed anywhere,
    the force's point lands on the grid or on another object's point."""
    b = win.document.add("beam", {"ax": 0, "ay": 0, "bx": 200, "by": 0, "scale_factor": SF})
    f = add(win, "force", cx=103.3, cy=20, scale_factor=SF)
    drag(win.view, (103.3, 61.7), (160, 51))
    p = params_of(win, f)
    assert (p["cx"], p["cy"]) == pytest.approx((160, 10))
    drag(win.view, (160, 60), (198, 48.5))                               # near the beam end
    p = params_of(win, f)
    assert (p["cx"], p["cy"]) == pytest.approx((200, 0)) and b


def test_rectangles_keep_their_corners_square(win):
    r = add(win, "rectangle", x0=0, y0=0, x1=100, y1=60)
    drag(win.view, (100, 60), (139, 82))
    assert [list(q) for q in params_of(win, r)["points"]] == [[0, 0], [140, 0], [140, 80], [0, 80]]
    drag(win.view, (140, 40), (161, 47))                                  # the right edge
    assert [list(q) for q in params_of(win, r)["points"]] == [[0, 0], [160, 0], [160, 80], [0, 80]]


# =============================================================================
# the hatchings that left the library
# =============================================================================

def test_a_file_with_the_old_hatchings_is_drawn_and_edited(win, tmp_path):
    doc = SketchDocument(name="alt")
    g = doc.add("ground_hatching", {"cx": 0, "cy": 0, "length": 100, "scale_factor": SF})
    w = doc.add("wall_hatching", {"cx": 120, "cy": 0, "length": 60, "scale_factor": SF,
                                  "side": "right"})
    path = str(tmp_path / "alt.msketch")
    doc.save(path)
    assert win.open_path(path)
    win.view.set_scale(3.0, QPointF(60, 0))
    assert win.document.load_report == [] and win.document.ids() == [g, w]
    assert win.core.visual_rect([g]).width() > 90
    win.core.set_selection([g])
    process()
    assert win.properties.editor("up") is not None
    drag(win.view, (50, 0), (50, 60), mods=ALT)
    p = params_of(win, g)
    assert p["length"] == pytest.approx(math.hypot(100, 60), abs=0.5)
    assert p["angle_deg"] == pytest.approx(math.degrees(math.atan2(60, 100)), abs=0.5)
    win.core.set_selection([w])
    process()
    x0, y0, x1, y1 = frame(win)
    drag(win.view, (x1, y1), (120 + 2 * (x1 - 120), 2 * y1))
    assert params_of(win, w)["length"] == 120 and params_of(win, w)["cx"] == 120 and params_of(win, w)["side"] == "right"
    assert_scene_matches(win.core.scene, win.document)
    assert "add_ground_hatching(" in to_python(win.document)
