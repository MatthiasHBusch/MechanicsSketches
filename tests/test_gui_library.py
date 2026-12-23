# -*- coding: utf-8 -*-
"""Element library list, defaults of new elements, dimensions and polygons drawn with the mouse.

* the icons of the list are drawn completely: inside their own canvas and inside their row;
* new elements get scale factor 30, also for users whose settings file was written by a version
  that stored every default;
* a dimension stands off from the two clicked points, its helper lines end exactly there;
* polygon and polyline: right click, Enter or double click finish, Esc cancels, a hint says so.
"""
import json
import math
import os
import subprocess
import sys

import pytest
from MechanicsSketches.gui.qt import (QColor, QImage, QPointF, QSize, Qt, QTreeWidget,
                                      QTreeWidgetItem)

from gui_helpers import (assert_scene_matches, click, close_window, drag, gui_guard,  # noqa: F401
                         key_click, make_window, mouse, mouse_px, process, to_view)
from MechanicsSketches import registry
from MechanicsSketches.gui import i18n, library_panel
from MechanicsSketches.gui.settings import DEFAULTS, Settings

ALL = registry.element_names()


@pytest.fixture
def win():
    w = make_window()
    yield w
    close_window(w)


# =============================================================================
# library list
# =============================================================================

def _ink(image, x, y):
    return QColor.fromRgba(image.pixel(x, y)).alpha() > 8


@pytest.mark.parametrize("ratio", [1.0, 1.25, 1.5, 2.0, 3.0])
@pytest.mark.parametrize("size", [(32, 20), (22, 22)])
def test_icons_are_drawn_completely_inside_their_canvas(size, ratio):
    """The outermost pixels stay free, something visible is drawn, and it fills the canvas."""
    w, h = size
    for name in ALL:
        scene, bounds = library_panel._icon_scene(name, w, h)
        im = library_panel._icon_image(scene, bounds, w, h, ratio)
        W, H = im.width(), im.height()
        assert (W, H) == (round(w * ratio), round(h * ratio))
        ink = [(x, y) for x in range(W) for y in range(H) if _ink(im, x, y)]
        assert ink, f"{name}: empty icon"
        x0, x1 = min(p[0] for p in ink), max(p[0] for p in ink)
        y0, y1 = min(p[1] for p in ink), max(p[1] for p in ink)
        assert x0 >= 1 and y0 >= 1 and x1 <= W - 2 and y1 <= H - 2, (name, x0, y0, x1, y1, W, H)
        fill = 0.5 if name == "text" else 0.75      # a text's height includes room for descenders
        assert x1 - x0 >= fill * W or y1 - y0 >= fill * H, f"{name}: the drawing is too small"
        darkest = max(QColor.fromRgba(im.pixel(x, y)).alpha() for x, y in ink)
        assert darkest > 150, f"{name}: only pale lines"


def test_library_rows_are_higher_and_show_the_whole_icon(win):
    """The rows had the height of the first one - a category without an icon, 18 px - and cut the
    40 px icons off at the top and bottom."""
    tree = win.library.tree
    plain = QTreeWidget()
    plain.setFont(tree.font())
    item = QTreeWidgetItem(plain, ["Xg"])
    plain.show()
    process()
    text_row = plain.visualItemRect(item).height()
    plain.close()

    # the row is 30 % taller than before, i.e. than a row of text, the icon smaller than the row
    rows = {tree.visualItemRect(it).height() for it in win.library._items.values()}
    assert rows == {math.ceil(1.3 * text_row)} == {tree.row_height}
    size = tree.iconSize()
    assert size.height() == tree.row_height - 2 * library_panel.ICON_MARGIN < 40
    assert size.width() < 40

    # and in the picture of the list every icon keeps clear of the edges of its row
    win.library.setParent(None)
    win.library.resize(320, 700)
    win.library.show()
    process()
    try:
        seen = set()
        for name, it in win.library._items.items():
            tree.scrollToItem(it)
            process(1)
            r = tree.visualItemRect(it)
            im = tree.viewport().grab(r).toImage().convertToFormat(QImage.Format.Format_RGB32)
            k = im.width() / r.width()
            cols = range(0, int((tree.iconSize().width() + 4) * k))
            white = im.pixel(int(k), int(k))
            assert all(im.pixel(x, y) == white for x in cols for y in (0, im.height() - 1)), name
            assert any(im.pixel(x, y) != white for x in cols for y in range(im.height())), name
            seen.add(name)
        assert seen == set(win.library.names()) and len(seen) > 50
    finally:
        win.library.close()


def test_library_rows_follow_the_font(win):
    tree = win.library.tree
    before = tree.row_height
    f = tree.font()
    f.setPointSizeF(2 * f.pointSizeF())
    win.library.setFont(f)
    process()
    assert tree.row_height > 1.5 * before
    assert tree.iconSize().height() == tree.row_height - 2 * library_panel.ICON_MARGIN
    it = win.library._items["beam"]
    assert tree.visualItemRect(it).height() == tree.row_height
    assert it.icon(0).actualSize(tree.iconSize()) == tree.iconSize()


# =============================================================================
# scale factor and the other defaults of new elements
# =============================================================================

def _last(win):
    obj = win.document.get(win.document.ids()[-1])
    return registry.get_params(obj)


def test_new_elements_get_scale_factor_30(win):
    win.set_tool("place:pinned_support")
    click(win.view, 100, 0)
    assert _last(win)["scale_factor"] == 30
    win.set_tool("place:beam")
    drag(win.view, (0, 0), (200, 0))
    assert _last(win)["scale_factor"] == 30
    win.library.elementActivated.emit("force")
    assert _last(win)["scale_factor"] == 30
    # the library functions keep their default: scripts draw as before
    assert registry.get_spec("force").param("scale_factor").default == 1.0


def test_sizes_of_new_elements_follow_the_scale_factor(win):
    """Circles, arcs, arrows ... were made for scale factor 13.5, in absolute numbers; an arrow
    and a dimension came out as bare heads, a double-clicked rectangle without any height."""
    drawn = {}
    for unit in (30.0, 12.0):
        win.settings.set("new_scale_factor", unit)
        for name in ("circle", "ellipse", "arc", "angle_arc", "arrow", "distributed_load", "line",
                     "rectangle", "polygon", "polyline", "dimension_arrow", "dimension_arrow_pp",
                     "dimension_thickness", "wall_hatching"):
            win.place_at(name, 0.0, 0.0)
            oid = win.document.ids()[-1]
            x0, y0, x1, y1 = win.document.bounds([oid])
            size = max(x1 - x0, y1 - y0)
            assert 2.0 <= size / unit <= 6.5, (name, unit, size)
            if name in ("rectangle", "polygon"):
                assert min(x1 - x0, y1 - y0) >= 1.5 * unit, name
            drawn.setdefault(name, []).append(size / unit)
    for name, (a, b) in drawn.items():
        assert a == pytest.approx(b, rel=0.03), name
    win.settings.set("new_scale_factor", 30.0)


def test_a_truss_member_is_not_as_thick_as_a_support_is_large(win):
    """Its scale factor is the line width: 30 (and 13.5 before) gave a black block."""
    win.set_tool("place:truss")
    drag(win.view, (0, 0), (200, 0))
    assert _last(win)["scale_factor"] == 3


def test_text_and_line_width_match_elements_of_the_default_scale(win):
    win.set_tool("place:line")
    drag(win.view, (0, 0), (200, 0))
    assert _last(win)["lw"] == 0.05 * 30          # as the outline of a beam or support
    win.set_tool("place:text")
    click(win.view, 0, 50)
    assert _last(win)["fontsize"] == 30            # as the label of a force


def test_empty_sketch_shows_room_for_a_beam(win):
    win.new_file()
    process()
    x0, y0, x1, y1 = win.view.visible_rect()
    assert x0 <= -100 and x1 >= 12 * 30 and y0 <= -100 and y1 >= 200
    from MechanicsSketches.gui.headless import HeadlessHost
    host = HeadlessHost()
    v = host.state()["view"]
    assert v["x0"] <= -100 and v["x1"] >= 12 * 30
    host.close()


def test_scale_factor_has_the_same_name_in_both_languages(win):
    try:
        for lang in ("en", "de"):
            i18n.set_language(lang)
            for name in ALL:
                spec = registry.get_spec(name)
                if "scale_factor" in spec.param_names:
                    assert spec.param("scale_factor").label_for(lang) == "Scale factor", name
            f = win.document.add("force", {"scale_factor": 30})
            win.core.set_selection([f])
            process()
            assert win.properties._labels["scale_factor"].text() == "Scale factor"
            assert win.properties._labels["scale_factor"].toolTip().startswith("scale_factor: ")
            win.core.set_selection([])
            process()
            assert win.properties._labels["__new_scale_factor"].text() == "Scale factor"
    finally:
        i18n.set_language("en")


# ------------------------------------------------------------------- settings file

OLD_FILE = {     # what an editor wrote that stored every default (December 2026)
    "language": "en", "recent_files": [], "window_geometry": "AAA=", "window_state": "AAA=",
    "show_grid": True, "snap_grid": True, "snap_objects": True, "grid_step": 10.0,
    "keep_tool": False, "new_scale_factor": 13.5, "new_fontsize": 20.0, "new_linewidth": 1.0,
    "autosave_seconds": 60, "last_dir": "", "code_font_size": 10, "script_timeout_seconds": 30}


def _write(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return str(path)


def test_new_defaults_reach_users_of_the_old_settings_file(tmp_path):
    """The file held all defaults, also those nobody had chosen: 13.5 would have stayed forever."""
    path = _write(tmp_path / "s.json", dict(OLD_FILE, language="de", new_linewidth=2.0))
    st = Settings(path)
    assert (st.get("new_scale_factor"), st.get("new_fontsize")) == (30.0, 30.0)
    assert st.get("new_linewidth") == 2.0 and st.get("language") == "de"     # chosen: kept
    assert st.get("window_geometry") == "AAA="
    st.set("show_grid", False)
    raw = json.load(open(path, encoding="utf-8"))
    assert "new_scale_factor" not in raw and raw["new_linewidth"] == 2.0
    assert Settings(path).get("new_scale_factor") == 30.0


def test_the_settings_file_holds_only_what_was_set(tmp_path):
    path = str(tmp_path / "s.json")
    a, b = Settings(path), Settings(path)
    a.set("grid_step", 5.0)
    assert json.load(open(path, encoding="utf-8")) == {"grid_step": 5.0}
    b.set("new_scale_factor", 13.5)              # chosen in a window opened before: kept
    a.set("keep_tool", True)
    assert json.load(open(path, encoding="utf-8")) == {
        "grid_step": 5.0, "new_scale_factor": 13.5, "keep_tool": True}
    assert Settings(path).get("new_scale_factor") == 13.5
    assert a.get("autosave_seconds") == DEFAULTS["autosave_seconds"]


def test_a_broken_scale_factor_in_the_settings_does_not_stop_the_tools(tmp_path):
    st = Settings(_write(tmp_path / "s.json", {"new_scale_factor": "big", "new_linewidth": -1}))
    w = make_window(settings=st)
    try:
        w.set_tool("place:force")
        mouse(w.view, "move", 0, 0)
        click(w.view, 0, 0)
        assert _last(w)["scale_factor"] == 30
        w.place_at("line", 0, 0)
        assert _last(w)["lw"] == 1.5
    finally:
        close_window(w)


# =============================================================================
# dimensions
# =============================================================================

def _helper_ends(obj):
    """Lower ends (towards the object) and upper ends of the two helper lines."""
    lines = [o for o in obj["objects"] if o["type"] == "line"]
    assert len(lines) == 3                          # arrow line and two helper lines
    (ax, ay), (bx, by) = [(o["x"][1], o["y"][1]) for o in lines[1:]]
    return (ax, ay), (bx, by)


def _arrow_line(obj):
    o = [o for o in obj["objects"] if o["type"] == "line"][0]
    return (o["x"][0], o["y"][0]), (o["x"][1], o["y"][1])


@pytest.mark.parametrize("name", ["dimension_arrow", "dimension_arrow_pp"])
@pytest.mark.parametrize("p, q", [((0, 0), (200, 0)), ((200, 0), (0, 0)), ((50, -40), (50, 60)),
                                  ((0, 0), (120, 50))])
def test_dimension_stands_off_with_helper_lines_to_the_clicked_points(win, name, p, q):
    v = win.view
    win.set_tool("place:" + name)
    mouse(v, "move", *p)
    click(v, *p)
    mouse(v, "move", *q)
    click(v, *q)
    assert not win.document.ids() and win.tool.name == "place:" + name     # now the distance
    click(v, *q)                                     # not moved: the default distance
    obj = win.document.get(win.document.ids()[0])
    ends = _helper_ends(obj)
    assert sorted(ends) == [pytest.approx(e, abs=1e-5) for e in sorted((p, q))]
    params = registry.get_params(obj)
    assert params["helper_line_1_length"] == params["helper_line_2_length"] == 30
    # the arrow line runs parallel to the measured one, 1.675 scale factors away, above or left
    length = math.dist(p, q)
    for x, y in _arrow_line(obj):
        d = ((q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0])) / length
        assert abs(d) == pytest.approx(1.675 * 30, abs=1e-4)
    (x, y), _ = _arrow_line(obj)
    assert (y > max(p[1], q[1])) if p[1] == q[1] else x < max(p[0], q[0])
    assert len(win.document.undo_stack_labels()) == 1 and win.tool.name == "select"
    assert_scene_matches(win.core.scene, win.document)


def test_the_mouse_chooses_side_and_distance_of_a_dimension(win):
    v = win.view
    win.set_tool("place:dimension_arrow_pp")
    drag(v, (0, 0), (200, 0))                        # the measured points by dragging
    assert not win.document.ids()
    mouse(v, "move", 100, -20)                       # below, nearer than the default: it waits there
    assert win.tool._dimension()["helper_line_1_length"] == 30
    assert win.tool._dimension()["ay"] == -30
    mouse(v, "move", 100, -83)                       # the line is under the mouse, on the grid
    assert win.tool._dimension()["ay"] == -60
    assert "60" in win.msg_label.text()
    mouse(v, "move", 100, -32)                       # once grabbed it also comes closer
    assert win.tool._dimension()["ay"] == -10
    mouse(v, "move", 100, -83, mods=Qt.KeyboardModifier.AltModifier)  # Alt: off the grid
    assert win.tool._dimension()["ay"] == pytest.approx(-83 + 0.675 * 30, abs=0.6)
    click(v, 100, -113)
    obj = win.document.get(win.document.ids()[0])
    assert sorted(_helper_ends(obj)) == [pytest.approx(e, abs=1e-9) for e in ((0, 0), (200, 0))]
    assert registry.get_params(obj)["helper_line_1_length"] == 90
    win.undo()
    assert not win.document.ids()


def test_dimension_by_double_click_on_the_second_point_and_escape(win):
    v = win.view
    win.set_tool("place:dimension_arrow")
    click(v, 0, 0)
    click(v, 200, 0)
    key_click(v, Qt.Key.Key_Escape)                      # forgets the points, keeps the tool
    assert win.tool.name == "place:dimension_arrow" and win.tool._b is None
    click(v, 0, 0)
    click(v, 200, 0)
    mouse(v, "double", 200, 0)                       # the second press of a double click
    mouse(v, "release", 200, 0)
    p = _last(win)
    assert (p["cx"], p["cy"], p["length"], p["angle_deg"]) == (100, 30, 200, 0)


def test_dropped_dimension_has_helper_lines_too(win):
    for name in ("dimension_arrow", "dimension_arrow_pp"):
        win.view.elementDropped.emit(name, 100.0, 50.0)
        obj = win.document.get(win.document.ids()[-1])
        assert {y for _x, y in _helper_ends(obj)} == {50.0}


def test_thickness_dimension_is_placed_by_two_clicks_as_before(win):
    win.set_tool("place:dimension_thickness_pp")
    click(win.view, 0, 0)
    click(win.view, 0, 30)
    p = _last(win)
    assert (p["ax"], p["ay"], p["bx"], p["by"]) == (0, 0, 0, 30)


# =============================================================================
# polygon and polyline
# =============================================================================

TRIANGLE = [(0, 0), (100, 0), (100, 80)]


def _draw(win, name, points):
    win.set_tool("place:" + name)
    for p in points:
        mouse(win.view, "move", *p)
        click(win.view, *p)


@pytest.fixture
def no_menu(win):
    asked = []
    win.view.contextMenuRequested.connect(lambda *a: asked.append(a))
    yield asked
    menu = getattr(win, "_last_menu", None)
    if menu is not None:
        menu.close()


@pytest.mark.parametrize("name", ["polygon", "polyline"])
@pytest.mark.parametrize("how", ["right click", "enter", "double click"])
def test_finish_a_polygon(win, no_menu, name, how):
    v = win.view
    _draw(win, name, TRIANGLE)
    before = v.visible_rect()
    if how == "right click":
        mouse(v, "move", 40, 90)
        x, y = to_view(v, 40, 90).x(), to_view(v, 40, 90).y()
        mouse_px(v, "press", x, y, button=Qt.MouseButton.RightButton)
        mouse_px(v, "move", x + 2, y + 1, buttons=Qt.MouseButton.RightButton)        # an unsteady hand
        mouse_px(v, "release", x + 2, y + 1, button=Qt.MouseButton.RightButton)
    elif how == "enter":
        key_click(v, Qt.Key.Key_Return)
    else:
        mouse(v, "press", 100, 80)
        mouse(v, "release", 100, 80)
        mouse(v, "double", 100, 80)
        mouse(v, "release", 100, 80)
    process()
    obj = win.document.get(win.document.ids()[0])
    assert len(win.document.ids()) == 1
    assert [tuple(p) for p in registry.get_params(obj)["points"]] == TRIANGLE
    assert win.tool.name == "select"
    assert no_menu == [] and v.visible_rect() == before
    assert len(win.document.undo_stack_labels()) == 1
    assert_scene_matches(win.core.scene, win.document)


def test_right_click_with_too_few_points_goes_on(win, no_menu):
    """Two points of a polygon used to vanish without a word."""
    v = win.view
    _draw(win, "polygon", TRIANGLE[:2])
    click(v, 100, 0, button=Qt.MouseButton.RightButton)
    assert no_menu == [] and win.document.ids() == [] and win.tool.name == "place:polygon"
    assert win.tool._points == TRIANGLE[:2]
    assert "at least 3 points" in win.msg_label.text()
    assert any(important and "at least 3 points" in t for t, important in win.tool.hint())
    click(v, *TRIANGLE[2])
    assert "at least" not in win.msg_label.text() and "Right click" in win.msg_label.text()
    click(v, 50, 50, button=Qt.MouseButton.RightButton)
    assert [tuple(p) for p in _last(win)["points"]] == TRIANGLE


def test_right_click_without_a_point_leaves_the_polygon_tool(win, no_menu):
    win.library.keep.setChecked(True)
    try:
        _draw(win, "polygon", TRIANGLE)
        click(win.view, 0, 0, button=Qt.MouseButton.RightButton)
        assert len(win.document.ids()) == 1 and win.tool.name == "place:polygon"
        click(win.view, 0, 0, button=Qt.MouseButton.RightButton)
        assert win.tool.name == "select" and no_menu == []
        click(win.view, 300, 200, button=Qt.MouseButton.RightButton)     # now the usual context menu
        assert len(no_menu) == 1
    finally:
        win.library.keep.setChecked(False)


def test_right_drag_still_pans_while_drawing_a_polygon(win, no_menu):
    v = win.view
    _draw(win, "polygon", TRIANGLE)
    before = v.visible_rect()
    mouse_px(v, "press", 300, 200, button=Qt.MouseButton.RightButton)
    for x in (303, 310, 330, 360):
        mouse_px(v, "move", x, 200, buttons=Qt.MouseButton.RightButton)
    mouse_px(v, "release", 360, 200, button=Qt.MouseButton.RightButton)
    after = v.visible_rect()
    assert before[0] - after[0] == pytest.approx(60 / v.scale_factor, abs=0.01)
    assert no_menu == [] and win.document.ids() == [] and win.tool._points == TRIANGLE


def test_escape_cancels_a_polygon(win):
    _draw(win, "polygon", TRIANGLE)
    key_click(win.view, Qt.Key.Key_Escape)
    assert win.document.ids() == [] and win.tool._points == []
    assert win.tool.name == "place:polygon" and not win.core.scene._previews
    key_click(win.view, Qt.Key.Key_Escape)
    assert win.tool.name == "select"


def test_escape_leaves_a_tool_chosen_in_the_library(win):
    """The click in the list left the keyboard there: Esc did nothing until a click on the canvas."""
    from MechanicsSketches.gui.qt import QTest
    tree = win.library.tree
    win.activateWindow()
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                     pos=tree.visualItemRect(win.library._items["pinned_support"]).center())
    assert win.tool.name == "place:pinned_support" and win.view.hasFocus()


def test_double_click_in_the_library_places_one_element(win):
    """The tool stayed active after the double click: the next click placed a second element."""
    from MechanicsSketches.gui.qt import QTest
    tree = win.library.tree
    pos = tree.visualItemRect(win.library._items["pinned_support"]).center()
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert len(win.document.ids()) == 1 and win.tool.name == "select"


@pytest.mark.parametrize("lang, texts", [
    ("en", ("Right click: finish", "Right click finishes")),
    ("de", ("Rechtsklick: fertigstellen", "Rechtsklick schließt ab"))])
def test_the_hint_says_how_to_finish(win, lang, texts):
    v = win.view
    i18n.set_language(lang)
    try:
        for name in ("polygon", "polyline"):
            win.set_tool("select")
            win.set_tool("place:" + name)
            assert texts[1] in win.msg_label.text()
            mouse(v, "move", 0, 0)
            assert any(texts[0] in t for t, _ in win.tool.hint())
            for p in TRIANGLE:
                click(v, *p)
            assert (texts[0], False) in win.tool.hint()
        # the box is painted beside the cursor
        mouse(v, "move", 20, 60)
        process()
        with_box = v.viewport().grab().toImage()
        win.tool.leave()
        process()
        assert win.tool._mouse is None
        assert v.viewport().grab().toImage() != with_box
    finally:
        i18n.set_language("en")


SCALED = """
import sys
sys.path.insert(0, sys.argv[1])
from gui_helpers import *
from MechanicsSketches.gui.qt import QRectF
w = make_window()
v = w.view
assert v.devicePixelRatioF() == float(sys.argv[2]), v.devicePixelRatioF()
w.set_tool("place:polygon")
W, H = v.viewport().width(), v.viewport().height()
for x, y in ((W // 2, H // 2), (W - 3, H // 2), (W - 3, H - 3), (3, H - 3), (3, 3)):
    mouse_px(v, "move", x, y)
    process()
    box = w.tool.hint_box
    assert box.width() > 60 and QRectF(v.viewport().rect()).contains(box), (x, y, box)
    assert not box.contains(x, y)
tree = w.library.tree
rows = {tree.visualItemRect(it).height() for it in w.library._items.values()}
assert rows == {tree.iconSize().height() + 4}, rows
close_window(w)
print("fine")
"""


@pytest.mark.parametrize("scaling", ["1", "1.5", "2"])
def test_hint_and_rows_on_scaled_displays(scaling):
    """At 150 % the canvas counted as two thirds of its size: the box was cut off at its edge."""
    env = dict(os.environ, QT_SCALE_FACTOR=scaling, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", SCALED, os.path.dirname(os.path.abspath(__file__)),
                        scaling], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "fine" in r.stdout, r.stdout + r.stderr


def test_the_hint_box_avoids_the_drawing_and_the_edges():
    from MechanicsSketches.gui.qt import QPainter
    from MechanicsSketches.gui import overlay
    im = QImage(600, 400, QImage.Format.Format_RGB32)
    p = QPainter(im)
    lines = [("Click: next point", False), ("Right click: finish", False), ("Esc: cancel", False)]
    cursor = QPointF(300, 200)
    free = overlay.draw_hint(p, cursor, lines)
    assert free.left() > 300 and free.top() > 200 and not free.contains(cursor)
    # a line to the lower right: the box goes elsewhere
    drawn = [QPointF(500, 300), cursor]
    box = overlay.draw_hint(p, cursor, lines, drawn)
    assert box != free and overlay._hits(box, drawn) == 0
    for corner in (QPointF(599, 399), QPointF(1, 399), QPointF(599, 1), QPointF(1, 1)):
        box = overlay.draw_hint(p, corner, lines)
        assert box.left() >= 0 and box.top() >= 0 and box.right() <= 600 and box.bottom() <= 400
        assert not box.contains(corner)
    p.end()
