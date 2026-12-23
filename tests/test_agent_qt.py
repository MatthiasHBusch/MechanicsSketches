"""The bridge's default marshalling: requests from connection threads run on the Qt GUI thread.

A QApplication on the offscreen platform; the bridge is created on the main (GUI) thread with no ``invoke``, a
worker thread plays the MCP server, and the main thread runs the event loop by hand (every wait has a timeout).
"""
import os
import threading
import time

import pytest

from agent_testkit import BridgeClient, FakeHost, beam_doc
from MechanicsSketches import agent_bridge
from MechanicsSketches.agent_bridge import create_bridge


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MECHANICSSKETCHES_HOME", str(tmp_path / "home"))


@pytest.fixture(scope="module")
def app():
    from MechanicsSketches.gui.qt import QApplication
    if QApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def spin(app, until, timeout=20.0):
    deadline = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < deadline, "timed out spinning the event loop"
        app.processEvents()
        time.sleep(0.005)


def test_requests_run_on_the_gui_thread(app):
    gui = threading.get_ident()
    host = FakeHost(beam_doc())
    bridge = create_bridge(host)                       # default: Qt queued calls
    notified = []
    bridge.subscribe(lambda kind: notified.append((kind, threading.get_ident())))
    bridge.start()
    assert bridge.error is None
    answers, done = {}, threading.Event()

    def worker():
        try:
            c = BridgeClient()
            answers["status"] = c.request("status")
            answers["edit"] = c.request("edit", {"revision": host.document.revision, "label": "Kraft", "operations": [
                {"op": "add", "type": "force", "params": {"cx": 90, "cy": 0}}]})
            answers["show"] = c.request("show", {"select": ["e1"], "note": "hier"})
            c.close()
        except Exception as exc:  # noqa: BLE001
            answers["error"] = repr(exc)
        finally:
            done.set()

    t = threading.Thread(target=worker)
    t.start()
    try:
        spin(app, done.is_set)
        t.join(5)
        assert "error" not in answers, answers
        assert answers["status"]["done"] and answers["edit"]["done"] and answers["show"]["done"]
        assert host.calls and {ident for _, ident in host.calls} == {gui}
        assert host.document.undo_stack_labels()[-1]["label"] == "Agent: Kraft"
        spin(app, lambda: any(k == "activity" for k, _ in notified))
        assert {ident for _, ident in notified} == {gui}
    finally:
        bridge.stop()


def test_busy_gui_drops_the_request_instead_of_running_it_late(app, monkeypatch):
    monkeypatch.setattr(agent_bridge, "START_WAIT", 0.4)
    host = FakeHost(beam_doc())
    bridge = create_bridge(host)
    bridge.start()
    answers, done = {}, threading.Event()

    def worker():
        try:
            c = BridgeClient()                         # the hello is answered on the connection thread
            answers["edit"] = c.request("edit", {"revision": host.document.revision, "label": "spät", "operations": [
                {"op": "remove", "ids": ["e1"]}]})
            done.set()
            answers["later"] = c.request("status")
            c.close()
        except Exception as exc:  # noqa: BLE001
            answers["error"] = repr(exc)
            done.set()

    t = threading.Thread(target=worker)
    t.start()
    try:
        assert done.wait(10)                           # the GUI thread is "busy": no events processed meanwhile
        assert "error" not in answers, answers
        assert answers["edit"]["done"] is False and "did not take the request" in answers["edit"]["error"]
        calls_before = list(host.calls)
        spin(app, lambda: "later" in answers or "error" in answers)
        t.join(5)
        assert answers["later"]["done"]
        assert host.document.has("e1")                 # the dropped edit never ran
        assert [c for c, _ in host.calls[len(calls_before):]] == ["state"]
        assert bridge.activity()[-2]["outcome"] == "error"
    finally:
        bridge.stop()


def test_stop_while_a_request_waits_for_the_gui(app):
    host = FakeHost(beam_doc())
    bridge = create_bridge(host)
    bridge.start()
    sent, finished, answers = threading.Event(), threading.Event(), {}

    def worker():
        c = BridgeClient()
        try:
            c.n += 1
            c.common.send(c.conn, {"id": c.n, "cmd": "status", "args": {}})
            sent.set()
            answers["reply"] = c.common.recv(c.conn, 10)["answer"]
        except Exception as exc:  # noqa: BLE001 - the connection may also just close
            answers["closed"] = repr(exc)
        finally:
            c.close()
            finished.set()

    t = threading.Thread(target=worker)
    t.start()
    assert sent.wait(10)
    time.sleep(0.2)                                    # the request now waits for the GUI thread
    t0 = time.monotonic()
    bridge.stop()                                      # called on the GUI thread, as closeEvent does
    assert time.monotonic() - t0 < 3
    assert finished.wait(10)
    t.join(5)
    reply = answers.get("reply")
    assert reply is None or (reply["done"] is False and "closing" in reply["error"])
    spin(app, lambda: True)
    assert [c for c, _ in host.calls] == []            # nothing ran after the stop
