"""The Qt binding: the only module that imports PyQt5 (Qt 5) or PySide6 (Qt 6).

Every other module takes its Qt names from here::

    from .qt import QPointF, Qt, Signal          # whatever module Qt keeps them in

so the same code runs on both. Names are looked up on first use; an unknown one is an ImportError.

Which binding:

1. ``MECHANICSSKETCHES_QT`` = ``pyqt5`` or ``pyside6``: that one, or an ImportError that says why not;
2. else the one this process has already loaded (two Qt versions in one process crash);
3. else the first one that works, PyQt5 before PySide6. "Works" means that its QtCore can really be
   imported: Anaconda may hold a PySide6 whose libraries do not load.

PyQt5 comes first because scripts have always been drawn with it: a PySide6 that somebody installs
next to it for another program must not change them. An installation with PySide6 alone (such as
the Windows Setup may be) needs no setting.

What the calling code has to observe, because Qt 6 or PySide6 insists on it and PyQt5 allows it:

* enum members with their enum: ``Qt.AlignmentFlag.AlignLeft``, not ``Qt.AlignLeft``;
* ``exec()``, not ``exec_()``;
* positions of mouse and drop events through :func:`event_pos` and :func:`event_global_pos`;
* signals that carry Python lists or dicts as ``Signal(object)`` (``Signal(list)`` copies them).
"""

import importlib
import os
import sys

ENV_BINDING = "MECHANICSSKETCHES_QT"
#: The bindings in order of preference.
BINDINGS = ("PyQt5", "PySide6")

_MODULES = ("QtCore", "QtGui", "QtWidgets", "QtSvg", "QtSvgWidgets", "QtPrintSupport", "QtNetwork",
            "QtTest")


def _choose():
    """(name, QtCore module) of the binding to use; ImportError if there is none."""
    wanted = os.environ.get(ENV_BINDING, "").strip()
    if wanted:
        names = [b for b in BINDINGS if b.lower() == wanted.lower()]
        if not names:
            raise ImportError(f"{ENV_BINDING}={wanted!r}: use one of {', '.join(BINDINGS).lower()}")
    else:
        names = [b for b in BINDINGS if b + ".QtCore" in sys.modules] or list(BINDINGS)
    problems = []
    for name in names:
        try:
            return name, importlib.import_module(name + ".QtCore")
        except ImportError as exc:
            problems.append(f"{name}: {exc}")
    raise ImportError("no working Qt binding (pip install PyQt5, or PySide6-Essentials). "
                      + "; ".join(problems))


#: "PyQt5" or "PySide6".
API, QtCore = _choose()
QT_VERSION = QtCore.qVersion()
QT6 = not QT_VERSION.startswith("5.")
BINDING_VERSION = QtCore.PYQT_VERSION_STR if API == "PyQt5" else QtCore.__version__

if API == "PyQt5":
    Signal, Slot = QtCore.pyqtSignal, QtCore.pyqtSlot
else:
    Signal, Slot = QtCore.Signal, QtCore.Slot


def __getattr__(name):
    """A Qt module (``QtGui``) or a name out of one (``QPainter``)."""
    if name in _MODULES:
        value = importlib.import_module(f"{API}.{name}")
    elif not name.startswith(("Q", "q")):
        raise AttributeError(name)
    else:
        for module in _MODULES:
            try:
                value = getattr(importlib.import_module(f"{API}.{module}"), name)
                break
            except (ImportError, AttributeError):       # PyQt5 has no QtSvgWidgets
                continue
        else:
            raise AttributeError(f"{API} has no {name}")
    globals()[name] = value
    return value


def event_pos(ev):
    """Position of a mouse, wheel or drop event in its widget, as QPointF."""
    if hasattr(ev, "position"):
        return ev.position()
    return ev.localPos() if hasattr(ev, "localPos") else ev.posF()


def event_global_pos(ev):
    """Position of a mouse event on the screen, as QPoint."""
    return ev.globalPosition().toPoint() if hasattr(ev, "globalPosition") else ev.globalPos()


def lines_cross(a, b):
    """True if the two QLineF meet between their ends."""
    kind = a.intersects(b)[0]                    # the enum has another name in Qt 5
    return getattr(kind, "value", kind) == 1     # BoundedIntersection


def font_families():
    """The installed font families."""
    database = __getattr__("QFontDatabase")
    return database.families() if QT6 else database().families()
