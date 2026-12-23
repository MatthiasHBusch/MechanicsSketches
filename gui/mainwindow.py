"""MainWindow: menus, toolbar, docks, file handling and the EditorHost of a window.

The window owns an :class:`~.core.EditorCore` (document, scene, selection,
marks) and the widgets around it. It changes the sketch only through the
document (directly or through the core's commands) and updates itself from
the document's change events: undo/redo, the code panel and agents look
exactly like the user's own edits.

Layout: canvas in the middle; Library and Objects on the left; Properties
and Agent on the right; Code and History at the bottom. Window geometry,
dock layout, grid/snap switches and recent files are kept in the JSON
settings (:mod:`.settings`).
"""

import base64
import html
import logging
import os

from .. import __version__, registry
from ..codegen import ScriptError, from_python, to_python
from ..document import DocumentError, SketchDocument
from . import autosave, icons, picture, reach
from .agent_panel import AgentPanel
from .code_panel import CodePanel
from .core import CLIPBOARD_MIME, EditorCore
from .dialogs import EXPORT_FILTER, PY_FILTER, SAVE_FILTER, SKETCH_FILTER, Dialogs
from .history_panel import HistoryPanel
from .host import SKETCH_EXTENSIONS, HostBase
from .i18n import LANGUAGES, label_of, set_language, tr
from .library_panel import LibraryPanel, element_icon
from .property_panel import PropertyPanel
from .qt import (QAction, QActionGroup, QApplication, QByteArray, QDesktopServices, QDockWidget,
                 QIcon, QKeySequence, QLabel, QMainWindow, QMenu, QSize, QStyle, Qt, QTimer,
                 QToolBar, QUrl)
from .settings import Settings
from .snapping import Snapper
from .tools import PlaceTool, SelectTool, params_at
from .tree_panel import ObjectTree
from .view import SketchView

APP_TITLE = "MechanicsSketches"
log = logging.getLogger("MechanicsSketches.editor")


def icon_path():
    """The application icon (.ico) shipped inside the package."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources",
                        "mechanicssketches.ico")


def _default_bridge_factory(host):
    from ..agent_bridge import create_bridge
    return create_bridge(host)


class MainWindow(QMainWindow, HostBase):
    """The editor window; also the ``EditorHost`` the agent bridge talks to.

    Args:
        document: SketchDocument to show (default: a new empty sketch).
        settings: :class:`~.settings.Settings` (default: the user's file).
        bridge_factory: ``f(host) -> AgentBridge`` or None for no agent support
            (default: ``agent_bridge.create_bridge``; a failing import or start
            leaves the editor working and the Agent panel says why).
        dialogs: Replacement for :class:`~.dialogs.Dialogs` (tests).
        autosave_enabled: Write crash-recovery files (default True).
    """

    def __init__(self, document=None, settings=None, bridge_factory=_default_bridge_factory,
                 dialogs=None, autosave_enabled=True):
        QMainWindow.__init__(self)
        self.settings = settings or Settings()
        set_language(self.settings.get("language"))
        self.core = EditorCore(document, parent=self)
        self.snapper = Snapper(self.core, self.settings)
        self.dialogs = dialogs or Dialogs(self)
        self.setObjectName("MainWindow")
        if os.path.exists(icon_path()):
            self.setWindowIcon(QIcon(icon_path()))
        self.resize(1400, 900)
        self.view = SketchView(self.core, self.settings, self)
        self.setCentralWidget(self.view)
        self.tool = None
        self._sticky = ""
        self._autosave_enabled = autosave_enabled
        self._paste_count = 0

        self._make_actions()
        self._make_docks()
        self._make_menus()
        self._make_toolbar()
        self._make_statusbar()
        self.set_tool("select")

        c = self.core
        c.documentChanged.connect(self._doc_changed)
        c.documentReplaced.connect(self._doc_replaced)
        c.selectionChanged.connect(self._selection_changed)
        c.agentEdited.connect(self.view.flash)
        c.notesChanged.connect(self._notes_changed)
        v = self.view
        v.cursorMoved.connect(self._cursor_moved)
        v.zoomChanged.connect(self._zoom_changed)
        v.contextMenuRequested.connect(self._canvas_menu)
        v.fileDropped.connect(self._open_dropped)
        v.elementDropped.connect(self._element_dropped)
        self.setAcceptDrops(True)
        self._looking = False            # in _reachable

        self._restore_layout()
        self._update_title()
        self._update_actions()

        self.bridge, self.bridge_error = None, ""
        self._start_bridge(bridge_factory)
        self.agent_panel = AgentPanel(self, self.bridge, self.bridge_error)
        self.agent_panel.agentsChanged.connect(self._agents_changed)
        self.dock_agent.setWidget(self.agent_panel)
        self._agents_changed([])

        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self.autosave_now)
        secs = int(self.settings.get("autosave_seconds") or 0)
        if autosave_enabled and secs > 0:
            self._autosave_timer.start(secs * 1000)
        QTimer.singleShot(0, self.zoom_fit)

    # ================================================================ setup
    def _act(self, text, slot, shortcut=None, tip=None, icon=None, checkable=False):
        a = QAction(tr(text), self)
        if shortcut:
            if isinstance(shortcut, (list, tuple)):
                # a sequence twice on one action is "ambiguous" for Qt and then does nothing:
                # QKeySequence.Redo already holds Ctrl+Y on Windows, so Ctrl+Y did not redo
                seqs, seen = [], set()
                for item in shortcut:
                    for ks in (QKeySequence.keyBindings(item)
                               if isinstance(item, QKeySequence.StandardKey) else [QKeySequence(item)]):
                        text = ks.toString(QKeySequence.SequenceFormat.PortableText)
                        if text and text not in seen:
                            seen.add(text)
                            seqs.append(ks)
                a.setShortcuts(seqs)
            else:
                a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        if icon is not None:
            a.setIcon(icon)
        a.setCheckable(checkable)
        if checkable:
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _c=False: slot())
        self.addAction(a)
        return a

    def _make_actions(self):
        st = self.style()
        A = self._act
        self.a_new = A("&New", self.new_file, QKeySequence.StandardKey.New,
                       icon=st.standardIcon(QStyle.StandardPixmap.SP_FileIcon))
        self.a_open = A("&Open...", self.open_dialog, QKeySequence.StandardKey.Open,
                        icon=st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.a_save = A("&Save", self.save_file, QKeySequence.StandardKey.Save,
                        icon=st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.a_save_as = A("Save &As...", self.save_as, "Ctrl+Shift+S")
        self.a_export = A("&Export...", self.export_dialog, "Ctrl+E")
        self.a_import_py = A("Import Python Script...", self.import_python_dialog)
        self.a_export_py = A("Export Python Script...", self.export_python_dialog)
        self.a_settings = A("Sketch &Settings...", self.sketch_settings_dialog)
        self.a_quit = A("&Quit", self.close, QKeySequence.StandardKey.Quit)
        self.a_undo = A("&Undo", self.undo, QKeySequence.StandardKey.Undo,
                        icon=st.standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.a_redo = A("&Redo", self.redo, [QKeySequence.StandardKey.Redo, "Ctrl+Y"],
                        icon=st.standardIcon(QStyle.StandardPixmap.SP_ArrowForward))
        self.a_cut = A("Cu&t", self.cut, QKeySequence.StandardKey.Cut)
        self.a_copy = A("&Copy", self.copy, QKeySequence.StandardKey.Copy)
        self.a_paste = A("&Paste", self.paste, QKeySequence.StandardKey.Paste)
        self.a_duplicate = A("&Duplicate", self.duplicate, "Ctrl+D")
        self.a_delete = A("&Delete", self.delete, [QKeySequence.StandardKey.Delete, "Backspace"],
                          icon=st.standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
        self.a_select_all = A("Select &All", self.core.select_all, QKeySequence.StandardKey.SelectAll)
        self.a_select_none = A("Select &None", lambda: self.core.set_selection([]),
                               "Ctrl+Shift+A")
        self.a_rot_ccw = A("Rotate 90° CCW", lambda: self.run(self.core.rotate, None, 90.0),
                           "Ctrl+R", icon=icons.icon("rotate_ccw"))
        self.a_rot_cw = A("Rotate 90° CW", lambda: self.run(self.core.rotate, None, -90.0),
                          "Ctrl+Shift+R", icon=icons.icon("rotate_cw"))
        self.a_rot_by = A("Rotate by...", self.rotate_dialog)
        self.a_front = A("Bring to &Front", lambda: self.run(self.core.reorder, None, "front"),
                         "Ctrl+Shift+]")
        self.a_up = A("Bring &Forward", lambda: self.run(self.core.reorder, None, "up"), "Ctrl+]")
        self.a_down = A("Send &Backward", lambda: self.run(self.core.reorder, None, "down"),
                        "Ctrl+[")
        self.a_back = A("Send to Bac&k", lambda: self.run(self.core.reorder, None, "back"),
                        "Ctrl+Shift+[")
        self.a_group = A("&Group", lambda: self.run(self.core.group, None, tr("Group")), "Ctrl+G")
        self.a_ungroup = A("&Ungroup", self.ungroup, "Ctrl+Shift+G")
        self.a_explode = A("E&xplode Component", self.explode)
        self.a_align = {}
        for how, text in (("left", "Align Left"), ("hcenter", "Center Horizontally"),
                          ("right", "Align Right"), ("top", "Align Top"),
                          ("vcenter", "Center Vertically"), ("bottom", "Align Bottom")):
            self.a_align[how] = A(text, lambda h=how: self.run(self.core.align, None, h))
        self.a_dist_x = A("Distribute Horizontally",
                          lambda: self.run(self.core.distribute, None, "x"))
        self.a_dist_y = A("Distribute Vertically",
                          lambda: self.run(self.core.distribute, None, "y"))
        self.a_zoom_in = A("Zoom &In", lambda: self.view.zoom_at(1.25),
                           [QKeySequence.StandardKey.ZoomIn, "Ctrl+="])
        self.a_zoom_out = A("Zoom &Out", lambda: self.view.zoom_at(0.8),
                            QKeySequence.StandardKey.ZoomOut)
        self.a_zoom_fit = A("Zoom to &Fit", self.zoom_fit, "Ctrl+0", icon=icons.icon("zoom_fit"))
        self.a_zoom_sel = A("Zoom to &Selection", self.zoom_selection, "Ctrl+9")
        self.a_zoom_100 = A("Actual Size", lambda: self.view.set_scale(self.unit_px()), "Ctrl+1")
        self.a_grid = A("Show &Grid", lambda on: self._toggle_setting("show_grid", on),
                        checkable=True, icon=icons.icon("grid"))
        self.a_snap_grid = A("Snap to Grid", lambda on: self._toggle_setting("snap_grid", on),
                             checkable=True, icon=icons.icon("snap_grid"))
        self.a_snap_obj = A("Snap to Objects",
                            lambda on: self._toggle_setting("snap_objects", on), checkable=True,
                            icon=icons.icon("snap_objects"))
        for a, key in ((self.a_grid, "show_grid"), (self.a_snap_grid, "snap_grid"),
                       (self.a_snap_obj, "snap_objects")):
            a.blockSignals(True)
            a.setChecked(bool(self.settings.get(key)))
            a.blockSignals(False)
        self.a_grid_step = A("Grid Spacing...", self.grid_step_dialog)
        self.a_select_tool = A("Select", lambda: self.set_tool("select"), "V",
                               tip=tr("Select tool") + " (V, Esc)", icon=icons.icon("select"))
        self.a_select_tool.setCheckable(True)
        self.a_manual = A("Editor Manual", self.show_manual, QKeySequence.StandardKey.HelpContents)
        self.a_about = A("About", self.show_about)
        # quick tools for primitives (toolbar)
        self.tool_actions = {}
        group = QActionGroup(self)
        group.addAction(self.a_select_tool)
        for name, key in (("line", "L"), ("rectangle", "R"), ("circle", "C"), ("polyline", "P"),
                          ("text", "T")):
            spec = registry.get_spec(name)
            a = QAction(element_icon(name), label_of(spec), self)
            a.setShortcut(QKeySequence(key))
            a.setCheckable(True)
            a.setToolTip(f"{label_of(spec)} ({key})")
            a.triggered.connect(lambda _c=False, n=name: self.set_tool("place:" + n))
            group.addAction(a)
            self.addAction(a)
            self.tool_actions[name] = a
        self.tool_group = group

    def _make_docks(self):
        def dock(title, name, widget, area):
            d = QDockWidget(tr(title), self)
            d.setObjectName(name)
            if widget is not None:
                d.setWidget(widget)
            self.addDockWidget(area, d)
            return d
        left, right, bottom = (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
                               Qt.DockWidgetArea.BottomDockWidgetArea)
        self.library = LibraryPanel(self.settings)
        self.library.elementChosen.connect(self._element_chosen)
        self.library.elementActivated.connect(self.place_in_view)
        self.dock_library = dock("Library", "DockLibrary", self.library, left)
        self.tree = ObjectTree(self.core)
        self.tree.contextMenuRequested.connect(self._context_menu)
        self.dock_tree = dock("Objects", "DockTree", self.tree, left)
        self.properties = PropertyPanel(self)
        self.properties.sketchSettingsRequested.connect(self.sketch_settings_dialog)
        self.dock_props = dock("Properties", "DockProps", self.properties, right)
        self.dock_agent = dock("Agent", "DockAgent", None, right)
        self.code = CodePanel(self)
        self.dock_code = dock("Code", "DockCode", self.code, bottom)
        self.history = HistoryPanel(self.core)
        self.dock_history = dock("History", "DockHistory", self.history, bottom)
        self.tabifyDockWidget(self.dock_code, self.dock_history)
        self.dock_code.raise_()
        self.tabifyDockWidget(self.dock_props, self.dock_agent)
        self.dock_props.raise_()
        self.resizeDocks([self.dock_library, self.dock_props], [270, 330], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_code], [220], Qt.Orientation.Vertical)
        self.resizeDocks([self.dock_library, self.dock_tree], [520, 280], Qt.Orientation.Vertical)

    def _make_menus(self):
        mb = self.menuBar()
        m = mb.addMenu(tr("&File"))
        m.addActions([self.a_new, self.a_open])
        self.recent_menu = m.addMenu(tr("Open &Recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_save, self.a_save_as])
        m.addSeparator()
        m.addActions([self.a_export, self.a_export_py, self.a_import_py])
        m.addSeparator()
        m.addAction(self.a_settings)
        m.addSeparator()
        m.addAction(self.a_quit)
        m = mb.addMenu(tr("&Edit"))
        m.addActions([self.a_undo, self.a_redo])
        m.addSeparator()
        m.addActions([self.a_cut, self.a_copy, self.a_paste, self.a_duplicate, self.a_delete])
        m.addSeparator()
        m.addActions([self.a_select_all, self.a_select_none])
        m = mb.addMenu(tr("&Insert"))
        cats = {}
        for name in registry.element_names(library=True):
            spec = registry.get_spec(name)
            sub = cats.get(spec.category)
            if sub is None:
                sub = cats[spec.category] = m.addMenu(tr(spec.category))
            a = sub.addAction(element_icon(name), label_of(spec))
            a.triggered.connect(lambda _c=False, n=name: self.set_tool("place:" + n))
        m = mb.addMenu(tr("&Arrange"))
        m.addActions([self.a_rot_ccw, self.a_rot_cw, self.a_rot_by])
        m.addSeparator()
        m.addActions([self.a_front, self.a_up, self.a_down, self.a_back])
        m.addSeparator()
        m.addActions([self.a_group, self.a_ungroup, self.a_explode])
        m.addSeparator()
        al = m.addMenu(tr("Align"))
        al.addActions(list(self.a_align.values()))
        al.addSeparator()
        al.addActions([self.a_dist_x, self.a_dist_y])
        m = mb.addMenu(tr("&View"))
        m.addActions([self.a_zoom_in, self.a_zoom_out, self.a_zoom_fit, self.a_zoom_sel,
                      self.a_zoom_100])
        m.addSeparator()
        m.addActions([self.a_grid, self.a_snap_grid, self.a_snap_obj, self.a_grid_step])
        m.addSeparator()
        panels = m.addMenu(tr("Panels"))
        for d in (self.dock_library, self.dock_tree, self.dock_props, self.dock_agent,
                  self.dock_code, self.dock_history):
            panels.addAction(d.toggleViewAction())
        lang = m.addMenu(tr("Language"))
        lg = QActionGroup(self)
        for code, text in LANGUAGES.items():
            a = lang.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.settings.get("language") == code)
            a.triggered.connect(lambda _c=False, c=code: self._set_language(c))
            lg.addAction(a)
        m = mb.addMenu(tr("&Help"))
        m.addActions([self.a_manual, self.a_about])

    def _make_toolbar(self):
        tb = QToolBar(tr("Tools"))
        tb.setObjectName("ToolbarMain")
        tb.setIconSize(QSize(22, 22))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        tb.addActions([self.a_new, self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        tb.addAction(self.a_select_tool)
        for a in self.tool_actions.values():
            tb.addAction(a)
        tb.addSeparator()
        tb.addActions([self.a_grid, self.a_snap_grid, self.a_snap_obj])
        tb.addSeparator()
        tb.addActions([self.a_zoom_fit, self.a_rot_ccw, self.a_rot_cw, self.a_delete])
        self.toolbar = tb

    def _make_statusbar(self):
        sb = self.statusBar()
        self.msg_label = QLabel()
        self.msg_label.setTextFormat(Qt.TextFormat.PlainText)     # messages may contain "<code panel>" etc.
        self.msg_label.setMinimumWidth(200)
        sb.addWidget(self.msg_label, 1)
        self.agent_label = QLabel()
        self.agent_label.setTextFormat(Qt.TextFormat.RichText)     # coloured dot; names are escaped
        self.coord_label = QLabel("x = 0   y = 0")
        self.coord_label.setMinimumWidth(170)
        self.zoom_label = QLabel()
        sb.addPermanentWidget(self.agent_label)
        sb.addPermanentWidget(self.coord_label)
        sb.addPermanentWidget(self.zoom_label)
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.timeout.connect(self._restore_sticky)

    def _restore_layout(self):
        g, s = self.settings.get("window_geometry"), self.settings.get("window_state")
        try:
            if g:
                self.restoreGeometry(QByteArray(base64.b64decode(g)))
            if s:
                self.restoreState(QByteArray(base64.b64decode(s)))
        except (ValueError, TypeError):
            pass

    def _save_layout(self):
        self.settings.set("window_geometry", base64.b64encode(bytes(self.saveGeometry())).decode(),
                          save=False)
        self.settings.set("window_state", base64.b64encode(bytes(self.saveState())).decode())

    def _start_bridge(self, factory):
        if factory is None:
            self.bridge_error = "agent support is switched off for this window"
            return
        try:
            bridge = factory(self)
        except ImportError as exc:
            self.bridge_error = f"the agent bridge module is not installed ({exc})"
            return
        except Exception as exc:  # noqa: BLE001 - the editor must work without agents
            self.bridge_error = f"{type(exc).__name__}: {exc}"
            return
        self.bridge = bridge
        try:
            bridge.start()
        except Exception as exc:  # noqa: BLE001
            self.bridge_error = f"{type(exc).__name__}: {exc}"
        if getattr(bridge, "error", None):          # start() failed (it does not raise)
            self.bridge_error = str(bridge.error)

    # ============================================================ status
    def _set_msg(self, text, error):
        self.msg_label.setText(text)
        self.msg_label.setStyleSheet("color: #c00000;" if error else "")

    def _restore_sticky(self):
        self._set_msg(self._sticky, False)

    def show_status(self, text, error=False, sticky=False):
        """Show a message in the status bar (sticky: stays until replaced)."""
        if sticky:
            self._sticky = text
            self._set_msg(text, error)
            return
        if not text:
            self._set_msg(self._sticky, False)
            return
        self._set_msg(text, error)
        self._msg_timer.start(6000 if error else 4000)

    def run(self, fn, *args, **kwargs):
        """Run an edit command; problems go to the status bar. Returns the result or None."""
        try:
            return fn(*args, **kwargs)
        except (DocumentError, ValueError, KeyError, TypeError) as exc:
            msg = str(exc).strip().splitlines()
            text = msg[-1].strip(" -") if msg else type(exc).__name__
            if len(msg) > 1 and "operation" in msg[0]:
                text = msg[-1].split(": ", 1)[-1]
            self.show_status(text, error=True)
            return None

    def _cursor_moved(self, x, y):
        self.coord_label.setText(f"x = {x:.4g}   y = {y:.4g}")

    def unit_px(self):
        """Pixels of one sketch unit at 100 % (a unit is 1 pt in exports)."""
        return max(self.logicalDpiX(), 1) / 72.0

    def _zoom_changed(self, scale):
        self.zoom_label.setText(f"{scale / self.unit_px() * 100:.0f} %")

    def _agents_changed(self, names):
        esc = html.escape
        if names:
            self.agent_label.setText("<span style='color:#0a7a0a'>●</span> " +
                                     esc(tr("Agent: %s") % ", ".join(str(n) for n in names)))
        elif self.bridge is not None and self.bridge_error:
            self.agent_label.setText("<span style='color:#c00000'>○</span> " +
                                     esc(tr("Agents cannot connect")))
            self.agent_label.setToolTip(self.bridge_error)
        elif self.bridge is not None:
            self.agent_label.setText("<span style='color:#999'>○</span> " +
                                     esc(tr("No agent connected.")))
        else:
            self.agent_label.setText("")

    def _notes_changed(self):
        pass

    # ============================================================ tools
    def set_tool(self, name):
        """Activate "select" or "place:<element>"."""
        if self.tool is not None:
            if self.tool.name == name:
                return
            self.tool.deactivate()
        if name.startswith("place:"):
            element = name.split(":", 1)[1]
            try:
                tool = PlaceTool(self, element)
            except KeyError:
                self.show_status(f"unknown element {element!r}", error=True)
                tool = SelectTool(self)
        else:
            tool = SelectTool(self)
        self.tool = tool
        self.view.tool = tool
        tool.activate()
        if tool.name == "select":
            self.a_select_tool.setChecked(True)
            self.library.select_tool(None)
            self.show_status("", sticky=True)
        else:
            el = tool.name.split(":", 1)[1]
            a = self.tool_actions.get(el)
            if a is not None:
                a.setChecked(True)
            else:
                for act in self.tool_group.actions():
                    act.setChecked(False)
            self.library.select_tool(el)
        self.view.viewport().update()

    def _element_chosen(self, name):
        self.set_tool("place:" + name)

    def place_at(self, element, x, y):
        """Place an element at (x, y) with default parameters (drop, double-click)."""
        try:
            spec = registry.get_spec(element)
        except KeyError:
            return None
        oid = self.run(self.core.add_element, element, params_at(spec, self.settings, x, y))
        if oid and element == "text":
            self.focus_properties("text")
        return oid

    def place_in_view(self, element):
        """Place an element in the middle of the view (double click in the library)."""
        c = self.view.center()
        x, y, _k = self.snapper.snap(c.x(), c.y(), self.view.scale_factor)
        if not self.settings.get("keep_tool"):
            self.set_tool("select")     # the first click of the double click chose the tool
        return self.place_at(element, x, y)

    def _element_dropped(self, element, x, y):
        """An element dragged from the library: snapped like a click with the tool."""
        x, y, _k = self.snapper.snap(x, y, self.view.scale_factor)
        oid = self.place_at(element, x, y)
        if oid:
            self.core.set_selection([oid])
        return oid

    def focus_properties(self, param=None):
        self.dock_props.show()
        self.dock_props.raise_()
        self.properties.focus_param(param)

    # ============================================================ reactions
    def _doc_changed(self, event):
        self._update_title()
        self._update_actions()
        if self.tool is not None:
            self.tool.document_changed(event)
        if event.kind == "save" or not self.core.document.dirty:
            autosave.remove()

    def _doc_replaced(self):
        self._update_title()
        self._update_actions()
        if self.tool is not None:
            self.tool.cancel()
        self._paste_count = 0
        autosave.remove()
        self._file_changed_for_agents()

    def _file_changed_for_agents(self):
        """Tell the bridge that the open file changed (its discovery file names
        it). The bridge refreshes that file on every agent request anyway; this
        uses a public ``refresh_discovery()`` if the bridge offers one."""
        refresh = getattr(self.bridge, "refresh_discovery", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:  # noqa: BLE001 - never break open/save for this
                log.warning("agent discovery file not refreshed: %s", exc)

    def _selection_changed(self):
        self._update_actions()
        n = len(self.core.selection)
        if n == 1:
            oid = self.core.selection[0]
            obj = self.core.document.get(oid)
            spec = registry.spec_for(obj)
            what = label_of(spec) if spec else tr("Plain group")
            self.show_status(f"{oid}: {what}  {obj.get('name') or ''}")
        elif n > 1:
            self.show_status(tr("%d objects selected") % n)
        self.view.viewport().update()

    def _update_title(self):
        doc = self.core.document
        name = os.path.basename(doc.path) if doc.path else doc.name
        self.setWindowTitle(f"{name}[*] - {APP_TITLE}")
        self.setWindowModified(doc.dirty)

    def _update_actions(self):
        doc = self.core.document
        undo, redo = doc.undo_stack_labels(), doc.redo_stack_labels()
        self.a_undo.setEnabled(bool(undo))
        self.a_redo.setEnabled(bool(redo))
        self.a_undo.setText(tr("Undo %s") % undo[-1]["label"] if undo else tr("&Undo"))
        self.a_redo.setText(tr("Redo %s") % redo[0]["label"] if redo else tr("&Redo"))
        has = bool(self.core.selection)
        for a in (self.a_cut, self.a_copy, self.a_duplicate, self.a_delete, self.a_rot_ccw,
                  self.a_rot_cw, self.a_rot_by, self.a_front, self.a_up, self.a_down,
                  self.a_back, self.a_group, self.a_zoom_sel):
            a.setEnabled(has)
        kinds = [registry.object_kind(doc.get(i)) for i in self.core.selection if doc.has(i)]
        self.a_ungroup.setEnabled("group" in kinds or "unknown_component" in kinds)
        self.a_explode.setEnabled("component" in kinds)
        for a in list(self.a_align.values()):
            a.setEnabled(len(kinds) >= 2)
        self.a_dist_x.setEnabled(len(kinds) >= 3)
        self.a_dist_y.setEnabled(len(kinds) >= 3)

    def _toggle_setting(self, key, on):
        self.settings.set(key, bool(on))
        self.view.viewport().update()

    def _set_language(self, code):
        self.settings.set("language", code)
        self.show_status(tr("Language changes take effect after a restart."))

    # ============================================================ edit commands
    def undo(self):
        if self.core.document.can_undo:
            self.core.document.undo()

    def redo(self):
        if self.core.document.can_redo:
            self.core.document.redo()

    def delete(self):
        if self.core.selection:
            self.run(self.core.delete)

    def duplicate(self):
        if self.core.selection:
            step = self.snapper.grid_step() or 10.0
            self.run(self.core.duplicate, None, step, -step)

    def copy(self):
        if not self.core.selection:
            return False
        objs = self.run(self.core.copy_objects)
        if not objs:
            return False
        import json
        from .qt import QMimeData
        md = QMimeData()
        md.setData(CLIPBOARD_MIME, QByteArray(json.dumps({"format": 1, "objects": objs})
                                              .encode("utf-8")))
        try:
            md.setText(to_python({"name": "clipboard", "objects": objs}))
        except Exception:  # noqa: BLE001 - text is a convenience
            pass
        QApplication.clipboard().setMimeData(md)
        self._paste_count = 0
        return True

    def cut(self):
        if self.copy():
            self.run(self.core.delete)

    def paste(self):
        import json
        md = QApplication.clipboard().mimeData()
        objs = None
        if md is not None and md.hasFormat(CLIPBOARD_MIME):
            try:
                objs = json.loads(bytes(md.data(CLIPBOARD_MIME)).decode("utf-8"))["objects"]
            except (ValueError, KeyError, TypeError):
                objs = None
        if not objs:
            self.show_status("nothing to paste", error=True)
            return None
        self._paste_count += 1
        step = (self.snapper.grid_step() or 10.0) * self._paste_count
        return self.run(self.core.paste_objects, objs, step, -step)

    def ungroup(self):
        self.run(self.core.ungroup, None, False)

    def explode(self):
        self.run(self.core.ungroup, None, True)

    def rotate_dialog(self):
        if not self.core.selection:
            return
        v = self.dialogs.ask_float(tr("Rotate"), tr("Angle in degrees (counter-clockwise):"),
                                   15.0, -360.0, 360.0, 3)
        if v:
            self.run(self.core.rotate, None, v)

    def grid_step_dialog(self):
        v = self.dialogs.ask_float(tr("Grid Spacing..."), tr("Grid spacing in sketch units:"),
                                   float(self.settings.get("grid_step") or 10), 0.001, 1e6, 4)
        if v:
            self.settings.set("grid_step", float(v))
            self.view.viewport().update()

    def zoom_fit(self):
        r = self.core.visual_rect()
        if r is None:
            self.view.show_rect(picture.EMPTY_RECT)
            return
        m = 0.08 * max(r.width(), r.height(), 10.0)
        self.view.show_rect((r.left() - m, r.top() - m, r.right() + m, r.bottom() + m))

    def zoom_selection(self):
        if self.core.selection:
            self.set_view(ids=self.core.selection, margin=0.25)

    def sketch_settings_dialog(self):
        doc = self.core.document
        res = self.dialogs.sketch_settings(doc.name, dict(doc.parameters))
        if res is None:
            return
        name, params = res
        if name == doc.name and params == doc.parameters:
            return
        self.run(doc.set_sketch, name=name, parameters=params, label="Sketch settings")

    # ============================================================ context menus
    def _canvas_menu(self, scene_pos, global_pos):
        tol = 4.0 / self.view.scale_factor
        oid = self.core.scene.object_at(scene_pos, tol)
        if oid is not None and oid not in self.core.selection:
            self.core.set_selection([oid])
        self._context_menu(global_pos)

    def _context_menu(self, global_pos):
        menu = QMenu(self)
        if self.core.selection:
            menu.addActions([self.a_cut, self.a_copy, self.a_paste, self.a_duplicate,
                             self.a_delete])
            menu.addSeparator()
            menu.addActions([self.a_rot_ccw, self.a_rot_cw, self.a_rot_by])
            menu.addSeparator()
            menu.addActions([self.a_front, self.a_up, self.a_down, self.a_back])
            menu.addSeparator()
            menu.addActions([self.a_group, self.a_ungroup, self.a_explode])
            menu.addSeparator()
            props = menu.addAction(tr("Properties"))
            props.triggered.connect(lambda: self.focus_properties())
            menu.addAction(self.a_zoom_sel)
        else:
            menu.addActions([self.a_paste, self.a_select_all])
            menu.addSeparator()
            menu.addAction(self.a_zoom_fit)
        self._last_menu = menu
        menu.popup(global_pos if hasattr(global_pos, "x") else self.cursor().pos())

    # ============================================================ files
    def maybe_save(self):
        """Ask before discarding unsaved changes; True = go on."""
        doc = self.core.document
        if not doc.dirty:
            return True
        ans = self.dialogs.ask_save(os.path.basename(doc.path) if doc.path else doc.name)
        if ans == "save":
            return self.save_file()
        return ans == "discard"

    def _start_dir(self):
        doc = self.core.document
        if doc.path:
            return os.path.dirname(doc.path)
        return self.settings.get("last_dir") or os.path.expanduser("~")

    def new_file(self):
        if not self.maybe_save():
            return False
        self._replace_document(SketchDocument(name="Sketch"))
        return True

    def open_dialog(self):
        if not self.maybe_save():
            return False
        path = self.dialogs.open_path(tr("Open Sketch"), self._start_dir(),
                                      SKETCH_FILTER + ";;" + PY_FILTER)
        if not path:
            return False
        return self.open_path(path, ask=False)

    def open_path(self, path, ask=True):
        """Open a sketch (.msketch/.json) or import a Python script (.py)."""
        path = os.path.abspath(path)
        if not self._reachable(path):
            return False
        if ask and not self.maybe_save():
            return False
        if path.lower().endswith(".py"):
            return self.import_python(path, ask=False)
        try:
            doc = SketchDocument.load(path)
        except (OSError, DocumentError, ValueError, RecursionError) as exc:
            text = str(exc) if path in str(exc) else f"{path}\n\n{exc}"
            self.dialogs.error(tr("Cannot open file"), text)
            self.settings.remove_recent(path)
            return False
        self._replace_document(doc)
        self.settings.set("last_dir", os.path.dirname(path))
        if doc.load_report:
            self.dialogs.info(tr("The file was repaired while loading"),
                              "\n".join(f"• {r}" for r in doc.load_report[:20]) +
                              ("\n..." if len(doc.load_report) > 20 else ""),
                              "\n".join(doc.load_report))
        return True

    def _reachable(self, path):
        """Look for the file's drive or server (:mod:`.reach`: the window stays alive). If it does
        not answer, say so, offer to take the file off the recent files and return False."""
        if self._looking:                # another file dropped while still looking for the first
            return False

        def busy():
            self._msg_timer.stop()       # this message stays until the answer is there
            self._set_msg(tr("Looking for %s ...") % path, False)
        self._looking = True
        try:
            if reach.reachable(path, busy):
                return True
        finally:
            self._looking = False
            self.show_status("")
        title = tr("File not reachable")
        text = tr("%s\n\nThe drive or server of this file does not answer.") % path
        if os.path.normcase(path) in map(os.path.normcase, self.settings.recent_files()):
            if self.dialogs.ask_yes_no(title, text + "\n\n" +
                                       tr("Remove the file from the list of recent files?")):
                self.settings.remove_recent(path)
        else:
            self.dialogs.error(title, text)
        return False

    def save_file(self):
        doc = self.core.document
        if doc.path and os.path.splitext(doc.path)[1].lower() in SKETCH_EXTENSIONS:
            try:
                path = doc.save()
            except (OSError, DocumentError) as exc:
                self.dialogs.error(tr("Cannot save file"), str(exc))
                return False
            self._after_save(path)
            return True
        return self.save_as()

    def save_as(self):
        doc = self.core.document
        start = doc.path or os.path.join(self._start_dir(), _safe_name(doc.name) + ".msketch")
        if start.lower().endswith(".py"):
            start = start[:-3] + ".msketch"
        path, selected = self.dialogs.save_path(tr("Save Sketch"), start, SAVE_FILTER)
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += ".json" if "json" in (selected or "").lower() else ".msketch"
        try:
            written = doc.save(path)
        except (OSError, DocumentError) as exc:
            self.dialogs.error(tr("Cannot save file"), str(exc))
            return False
        self._after_save(written)
        return True

    def _after_save(self, path):
        self.settings.add_recent(path)
        self.settings.set("last_dir", os.path.dirname(path))
        self._update_title()
        autosave.remove()
        self._file_changed_for_agents()
        self.show_status(tr("Saved %s") % path)

    def export_dialog(self):
        doc = self.core.document
        stem = os.path.splitext(doc.path)[0] if doc.path else os.path.join(
            self._start_dir(), _safe_name(doc.name))
        path, selected = self.dialogs.save_path(tr("Export Sketch"), stem + ".pdf", EXPORT_FILTER)
        if not path:
            return None
        if not os.path.splitext(path)[1]:
            for ext in (".pdf", ".svg", ".png", ".jpg"):
                if ext[1:] in (selected or "").lower():
                    path += ext
                    break
            else:
                path += ".pdf"
        try:
            written = picture.export_document(doc, path)
        except ValueError as exc:
            self.dialogs.error(tr("Export failed"), str(exc))
            return None
        self.show_status(tr("Exported to %s") % written)
        return written

    def import_python_dialog(self):
        if not self.maybe_save():
            return False
        path = self.dialogs.open_path(tr("Import Python Script"), self._start_dir(), PY_FILTER)
        return self.import_python(path, ask=False) if path else False

    def import_python(self, path, ask=True):
        """Run a sketch script through codegen.from_python and show the result (unsaved)."""
        if ask and not self.maybe_save():
            return False
        import tokenize
        from .code_panel import script_timeout
        error = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with tokenize.open(path) as f:        # BOM and "# -*- coding: ... -*-" as Python reads them
                code = f.read()
            sketch = from_python(code, filename=path, timeout=script_timeout(self.settings))
            doc = SketchDocument(sketch)
        except ScriptError as exc:
            error = (tr("Script error"), str(exc))
        except (OSError, SyntaxError, ValueError) as exc:    # unreadable, undecodable, not a sketch
            error = (tr("Cannot open file"), f"{path}\n\n{exc}")
        finally:
            QApplication.restoreOverrideCursor()
        if error is not None:
            self.dialogs.error(*error)
            return False
        self._replace_document(doc)
        self.settings.set("last_dir", os.path.dirname(os.path.abspath(path)))
        if doc.load_report:
            self.dialogs.info(tr("The file was repaired while loading"),
                              "\n".join(doc.load_report[:20]), "\n".join(doc.load_report))
        return True

    def export_python_dialog(self):
        doc = self.core.document
        stem = os.path.splitext(doc.path)[0] if doc.path else os.path.join(
            self._start_dir(), _safe_name(doc.name))
        path, _sel = self.dialogs.save_path(tr("Export Python Script"), stem + ".py", PY_FILTER)
        if not path:
            return None
        if not path.lower().endswith(".py"):
            path += ".py"
        code = to_python(doc, output=os.path.splitext(os.path.basename(path))[0] + ".pdf")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(code)
        except OSError as exc:
            self.dialogs.error(tr("Cannot save file"), str(exc))
            return None
        self.show_status(tr("Saved %s") % path)
        return path

    def _fill_recent(self):
        self.recent_menu.clear()
        files = self.settings.recent_files()
        for p in files:
            a = self.recent_menu.addAction(p)
            a.triggered.connect(lambda _c=False, q=p: self.open_path(q))
        if files:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction(tr("Clear list")).triggered.connect(
                lambda: self.settings.set("recent_files", []))
        else:
            a = self.recent_menu.addAction("-")
            a.setEnabled(False)

    def autosave_now(self):
        """Write the crash-recovery file if there are unsaved changes."""
        if self._autosave_enabled and self.core.document.dirty:
            return autosave.write(self.core.document)
        return None

    def offer_recovery(self):
        """Offer autosaved sketches of crashed editors, newest first; returns True if one was opened.

        A declined sketch is deleted. Once one is opened in this window, the
        others are kept and offered at the next start (they used to be deleted
        without being offered, when two editors had crashed).
        """
        orphans = sorted(autosave.orphans(), key=lambda pd: str(pd[1].get("time", "")), reverse=True)
        for path, data in orphans:
            name = data.get("name") or tr("Recovered sketch")
            if not self.dialogs.ask_yes_no(
                    tr("Recover unsaved work"),
                    tr("The editor was not closed properly. Recover the sketch '%s' from %s? "
                       "(No deletes the recovery file.)") % (name, data.get("time", "?"))):
                _unlink(path)
                continue
            doc = SketchDocument(name=name)
            try:
                doc.replace(data.get("sketch") or {"objects": []}, label="Recover unsaved work")
            except (DocumentError, ValueError, RecursionError) as exc:
                self.dialogs.error(tr("Recover unsaved work"), f"{path}\n\n{exc}")
                continue                     # keep the file: it may help to recover by hand
            doc.path = data.get("autosave_of")
            self._replace_document(doc)
            _unlink(path)
            return True
        return False

    def show_manual(self):
        """Open the manual that belongs to this copy: the wheel and the setup bring it along."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(here, "docs_editor.md")
        if os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:       # a copy without its documentation files
            QDesktopServices.openUrl(QUrl(
                "https://github.com/MatthiasHBusch/MechanicsSketches/blob/main/docs_editor.md"))

    def show_about(self):
        self.dialogs.info(tr("About"), f"MechanicsSketches {__version__}\n\n"
                                       "Editor for engineering-mechanics sketches.")

    # ============================================================ drag & drop
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for url in ev.mimeData().urls():
            if url.isLocalFile():
                self._open_dropped(url.toLocalFile())
                break

    def _open_dropped(self, path):
        """Open a dropped file once the drop is over: until the drop handler returns, the program
        the file comes from (Explorer) waits, and opening may ask or report something."""
        QTimer.singleShot(0, lambda: self.open_path(path))

    # ============================================================ closing
    def closeEvent(self, ev):
        if not self.maybe_save():
            ev.ignore()
            return
        self._save_layout()
        self._autosave_timer.stop()
        autosave.remove()
        if self.bridge is not None:
            try:
                self.bridge.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.tool is not None:
            self.tool.cancel()
        self.core.close()
        ev.accept()

    # ============================================================ EditorHost
    def _visible_rect(self):
        return self.view.visible_rect()

    def _pixels_per_unit(self):
        return self.view.scale_factor

    def _show_rect(self, rect):
        self.view.show_rect(rect)

    def _tool_name(self):
        return self.tool.name if self.tool is not None else "select"

    def _replace_document(self, doc):
        if self.tool is not None:
            self.tool.cancel()
        self.core.set_document(doc)
        if doc.path:
            self.settings.add_recent(doc.path)
        self.zoom_fit()

    def _note_shown(self, note):
        self.show_status(tr("Agent: %s") % note["text"].splitlines()[0])
        self.dock_agent.show()

def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _safe_name(name):
    import re
    s = re.sub(r"[^\w\-]+", "_", name or "sketch", flags=re.UNICODE).strip("_")
    return s or "sketch"


__all__ = ["MainWindow", "icon_path"]
