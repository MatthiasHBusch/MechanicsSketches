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


