# -*- coding: utf-8 -*-
"""Shared helpers of the editor tests (tests/test_gui_*.py).

Importing this module

* points ``MECHANICSSKETCHES_HOME`` to a fresh temporary folder, so no test
  ever reads or writes the real settings, autosave or discovery files;
* selects the offscreen Qt platform and creates the QApplication;
* records every Qt warning (``qt_messages``) - the tests treat them as defects;
* turns RuntimeWarnings (exceptions inside document subscribers) into errors.

It offers scripted dialogs, a fake agent bridge, mouse/key helpers that
address the canvas in sketch coordinates, and ``scene_signature`` to compare
an incrementally updated scene with a freshly built one.
"""
import json
import os
import sys
import tempfile
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

HOME = tempfile.mkdtemp(prefix="msk_gui_tests_")
os.environ["MECHANICSSKETCHES_HOME"] = HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from MechanicsSketches.gui.qt import (QApplication, QEvent, qInstallMessageHandler, QKeyEvent,
                                      QMouseEvent, QPoint, QPointF, Qt, QWheelEvent)  # noqa: E402

from MechanicsSketches.gui.qtutil import ensure_qapp  # noqa: E402

APP = ensure_qapp()
qt_messages = []


def _qt_handler(mode, context, message):
    # Limits of the offscreen platform plugin (popups cannot raise or grab the
    # keyboard there; no font hinting) are not defects of the editor.
    if ("QFont::" in message or "propagateSizeHints" in message
            or message.startswith("This plugin does not support")):
        return
    qt_messages.append(message)


qInstallMessageHandler(_qt_handler)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def gui_guard():
    """Autouse in every GUI test module (import it there): exceptions inside
    document subscribers (RuntimeWarning) fail the test, and so do Qt warnings."""
    del qt_messages[:]
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        yield
    check_qt_messages()

from MechanicsSketches.gui import i18n  # noqa: E402
from MechanicsSketches.gui.items import GGroup, GText, drawing_items  # noqa: E402
from MechanicsSketches.gui.settings import Settings  # noqa: E402


def process(n=3):
    for _ in range(n):
        APP.processEvents()


# =============================================================================
# dialogs and bridge doubles
# =============================================================================

class FakeDialogs:
    """Scripted answers; every call is recorded in ``calls``."""

    def __init__(self):
        self.calls = []
        self.answers = {}

    def _answer(self, name, default):
        self.calls.append(name)
        queue = self.answers.get(name)
        if isinstance(queue, list):
            return queue.pop(0) if queue else default
        return queue if name in self.answers else default

    def ask_save(self, name):
        return self._answer("ask_save", "cancel")

    def open_path(self, title, start, filters=""):
        return self._answer("open_path", "")

    def save_path(self, title, start, filters=""):
        return self._answer("save_path", ("", ""))

    def info(self, title, text, details=None):
        self.calls.append(("info", title, text))

    def error(self, title, text, details=None):
        self.calls.append(("error", title, text))

    def ask_yes_no(self, title, text):
        return self._answer("ask_yes_no", False)

    def ask_float(self, title, label, value, minimum=-1e9, maximum=1e9, decimals=4):
        return self._answer("ask_float", None)

    def sketch_settings(self, name, parameters):
        return self._answer("sketch_settings", None)

    def messages(self, kind):
        return [c for c in self.calls if isinstance(c, tuple) and c[0] == kind]


class FakeBridge:
    """An AgentBridge as the contract describes it (agent_api.AgentBridge)."""

    def __init__(self, host):
        self.host = host
        self._level = "edit"
        self.started = self.stopped = False
        self._subs = []
        self.agents = []
        self.entries = []

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    @property
    def level(self):
        return self._level

    def set_level(self, level):
        self._level = level
        self._emit("level")

    def connected_agents(self):
        return list(self.agents)

    def activity(self):
        return list(self.entries)

    def clear_activity(self):
        self.entries = []
        self._emit("activity")

    def subscribe(self, callback):
        self._subs.append(callback)

    def mcp_command(self):
        return {"command": "python", "args": ["-m", "MechanicsSketches.mcp_server"],
                "line": "python -m MechanicsSketches.mcp_server",
                "claude_code": "claude mcp add mechanics-sketches -- python -m "
                               "MechanicsSketches.mcp_server",
                "json": json.dumps({"mcpServers": {"mechanics-sketches": {"command": "python"}}})}

    # test helpers
    def _emit(self, kind):
        for cb in list(self._subs):
            cb(kind)

    def connect_agent(self, name="claude"):
        self.agents.append({"name": name, "since": "12:00:00", "calls": 0})
        self._emit("agents")

    def log(self, tool, summary, outcome="done", revision=None):
        self.entries.append({"time": "12:00:01", "agent": "claude", "tool": tool,
                             "summary": summary, "level": "edit", "outcome": outcome,
                             "revision": revision})
        self._emit("activity")


# =============================================================================
# window
# =============================================================================

def make_window(document=None, bridge=True, size=(1400, 900), settings=None):
    """A shown MainWindow on scripted dialogs.

    Args:
        bridge: True - a FakeBridge; "real" - the real agent bridge; False - none.
    """
    from MechanicsSketches.gui.mainwindow import MainWindow, _default_bridge_factory
    i18n.set_language("en")
    st = settings or Settings(os.path.join(tempfile.mkdtemp(dir=HOME), "settings.json"))
    if bridge == "real":
        factory = _default_bridge_factory
    else:
        factory = (lambda host: FakeBridge(host)) if bridge else None
    w = MainWindow(document=document, settings=st, bridge_factory=factory,
                   dialogs=FakeDialogs(), autosave_enabled=False)
    w.resize(*size)
    w.show()
    process()
    w.view.set_scale(2.0, QPointF(150, 0))
    process()
    return w


def close_window(w):
    w.core.document._saved_token = w.core.document._token   # never ask on close
    w.close()
    w.deleteLater()
    QApplication.clipboard().clear()      # the offscreen one; what is left on it at the exit crashes PySide6
    # really delete the window: without a running event loop deleteLater() waits for the next one, and
    # the first test that runs one would be held up by the thousands of widgets of all tests before it
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    process()


# =============================================================================
# input in sketch coordinates
# =============================================================================

def to_view(view, x, y):
    p = view.viewportTransform().map(QPointF(x, y))
    return QPointF(p.x(), p.y())


def mouse(view, kind, x, y, button=Qt.MouseButton.LeftButton, buttons=None, mods=Qt.KeyboardModifier.NoModifier):
    """Send one mouse event to the canvas at sketch point (x, y)."""
    p = to_view(view, x, y)
    mouse_px(view, kind, p.x(), p.y(), button, buttons, mods)


def mouse_px(view, kind, px, py, button=Qt.MouseButton.LeftButton, buttons=None, mods=Qt.KeyboardModifier.NoModifier):
    """Send one mouse event to the canvas at viewport pixel (px, py)."""
    pos = QPointF(px, py)
    types ={"press": QEvent.Type.MouseButtonPress, "release": QEvent.Type.MouseButtonRelease,
             "move": QEvent.Type.MouseMove, "double": QEvent.Type.MouseButtonDblClick}
    if buttons is None:
        buttons = Qt.MouseButton.NoButton if kind == "release" else button
        if kind == "move":
            buttons = Qt.MouseButton.NoButton
    ev = QMouseEvent(types[kind], pos, QPointF(view.viewport().mapToGlobal(pos.toPoint())),
                     Qt.MouseButton.NoButton if kind == "move" else button, buttons, mods)
    QApplication.sendEvent(view.viewport(), ev)


def click(view, x, y, mods=Qt.KeyboardModifier.NoModifier, button=Qt.MouseButton.LeftButton):
    mouse(view, "press", x, y, button=button, mods=mods)
    mouse(view, "release", x, y, button=button, mods=mods)


def drag(view, a, b, mods=Qt.KeyboardModifier.NoModifier, steps=6, button=Qt.MouseButton.LeftButton, release=True):
    """Press at a, move in steps to b (button held), release (sketch coordinates)."""
    mouse(view, "press", a[0], a[1], button=button, mods=mods)
    for k in range(1, steps + 1):
        t = k / steps
        mouse(view, "move", a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]),
              button=button, buttons=button, mods=mods)
    if release:
        mouse(view, "release", b[0], b[1], button=button, mods=mods)


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text=""):
    for t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        ev = QKeyEvent(t, k, mods, text)
        QApplication.sendEvent(widget, ev)
        if t == QEvent.Type.ShortcutOverride and ev.isAccepted():
            continue


def key_click(widget, k, mods=Qt.KeyboardModifier.NoModifier, text=""):
    """Press and release one key on a widget (without QtTest, which the Windows
    installer's runtime does not ship). Window shortcuts are not triggered."""
    for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(widget, QKeyEvent(t, k, mods, text))


def type_keys(widget, text):
    """Type ``text`` into a widget character by character (see :func:`key_click`)."""
    for ch in text:
        key_click(widget, ord(ch.upper()) if ch.isalpha() and ch.isascii() else 0,
                  Qt.KeyboardModifier.ShiftModifier if ch.isupper() else Qt.KeyboardModifier.NoModifier, ch)


def wheel(view, x, y, delta, mods=Qt.KeyboardModifier.NoModifier):
    pos = to_view(view, x, y)
    ev = QWheelEvent(pos, QPointF(view.viewport().mapToGlobal(pos.toPoint())), QPoint(0, 0),
                     QPoint(0, delta), Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(view.viewport(), ev)


# =============================================================================
# scene comparison
# =============================================================================

def _r(v, nd=3):
    v = round(float(v), nd)
    return 0.0 if v == 0 else v


def item_signature(it):
    """Geometry/style fingerprint of one drawing item (independent of the item's identity)."""
    r = it.sceneBoundingRect()
    sig = [type(it).__name__, _r(it.zValue(), 6), _r(r.x(), 2), _r(r.y(), 2), _r(r.width(), 2),
           _r(r.height(), 2), it.isVisible(), _r(it.opacity(), 3)]
    if isinstance(it, GText):
        sig += [it.data_obj.get("text"), _r(it.rotation(), 3)]
    elif hasattr(it, "pen"):
        pen = it.pen()
        sig += [pen.color().name(), _r(pen.widthF(), 4), pen.style()]
        if hasattr(it, "brush"):
            filled = it.brush().style() != Qt.BrushStyle.NoBrush
            sig.append(it.brush().color().name() if filled else "none")
    return sig


def scene_signature(scene):
    """Drawing items of a scene in stacking order, as fingerprints."""
    items = []
    for top in scene.top_items():
        items.extend(drawing_items(top))
    items.sort(key=lambda i: i.zValue())
    return [item_signature(i) for i in items]


def fresh_signature(document):
    """Fingerprint of a scene freshly built from the document."""
    from MechanicsSketches.gui.scene import SketchScene
    sc = SketchScene()
    sc.load_sketch(document.to_sketch())
    return scene_signature(sc)


def assert_scene_matches(scene, document):
    a, b = scene_signature(scene), fresh_signature(document)
    assert len(a) == len(b), f"scene has {len(a)} drawing items, a fresh build {len(b)}"
    for k, (x, y) in enumerate(zip(a, b)):
        assert x == y, f"item {k}: {x} != {y}"


def check_qt_messages():
    msgs = list(qt_messages)
    del qt_messages[:]
    assert not msgs, "Qt warnings: " + " | ".join(msgs[:5])
