"""The graphical editor of MechanicsSketches (Qt 5 or Qt 6).

Module map (each module has its own docstring)::

    qt            the Qt binding (PyQt5 or PySide6); every module imports Qt from here
    qtutil        QApplication on demand, PNG encoding
    textrender    LaTeX / mathtext / Typst typesetting of labels, cached
    items         scene item classes = the library's renderer (GLine ... GGroup)
    scene         SketchScene: items of a sketch dict or of a SketchDocument
    core          EditorCore: document + scene + selection + marks + edit commands
    overlay       drawing of selection frames, handles, marks, grid, id labels
    picture       pictures for agents (EditorHost.picture), exports
    host          HostBase: the EditorHost contract on top of an EditorCore
    headless      HeadlessHost: EditorHost without a window
    view          SketchView: zoom, pan, grid, overlays, tool dispatch
    snapping      grid / object / angle snapping
    tools         select/move/handle/rotate tool and the placement tool
    widgets       small input widgets (number, colour, linestyle, points, expr)
    property_panel, library_panel, tree_panel, code_panel, history_panel,
    agent_panel   the docks of the main window
    settings      JSON settings in platform_util.app_data_dir()
    i18n          English/German user interface texts
    mainwindow    MainWindow: menus, toolbar, docks, files, EditorHost

The rule of the editor: the sketch changes only through ``SketchDocument``;
everything visible is rebuilt from the document's change events.

Heavy modules are imported lazily: ``qt_renderer`` only needs ``scene``.
"""

__all__ = ["MainWindow", "SketchScene", "HeadlessHost", "EditorCore"]


def __getattr__(name):
    if name == "SketchScene":
        from .scene import SketchScene
        return SketchScene
    if name == "MainWindow":
        from .mainwindow import MainWindow
        return MainWindow
    if name == "HeadlessHost":
        from .headless import HeadlessHost
        return HeadlessHost
    if name == "EditorCore":
        from .core import EditorCore
        return EditorCore
    raise AttributeError(name)
