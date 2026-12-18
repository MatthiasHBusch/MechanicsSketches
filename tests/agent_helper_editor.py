"""A stand-in editor process for the tests: an agent bridge on a FakeHost, no window.

    python agent_helper_editor.py NAME                  serve until stdin closes; prints "READY <pid>"
    python agent_helper_editor.py NAME --seconds N      serve for N seconds (stdin is not used)
    ... --delay S                                       start the bridge only after S seconds (a slow start)

Needs MECHANICSSKETCHES_HOME (the tests set it) and the package on PYTHONPATH.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_testkit import FakeHost, beam_doc  # noqa: E402

from MechanicsSketches.agent_bridge import create_bridge  # noqa: E402


def main():
    if not os.environ.get("MECHANICSSKETCHES_HOME"):
        raise SystemExit("MECHANICSSKETCHES_HOME must be set")
    name = sys.argv[1] if len(sys.argv) > 1 else "Helper"
    if "--delay" in sys.argv:
        time.sleep(float(sys.argv[sys.argv.index("--delay") + 1]))
    doc = beam_doc()
    doc.set_sketch(name=name)
    host = FakeHost(doc)
    bridge = create_bridge(host, lambda fn: fn())
    bridge.start()
    if bridge.error:
        raise SystemExit(bridge.error)
    print("READY", os.getpid(), flush=True)
    try:
        if "--seconds" in sys.argv:
            time.sleep(float(sys.argv[sys.argv.index("--seconds") + 1]))
        else:
            sys.stdin.read()
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()
