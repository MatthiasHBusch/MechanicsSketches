# -*- coding: utf-8 -*-
"""File handling of the editor window: new / open / save / save as, the title,
asking before discarding, recent files, old files with a load report, the
owner's real sketch (a copy), drag and drop, export, Python import/export,
autosave and recovery, settings that stay in the test data folder."""
import json
import os
import shutil
import threading
import time

import pytest
from MechanicsSketches.gui.qt import (QApplication, QDragEnterEvent, QDropEvent, QMimeData, QPointF,
                                      Qt, QTimer, QUrl)

from gui_helpers import HOME, close_window, gui_guard, make_window, process  # noqa: F401

from MechanicsSketches import base, elements
from MechanicsSketches.document import SketchDocument
from MechanicsSketches.gui import autosave, reach
from MechanicsSketches.gui.settings import Settings
from MechanicsSketches.platform_util import app_data_dir

OWNER_SKETCH = r"C:\lib\PythonLibraries\test_sketch.json"


@pytest.fixture
def win():
    w = make_window()
    yield w
    close_window(w)


def beam_file(tmp_path, name="beam.msketch"):
    doc = SketchDocument(name="Balken")
    doc.add("beam", {"ax": 0, "ay": 0, "bx": 180, "by": 0, "scale_factor": 13.5})
    doc.add("force", {"cx": 90, "cy": 0, "scale_factor": 13.5})
    return doc.save(str(tmp_path / name))


def title(w):
    return w.windowTitle().replace("[*]", "*" if w.isWindowModified() else "")


def test_data_folder_is_the_test_home():
    assert os.path.abspath(app_data_dir()).startswith(os.path.abspath(HOME))


def test_new_open_save_title_and_dirty(win, tmp_path):
    d = win.dialogs
    assert title(win) == "Sketch - MechanicsSketches"
    win.place_at("force", 10, 20)
    assert title(win) == "Sketch* - MechanicsSketches"
    # New with unsaved changes: cancel keeps everything, discard starts empty
    d.answers["ask_save"] = "cancel"
    assert win.new_file() is False and len(win.document.ids()) == 1
    d.answers["ask_save"] = "discard"
    assert win.new_file() is True and win.document.ids() == []
    assert title(win) == "Sketch - MechanicsSketches"

    win.place_at("beam", 0, 0)
    # Save on a never-saved sketch asks for a path; no extension -> .msketch
    d.answers["save_path"] = (str(tmp_path / "eins"), "Sketch (*.msketch)")
    assert win.save_file() is True
    path = str(tmp_path / "eins.msketch")
    assert os.path.isfile(path) and win.document.path == path and not win.document.dirty
    assert title(win) == "eins.msketch - MechanicsSketches"
    assert win.settings.recent_files()[0] == path
    # Save again writes to the same file without asking
    n = d.calls.count("save_path")
    win.place_at("force", 50, 0)
    assert win.save_file() is True and d.calls.count("save_path") == n
    assert len(SketchDocument.load(path).ids()) == 2
    # Save As .json
    d.answers["save_path"] = (str(tmp_path / "zwei"), "JSON (*.json)")
    assert win.save_as() is True and win.document.path.endswith("zwei.json")
    raw = json.load(open(win.document.path, encoding="utf-8"))
    assert raw["format"] == 2 and len(raw["objects"]) == 2
    # Cancelled Save As changes nothing
    d.answers["save_path"] = ("", "")
    assert win.save_as() is False and win.document.path.endswith("zwei.json")


def test_save_when_asked_on_discard(win, tmp_path):
    win.place_at("force", 0, 0)
    win.dialogs.answers["ask_save"] = "save"
    win.dialogs.answers["save_path"] = (str(tmp_path / "gerettet.msketch"), "")
    assert win.open_path(beam_file(tmp_path, "anderer.msketch")) is True
    assert os.path.isfile(tmp_path / "gerettet.msketch")
    assert win.document.path.endswith("anderer.msketch")
    # "save" on a sketch with a file saves there without asking for a path
    win.place_at("force", 0, 0)
    n = win.dialogs.calls.count("save_path")
    assert win.open_path(beam_file(tmp_path, "dritter.msketch")) is True
    assert win.dialogs.calls.count("save_path") == n
    assert len(SketchDocument.load(str(tmp_path / "anderer.msketch")).ids()) == 3
    # "save" on a never-saved sketch whose save dialog is cancelled: nothing happens
    win.dialogs.answers["ask_save"] = "discard"
    win.new_file()
    win.place_at("force", 0, 0)
    win.dialogs.answers["ask_save"] = "save"
    win.dialogs.answers["save_path"] = ("", "")
    assert win.open_path(str(tmp_path / "dritter.msketch")) is False
    assert win.document.path is None and win.document.dirty


def test_open_resets_selection_history_and_panels(win, tmp_path):
    p = beam_file(tmp_path)
    win.place_at("force", 0, 0)
    win.core.set_selection(win.document.ids())
    win.dialogs.answers["ask_save"] = "discard"
    win.dialogs.answers["open_path"] = p
    assert win.open_dialog() is True
    doc = win.document
    assert doc.ids() == ["e1", "e2"] and not doc.dirty and doc.undo_stack_labels() == []
    assert win.core.selection == [] and win.tree.topLevelItemCount() == 2
    assert not win.a_undo.isEnabled()
    assert "add_force" in win.code.text() or win.code._stale
    # the view shows the sketch
    process()
    x0, y0, x1, y1 = win.view.visible_rect()
    assert x0 < 0 and x1 > 180


def test_open_errors_and_recent_list(win, tmp_path):
    bad = tmp_path / "kaputt.msketch"
    bad.write_text("{ not json", encoding="utf-8")
    win.settings.add_recent(str(bad))
    assert win.open_path(str(bad)) is False
    assert win.dialogs.messages("error") and str(bad) not in win.settings.recent_files()
    assert win.open_path(str(tmp_path / "fehlt.msketch")) is False
    p = beam_file(tmp_path)
    win.open_path(p)
    win.save_file()
    win._fill_recent()
    texts = [a.text() for a in win.recent_menu.actions()]
    assert p in texts
    win.recent_menu.actions()[texts.index(p)].trigger()
    assert win.document.path == p


@pytest.fixture
def slow(monkeypatch):
    """A drive or server that does not answer until ``slow.set()``; the editor waits 0.6 s."""
    answer, asked = threading.Event(), []

    def probe(path):
        asked.append((path, threading.current_thread() is threading.main_thread()))
        answer.wait(20)
        return True
    monkeypatch.setattr(reach, "probe", probe)
    monkeypatch.setattr(reach, "TIMEOUT", 0.6)
    answer.asked = asked
    yield answer
    answer.set()


def test_recent_file_on_a_dead_server_does_not_freeze_the_window(win, tmp_path, slow):
    """It froze for 42 s: Windows waits that long for a server that does not answer."""
    path = beam_file(tmp_path)
    win.settings.add_recent(path)
    win.place_at("force", 0, 0)                      # unsaved: not even asked about
    win._fill_recent()
    assert slow.asked == []                          # filling the menu asks no server
    entry = next(a for a in win.recent_menu.actions() if a.text() == path)
    seen, questions = [], []

    def tick():
        cursor = QApplication.overrideCursor()
        seen.append((win.msg_label.text(), cursor.shape() if cursor else None))
        assert win.open_path(path) is False          # a second one meanwhile: refused, no dialog
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(50)

    def yes_no(title, text):
        questions.append((title, text, QApplication.overrideCursor()))
        return len(questions) > 1
    win.dialogs.ask_yes_no = yes_no
    t0 = time.monotonic()
    entry.trigger()
    took = time.monotonic() - t0
    timer.stop()
    assert 0.5 < took < 3
    assert len(seen) >= 4                            # the event loop kept running
    assert (f"Looking for {path} ...", Qt.CursorShape.WaitCursor) in seen
    assert slow.asked == [(path, False)]             # one question, not on the GUI thread
    (title_, text, cursor), = questions
    assert title_ == "File not reachable" and path in text and "Remove" in text and cursor is None
    assert "ask_save" not in win.dialogs.calls and win.document.dirty
    assert win.settings.recent_files() == [path]     # answered No
    entry.trigger()                                  # answered Yes
    assert win.settings.recent_files() == [] and len(questions) == 2
    assert win.open_path(path) is False              # not on the list: just the message
    assert len(questions) == 2 and win.dialogs.messages("error")[-1][1] == "File not reachable"
    assert "Looking" not in win.msg_label.text()


def test_a_slow_server_that_answers_in_time(win, tmp_path, slow, monkeypatch):
    monkeypatch.setattr(reach, "TIMEOUT", 10.0)
    path = beam_file(tmp_path)
    QTimer.singleShot(300, slow.set)
    assert win.open_path(path) is True and win.document.path == path
    assert QApplication.overrideCursor() is None and not win.dialogs.messages("error")


def test_what_counts_as_reachable(tmp_path):
    assert reach.probe(beam_file(tmp_path))
    assert reach.probe(str(tmp_path / "missing" / "a.msketch"))      # the drive is there
    free = [d for d in "QXYZ" if not os.path.exists(d + ":\\")]
    if os.name == "nt" and free:                                     # an unplugged stick, say
        assert reach.reachable(free[0] + ":\\a.msketch") is False


def test_old_file_with_load_report(win, tmp_path):
    old = base.create_sketch("alt")
    g = elements.add_force(old, 10, 0, scale_factor=30)
    del g["c_params"]["arrow_length"]
    old["objects"].append({"type": "group", "name": "X", "c_type": "future_thing",
                           "c_params": {"q": 1}, "objects": [base.make_line(0, 0, 1, 1)]})
    old["objects"].append(42)
    p = tmp_path / "old.json"
    p.write_text(json.dumps(old), encoding="utf-8")
    assert win.open_path(str(p)) is True
    info = win.dialogs.messages("info")
    assert info and "repaired" in info[-1][1]
    assert "arrow_length" in info[-1][2] and "future_thing" in info[-1][2]
    assert len(win.document.ids()) == 2
    # the unknown component is shown and survives a save
    win.save_as_path = None
    win.dialogs.answers["save_path"] = (str(tmp_path / "neu.msketch"), "")
    assert win.save_as()
    again = SketchDocument.load(str(tmp_path / "neu.msketch"))
    assert again.get("e2")["c_type"] == "future_thing"


@pytest.mark.skipif(not os.path.isfile(OWNER_SKETCH), reason="owner's sketch not on this machine")
def test_owners_real_sketch_copy(win, tmp_path):
    p = tmp_path / "test_sketch.json"
    shutil.copyfile(OWNER_SKETCH, p)
    before = os.path.getmtime(OWNER_SKETCH)
    assert win.open_path(str(p)) is True
    doc = win.document
    assert len(doc.ids()) > 0
    from gui_helpers import assert_scene_matches
    assert_scene_matches(win.core.scene, doc)
    win.core.select_all()
    win.core.move(None, 5, 5)
    win.document.undo()
    win.dialogs.answers["save_path"] = (str(tmp_path / "kopie.msketch"), "")
    assert win.save_as()
    out = str(tmp_path / "kopie.pdf")
    win.dialogs.answers["save_path"] = (out, "")
    assert win.export_dialog() == out and os.path.getsize(out) > 1000
    assert os.path.getmtime(OWNER_SKETCH) == before


def _drop(widget, md, pos=QPointF(100, 100)):
    """Run the widget's drag-enter and drop handlers with real events (Qt only
    delivers a Drop to the target of a real drag, which a test cannot start)."""
    enter = QDragEnterEvent(pos.toPoint(), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dragEnterEvent(enter)
    assert enter.isAccepted()
    ev = QDropEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dropEvent(ev)


def test_drop_file_on_window_and_canvas(win, tmp_path):
    p = beam_file(tmp_path)
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p)])
    _drop(win, md)
    process()
    assert win.document.path == os.path.abspath(p)
    # dropped on the canvas while dirty: asks, "cancel" keeps the sketch
    win.place_at("force", 0, 0)
    q = beam_file(tmp_path, "b.msketch")
    md2 = QMimeData()
    md2.setUrls([QUrl.fromLocalFile(q)])
    win.dialogs.answers["ask_save"] = "cancel"
    _drop(win.view, md2)
    process()
    assert win.document.path == os.path.abspath(p) and win.document.dirty
    win.dialogs.answers["ask_save"] = "discard"
    _drop(win.view, md2)
    process()
    assert win.document.path == os.path.abspath(q)


@pytest.mark.parametrize("target", ["window", "canvas"])
def test_a_drop_is_over_before_any_dialog_is_shown(win, tmp_path, target):
    """Explorer waits until the drop handler returns; it used to wait for the message boxes."""
    widget = win if target == "window" else win.view
    bad = tmp_path / "kaputt.msketch"
    bad.write_text("{ not json", encoding="utf-8")
    win.place_at("force", 0, 0)
    win.dialogs.answers["ask_save"] = "discard"
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(bad))])
    calls = len(win.dialogs.calls)
    _drop(widget, md)
    assert len(win.dialogs.calls) == calls                      # the handler has returned: nothing yet
    process()
    assert win.dialogs.calls[calls] == "ask_save"               # now it asks, tries and reports
    assert win.dialogs.calls[calls + 1][:2] == ("error", "Cannot open file")
    assert len(win.dialogs.calls) == calls + 2


def test_drop_library_element_on_canvas(win):
    from MechanicsSketches.gui.view import LIBRARY_MIME
    md = QMimeData()
    md.setData(LIBRARY_MIME, b"pinned_support")
    pos = QPointF(300, 250)
    _drop(win.view, md, pos)
    obj = win.document.get(win.document.ids()[-1])
    assert obj["c_type"] == "pinned_support"
    want = win.view.to_scene(pos)
    cx, cy = obj["c_params"]["cx"], obj["c_params"]["cy"]
    step = win.snapper.grid_step()
    assert abs(cx - want.x()) <= step / 2 + 1e-9 and abs(cy - want.y()) <= step / 2 + 1e-9
    assert cx / step == pytest.approx(round(cx / step)) and cy / step == pytest.approx(round(cy / step))
    assert win.core.selection == [win.document.ids()[-1]]


@pytest.mark.parametrize("ext", [".pdf", ".svg", ".png", ".jpg"])
def test_export_formats(win, tmp_path, ext):
    win.open_path(beam_file(tmp_path))
    out = str(tmp_path / ("bild" + ext))
    win.dialogs.answers["save_path"] = (out, "")
    assert win.export_dialog() == out
    data = open(out, "rb").read()
    magic = {".pdf": b"%PDF", ".svg": b"<?xml", ".png": b"\x89PNG", ".jpg": b"\xff\xd8"}[ext]
    assert data.startswith(magic) and len(data) > 500
    assert not win.document.dirty


def test_export_errors(win, tmp_path):
    win.dialogs.answers["save_path"] = (str(tmp_path / "x.bmp"), "")
    assert win.export_dialog() is None and win.dialogs.messages("error")
    win.dialogs.answers["save_path"] = (str(tmp_path / "fehlt" / "x.pdf"), "")
    assert win.export_dialog() is None
    win.dialogs.answers["save_path"] = (str(tmp_path / "ohne"), "PNG (*.png)")
    assert win.export_dialog() == str(tmp_path / "ohne.png")


def test_python_export_and_import(win, tmp_path):
    win.open_path(beam_file(tmp_path))
    win.core.rename("e2", "F1")
    py = str(tmp_path / "skizze.py")
    win.dialogs.answers["save_path"] = (py, "")
    assert win.export_python_dialog() == py
    code = open(py, encoding="utf-8").read()
    assert "render(sketch" in code and "figsize" not in code and "skizze.pdf" in code
    compile(code, py, "exec")
    win.dialogs.answers["ask_save"] = "discard"
    assert win.open_path(py) is True
    doc = win.document
    assert [doc.get(i)["c_type"] for i in doc.ids()] == ["beam", "force"]
    assert doc.get("e2")["name"] == "F1"
    assert not os.path.exists(tmp_path / "skizze.pdf")      # importing never renders
    # a broken script: error dialog, sketch unchanged
    bad = tmp_path / "kaputt.py"
    bad.write_text("from MechanicsSketches import *\nsketch = create_sketch('x')\n1/0\n",
                   encoding="utf-8")
    assert win.import_python(str(bad)) is False
    err = win.dialogs.messages("error")[-1]
    assert "ZeroDivisionError" in err[2] and "line 3" in err[2]
    assert [doc.get(i)["c_type"] for i in win.document.ids()] == ["beam", "force"]
    # an endless loop is stopped after the time limit instead of freezing the window
    win.settings.set("script_timeout_seconds", 0.5)
    loop = tmp_path / "schleife.py"
    loop.write_text("# -*- coding: utf-8 -*-\nfrom MechanicsSketches import *\n"
                    "sketch = create_sketch('Träger')\nwhile True:\n    pass\n", encoding="utf-8-sig")
    assert win.import_python(str(loop)) is False
    err = win.dialogs.messages("error")[-1]
    assert "longer than 0.5 s" in err[2], err
    assert [doc.get(i)["c_type"] for i in win.document.ids()] == ["beam", "force"]


def test_autosave_and_recovery(tmp_path):
    w = make_window()
    try:
        w._autosave_enabled = True
        w.place_at("force", 0, 0)
        path = w.autosave_now()
        assert path and os.path.isfile(path)
        data = json.load(open(path, encoding="utf-8"))
        assert data["pid"] == os.getpid() and data["sketch"]["objects"]
        # a file of a crashed editor (dead pid) is offered; this one's own is not
        orphan = os.path.join(autosave.autosave_dir(), "autosave-999999.json")
        data["pid"] = 999999
        data["name"] = data["sketch"]["name"] = "Absturz"
        with open(orphan, "w", encoding="utf-8") as f:
            json.dump(data, f)
        assert [p for p, _ in autosave.orphans()] == [orphan]
        w.document._saved_token = w.document._token
        w.dialogs.answers["ask_yes_no"] = True
        assert w.offer_recovery() is True
        assert w.document.name == "Absturz" and w.document.dirty and len(w.document.ids()) == 1
        assert w.document.undo_stack_labels()[-1]["label"] == "Recover unsaved work"
        assert not os.path.exists(orphan)
        # saving removes this editor's autosave file
        w.dialogs.answers["save_path"] = (str(tmp_path / "r.msketch"), "")
        w.save_file()
        assert not os.path.exists(autosave.autosave_path())
    finally:
        close_window(w)


def test_two_crashed_editors_lose_nothing(tmp_path):
    """Two autosave files of crashed editors: the second was deleted without being offered."""
    w = make_window()
    try:
        files = []
        for pid, name, when in ((999991, "Erste", "2026-12-18 10:00:00"),
                                (999992, "Zweite", "2026-12-18 11:00:00")):
            doc = SketchDocument(name=name)
            doc.add("hinge", {"cx": 0, "cy": 0})
            data = {"autosave_of": None, "name": name, "time": when, "pid": pid,
                    "sketch": doc.to_sketch()}
            path = os.path.join(autosave.autosave_dir(), f"autosave-{pid}.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            files.append(path)
        w.dialogs.answers["ask_yes_no"] = [True]
        assert w.offer_recovery() is True
        assert w.document.name == "Zweite"                 # the newest first
        assert not os.path.exists(files[1]) and os.path.exists(files[0])   # kept for the next start
        w.document._saved_token = w.document._token
        w.dialogs.answers["ask_yes_no"] = [False]           # declined: deleted
        assert w.offer_recovery() is False
        assert not os.path.exists(files[0])
    finally:
        close_window(w)


def test_settings_of_two_windows_do_not_overwrite_each_other(tmp_path):
    path = str(tmp_path / "s.json")
    a, b = Settings(path), Settings(path)
    a.set("language", "de")
    b.set("show_grid", False)                  # used to write b's stale "language": "en" back
    a.add_recent(str(tmp_path / "eins.msketch"))
    b.add_recent(str(tmp_path / "zwei.msketch"))
    raw = json.load(open(path, encoding="utf-8"))
    assert raw["language"] == "de" and raw["show_grid"] is False
    assert raw["recent_files"] == [str(tmp_path / "zwei.msketch"), str(tmp_path / "eins.msketch")]
    assert Settings(path).get("language") == "de"


def test_settings_and_layout_persist(tmp_path):
    st = Settings(str(tmp_path / "s.json"))
    w = make_window(settings=st)
    w.a_grid.setChecked(False)
    w.settings.set("grid_step", 5.0)
    w.dock_code.hide()
    close_window(w)
    raw = json.load(open(tmp_path / "s.json", encoding="utf-8"))
    assert raw["show_grid"] is False and raw["grid_step"] == 5.0
    assert raw["window_geometry"] and raw["window_state"]
    w2 = make_window(settings=Settings(str(tmp_path / "s.json")))
    try:
        assert not w2.a_grid.isChecked()
        assert w2.dock_code.isHidden()
    finally:
        close_window(w2)


def test_close_asks_and_can_be_cancelled(tmp_path):
    w = make_window()
    try:
        w.place_at("force", 0, 0)
        w.dialogs.answers["ask_save"] = "cancel"
        assert w.close() is False and w.isVisible()
        assert not w.bridge.stopped
        w.dialogs.answers["ask_save"] = "discard"
        assert w.close() is True and w.bridge.stopped
    finally:
        w.deleteLater()
        process()
