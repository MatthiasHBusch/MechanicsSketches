# -*- coding: utf-8 -*-
"""End to end: the real MCP server (stdio child process) <-> real agent bridge <-> editor.

* an offscreen editor window in this process with the real bridge: status,
  edit, picture, show (selection, view, marks, note), script, undo, the
  level switch in the Agent panel, the activity list, the panel's Undo
  button, save / export / open including the refusal on unsaved changes;
* a HeadlessHost in a helper process behind the bridge (MainThreadInvoker).

The MCP calls run on a worker thread while this (GUI) thread processes Qt
events, as in the real editor. Everything uses a temporary data folder.
"""
import os
import subprocess
import sys
import threading
import time

import pytest
from MechanicsSketches.gui.qt import QImage

from gui_helpers import APP, assert_scene_matches, close_window, gui_guard, make_window  # noqa: F401
from agent_testkit import Home, StdioMcp, answer_json, child_env, images, png_size

pytest.importorskip("mcp")


def pump(fn, timeout=120.0):
    """Run fn() on a worker thread while processing Qt events here; return its result."""
    box = {}

    def run():
        try:
            box["result"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc
    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    while t.is_alive():
        APP.processEvents()
        time.sleep(0.003)
        if time.monotonic() > deadline:
            raise AssertionError("MCP call timed out")
    APP.processEvents()
    if "error" in box:
        raise box["error"]
    return box["result"]


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path / "home")
    yield h
    h.close()


def _editor(st):
    return st["editors"][0] if "editors" in st else st


def test_mcp_session_against_the_editor_window(home, tmp_path):
    win = make_window(bridge="real")
    srv = None
    try:
        assert win.bridge is not None and not win.bridge_error, win.bridge_error
        srv = StdioMcp()
        pump(srv.initialize)

        def call(tool, args=None):
            res = pump(lambda: srv.call(tool, args or {}))
            return answer_json(res), res

        st, _ = call("ms_status")
        ed = _editor(st)
        assert ed["editor"] == os.getpid() and ed["revision"] == 0
        assert ed["view"]["pixels_per_unit"] > 0 and ed["tool"] == "select"

        # -- edit: the window shows what the agent built
        ops = [{"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0, "bx": 240, "by": 0,
                                                       "scale_factor": 13.5}, "ref": "b"},
               {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0,
                                                                 "scale_factor": 13.5}},
               {"op": "add", "type": "roller_support", "params": {"cx": 240, "cy": 0,
                                                                 "scale_factor": 13.5}},
               {"op": "add", "type": "force", "params": {"cx": 120, "cy": 0, "scale_factor": 13.5,
                                                        "annotation": "F"}},
               {"op": "add", "type": "dimension_arrow_pp",
                "params": {"ax": 0, "ay": -45, "bx": 240, "by": -45, "scale_factor": 13.5,
                           "annotation": "l"}}]
        a, _ = call("ms_edit", {"revision": 0, "label": "Einfeldträger", "operations": ops})
        assert a["done"] and a["added"] == ["e1", "e2", "e3", "e4", "e5"], a
        doc = win.document
        assert doc.ids() == ["e1", "e2", "e3", "e4", "e5"]
        assert doc.undo_stack_labels()[-1] == {"label": "Agent: Einfeldträger", "author": "agent",
                                               "revision": 1}
        assert win.a_undo.text() == "Undo Agent: Einfeldträger"
        assert set(win.view._flashes) >= {"e1", "e4"}
        assert win.tree.topLevelItemCount() == 5
        assert_scene_matches(win.core.scene, doc)

        # -- picture of the whole sketch, with ids and grid
        a, res = call("ms_picture", {"what": "sketch", "show_ids": True, "show_grid": True,
                                     "width": 800})
        png = images(res)[0]
        assert png_size(png) == (a["width"], a["height"]) and a["width"] == 800
        img = QImage.fromData(png, "PNG")
        assert not img.isNull()
        r = a["rect"]
        b = win.core.visual_rect()
        assert r["x0"] <= b.left() and r["x1"] >= b.right()

        # -- show: selection, view, marks, note
        a, _ = call("ms_show", {"select": ["e4"], "view": {"ids": ["e4"]},
                                "marks": [{"target": "e4", "text": "load"}, {"point": [240, 0]}],
                                "note": "I built a simply supported beam."})
        assert a["done"], a
        assert win.state()["selection"] == ["e4"]
        assert [m.get("target") for m in win.core.marks] == ["e4", None]
        assert win.core.notes[-1]["text"] == "I built a simply supported beam."
        assert win.agent_panel.notes.count() == 1 and win.agent_panel.marks.count() == 2
        x0, y0, x1, y1 = win.view.visible_rect()
        fr = win.core.object_rect("e4")
        assert x0 <= fr.left() and x1 >= fr.right() and y0 <= fr.top() and y1 >= fr.bottom()
        a, _ = call("ms_show", {"marks": [{"rect": [-10, -10, 10, 10]}], "add_marks": True})
        assert len(a["marks"]) == 3            # state()["marks"] went back through set_marks

        # -- script, undo
        st, _ = call("ms_status")
        rev = _editor(st)["revision"]
        a, _ = call("ms_run_script", {"revision": rev, "label": "drei Kräfte",
                                      "code": "for i in range(3):\n    add_force(sketch, cx=60*(i+1),"
                                              " cy=0, scale_factor=13.5)\n"})
        assert a["done"] and len(a["added"]) == 3, a
        assert len(doc.ids()) == 8
        a, _ = call("ms_undo")
        assert a["done"] and len(doc.ids()) == 5
        assert_scene_matches(win.core.scene, doc)

        # -- the level switch in the Agent panel
        win.agent_panel.level_buttons["look"].click()
        assert win.bridge.level == "look"
        st, _ = call("ms_status")
        a, _ = call("ms_edit", {"revision": _editor(st)["revision"], "label": "x",
                                "operations": [{"op": "remove", "ids": ["e4"]}]})
        assert not a.get("done") and doc.has("e4"), a
        a, res = call("ms_picture", {})                    # look still allows pictures
        assert images(res)
        a, _ = call("ms_show", {"select": []})             # steer is refused at look
        assert not a.get("done") and win.state()["selection"] == ["e4"]
        win.agent_panel.level_buttons["off"].click()
        st, _ = call("ms_status")
        assert "off" in json_text(st)
        win.agent_panel.level_buttons["edit"].click()
        APP.processEvents()
        rows = win.agent_panel.activity
        outcomes = [rows.topLevelItem(i).text(4) for i in range(rows.topLevelItemCount())]
        assert "done" in outcomes and "refused" in outcomes

        # -- the panel's Undo button takes back the agent's last step
        st, _ = call("ms_status")
        a, _ = call("ms_edit", {"revision": _editor(st)["revision"], "label": "remove F",
                                "operations": [{"op": "remove", "ids": ["e4"]}]})
        assert a["done"] and not doc.has("e4")
        APP.processEvents()
        assert win.agent_panel.undo_btn.isEnabled()
        win.agent_panel.undo_btn.click()
        assert doc.has("e4")
        assert not win.agent_panel.undo_btn.isEnabled() or \
            doc.undo_stack_labels()[-1]["author"] == "agent"

        # -- save, export, open (refused while unsaved)
        a, _ = call("ms_open", {"new": True})
        assert not a["done"] and "unsaved" in a["message"]
        a, _ = call("ms_save", {})
        assert not a["done"]
        path = str(tmp_path / "beam.msketch")
        a, _ = call("ms_save", {"path": path})
        assert a["done"] and os.path.exists(path) and not doc.dirty
        assert win.windowTitle().startswith("beam.msketch")
        for ext in (".pdf", ".svg", ".png", ".jpg"):
            a, _ = call("ms_export", {"path": str(tmp_path / ("beam" + ext)), "dpi": 100})
            assert a["done"] and a["bytes"] > 0, a
        a, _ = call("ms_open", {"new": True, "name": "leer"})
        assert a["done"] and win.document.name == "leer" and win.document.ids() == []
        a, _ = call("ms_open", {"path": path})
        assert a["done"] and len(win.document.ids()) == 5
        assert win.tree.topLevelItemCount() == 5
    finally:
        if srv is not None:
            pump(srv.close, timeout=30)
        close_window(win)
    assert win.bridge._started is False


def json_text(obj):
    import json
    return json.dumps(obj)


def test_headless_host_behind_the_bridge(home):
    tests = os.path.dirname(os.path.abspath(__file__))
    env = child_env({"QT_QPA_PLATFORM": "offscreen"})
    proc = subprocess.Popen([sys.executable, os.path.join(tests, "gui_helper_headless.py"),
                             "Ohne Fenster"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, text=True)
    srv = None
    try:
        line = proc.stdout.readline()
        assert line.startswith("READY"), line + proc.stderr.read()
        pid = int(line.split()[1])
        srv = StdioMcp()
        srv.initialize()
        st = answer_json(srv.call("ms_status"))
        ed = _editor(st)
        assert ed["editor"] == pid and ed["name"] == "Ohne Fenster" and ed["tool"] == "select"
        a = answer_json(srv.call("ms_edit", {"revision": 0, "label": "Balken", "operations": [
            {"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0, "bx": 180, "by": 0,
                                                    "scale_factor": 13.5}},
            {"op": "add", "type": "force", "params": {"cx": 90, "cy": 0, "scale_factor": 13.5,
                                                     "annotation": "F"}}]}))
        assert a["done"] and a["added"] == ["e1", "e2"]
        res = srv.call("ms_picture", {"what": "sketch", "show_ids": True, "width": 600})
        png = images(res)[0]
        assert png_size(png)[0] == 600
        a = answer_json(srv.call("ms_show", {"select": ["e2"], "view": {"ids": ["e2"]},
                                             "marks": [{"target": "e1", "text": "Balken"}],
                                             "note": "hallo"}))
        assert a["done"] and a["selection"] == ["e2"] and a["marks"][0]["target"] == "e1"
        st = answer_json(srv.call("ms_status"))
        ed = _editor(st)
        assert ed["selection"] == ["e2"] and ed["marks"][0]["text"] == "Balken"
        v = ed["view"]
        assert v["x0"] < 90 < v["x1"]
        d = answer_json(srv.call("ms_describe", {}))
        assert [o["type"] for o in d["objects"]] == ["beam", "force"]
    finally:
        if srv is not None:
            srv.close()
        try:
            proc.stdin.close()
            proc.wait(20)
        except Exception:  # noqa: BLE001
            proc.kill()
            proc.wait(10)
    assert proc.returncode == 0, proc.stderr.read()


def test_leftovers_of_the_first_release(home, tmp_path):
    """What an agent and the user ran into in QA:
    * the discovery file named the old file after Save As / Open until the next agent request;
    * ms_run_script answered created: [[]];
    * ms_picture() of a view zoomed away from the sketch was blank and said nothing about it;
    * the editor's own Add steps said "Add Pinned support", the document's "Add pinned_support"."""
    import json
    from MechanicsSketches import agent_common as common
    win = make_window(bridge="real")
    srv = None
    try:
        assert win.bridge is not None and not win.bridge_error, win.bridge_error
        disc = common.discovery_path()
        assert json.load(open(disc, encoding="utf-8"))["file"] is None
        win.document.add("pinned_support", {"cx": 0, "cy": 0, "scale_factor": 13.5})
        assert win.document.undo_stack_labels()[-1]["label"] == "Add Pinned support"
        win.dialogs.answers["save_path"] = (str(tmp_path / "Träger.msketch"), "")
        assert win.save_as()
        assert json.load(open(disc, encoding="utf-8"))["file"] == str(tmp_path / "Träger.msketch")
        win.dialogs.answers["ask_save"] = "discard"
        assert win.new_file()
        assert json.load(open(disc, encoding="utf-8"))["file"] is None

        srv = StdioMcp()
        pump(srv.initialize)

        def call(tool, args=None):
            return answer_json(pump(lambda: srv.call(tool, args or {})))

        a = call("ms_run_script", {"revision": win.document.revision, "label": "Gelenke",
                                   "code": "for i in range(3):\n    add_hinge(sketch, 30*i, 0)\n"})
        assert a["done"] and len(a["added"]) == 3 and "created" not in a, a
        win.view.show_rect((5000, 5000, 5100, 5080))            # the user looks somewhere else
        a = call("ms_picture", {})
        assert a["objects_shown"] == 0 and a["objects_total"] == 3, a
        assert "does not show the whole sketch" in a["message"] and 'what="sketch"' in a["message"]
        a = call("ms_picture", {"what": "sketch"})
        assert a["objects_shown"] == 3 and "does not show" not in a["message"]
    finally:
        if srv is not None:
            srv.close()
        close_window(win)


def test_every_tool_at_every_level_against_the_window(home, tmp_path):
    """QA: the level matrix through the real MCP server, the real bridge and the editor window; the level
    is switched with the Agent panel's buttons. A refused call changes nothing - sketch, selection, view,
    marks, notes, files - and says which level it needs."""
    import json
    win = make_window(bridge="real")
    srv = None
    try:
        win.document.add("beam", {"ax": 0, "ay": 0, "bx": 100, "by": 0, "scale_factor": 13.5})
        win.document.add("force", {"cx": 50, "cy": 0, "scale_factor": 13.5})
        srv = StdioMcp()
        pump(srv.initialize)

        def call(tool, args=None):
            return answer_json(pump(lambda: srv.call(tool, args or {})))
        needs = {"ms_status": "off", "ms_describe": "look", "ms_picture": "look", "ms_catalogue": "look",
                 "ms_help": "look", "ms_show": "steer", "ms_edit": "edit", "ms_run_script": "edit",
                 "ms_undo": "edit", "ms_save": "edit", "ms_export": "edit", "ms_open": "edit",
                 "ms_render": "edit"}
        out = tmp_path / "out"
        out.mkdir()

        def args_for(tool):
            rev = win.document.revision
            return {"ms_describe": {}, "ms_picture": {"width": 200}, "ms_catalogue": {"names": ["beam"]},
                    "ms_help": {}, "ms_status": {},
                    "ms_show": {"select": ["e2"], "view": {"rect": [500, 500, 600, 600]},
                                "marks": [{"target": "e1", "text": "x"}], "note": "hallo"},
                    "ms_edit": {"revision": rev, "label": "x", "operations": [{"op": "remove", "ids": ["e2"]}]},
                    "ms_run_script": {"revision": rev, "label": "x", "code": "add_hinge(sketch, 0, 0)"},
                    "ms_undo": {}, "ms_save": {"path": str(out / "s.msketch")},
                    "ms_export": {"path": str(out / "s.pdf")}, "ms_open": {"new": True},
                    "ms_render": {"script": "sketch = create_sketch('r')\nadd_hinge(sketch, 0, 0)",
                                  "picture": False, "output": str(out / "r.png")}}[tool]

        def snapshot():
            return (win.document.revision, list(win.core.selection), [dict(m) for m in win.core.marks],
                    len(win.core.notes), tuple(round(v, 3) for v in win.view.visible_rect()),
                    sorted(os.listdir(out)), win.document.dirty)
        order = ["off", "look", "steer", "edit"]
        for level in ("off", "look", "steer"):
            win.agent_panel.level_buttons[level].click()
            assert win.bridge.level == level
            for tool, need in needs.items():
                if order.index(need) <= order.index(level):
                    continue
                before = snapshot()
                a = call(tool, args_for(tool))
                assert a.get("done") is not True and a.get("refused"), (level, tool, a)
                assert snapshot() == before, (level, tool)
        acts = win.bridge.activity()
        assert acts and all(e["outcome"] == "refused" for e in acts if e["tool"] not in ("status",)), acts
    finally:
        if srv is not None:
            srv.close()
        close_window(win)
