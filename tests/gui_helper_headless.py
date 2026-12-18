"""A headless editor process for the tests: HeadlessHost + the real agent bridge, no window.

    python gui_helper_headless.py NAME       serve until stdin closes; prints "READY <pid>"

The bridge's connection threads call the host through a MainThreadInvoker,
so every Qt object is used on this process's main thread only. Needs
MECHANICSSKETCHES_HOME (the tests set it) and the package on PYTHONPATH.
"""
import os
import sys
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main():
    if not os.environ.get("MECHANICSSKETCHES_HOME"):
        raise SystemExit("MECHANICSSKETCHES_HOME must be set")
    from MechanicsSketches.agent_bridge import create_bridge
    from MechanicsSketches.document import SketchDocument
    from MechanicsSketches.gui.headless import HeadlessHost, MainThreadInvoker

    name = sys.argv[1] if len(sys.argv) > 1 else "Headless"
    host = HeadlessHost(SketchDocument(name=name))
    invoke = MainThreadInvoker()
    bridge = create_bridge(host, invoke=invoke)
    bridge.start()
    if bridge.error:
        raise SystemExit(bridge.error)
    stop = threading.Event()

    def wait_stdin():
        sys.stdin.read()
        stop.set()
    threading.Thread(target=wait_stdin, daemon=True).start()
    print("READY", os.getpid(), flush=True)
    try:
        invoke.serve(stop)
    finally:
        bridge.stop()
        host.close()


if __name__ == "__main__":
    main()
