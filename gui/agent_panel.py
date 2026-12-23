"""Agent panel: what AI agents may do, what they did, and how to connect one.

Built only on the :class:`~MechanicsSketches.agent_api.AgentBridge` contract:

* level selector off / look / steer / edit with a one-line explanation each
  (``bridge.set_level`` - only this panel changes the level);
* connected agents (``connected_agents()``);
* activity list (time, agent, tool, summary, outcome) and an Undo button
  for the last agent edit while it is the last step of the undo stack;
* the agent's notes and marks, each dismissable, "clear all";
* copy buttons for the three connection texts of ``mcp_command()``.

Without a bridge (module missing, or it failed to start) the panel says so;
notes and marks still work.
"""

import html

from ..agent_api import LEVELS
from .i18n import tr
from .qt import (QApplication, QBrush, QButtonGroup, QColor, QGroupBox, QHBoxLayout, QHeaderView,
                 QLabel, QListWidget, QListWidgetItem, QPushButton, QRadioButton, QScrollArea,
                 QSizePolicy, Qt, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Signal)

LEVEL_TEXT = {
    "off": "Agents get no answer.",
    "look": "Agents may read the sketch and get pictures.",
    "steer": "Also select, zoom, mark and leave notes.",
    "edit": "Also change the sketch (each change can be undone), save, export and open files, and run "
            "Python scripts in the editor with your rights - not a sandbox.",
}
OUTCOME_COLOR = {"done": QColor(0, 120, 0), "refused": QColor(170, 110, 0),
                 "error": QColor(190, 0, 0)}


class AgentPanel(QScrollArea):
    """The Agent dock widget.

    Args:
        window: The main window (core, status bar).
        bridge: An AgentBridge or None.
        unavailable: Reason shown when ``bridge`` is None.

    Signals:
        agentsChanged(list): the connected agents changed (names).
    """

    agentsChanged = Signal(list)

    def __init__(self, window, bridge=None, unavailable="", parent=None):
        super().__init__(parent)
        self.win = window
        self.core = window.core
        self.bridge = bridge
        self.setWidgetResizable(True)
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        # level
        box = QGroupBox(tr("Agent level"))
        bl = QVBoxLayout(box)
        self.level_group = QButtonGroup(self)
        self.level_buttons = {}
        bl.setSpacing(2)
        self.level_texts = {}
        for i, lvl in enumerate(LEVELS):
            # the name on its own line, the explanation wrapped below it: in a narrow dock a
            # name beside the text was squeezed to "of", "lool", "stee", "edi"
            rb = QRadioButton(f"{tr(lvl)}")
            rb.setToolTip(tr(LEVEL_TEXT[lvl]))
            rb.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            self.level_group.addButton(rb, i)
            self.level_buttons[lvl] = rb
            bl.addWidget(rb)
            exp = QLabel(tr(LEVEL_TEXT[lvl]))
            exp.setStyleSheet("color: #556; margin-left: 22px; margin-bottom: 3px;")
            exp.setWordWrap(True)
            exp.setTextFormat(Qt.TextFormat.PlainText)
            bl.addWidget(exp)
            self.level_texts[lvl] = exp
        self.level_group.buttonClicked.connect(self._level_clicked)
        lay.addWidget(box)
        self.level_box = box

        # agents
        box = QGroupBox(tr("Connected agents"))
        bl = QVBoxLayout(box)
        self.agents_label = QLabel()
        self.agents_label.setTextFormat(Qt.TextFormat.RichText)
        self.agents_label.setWordWrap(True)
        bl.addWidget(self.agents_label)
        lay.addWidget(box)

        # activity
        box = QGroupBox(tr("Activity"))
        bl = QVBoxLayout(box)
        self.activity = QTreeWidget()
        self.activity.setRootIsDecorated(False)
        self.activity.setHeaderLabels([tr("Time"), tr("Agent"), tr("Tool"), tr("Summary"),
                                       tr("Outcome")])
        self.activity.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.activity.header().setStretchLastSection(False)
        self.activity.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.activity.setMinimumHeight(120)
        bl.addWidget(self.activity)
        row = QHBoxLayout()
        self.undo_btn = QPushButton(tr("Undo last agent edit"))
        self.clear_btn = QPushButton(tr("Clear"))
        row.addWidget(self.undo_btn, 1)
        row.addWidget(self.clear_btn)
        bl.addLayout(row)
        lay.addWidget(box)
        self.undo_btn.clicked.connect(self._undo)
        self.clear_btn.clicked.connect(self._clear_activity)

        # notes
        box = QGroupBox(tr("Notes from the agent"))
        bl = QVBoxLayout(box)
        self.notes = QListWidget()
        self.notes.setWordWrap(True)
        self.notes.setMaximumHeight(110)
        bl.addWidget(self.notes)
        row = QHBoxLayout()
        b1 = QPushButton(tr("Dismiss"))
        b2 = QPushButton(tr("Clear all"))
        row.addWidget(b1)
        row.addWidget(b2)
        bl.addLayout(row)
        b1.clicked.connect(self._dismiss_note)
        b2.clicked.connect(lambda: self.core.dismiss_note(None))
        lay.addWidget(box)

        # marks
        box = QGroupBox(tr("Marks"))
        bl = QVBoxLayout(box)
        self.marks = QListWidget()
        self.marks.setMaximumHeight(90)
        bl.addWidget(self.marks)
        row = QHBoxLayout()
        b1 = QPushButton(tr("Dismiss"))
        b2 = QPushButton(tr("Clear all"))
        row.addWidget(b1)
        row.addWidget(b2)
        bl.addLayout(row)
        b1.clicked.connect(self._dismiss_mark)
        b2.clicked.connect(self.core.clear_marks)
        lay.addWidget(box)

        # connect
        box = QGroupBox(tr("Connect an agent"))
        bl = QVBoxLayout(box)
        self.copy_buttons = {}
        for key, text in (("line", tr("Copy command line")),
                          ("claude_code", tr("Copy for Claude Code")),
                          ("json", tr("Copy for Claude Desktop"))):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, k=key: self.copy(k))
            bl.addWidget(b)
            self.copy_buttons[key] = b
        lay.addWidget(box)
        self.connect_box = box
        lay.addStretch(1)
        self.setWidget(root)

        self.unavailable = unavailable
        self.core.notesChanged.connect(self._refresh_notes)
        self.core.marksChanged.connect(self._refresh_marks)
        self.core.documentChanged.connect(self._on_document_changed)
        self.core.documentReplaced.connect(self._refresh_undo)
        if bridge is not None:
            try:
                bridge.subscribe(self._bridge_event)
            except Exception as exc:  # noqa: BLE001 - a broken bridge must not break the editor
                self.unavailable = f"{type(exc).__name__}: {exc}"
                self.bridge = None
        self.refresh_all()

    # -------------------------------------------------------------- refresh
    def _bridge_error(self):
        """Why a created bridge is not listening (its ``error`` attribute), or ''."""
        if self.bridge is None:
            return ""
        return str(getattr(self.bridge, "error", None) or self.unavailable or "")

    def refresh_all(self):
        available = self.bridge is not None
        self.level_box.setEnabled(available)
        self.connect_box.setEnabled(available)
        self.clear_btn.setEnabled(available)
        if not available:
            self.status.setText("<span style='color:#a00'>" + html.escape(tr(
                "Agents are not available in this installation: %s") % (
                self.unavailable or "the agent bridge is missing")) + "</span>")
        self._refresh_level()
        self._refresh_agents()
        self._refresh_activity()
        self._refresh_notes()
        self._refresh_marks()
        self._refresh_undo()

    def _on_document_changed(self, _event):
        self._refresh_undo()

    def _bridge_event(self, kind):
        if kind == "level":
            self._refresh_level()
        elif kind == "agents":
            self._refresh_agents()
        else:
            self._refresh_activity()
            self._refresh_undo()

    def _safe(self, fn, default):
        if self.bridge is None:
            return default
        try:
            return fn()
        except Exception:  # noqa: BLE001
            return default

    def _refresh_level(self):
        level = self._safe(lambda: self.bridge.level, None)
        for lvl, rb in self.level_buttons.items():
            rb.setChecked(lvl == level)

    def _refresh_agents(self):
        agents = self._safe(self.bridge.connected_agents if self.bridge else list, [])
        esc = html.escape
        if agents:
            lines = [f"<b>{esc(str(a.get('name', '?')))}</b> - since {esc(str(a.get('since', '')))}, "
                     f"{a.get('calls', 0)} calls" for a in agents]
            self.agents_label.setText("<br>".join(lines))
        else:
            self.agents_label.setText(tr("No agent connected."))
        if self.bridge is not None:
            err = self._bridge_error()
            if err:
                self.status.setText("<span style='color:#a00'>" + esc(tr(
                    "Agents cannot connect: %s") % err) + "</span>")
            else:
                self.status.setText(esc(tr("Agent connected: %s") % ", ".join(
                    str(a.get("name", "?")) for a in agents)) if agents else tr("No agent connected."))
        self.agentsChanged.emit([a.get("name", "?") for a in agents])

    def _refresh_activity(self):
        entries = self._safe(self.bridge.activity if self.bridge else list, [])
        self.activity.clear()
        for e in entries:
            when = str(e.get("time", ""))
            # "2026-12-18 20:49:28" -> "20:49:28" (the date is in the tooltip): the dock is narrow
            it = QTreeWidgetItem([when.split(" ")[-1], str(e.get("agent", "")),
                                  str(e.get("tool", "")), str(e.get("summary", "")),
                                  tr(str(e.get("outcome", "")))])
            color = OUTCOME_COLOR.get(e.get("outcome"))
            if color is not None:
                it.setForeground(4, QBrush(color))
            it.setToolTip(0, when)
            it.setToolTip(3, str(e.get("summary", "")))
            self.activity.addTopLevelItem(it)
        if entries:
            self.activity.scrollToItem(self.activity.topLevelItem(len(entries) - 1))

    def _last_agent_step(self):
        undo = self.core.document.undo_stack_labels()
        if undo and undo[-1]["author"] == "agent":
            return undo[-1]
        return None

    def _refresh_undo(self):
        step = self._last_agent_step()
        self.undo_btn.setEnabled(step is not None)
        self.undo_btn.setText(tr("Undo last agent edit") + (f": {step['label']}" if step else ""))

    def _refresh_notes(self):
        self.notes.clear()
        for n in self.core.notes:
            it = QListWidgetItem(f"{n['time']}  {n['text']}")
            it.setData(Qt.ItemDataRole.UserRole, n["id"])
            self.notes.addItem(it)
        if self.core.notes:
            self.notes.scrollToBottom()

    def _refresh_marks(self):
        self.marks.clear()
        for m in self.core.marks:
            where = (f"→ {m['target']}" if "target" in m else
                     f"→ ({m['point'][0]:g}, {m['point'][1]:g})" if "point" in m else
                     "→ [" + ", ".join(f"{v:g}" for v in m["rect"]) + "]")
            it = QListWidgetItem(f"{m['id']} {where}  {m.get('text', '')}")
            it.setData(Qt.ItemDataRole.UserRole, m["id"])
            self.marks.addItem(it)

    # -------------------------------------------------------------- actions
    def _level_clicked(self, button):
        level = LEVELS[self.level_group.id(button)]
        if self.bridge is None:
            return
        try:
            self.bridge.set_level(level)
        except Exception as exc:  # noqa: BLE001
            self.win.show_status(str(exc), error=True)
        self._refresh_level()

    def _undo(self):
        if self._last_agent_step() is not None:
            self.core.document.undo()

    def _clear_activity(self):
        if self.bridge is not None:
            try:
                self.bridge.clear_activity()
            except Exception:  # noqa: BLE001
                pass
        self._refresh_activity()

    def _dismiss_note(self):
        for it in self.notes.selectedItems() or ([self.notes.item(self.notes.count() - 1)]
                                                if self.notes.count() else []):
            self.core.dismiss_note(it.data(Qt.ItemDataRole.UserRole))

    def _dismiss_mark(self):
        for it in self.marks.selectedItems() or ([self.marks.item(self.marks.count() - 1)]
                                                if self.marks.count() else []):
            self.core.dismiss_mark(it.data(Qt.ItemDataRole.UserRole))

    def copy(self, key):
        """Copy one of the connection texts ("line", "claude_code", "json")."""
        info = self._safe(self.bridge.mcp_command if self.bridge else dict, {})
        text = info.get(key) if isinstance(info, dict) else None
        if not text:
            self.win.show_status("no connection text available", error=True)
            return False
        QApplication.clipboard().setText(str(text))
        self.win.show_status(tr("Copied to the clipboard."))
        return True
