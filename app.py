"""Entry point of the graphical editor: ``python -m MechanicsSketches.app``.

Command line (a contract: the installer's shortcuts, the file association and
the MCP server start the editor this way)::

    python -m MechanicsSketches.app [FILE] [--smoke-test OUT]

    FILE              a sketch to open (.msketch or .json)
    --smoke-test OUT  start without showing a window, open FILE if given,
                      export the sketch to OUT (.pdf, .png or .svg) and exit
                      with code 0; any failure exits with a non-zero code.
                      The installer build uses it to check a finished bundle.

Importing ``MechanicsSketches`` as a library switches Qt to "offscreen";
``main`` undoes that before it creates the QApplication.
"""

import argparse
import os
import sys


def _parse(argv):
    parser = argparse.ArgumentParser(prog="MechanicsSketches", description="MechanicsSketches editor")
    parser.add_argument("file", nargs="?", help="sketch to open (.msketch or .json)")
    parser.add_argument("--smoke-test", metavar="OUT", help="export to OUT without showing a window, then exit")
    return parser.parse_args(argv)


def main(argv=None):
    """Start the editor. Returns the process exit code."""
    args = _parse(sys.argv[1:] if argv is None else argv)

    # Importing the package (which "python -m MechanicsSketches.app" has done by
    # now) sets QT_QPA_PLATFORM=offscreen for library use. The editor needs the
    # real display, so that setting is removed before QApplication is created.
    if args.smoke_test:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    elif os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        del os.environ["QT_QPA_PLATFORM"]

    from PyQt5.QtWidgets import QApplication

    from . import base as ms_base
    from . import editor
    from .platform_util import EDITOR_MUTEX, hold_named_mutex

    hold_named_mutex(EDITOR_MUTEX)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = editor.MainWindow()

    if args.file:
        window.current_sketch = ms_base.load_sketch(args.file)
        window.scene.load_sketch(window.current_sketch)
        window.rebuild_tree()

    if args.smoke_test:
        from . import qt_renderer
        qt_renderer.render_scene(window.scene, args.smoke_test)
        return 0 if os.path.getsize(args.smoke_test) > 0 else 1

    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
