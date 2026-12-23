# -*- coding: utf-8 -*-
"""The code panel: the generated script follows the sketch; edited code is
applied as ONE undo step that keeps the ids of unchanged objects; errors are
shown with their line and change nothing; Revert; Ctrl+Enter."""
import pytest
from MechanicsSketches.gui import qt
from MechanicsSketches.gui.qt import Qt

from gui_helpers import assert_scene_matches, close_window, gui_guard, make_window, process  # noqa: F401

from MechanicsSketches.codegen import from_python


@pytest.fixture
def win():
    w = make_window()
    w.dock_code.show()
    w.dock_code.raise_()
    process()
    yield w
    close_window(w)


def test_script_follows_the_sketch(win):
    code = win.code
    assert "create_sketch" in code.text() and not code.edited
    win.place_at("force", 10, 0)
    assert "add_force(sketch, cx=10" in code.text()
    win.document.undo()
    assert "add_force" not in code.text()
    # the generated script rebuilds the sketch
    win.document.redo()
    assert from_python(code.text())["objects"][0]["c_type"] == "force"


def test_apply_good_code_is_one_undo_step(win):
    code = win.code
    win.place_at("beam", 0, 0)
    win.place_at("force", 50, 0)
    ids = win.document.ids()
    text = code.text().replace("cx=50", "cx=70") + \
        "\nfor i in range(3):\n    add_hinge(sketch, cx=20*i, cy=0)\n"
    code.set_code(text)
    assert code.edited and code.banner.isVisible()
    n = len(win.document.undo_stack_labels())
    assert code.apply() is True
    doc = win.document
    assert len(doc.undo_stack_labels()) == n + 1
    assert doc.undo_stack_labels()[-1] == {"label": "Apply code", "author": "user",
                                           "revision": doc.revision}
    assert doc.ids()[:2] == ids                      # unchanged objects keep their ids
    assert doc.get(ids[1])["c_params"]["cx"] == 70
    assert len(doc.ids()) == 5 and not code.edited and not code.banner.isVisible()
    assert_scene_matches(win.core.scene, doc)
    doc.undo()
    assert doc.ids() == ids and doc.get(ids[1])["c_params"]["cx"] == 50


@pytest.mark.parametrize("bad, line, words", [
    ("sketch = create_sketch('x')\nadd_force(sketch, cx=0, cy=0\n", 2, "SyntaxError"),
    ("sketch = create_sketch('x')\nx = 1\ny = 1/0\n", 3, "ZeroDivisionError"),
    ("sketch = create_sketch('x')\nadd_force(sketch, cx=0, cy=0, scale_factor=-3)\n", 2, "scale_factor"),
    ("sketch = create_sketch('x')\nadd_force(sketch, cx=0, cy=0, colour='red')\n", 2, "colour"),
])
def test_broken_code_changes_nothing(win, bad, line, words):
    code = win.code
    win.place_at("beam", 0, 0)
    before = (win.document.revision, win.document.ids())
    code.set_code("from MechanicsSketches import *\n" + bad)
    assert code.apply() is False
    assert (win.document.revision, win.document.ids()) == before
    assert code.error.isVisible() and words in code.error.text()
    # shown as typed: "<code panel>" in the message is not swallowed as an HTML tag
    assert code.error.textFormat() == Qt.TextFormat.PlainText and win.msg_label.textFormat() == Qt.TextFormat.PlainText
    assert code.error_line() == line + 1               # +1 for the import line
    assert code.edited and words in win.msg_label.text()
    # fixing it clears the error
    code.set_code(code.text().replace("1/0", "2").replace("scale_factor=-3", "scale_factor=3")
                  .replace("colour=", "color=").replace("cy=0\n", "cy=0)\n"))
    assert code.apply() is True and not code.error.isVisible() and code.error_line() is None


def test_revert_and_external_change_while_editing(win):
    code = win.code
    win.place_at("force", 0, 0)
    original = code.text()
    code.set_code(original + "\n# mein Kommentar\n")
    win.document.apply([{"op": "add", "type": "hinge", "params": {"cx": 5, "cy": 5}}],
                       author="agent", label="Agent: Gelenk")
    assert code.edited and "changed while you edited" in code.banner_text.text()
    assert "mein Kommentar" in code.text()             # the user's text is kept
    code.revert_btn.click()
    assert not code.edited and "add_hinge" in code.text() and "mein Kommentar" not in code.text()


def test_ctrl_enter_applies(win):
    # a QShortcut only fires through QtTest's key events (the installer's runtime has no QtTest)
    QTest = getattr(qt, "QTest", None)
    if QTest is None:
        pytest.skip("this Qt has no QtTest")
    code = win.code
    code.set_code("from MechanicsSketches import *\nsketch = create_sketch('k')\n"
                  "add_force(sketch, cx=1, cy=2)\n")
    code.editor.setFocus()
    QTest.keyClick(code.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    process()
    assert [win.document.get(i)["c_type"] for i in win.document.ids()] == ["force"]
    assert not code.edited


def test_endless_loop_is_stopped_and_changes_nothing(win):
    """The script runs on the window's thread: an endless loop froze the editor for good."""
    import time
    win.settings.set("script_timeout_seconds", 0.5)
    code = win.code
    win.place_at("beam", 0, 0)
    before = (win.document.revision, win.document.ids())
    code.set_code(code.text() + "\nadd_hinge(sketch, cx=0, cy=0)\nwhile True:\n    pass\n")
    t0 = time.monotonic()
    assert code.apply() is False
    assert time.monotonic() - t0 < 10
    assert (win.document.revision, win.document.ids()) == before
    assert "longer than 0.5 s" in code.error.text() and code.edited
    assert code.error_line() is not None


def test_hidden_panel_postpones_work(win):
    code = win.code
    win.dock_code.hide()
    process()
    win.place_at("hinge", 0, 0)
    assert "add_hinge" not in code.text() and code._stale
    win.dock_code.show()
    process()
    assert "add_hinge" in code.text()
