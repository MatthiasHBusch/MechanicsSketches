"""Is a file's drive or server there? Asked without freezing the window.

Windows takes up to a minute to notice that a network server does not answer,
and every file call waits for it. :func:`reachable` therefore asks in a
thread and gives up after :data:`TIMEOUT` seconds; the event loop runs
meanwhile, so the window is repainted and agents get their answers. Clicks and
keys wait until the answer is there.
"""

import os
import threading
import time

from PyQt5.QtCore import QEventLoop, Qt, QTimer
from PyQt5.QtWidgets import QApplication

#: Seconds until a drive or server counts as not reachable.
TIMEOUT = 5.0
#: Seconds to wait before showing the busy state: enough for any local file.
PATIENCE = 0.1


def probe(path):
    """True if the file, or at least its drive or network share, is there. May take very long."""
    try:
        os.stat(path)
        return True
    except (OSError, ValueError):
        return os.path.isdir(os.path.splitdrive(path)[0] + os.sep)


def reachable(path, busy=None):
    """Ask :func:`probe` in a thread; False as well if it has not answered after TIMEOUT seconds.

    A file that is missing on a drive that is there counts as reachable: opening it says quickly
    what is wrong.

    Args:
        path: Absolute path of a file.
        busy: Called without arguments once if the answer takes longer than a moment.
    """
    answer, done = [], threading.Event()
    ask = probe

    def work():
        try:
            answer.append(ask(path))
        finally:
            done.set()

    end = time.monotonic() + TIMEOUT
    # daemon: a thread still waiting for a server does not keep the program from ending
    threading.Thread(target=work, name="reach", daemon=True).start()
    if not done.wait(PATIENCE):
        if busy is not None:
            busy()
        loop, timer = QEventLoop(), QTimer()
        timer.timeout.connect(
            lambda: loop.quit() if done.is_set() or time.monotonic() > end else None)
        timer.start(30)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            loop.exec_(QEventLoop.ExcludeUserInputEvents)
        finally:
            timer.stop()
            QApplication.restoreOverrideCursor()
    return bool(answer and answer[0])


__all__ = ["reachable", "probe", "TIMEOUT"]
