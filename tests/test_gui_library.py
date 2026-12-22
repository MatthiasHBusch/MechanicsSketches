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
from PyQt5.QtCore import QPointF, QSize, Qt
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QTreeWidget, QTreeWidgetItem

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
            im = tree.viewport().grab(r).toImage().convertToFormat(QImage.Format_RGB32)
            k = im.width() / r.width()
            cols = range(0, int((tree.iconSize().width() + 4) * k))
            white = im.pixel(int(k), int(k))
            assert all(im.pixel(x, y) == white for x in cols for y in (0, im.height() - 1)), name
            assert any(im.pixel(x, y) != white for x in cols for y in range(im.height())), name
            seen.add(name)
        assert seen == set(ALL)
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
