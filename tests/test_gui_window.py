# -*- coding: utf-8 -*-
"""The editor window driven like a user: mouse and keys on the canvas, the forms.

* every registry entry is placed with its library tool;
* every parameter of every element is edited through its form widget;
* move / handle / rotate drags, rubber band, Shift/Ctrl clicks, arrow keys;
* Edit and Arrange commands, undo/redo labels, context menu, zoom and pan;
* changes by an agent while the user has a selection or is dragging.

After the interactions the scene is compared with a scene freshly built
from the document (it must never drift).
"""
import json
import math
import os

import pytest
from MechanicsSketches.gui.qt import QPointF, Qt

from gui_helpers import (FakeBridge, assert_scene_matches, click, close_window, drag,  # noqa: F401
                         gui_guard, key, key_click, make_window, mouse, mouse_px, process,
                         type_keys, wheel)
from MechanicsSketches import registry
from MechanicsSketches.gui import widgets
from test_codegen import varied_params
from test_registry import sample_params

ALL = registry.element_names()
SHOWN = registry.element_names(library=True)
SF = 13.5
DIMENSIONS = ("dimension_arrow", "dimension_arrow_pp")


@pytest.fixture
def win():
    w = make_window()
    yield w
    close_window(w)


def _type_of(obj):
    return obj.get("c_type") or obj.get("type")


# =============================================================================
# library and placement
# =============================================================================

def test_library_lists_every_registry_entry(win):
    lib = win.library
    assert lib.names() == SHOWN and len(ALL) >= 59 and len(SHOWN) == len(ALL) - 2
    assert lib.tree.topLevelItemCount() == len(registry.CATEGORIES)
    lib.search.setText("festlager")
    assert lib.visible_names() == ["pinned_support"]
    lib.search.setText("kraft")
    assert {"force", "force_pull", "force_normal"} <= set(lib.visible_names())
    lib.search.setText("zzzz")
    assert lib.visible_names() == []
    lib.search.setText("")
    assert len(lib.visible_names()) == len(SHOWN)
    for name in SHOWN:      # every element has a non-empty icon
        assert not lib._items[name].icon(0).isNull(), name


def test_one_entry_for_fixed_support_ground_and_wall(win):
    """The owner's request: the hatchings are gone from the library and the Insert menu; searching
    for them finds the fixed support. Their tools, files and objects still work."""
    for word in ("bodenschraffur", "wandschraffur", "ground hatching", "wall hatching",
                 "einspannung"):
        win.library.search.setText(word)
        assert win.library.visible_names() == ["fixed_support"], word
    win.library.search.setText("")
    from MechanicsSketches.gui.i18n import label_of
    shown = [a.text() for m in win.menuBar().actions() if m.text() == "&Insert"
             for sub in m.menu().actions() for a in sub.menu().actions()]
    assert shown == [label_of(registry.get_spec(n)) for n in SHOWN]
    assert "Fixed support" in shown and "Ground hatching" not in shown


@pytest.mark.parametrize("name", ALL)
def test_place_every_element_with_its_tool(win, name):
    spec = registry.get_spec(name)
    win.set_tool("place:" + name)
    assert win.state()["tool"] == "place:" + name
    v = win.view
    if name in DIMENSIONS:           # two measured points, then the place of the dimension line
        for x, y in ((40, 50), (160, 50), (100, 100)):
            mouse(v, "move", x, y)
            click(v, x, y)
    elif spec.placement == "point":
        mouse(v, "move", 100, 50)
        click(v, 100, 50)
    elif spec.placement == "two_points":
        mouse(v, "move", 0, 0)
        click(v, 0, 0)
        mouse(v, "move", 120, 30)
        click(v, 120, 30)
    else:
        for x, y in ((0, 0), (60, 0), (60, 40)):
            mouse(v, "move", x, y)
            click(v, x, y)
        key(v, Qt.Key.Key_Return)
    process()
    doc = win.document
    assert len(doc.ids()) == 1, f"{name}: {doc.ids()}"
    obj = doc.get(doc.ids()[0])
    expected = spec.stored_type if spec.kind == "primitive" else name
    assert _type_of(obj) == expected
    params = registry.get_params(obj)
    if name in DIMENSIONS:           # helper lines of 30 end at the measured points
        assert (params["helper_line_1_length"], params["helper_line_2_length"]) == (30, 30)
        assert [tuple(p) for p in registry.anchor_points(obj)][0] == \
            ((100, 80) if spec.placement == "point" else (40, 80))
    elif spec.placement == "point":
        (ax, ay), = spec.anchors
        assert (params[ax], params[ay]) == (100, 50)
    elif spec.placement == "two_points" and spec.name != "rectangle":
        (ax, ay), (bx, by) = spec.anchors
        assert (params[ax], params[ay], params[bx], params[by]) == (0, 0, 120, 30)
    elif spec.placement == "points":
        assert [list(p) for p in params["points"]] == [[0, 0], [60, 0], [60, 40]]
    assert win.state()["selection"] == doc.ids()
    assert win.state()["tool"] == "select"            # keep_tool is off
    assert doc.undo_stack_labels()[-1]["label"] == f"Add {spec.label_en}"
    assert_scene_matches(win.core.scene, doc)


def test_distributed_load_is_placed_along_a_span_and_towards_the_beam(win):
    """One click placed a distributed load 5 units long with a single arrow pointing away from the
    beam. Now: drag from one end of the span to the other; a click gives 4 scale factors; the arrows
    point towards the beam."""
    win.set_tool("place:distributed_load")
    assert "Drag along the span" in win.msg_label.text()
    drag(win.view, (0, 0), (120, 0))
    q = win.document.get(win.document.ids()[-1])["c_params"]
    assert (q["cx"], q["cy"], q["length"], q["angle_deg"]) == (60, 0, 120, 0)
    assert q["distribution"] == -0.5
    win.set_tool("place:distributed_load")
    drag(win.view, (200, 0), (100, 0))              # right to left: the load hangs below the line
    q = win.document.get(win.document.ids()[-1])["c_params"]
    assert (q["cx"], q["length"], abs(q["angle_deg"])) == (150, 100, 180)
    win.set_tool("place:distributed_load")
    mouse(win.view, "move", 50, 50)
    click(win.view, 50, 50)
    q = win.document.get(win.document.ids()[-1])["c_params"]
    assert (q["cx"], q["cy"], q["length"]) == (50, 50, 4 * 30)
    assert_scene_matches(win.core.scene, win.document)


def test_fixed_support_is_placed_as_ground_or_wall_by_dragging(win):
    """It replaces the ground hatching, which was dragged along its length."""
    for a, b, angle in (((0, 0), (120, 0), 90), ((0, 0), (0, -80), 0), ((0, 0), (0, 80), 180)):
        win.set_tool("place:fixed_support")
        drag(win.view, a, b)
        q = win.document.get(win.document.ids()[-1])["c_params"]
        assert (q["cx"], q["cy"]) == ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert q["abs_length"] == math.hypot(b[0] - a[0], b[1] - a[1]) and q["angle_deg"] == angle
        win.document.undo()
    win.set_tool("place:fixed_support")
    click(win.view, 50, 50)                                    # a click: the usual symbol
    q = win.document.get(win.document.ids()[-1])["c_params"]
    assert (q["cx"], q["cy"], q["abs_length"], q["length"]) == (50, 50, None, 1.0)


def test_two_point_element_by_dragging_and_escape(win):
    win.set_tool("place:beam")
    drag(win.view, (0, 0), (200, 0))
    beam = win.document.get(win.document.ids()[0])
    assert (beam["c_params"]["ax"], beam["c_params"]["bx"]) == (0, 200)
    win.set_tool("place:force")
    key(win.view, Qt.Key.Key_Escape)
    assert win.state()["tool"] == "select"


def test_keep_tool_active_places_repeatedly(win):
    win.library.keep.setChecked(True)
    win.set_tool("place:hinge")
    for x in (0, 50, 100):
        click(win.view, x, 0)
    assert len(win.document.ids()) == 3 and win.state()["tool"] == "place:hinge"
    win.library.keep.setChecked(False)


def test_snapping_grid_objects_and_angle(win):
    win.document.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": SF})
    win.set_tool("place:hinge")
    click(win.view, 297.5, 1.5)                    # within 8 px of the beam end: object snap
    h = win.document.get(win.document.ids()[-1])
    assert (h["c_params"]["cx"], h["c_params"]["cy"]) == (300, 0)
    win.settings.set("snap_objects", False)
    win.set_tool("place:hinge")
    click(win.view, 103, 48)                         # grid 10
    h = win.document.get(win.document.ids()[-1])
    assert (h["c_params"]["cx"], h["c_params"]["cy"]) == (100, 50)
    win.set_tool("place:line")
    click(win.view, 0, 100)
    mouse(win.view, "move", 100, 120, mods=Qt.KeyboardModifier.ShiftModifier)
    click(win.view, 100, 120, mods=Qt.KeyboardModifier.ShiftModifier)      # Shift: 15 degree steps
    ln = registry.get_params(win.document.get(win.document.ids()[-1]))
    ang = math.degrees(math.atan2(ln["y1"] - ln["y0"], ln["x1"] - ln["x0"]))
    assert abs(ang / 15 - round(ang / 15)) < 1e-9
    win.set_tool("place:hinge")
    click(win.view, 203, 48, mods=Qt.KeyboardModifier.AltModifier)    # Alt: no snapping
    h = win.document.get(win.document.ids()[-1])
    assert (h["c_params"]["cx"], h["c_params"]["cy"]) == pytest.approx((203, 48), abs=0.6)
    win.settings.set("snap_objects", True)


def test_polyline_backspace_and_escape(win):
    win.set_tool("place:polyline")
    for p in ((0, 0), (50, 0), (50, 50)):
        click(win.view, *p)
    key(win.view, Qt.Key.Key_Backspace)                  # removes (50, 50), no object deleted
    key(win.view, Qt.Key.Key_Return)
    pl = win.document.get(win.document.ids()[0])
    assert [list(p) for p in pl["points"]] == [[0, 0], [50, 0]]


def test_text_tool_focuses_the_text_field(win):
    win.set_tool("place:text")
    click(win.view, 10, 10)
    process()
    ed = win.properties.editor("text")
    assert ed is not None and ed.hasFocus()
    type_keys(ed, "$M_A$")
    key_click(ed, Qt.Key.Key_Return)
    t = win.document.get(win.document.ids()[0])
    assert t["text"] == "$M_A$"


def test_place_from_library_double_click_and_drop(win):
    win.library.elementActivated.emit("force")
    win.view.elementDropped.emit("beam", 10.0, 20.0)
    types = [_type_of(win.document.get(i)) for i in win.document.ids()]
    assert types == ["force", "beam"]
    b = win.document.get(win.document.ids()[1])["c_params"]
    assert (b["ax"], b["ay"]) == (10, 20)


# =============================================================================
# property forms
# =============================================================================

def test_number_fields_parse_hostile_input_quickly():
    """'9**9**9' in a number field computed a 370-million-digit integer: the editor froze for minutes."""
    import time
    from MechanicsSketches.gui.widgets import parse_number
    assert parse_number("1,5") == 1.5 and parse_number("2*13,5") == 27.0
    assert parse_number("2**10") == 1024 and parse_number("pi/4") == pytest.approx(0.7853981634)
    for bad in ("9**9**9", "10**400", "9" * 400, "1.000,5", "abc", "", "(-8)**(1/3)",
                "-" * 150 + "1" + "**2" * 20):
        t0 = time.monotonic()
        with pytest.raises(ValueError):
            parse_number(bad)
        assert time.monotonic() - t0 < 1.0, bad


def _new_value(p, current, varied):
    if p.required and p.kind == "float":
        return (current or 0) + 10
    if p.kind == "choice":
        return next(c for c in p.choices if c != current)
    if p.optional and p.kind != "expr":
        return varied if varied is not None else (current if current is not None else 2.0)
    if p.kind == "bool":
        return not current
    if p.kind == "points":
        return [list(q) for q in current] + [[100.0, 100.0]]
    if p.kind == "text" and varied == current:
        return "X"
    return varied


def _type_into(ed, text):
    ed.setFocus()
    ed.selectAll()
    key_click(ed, Qt.Key.Key_Delete)
    type_keys(ed, text)
    key_click(ed, Qt.Key.Key_Return)


def _enter(editor, p, value):
    """Feed a value through the widget the way a user would."""
    if isinstance(editor, widgets.OptionalEdit):
        if value is None:
            if not editor.auto.isChecked():
                editor.auto.click()
            return
        if editor.auto.isChecked():
            editor.auto.click()      # commits the guess
            process()
        editor = editor.inner
    if isinstance(editor, widgets.NumberEdit):
        _type_into(editor, widgets.format_number(value, editor.integer))
    elif isinstance(editor, widgets.ExprEdit):
        _type_into(editor, widgets.ExprEdit.to_text(value) if value is not None else "")
    elif isinstance(editor, widgets.TextEdit):
        _type_into(editor, value)
    elif isinstance(editor, widgets.BoolEdit):
        if editor.isChecked() != bool(value):
            editor.click()
    elif isinstance(editor, widgets.ChoiceEdit):
        i = editor.choices.index(value)
        editor.setCurrentIndex(i)
        editor.activated.emit(i)
    elif isinstance(editor, widgets.ColorEdit):
        _type_into(editor.combo.lineEdit(), value)
    elif isinstance(editor, widgets.LinestyleEdit):
        _type_into(editor.lineEdit(), widgets.LinestyleEdit.to_text(value))
    elif isinstance(editor, widgets.PointsEdit):
        if len(value) > editor.table.rowCount():
            editor.add_btn.click()
            process()
        last = len(value) - 1
        editor.table.item(last, 0).setText(widgets.format_number(value[last][0]))
        editor.table.item(last, 1).setText(widgets.format_number(value[last][1]))
    else:
        raise AssertionError(f"no input for {type(editor).__name__}")


def _norm(v):
    return json.loads(json.dumps(v))


@pytest.mark.parametrize("name", ALL)
def test_edit_every_parameter_through_its_widget(win, name):
    spec = registry.get_spec(name)
    doc = win.document
    oid = doc.add(name, sample_params(spec) if spec.kind == "component" else
                  sample_params(spec))
    win.core.set_selection([oid])
    process()
    if name == "rectangle":          # stored and edited as a polygon
        spec = registry.get_spec("polygon")
    varied = varied_params(spec)
    edited = 0
    for p in spec.params:
        obj = doc.get(oid)
        current = registry.get_params(obj).get(p.name)
        value = _new_value(p, current, varied.get(p.name, current))
        if p.kind == "float" and value is not None and p.max is not None:
            value = min(value, p.max)
        if _norm(value) == _norm(current):
            continue
        ed = win.properties.editor(p.name)
        assert ed is not None, f"{name}: no widget for {p.name}"
        n_steps = len(doc.undo_stack_labels())
        _enter(ed, p, value)
        process()
        got = registry.get_params(doc.get(oid)).get(p.name)
        err = win.properties._errors[p.name]
        assert not err.isVisible(), f"{name}.{p.name}: {err.text()}"
        if p.kind == "points":
            assert [list(q) for q in got] == [list(q) for q in value], f"{name}.{p.name}"
        elif p.kind == "expr":
            assert got == value, f"{name}.{p.name}: {got!r} != {value!r}"
        elif p.kind in ("float", "int") and value is not None:
            assert got == pytest.approx(value), f"{name}.{p.name}: {got!r} != {value!r}"
        elif p.kind == "linestyle":
            assert _norm(got) == _norm(value)
        else:
            assert got == value, f"{name}.{p.name}: {got!r} != {value!r}"
        assert len(doc.undo_stack_labels()) >= n_steps + 1
        assert doc.undo_stack_labels()[-1]["label"].startswith("Edit ")
        edited += 1
    assert edited >= 3
    assert_scene_matches(win.core.scene, doc)
    while doc.can_undo:          # every edit is undoable and the form follows
        doc.undo()
    process()
    assert not doc.ids()


def test_invalid_input_shows_message_and_changes_nothing(win):
    doc = win.document
    f = doc.add("force", {"scale_factor": SF})
    win.core.set_selection([f])
    rev = doc.revision
    _type_into(win.properties.editor("scale_factor"), "-3")
    process()
    assert doc.revision == rev
    assert win.properties._errors["scale_factor"].isVisible()
    assert "too small" in win.properties._errors["scale_factor"].text()
    _type_into(win.properties.editor("color").combo.lineEdit(), "notacolour")
    assert doc.revision == rev and "unknown colour" in win.properties._errors["color"].text()
    _type_into(win.properties.editor("angle_deg"), "abc")
    assert doc.revision == rev
    _type_into(win.properties.editor("angle_deg"), "2*45")        # arithmetic is allowed
    assert doc.get(f)["c_params"]["angle_deg"] == 90


def test_multi_selection_edits_common_parameters_in_one_step(win):
    doc = win.document
    a = doc.add("force", {"scale_factor": SF, "color": "red"})
    b = doc.add("moment", {"cx": 100, "scale_factor": 20})
    win.core.set_selection([a, b])
    process()
    sf = win.properties.editor("scale_factor")
    assert sf.text() == "" and sf.placeholderText() == "(mixed)"
    assert win.properties.editor("tip_at_surface") is None        # not common
    n = len(doc.undo_stack_labels())
    _type_into(win.properties.editor("color").combo.lineEdit(), "blue")
    assert doc.get(a)["c_params"]["color"] == doc.get(b)["c_params"]["color"] == "blue"
    assert len(doc.undo_stack_labels()) == n + 1
    assert doc.undo_stack_labels()[-1]["label"] == "Edit color (2 objects)"


def test_name_field_and_sketch_name(win):
    doc = win.document
    f = doc.add("force", {"scale_factor": SF})
    win.core.set_selection([f])
    _type_into(win.properties.editor("__name"), "F1")
    assert doc.get(f)["name"] == "F1"
    assert win.tree.item_for(f).text(0) == "F1"
    win.core.set_selection([])
    process()
    _type_into(win.properties.editor("__sketch_name"), "Kragarm")
    assert doc.name == "Kragarm"
    item = win.tree.item_for(f)
    item.setText(0, "F2")                                          # rename in the tree
    assert doc.get(f)["name"] == "F2"


# =============================================================================
# canvas interaction
# =============================================================================

def _beam_scene(win):
    doc = win.document
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": SF})
    f = doc.add("force", {"cx": 150, "cy": 0, "scale_factor": SF})
    h = doc.add("hinge", {"cx": 300, "cy": 0, "scale_factor": SF})
    process()
    return b, f, h


def test_click_selects_shift_and_ctrl_toggle_escape_clears(win):
    b, f, h = _beam_scene(win)
    click(win.view, 150, 30)                         # the force arrow above the beam
    assert win.state()["selection"] == [f]
    click(win.view, 60, 0, mods=Qt.KeyboardModifier.ShiftModifier)
    assert win.state()["selection"] == [f, b]
    click(win.view, 150, 30, mods=Qt.KeyboardModifier.ControlModifier)
    assert win.state()["selection"] == [b]
    click(win.view, 150, -200)                       # empty space
    assert win.state()["selection"] == []
    win.core.set_selection([b])
    key(win.view, Qt.Key.Key_Escape)
    assert win.state()["selection"] == []
    assert win.properties._ids == []
    assert win.tree.selectedItems() == []


def test_rubber_band_selects_touched_objects(win):
    b, f, h = _beam_scene(win)
    drag(win.view, (120, 60), (180, -30))
    assert set(win.state()["selection"]) == {b, f}
    drag(win.view, (280, 20), (320, -20), mods=Qt.KeyboardModifier.ShiftModifier)
    assert set(win.state()["selection"]) == {b, f, h}


def test_drag_moves_with_one_operation(win):
    b, f, h = _beam_scene(win)
    n = len(win.document.undo_stack_labels())
    drag(win.view, (150, 30), (190, 50))             # grab the arrow, grid snap 10
    p = win.document.get(f)["c_params"]
    assert (p["cx"], p["cy"]) == (190, 20) or (p["cx"], p["cy"]) == (190, 20.0)
    assert len(win.document.undo_stack_labels()) == n + 1
    assert win.document.undo_stack_labels()[-1]["label"] == "Move Force"
    assert_scene_matches(win.core.scene, win.document)
    win.document.undo()
    assert win.document.get(f)["c_params"]["cx"] == 150


def test_drag_selection_of_several_objects(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f, h])
    drag(win.view, (300, 0), (300, 40))
    assert win.document.get(f)["c_params"]["cy"] == 40
    assert win.document.get(h)["c_params"]["cy"] == 40
    assert win.document.get(b)["c_params"]["ay"] == 0


def test_click_without_drag_changes_nothing(win):
    b, f, h = _beam_scene(win)
    rev = win.document.revision
    mouse(win.view, "press", 150, 30)
    mouse(win.view, "move", 150.5, 30.5, buttons=Qt.MouseButton.LeftButton)   # below the threshold
    mouse(win.view, "release", 150.5, 30.5)
    assert win.document.revision == rev


def test_handle_drag_moves_one_anchor(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([b])
    process()
    handles = win.tool.handles()
    assert [hd[0] for hd in handles] == ["anchor", "anchor", "rotate"]
    drag(win.view, (300, 0), (300, 60))
    p = win.document.get(b)["c_params"]
    assert (p["ax"], p["ay"], p["bx"], p["by"]) == (0, 0, 300, 60)
    assert win.document.undo_stack_labels()[-1]["label"] == f"Move point of {b}"
    assert win.core.scene._previews == []
    assert_scene_matches(win.core.scene, win.document)


def test_polygon_point_handle(win):
    pid = win.document.add("polygon", {"points": [[0, 0], [100, 0], [50, 80]]})
    win.core.set_selection([pid])
    process()
    drag(win.view, (50, 80), (60, 120))
    assert [list(p) for p in win.document.get(pid)["points"]][2] == [60, 120]


def test_rotate_handle_turns_about_the_anchor(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f])
    process()
    rot = [hd for hd in win.tool.handles() if hd[0] == "rotate"][0]
    cx, cy = 150, 0                                   # the force's anchor is the pivot
    r = math.hypot(rot[1] - cx, rot[2] - cy)
    a0 = math.atan2(rot[2] - cy, rot[1] - cx)
    end = (cx + r * math.cos(a0 + math.radians(88)), cy + r * math.sin(a0 + math.radians(88)))
    drag(win.view, (rot[1], rot[2]), end, mods=Qt.KeyboardModifier.ShiftModifier)
    p = win.document.get(f)["c_params"]
    assert p["angle_deg"] == pytest.approx(90)
    assert (p["cx"], p["cy"]) == pytest.approx((150, 0))
    assert_scene_matches(win.core.scene, win.document)


def test_arrow_keys_nudge_by_grid_step(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([h])
    win.view.setFocus()
    key(win.view, Qt.Key.Key_Right)
    key(win.view, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    p = win.document.get(h)["c_params"]
    assert (p["cx"], p["cy"]) == (310, 100)


def test_double_click_selects_inside_a_group(win):
    doc = win.document
    a = doc.add("hinge", {"cx": 0, "cy": 0, "scale_factor": SF})
    c = doc.add("hinge", {"cx": 100, "cy": 0, "scale_factor": SF})
    g = doc.group([a, c], name="G")
    click(win.view, 100, 0)
    assert win.state()["selection"] == [g]
    mouse(win.view, "press", 100, 0)
    mouse(win.view, "release", 100, 0)
    mouse(win.view, "double", 100, 0)
    mouse(win.view, "release", 100, 0)
    assert win.state()["selection"] == [c]
    drag(win.view, (100, 0), (100, 50))               # moving a child inside the group
    assert doc.get(c)["c_params"]["cy"] == 50
    assert doc.parent_of(c) == g


# =============================================================================
# commands
# =============================================================================

def test_undo_redo_actions_show_labels(win):
    b, f, h = _beam_scene(win)
    assert win.a_undo.text() == "Undo Add Hinge" and win.a_undo.isEnabled()
    assert not win.a_redo.isEnabled()
    win.a_undo.trigger()
    assert win.a_redo.text() == "Redo Add Hinge"
    win.a_redo.trigger()
    assert win.document.has(h)
    hist = win.history.list
    assert hist.count() == 4 and hist.item(0).text() == "(start)"
    hist.itemClicked.emit(hist.item(1))               # back to after the first step
    assert win.document.ids() == [b]
    win.history.list.itemClicked.emit(win.history.list.item(3))
    assert win.document.ids() == [b, f, h]


def test_copy_paste_cut_duplicate_delete(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f])
    assert win.copy()
    new = win.paste()
    assert len(new) == 1 and win.state()["selection"] == new
    p = win.document.get(new[0])["c_params"]
    assert (p["cx"], p["cy"]) == (160, -10)
    win.paste()
    assert len(win.document.ids()) == 5
    win.core.set_selection([h])
    win.a_duplicate.trigger()
    assert len(win.document.ids()) == 6
    win.core.set_selection([b])
    win.a_cut.trigger()
    assert not win.document.has(b)
    win.paste()
    assert len(win.document.ids()) == 6
    win.core.select_all()
    win.a_delete.trigger()
    assert win.document.ids() == []
    win.view.setFocus()
    win.document.undo()
    assert len(win.document.ids()) == 6


def test_group_ungroup_explode_and_reorder(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f, h])
    win.a_group.trigger()
    g = win.state()["selection"][0]
    assert win.document.get(g)["type"] == "group" and win.document.ids() == [b, g]
    assert win.tree.item_for(g).childCount() == 2
    win.a_ungroup.trigger()
    assert set(win.state()["selection"]) == {f, h}
    win.core.set_selection([h])
    assert win.a_explode.isEnabled()
    win.a_explode.trigger()
    assert not win.document.has(h) and all(
        registry.object_kind(win.document.get(i)) == "primitive" for i in win.state()["selection"])
    win.core.set_selection([b])
    win.a_front.trigger()
    assert win.document.ids()[-1] == b
    win.a_back.trigger()
    assert win.document.ids()[0] == b
    assert_scene_matches(win.core.scene, win.document)


def test_tree_drop_reorders_within_parent(win):
    b, f, h = _beam_scene(win)
    tree = win.tree
    tree.clearSelection()
    tree.item_for(b).setSelected(True)

    class _Ev:                          # what QTreeWidget.dropEvent reads
        def __init__(self, pos):
            self._pos = pos
        def position(self):
            return self._pos
        def setDropAction(self, a):
            pass
        def accept(self):
            pass
    rect = tree.visualItemRect(tree.item_for(h))
    tree.dropIndicatorPosition = lambda: tree.DropIndicatorPosition.BelowItem
    tree.dropEvent(_Ev(QPointF(rect.center())))
    assert win.document.ids() == [f, h, b]


def test_align_and_distribute(win):
    doc = win.document
    ids = [doc.add("hinge", {"cx": x, "cy": y, "scale_factor": SF})
           for x, y in ((0, 0), (37, 20), (200, -15))]
    win.core.set_selection(ids)
    win.a_align["bottom"].trigger()
    ys = [doc.get(i)["c_params"]["cy"] for i in ids]
    assert ys == pytest.approx([-15, -15, -15])
    win.a_dist_x.trigger()
    xs = [doc.get(i)["c_params"]["cx"] for i in ids]
    assert xs[1] - xs[0] == pytest.approx(xs[2] - xs[1])


def test_rotate_commands(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f])
    win.a_rot_ccw.trigger()
    assert win.document.get(f)["c_params"]["angle_deg"] == pytest.approx(90)
    win.dialogs.answers["ask_float"] = 30.0
    win.a_rot_by.trigger()
    assert win.document.get(f)["c_params"]["angle_deg"] == pytest.approx(120)
    win.core.set_selection([b, h])
    win.a_rot_cw.trigger()
    p = win.document.get(b)["c_params"]
    assert p["ax"] == pytest.approx(p["bx"])          # the beam is vertical now


def test_commands_report_problems_in_the_status_bar(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f])
    win.a_align["left"].trigger()                    # disabled for one object
    win.run(win.core.align, [f], "left")
    assert "at least two" in win.msg_label.text()


# =============================================================================
# view
# =============================================================================

def test_zoom_pan_and_context_menu(win):
    b, f, h = _beam_scene(win)
    v = win.view
    s0 = v.scale_factor
    before = v.to_scene(QPointF(v.mapFromScene(QPointF(100, 0))))
    wheel(v, 100, 0, 120, Qt.KeyboardModifier.ControlModifier)
    assert v.scale_factor == pytest.approx(s0 * 1.15)
    after = v.to_scene(QPointF(v.mapFromScene(QPointF(100, 0))))
    assert abs(after.x() - before.x()) < 2 / v.scale_factor + 1e-6
    c0 = v.center()
    pa = v.mapFromScene(QPointF(100, 0))
    dx = 50 * v.scale_factor
    mouse_px(v, "press", pa.x(), pa.y(), button=Qt.MouseButton.RightButton)
    for k in range(1, 6):
        mouse_px(v, "move", pa.x() + dx * k / 5, pa.y(), buttons=Qt.MouseButton.RightButton)
    mouse_px(v, "release", pa.x() + dx, pa.y(), button=Qt.MouseButton.RightButton)
    c1 = v.center()
    assert c1.x() == pytest.approx(c0.x() - 50, abs=1.0)        # content follows the mouse
    assert win.document.revision == 3                              # panning edits nothing
    click(v, 150, 30, button=Qt.MouseButton.RightButton)                       # context menu on the force
    assert win.state()["selection"] == [f]
    menu = win._last_menu
    assert any(a.text() == "&Delete" for a in menu.actions())
    menu.close()
    win.zoom_fit()
    x0, y0, x1, y1 = v.visible_rect()
    r = win.core.visual_rect()
    assert x0 <= r.left() and x1 >= r.right() and y0 <= r.top() and y1 >= r.bottom()
    win.set_view(rect=(0, -10, 10, 10))
    assert win.state()["view"]["pixels_per_unit"] > 20


# =============================================================================
# changes from outside (agent, code) during user interaction
# =============================================================================

def test_agent_change_keeps_selection_and_updates_form(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([f])
    process()
    win.document.apply([{"op": "update", "id": f, "params": {"angle_deg": 45}}],
                       author="agent", label="Agent turns F")
    process()
    assert win.state()["selection"] == [f]
    assert win.properties.editor("angle_deg").text() == "45"
    assert f in win.view._flashes
    win.document.apply([{"op": "remove", "ids": [f]}], author="agent")
    assert win.state()["selection"] == []
    assert win.properties._ids == []


def test_agent_change_during_a_drag(win):
    b, f, h = _beam_scene(win)
    v = win.view
    mouse(v, "press", 150, 30)
    for x in (155, 160, 170):
        mouse(v, "move", x, 30, buttons=Qt.MouseButton.LeftButton)
    # the agent edits the dragged force and another object mid-drag
    win.document.apply([{"op": "update", "id": f, "params": {"color": "red"}},
                        {"op": "move", "ids": [h], "dx": 0, "dy": 10}], author="agent")
    it = win.core.scene.item_for(f)
    assert it.child_items[0].pos().x() == pytest.approx(20)          # offset re-applied
    mouse(v, "move", 180, 30, buttons=Qt.MouseButton.LeftButton)
    mouse(v, "release", 180, 30)
    p = win.document.get(f)["c_params"]
    assert (p["cx"], p["color"]) == (180, "red")
    assert win.document.get(h)["c_params"]["cy"] == 10
    assert_scene_matches(win.core.scene, win.document)
    # the agent deletes the object while it is being dragged: the drag is dropped
    mouse(v, "press", 180, 30)
    mouse(v, "move", 200, 30, buttons=Qt.MouseButton.LeftButton)
    win.document.apply([{"op": "remove", "ids": [f]}], author="agent")
    mouse(v, "move", 210, 30, buttons=Qt.MouseButton.LeftButton)
    mouse(v, "release", 210, 30)
    assert not win.document.has(f)
    assert_scene_matches(win.core.scene, win.document)


def test_agent_change_during_handle_drag_and_placement(win):
    b, f, h = _beam_scene(win)
    win.core.set_selection([b])
    process()
    v = win.view
    mouse(v, "press", 300, 0)
    mouse(v, "move", 300, 30, buttons=Qt.MouseButton.LeftButton)
    win.document.apply([{"op": "update", "id": b, "params": {"color": "blue"}}], author="agent")
    mouse(v, "move", 300, 40, buttons=Qt.MouseButton.LeftButton)
    mouse(v, "release", 300, 40)
    p = win.document.get(b)["c_params"]
    assert (p["by"], p["color"]) == (40, "blue")
    assert_scene_matches(win.core.scene, win.document)
    win.set_tool("place:beam")
    click(v, 0, 100)
    win.document.apply([{"op": "remove", "ids": [h]}], author="agent")
    click(v, 100, 100)
    assert _type_of(win.document.get(win.document.ids()[-1])) == "beam"
    assert_scene_matches(win.core.scene, win.document)


def test_large_sketch_select_all_and_delete_stay_fast(win):
    """With 1000 objects select all took 21 s and deleting them grew quadratically (3000: 47 s / 22 s)."""
    import time
    doc = win.document
    doc.apply([{"op": "add", "type": "hinge" if i % 2 else "line",
                "params": ({"cx": 10 * i, "cy": 0} if i % 2 else
                           {"x0": 10 * i, "y0": 0, "x1": 10 * i + 5, "y1": 5})} for i in range(1000)])
    process()
    t0 = time.monotonic()
    win.core.select_all()
    process()
    t_select = time.monotonic() - t0
    assert len(win.tree.selectedItems()) == 1000
    t0 = time.monotonic()
    win.delete()
    process()
    t_delete = time.monotonic() - t0
    assert doc.ids() == []
    assert t_select < 5 and t_delete < 5, (t_select, t_delete)


def test_property_rows_use_readable_labels_and_keep_the_raw_name(win, monkeypatch):
    """Rows were labelled with the raw names (cx, angle_deg). The row shows ParamSpec.label_for(lang)
    in the interface language; the raw name - which the code panel and agents use - stays in the
    tooltip. A registry without label_for (older element code) keeps the raw name as the label."""
    from MechanicsSketches import registry
    from MechanicsSketches.registry import ParamSpec
    from MechanicsSketches.gui import i18n
    win.place_at("force", 0, 0)
    process()
    panel = win.properties
    p = registry.get_spec("force").param("angle_deg")
    assert panel._labels["angle_deg"].text() == p.label_for("en") != "angle_deg"
    assert panel._labels["angle_deg"].toolTip().startswith("angle_deg: ")

    def reselect():
        win.core.set_selection([])
        win.core.set_selection(win.document.ids())
        process()
    monkeypatch.setattr(i18n, "_language", "de")
    reselect()
    assert panel._labels["angle_deg"].text() == p.label_for("de")
    monkeypatch.delattr(ParamSpec, "label_for")
    reselect()
    assert panel._labels["angle_deg"].text() == "angle_deg"


def test_no_keyboard_shortcut_is_ambiguous(win):
    """Ctrl+Y sat twice on Redo (QKeySequence.Redo already holds it on Windows): Qt called it
    ambiguous and Ctrl+Y - as the manual and the Edit menu promise - did nothing."""
    from collections import defaultdict
    from MechanicsSketches.gui.qt import QAction, QKeySequence
    owners = defaultdict(list)
    for a in win.findChildren(QAction):
        for ks in a.shortcuts():
            owners[ks.toString(QKeySequence.SequenceFormat.PortableText)].append(a.text())
    assert not {k: v for k, v in owners.items() if len(v) > 1}
    redo = {ks.toString(QKeySequence.SequenceFormat.PortableText) for ks in win.a_redo.shortcuts()}
    assert {"Ctrl+Y", "Ctrl+Shift+Z"} <= redo


def test_f1_opens_the_manual_of_this_copy(win, monkeypatch):
    """Installed copies have it, too: pyproject.toml puts docs*.md next to the modules."""
    from MechanicsSketches.gui import mainwindow
    opened = []
    monkeypatch.setattr(mainwindow.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    assert "F1" in [s.toString() for s in win.a_manual.shortcuts()]
    win.a_manual.trigger()
    package = os.path.dirname(os.path.abspath(registry.__file__))
    assert len(opened) == 1
    assert os.path.samefile(opened[0].toLocalFile(), os.path.join(package, "docs_editor.md"))
    repository = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(repository, "pyproject.toml"), encoding="utf-8") as f:
        assert '"/docs*.md"' in f.read()
