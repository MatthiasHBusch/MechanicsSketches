"""Small Qt helpers shared by the editor modules (no widgets here).

* :func:`ensure_qapp` creates the one ``QApplication`` of the process on demand.
  Importing the library must NOT create one: an application created at import
  time is bound to the "offscreen" platform that library use selects, and a
  later editor window would then never become visible.
"""

import os
import sys

from PyQt5.QtWidgets import QApplication

_app = None  # keeps an application created here alive (else Qt crashes on exit)


def ensure_qapp():
    """Return the ``QApplication``, creating an offscreen one if none exists.

    Library use (``render()``, the headless host) needs an application but no
    display. If ``QT_QPA_PLATFORM`` is not set, "offscreen" is chosen and the
    Windows font directory is announced (the offscreen plugin cannot find
    fonts on its own).
    """
    global _app
    app = QApplication.instance()
    if app is None:
        if "QT_QPA_PLATFORM" not in os.environ:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        if (os.environ.get("QT_QPA_PLATFORM") == "offscreen" and sys.platform == "win32"
                and "QT_QPA_FONTDIR" not in os.environ):
            fontdir = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
            if os.path.isdir(fontdir):
                os.environ["QT_QPA_FONTDIR"] = fontdir
        app = QApplication(sys.argv[:1])
        _app = app
    return app


def png_bytes(image):
    """Encode a ``QImage`` as PNG and return the bytes."""
    from PyQt5.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data)
