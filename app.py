"""Entry point of the graphical editor: ``python -m MechanicsSketches.app``.

Command line (a contract: the installer's shortcuts, the file association and
the MCP server start the editor this way)::

    python -m MechanicsSketches.app [FILE] [--smoke-test OUT]

    FILE              a sketch to open (.msketch or .json; a .py sketch script
                      is imported)
    --smoke-test OUT  start without showing a window, open FILE if given,
                      export the sketch to OUT (.pdf, .png, .jpg or .svg) and
                      exit with code 0; any failure exits with a non-zero code.
                      The installer build uses it to check a finished bundle.

Importing ``MechanicsSketches`` as a library switches Qt to "offscreen" (but
creates no QApplication); ``main`` undoes that before it creates the
QApplication, so the window appears on the real display. The named mutex
``platform_util.EDITOR_MUTEX`` is held while the editor runs.
"""

import argparse
import os
import sys

APP_USER_MODEL_ID = "MatthiasHBusch.MechanicsSketches"


def _parse(argv):
    parser = argparse.ArgumentParser(prog="MechanicsSketches", description="MechanicsSketches editor")
    parser.add_argument("file", nargs="?", help="sketch to open (.msketch or .json)")
    parser.add_argument("--smoke-test", metavar="OUT", help="export to OUT without showing a window, then exit")
    return parser.parse_args(argv)


def _real_display():
    """Undo the offscreen setting that importing the library made."""
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        del os.environ["QT_QPA_PLATFORM"]
        fontdir = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
        if os.environ.get("QT_QPA_FONTDIR") == fontdir:
            del os.environ["QT_QPA_FONTDIR"]


def _matplotlib_home():
    """Keep matplotlib's font cache in the editor's data folder (which the
    uninstaller removes) instead of ~/.matplotlib. Only for the editor process;
    importing the package does not load matplotlib, so this is early enough."""
    if "MPLCONFIGDIR" not in os.environ and "matplotlib" not in sys.modules:
        from .platform_util import app_data_dir
        os.environ["MPLCONFIGDIR"] = os.path.join(app_data_dir(), "matplotlib")


def _set_app_user_model_id():
    """Windows: group the window under the shortcut's icon in the taskbar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


class _NoDialogs:
    """Dialogs of a smoke test: never block, fail loudly."""

    def __getattr__(self, name):
        def refuse(*args, **kwargs):
            raise RuntimeError(f"smoke test: unexpected dialog {name}: {args!r}")
        return refuse


def _smoke_test(args):
    from .document import SketchDocument
    from .gui import picture
    from .gui.mainwindow import MainWindow
    from .gui.qtutil import ensure_qapp

    ensure_qapp()
    window = MainWindow(bridge_factory=None, dialogs=_NoDialogs(), autosave_enabled=False)
    try:
        if args.file:
            if args.file.lower().endswith(".py"):
                from .codegen import from_python
                with open(args.file, encoding="utf-8") as f:
                    doc = SketchDocument(from_python(f.read(), filename=args.file))
            else:
                doc = SketchDocument.load(args.file)
            window._replace_document(doc)
        picture.export_document(window.document, args.smoke_test)
    finally:
        window.core.close()
    return 0 if os.path.getsize(args.smoke_test) > 0 else 1


def main(argv=None):
    """Start the editor. Returns the process exit code."""
    args = _parse(sys.argv[1:] if argv is None else argv)
    _matplotlib_home()

    if args.smoke_test:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from .platform_util import EDITOR_MUTEX, hold_named_mutex
        hold_named_mutex(EDITOR_MUTEX)
        return _smoke_test(args)

    _real_display()
    _set_app_user_model_id()

    from PyQt5.QtCore import Qt, QTimer
    from PyQt5.QtGui import QIcon
    from PyQt5.QtWidgets import QApplication

    from .platform_util import EDITOR_MUTEX, hold_named_mutex

    hold_named_mutex(EDITOR_MUTEX)
    if QApplication.instance() is None:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("MechanicsSketches")
    app.setOrganizationName("MechanicsSketches")

    from .gui.mainwindow import MainWindow, icon_path
    if os.path.exists(icon_path()):
        app.setWindowIcon(QIcon(icon_path()))
    window = MainWindow()
    window.show()
    if args.file:
        window.open_path(args.file, ask=False)
    else:
        QTimer.singleShot(300, window.offer_recovery)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
