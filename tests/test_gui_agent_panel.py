# -*- coding: utf-8 -*-
"""The Agent panel on the AgentBridge contract (FakeBridge): level buttons,
connected agents, activity, Undo of the last agent edit, notes and marks,
copy buttons, and the status when agents are unavailable or the bridge failed."""
import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from gui_helpers import FakeBridge, close_window, gui_guard, make_window, process  # noqa: F401

from MechanicsSketches.gui.mainwindow import MainWindow


@pytest.fixture
def win():
    w = make_window()
    yield w
    close_window(w)


def test_levels(win):
    p, b = win.agent_panel, win.bridge
    assert p.level_buttons["edit"].isChecked()
    p.level_buttons["look"].click()
    assert b.level == "look" and p.level_buttons["look"].isChecked()
    b.set_level("off")                       # changed elsewhere: the panel follows
    assert p.level_buttons["off"].isChecked() and not p.level_buttons["look"].isChecked()


def test_level_names_are_readable_in_a_narrow_dock_and_edit_warns_about_scripts(win):
    """In the default 330 px dock the names were clipped to "of", "lool", "stee", "edi", and the edit
    text said "always undoable" - although edit lets an agent overwrite files and run Python."""
    p = win.agent_panel
    win.dock_agent.show()
    win.dock_agent.raise_()
    win.resizeDocks([win.dock_agent], [300], Qt.Horizontal)
    process()
    for lvl, rb in p.level_buttons.items():
        assert rb.width() >= rb.sizeHint().width(), (lvl, rb.width(), rb.sizeHint().width())
        text = p.level_texts[lvl]
        assert text.isVisible() and text.height() >= text.heightForWidth(text.width()) - 2, lvl
    edit = p.level_texts["edit"].text()
    assert "Python" in edit and "not a sandbox" in edit and "always undoable" not in edit
    assert p.level_buttons["edit"].toolTip() == edit


def test_activity_shows_the_time_of_day(win):
    p, b = win.agent_panel, win.bridge
    b.entries.append({"time": "2026-12-18 20:49:28", "agent": "claude-code", "tool": "edit",
                      "summary": "Agent: Balken", "level": "edit", "outcome": "done", "revision": 3})
    b._emit("activity")
    it = p.activity.topLevelItem(0)
    assert it.text(0) == "20:49:28" and it.toolTip(0) == "2026-12-18 20:49:28"


def test_agents_activity_and_status_bar(win):
    p, b = win.agent_panel, win.bridge
    assert "No agent connected" in p.status.text()
    b.connect_agent("claude-code")
    assert "claude-code" in p.agents_label.text() and "claude-code" in p.status.text()
    assert "claude-code" in win.agent_label.text()
    b.connect_agent("<evil>")                  # names are shown as text, never as markup
    assert "&lt;evil&gt;" in win.agent_label.text() and "&lt;evil&gt;" in p.agents_label.text()
    b.log("edit", "Agent: Balken", "done", 3)
    b.log("show", "refused: changing what the user sees", "refused")
    b.log("script", "failed", "error")
    rows = [[p.activity.topLevelItem(i).text(c) for c in range(5)]
            for i in range(p.activity.topLevelItemCount())]
    assert [r[2] for r in rows] == ["edit", "show", "script"]
    assert [r[4] for r in rows] == ["done", "refused", "error"]
    colors = [p.activity.topLevelItem(i).foreground(4).color().name() for i in range(3)]
    assert len(set(colors)) == 3
    p.clear_btn.click()
    assert p.activity.topLevelItemCount() == 0 and b.entries == []
    b.agents = []
    b._emit("agents")
    assert "No agent connected" in p.status.text()


def test_undo_last_agent_edit(win):
    p, doc = win.agent_panel, win.document
    assert not p.undo_btn.isEnabled()
    doc.apply([{"op": "add", "type": "force", "params": {"cx": 0, "cy": 0}}],
              author="agent", label="Agent: Kraft")
    assert p.undo_btn.isEnabled() and "Agent: Kraft" in p.undo_btn.text()
    p.undo_btn.click()
    assert doc.ids() == [] and not p.undo_btn.isEnabled()
    doc.redo()
    assert p.undo_btn.isEnabled()
    win.place_at("beam", 0, 0)               # the user's step is on top: not undoable here
    assert not p.undo_btn.isEnabled()


def test_notes_and_marks(win):
    p, core = win.agent_panel, win.core
    win.place_at("force", 0, 0)
    win.show_note("eins")
    win.show_note("zwei")
    assert p.notes.count() == 2 and "zwei" in win.msg_label.text()
    p.notes.item(0).setSelected(True)
    p._dismiss_note()
    assert [n["text"] for n in core.notes] == ["zwei"]
    core.set_marks([{"target": "e1"}, {"point": [0, 0], "text": "hier"}])
    assert p.marks.count() == 2 and "hier" in p.marks.item(1).text()
    p._dismiss_mark()                         # nothing selected: the newest
    assert [m.get("text") for m in core.marks] == [None]
    core.clear_marks()
    assert p.marks.count() == 0


def test_copy_buttons(win):
    p = win.agent_panel
    for key, button in p.copy_buttons.items():
        QApplication.clipboard().clear()
        button.click()
        assert QApplication.clipboard().text() == win.bridge.mcp_command()[key]


def test_without_bridge():
    w = make_window(bridge=False)
    try:
        p = w.agent_panel
        assert "not available" in p.status.text()
        assert not p.level_box.isEnabled() and not p.connect_box.isEnabled()
        w.show_note("geht trotzdem")
        assert p.notes.count() == 1
    finally:
        close_window(w)


def test_bridge_module_missing():
    def factory(host):
        raise ImportError("No module named 'MechanicsSketches.agent_bridge'")
    w = MainWindow(bridge_factory=factory, dialogs=None, autosave_enabled=False)
    try:
        assert w.bridge is None and "not installed" in w.bridge_error
        assert "not installed" in w.agent_panel.status.text()
    finally:
        w.core.document._saved_token = w.core.document._token
        w.close()
        w.deleteLater()
        process()


def test_bridge_start_failed():
    class Failing(FakeBridge):
        def start(self):
            self.error = "OSError: the pipe is in use"
    w = MainWindow(bridge_factory=Failing, dialogs=None, autosave_enabled=False)
    try:
        assert w.bridge is not None and w.bridge_error == "OSError: the pipe is in use"
        p = w.agent_panel
        assert "cannot connect" in p.status.text() and "pipe is in use" in p.status.text()
        assert p.level_box.isEnabled()            # the level can still be set and saved
        assert "cannot connect" in w.agent_label.text() and "pipe" in w.agent_label.toolTip()
    finally:
        w.core.document._saved_token = w.core.document._token
        w.close()
        w.deleteLater()
        process()


def test_discovery_refresh_hook(win, tmp_path):
    calls = []
    win.bridge.refresh_discovery = lambda: calls.append(win.document.path)
    win.place_at("force", 0, 0)
    win.dialogs.answers["save_path"] = (str(tmp_path / "a.msketch"), "")
    win.save_file()
    win.new_file()
    assert calls == [str(tmp_path / "a.msketch"), None]
