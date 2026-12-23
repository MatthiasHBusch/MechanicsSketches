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

Errors: the editor logs to ``<data folder>/logs/editor.log`` (a window started
with ``pythonw.exe`` has no console) and installs :func:`install_error_handler`:
an exception that escapes a Qt slot or event handler is logged and shown in
the status bar - without it PyQt5 ends the whole process (``qFatal``) and the
user loses the unsaved sketch, and PySide6 prints it where nobody sees it.
"""

import argparse
import logging
import os
import sys
import traceback

APP_USER_MODEL_ID = "MatthiasHBusch.MechanicsSketches"
LOG_NAME = "editor.log"
LOG_MAX_BYTES = 2_000_000
log = logging.getLogger("MechanicsSketches.editor")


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


def _version():
    from . import __version__
    return __version__


def _set_app_user_model_id():
    """Windows: group the window under the shortcut's icon in the taskbar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def log_path():
    """``<data folder>/logs/editor.log``."""
    from .platform_util import app_data_dir
    return os.path.join(app_data_dir(), "logs", LOG_NAME)


def setup_logging():
    """Log warnings and errors of the editor (and of the agent bridge) to :func:`log_path`.

    The file is shared by all editor windows (lines carry the process id); one
    that has grown beyond :data:`LOG_MAX_BYTES` is renamed to ``editor.log.1``
    first. Without a console (``pythonw.exe``) stderr goes there, too. Returns
    the path, or None if the folder is not writable (the editor runs anyway).
    """
    path = log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass                       # another editor has the file open: keep appending
    try:
        handler = logging.FileHandler(path, encoding="utf-8", delay=True)
    except OSError:
        return None
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(process)d] %(name)s %(levelname)s %(message)s"))
    handler.setLevel(logging.INFO)
    root = logging.getLogger()
    root.addHandler(handler)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)
    if sys.stderr is None:         # pythonw.exe: tracebacks must not vanish
        try:
            sys.stderr = open(path, "a", encoding="utf-8", buffering=1)
        except OSError:
            pass
    return path


def install_error_handler(status=None):
    """Keep the editor alive when Python code called by Qt raises.

    PyQt5 ends the process on an exception that escapes a slot or an event
    handler unless ``sys.excepthook`` is replaced. This hook logs the
    exception (the same traceback at most 5 times) and hands a one-line
    message to ``status(text)`` - the status bar of the window, by default.

    Args:
        status: ``f(text)`` that shows a message, or None for the status bar
            of the first editor window.
    """
    seen = {}

    def show(text):
        if status is not None:
            status(text)
            return
        from .gui.qt import QApplication
        from .gui.mainwindow import MainWindow
        for w in QApplication.topLevelWidgets():
            if isinstance(w, MainWindow):
                w.show_status(text, error=True)
                break

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        frames = traceback.extract_tb(tb)
        key = (exc_type.__name__, tuple((f.filename, f.lineno) for f in frames[-6:]))
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= 5:
            log.error("unhandled exception (the editor goes on)", exc_info=(exc_type, exc, tb))
        try:
            from .gui.i18n import tr
            show(tr("Internal error: %s - the editor goes on; details in %s. Save your work.")
                 % (f"{exc_type.__name__}: {str(exc)[:200]}", log_path()))
        except Exception:  # noqa: BLE001 - the hook itself must never raise
            pass

    sys.excepthook = hook
    return hook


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
    setup_logging()
    log.info("editor %s starting (Python %s, %s)", _version(), sys.version.split()[0], sys.executable)
    install_error_handler()

    from .gui import qt
    from .gui.qt import QApplication, QIcon, Qt, QTimer

    from .platform_util import EDITOR_MUTEX, hold_named_mutex

    hold_named_mutex(EDITOR_MUTEX)
    log.info("%s %s, Qt %s", qt.API, qt.BINDING_VERSION, qt.QT_VERSION)
    if QApplication.instance() is None and not qt.QT6:       # Qt 6 always scales
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if qt.QT6 and sys.platform == "win32":
        # the look Qt 5 has; Qt 6's own style for Windows 11 follows the dark mode, and the colours
        # of the panels are made for a light window
        app.setStyle("windowsvista")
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
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
