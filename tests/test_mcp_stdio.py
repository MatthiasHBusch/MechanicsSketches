"""The real entry point as an MCP client starts it: ``python -m MechanicsSketches.mcp_server`` over stdio.

The client here speaks raw JSON-RPC (independent of the SDK on either side). Cases: (a) no editor, (b) a bridge
on a FakeHost in this process, (c) two editors (one here, one in a helper process). Also --self-test, --version,
the mutex, the headless renderer and starting an editor. Every wait has a timeout; every process started here is
ended here. No pytest import: also runnable as a script (``python tests/test_mcp_stdio.py``).
"""
import base64
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_testkit import (HelperEditor, Home, StdioMcp, answer_json, child_env, images, png_size,  # noqa: E402
                           running_bridge, wait_for)
from MechanicsSketches import agent_common as common, mcp_server  # noqa: E402


def mutex_exists(name):
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = ctypes.c_void_p
    handle = k32.OpenMutexW(0x00100000, False, name)            # SYNCHRONIZE
    if handle:
        k32.CloseHandle(ctypes.c_void_p(handle))
        return True
    return False


def test_stdio_without_an_editor(tmp_path):
    home = Home(tmp_path / "home")
    server = None
    try:
        server = StdioMcp()
        init = server.initialize()
        assert init["serverInfo"]["name"] == "mechanics-sketches" and "Workflow" in init["instructions"]
        assert init["capabilities"].get("tools") is not None
        names = {t["name"] for t in server.request("tools/list")["tools"]}
        assert len(names) == 14 and "ms_edit" in names
        out = answer_json(server.call("ms_status"))
        assert out["app_running"] is False and out["done"] is True
        r = server.call("ms_edit", {"revision": 0, "label": "x", "operations": [{"op": "remove", "ids": ["e1"]}]})
        assert answer_json(r)["app_running"] is False
        if sys.platform == "win32":
            assert mutex_exists(os.environ["MECHANICSSKETCHES_MCP_MUTEX"])
        code = server.close()
        assert code == 0
        for line in server.stdout_raw:                          # nothing but protocol on stdout
            assert json.loads(line)["jsonrpc"] == "2.0"
        assert "MCP server" in "".join(server.stderr)
        if sys.platform == "win32":
            assert not mutex_exists(os.environ["MECHANICSSKETCHES_MCP_MUTEX"])
    finally:
        if server and server.proc.poll() is None:
            server.close()
        home.close()


def test_stdio_session_with_an_editor(tmp_path):
    """What an agent does: look, look up elements, edit, check the picture, fix, point the user at it."""
    home = Home(tmp_path / "home")
    server = None
    try:
        with running_bridge() as (bridge, host):
            server = StdioMcp()
            server.initialize()
            st = answer_json(server.call("ms_status"))
            ed = st["editors"][0]
            assert ed["editor"] == os.getpid() and ed["objects"][0][1] == "beam"
            wait_for(lambda: [a["name"] for a in bridge.connected_agents()] == ["pytest-stdio"],
                     what="the agent's name")
            wrong = answer_json(server.call("ms_catalogue", {"names": ["line_load"]}))
            assert "distributed_load" in wrong["message"]                # the error suggests the right name
            cat = answer_json(server.call("ms_catalogue", {"names": ["distributed_load", "dimension_arrow_pp"]}))
            assert {e["name"] for e in cat["elements"]} == {"distributed_load", "dimension_arrow_pp"}
            r = server.call("ms_edit", {"revision": ed["revision"], "label": "Lager und Last", "picture": "sketch",
                                        "operations": [
                {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0, "scale_factor": 30}},
                {"op": "add", "type": "roller_support", "params": {"cx": 180, "cy": 0, "scale_factor": 30}},
                {"op": "add", "type": "distributed_load", "params": {"cx": 90, "cy": 0, "length": 180,
                                                                    "distribution": -0.5, "scale_factor": 30,
                                                                    "annotation": "$q_0$"},
                 "ref": "q"},
                {"op": "add", "type": "dimension_arrow_pp", "params": {"ax": 0, "ay": -84, "bx": 180, "by": -84,
                                                                      "scale_factor": 15, "annotation": "$l$"}}]})
            out = answer_json(r)
            assert out["done"], out
            assert len(out["added"]) == 4 and len(images(r)) == 1
            load = out["created"][2][0]
            fixed = answer_json(server.call("ms_edit", {"revision": out["revision"], "label": "Last höher",
                                                        "operations": [{"op": "update", "id": load,
                                                                        "params": {"cy": 15}}]}))
            assert fixed["done"] and fixed["changed_ids"] == [load]
            shown = server.call("ms_show", {"select": [load], "view": {"fit": True},
                                            "marks": [{"target": load, "text": "q0"}], "note": "Streckenlast q0"})
            assert answer_json(shown)["done"] and host.notes == ["Streckenlast q0"]
            labels = [s["label"] for s in host.document.undo_stack_labels()]
            assert labels[-2:] == ["Agent: Lager und Last", "Agent: Last höher"]
            assert server.close() == 0
    finally:
        if server and server.proc.poll() is None:
            server.close()
        home.close()


def test_stdio_two_editors(tmp_path):
    home = Home(tmp_path / "home")
    server = helper = None
    try:
        with running_bridge() as (bridge, host):
            helper = HelperEditor("Zweites Fenster")
            server = StdioMcp()
            server.initialize()
            out = answer_json(server.call("ms_describe"))
            assert out["choose_editor"] is True and out["done"] is False
            assert sorted(e["editor"] for e in out["editors"]) == sorted([os.getpid(), helper.pid])
            st = answer_json(server.call("ms_status"))
            assert sorted(e["editor"] for e in st["editors"]) == sorted([os.getpid(), helper.pid])
            assert "editor=<pid>" in st["message"]
            other = answer_json(server.call("ms_describe", {"editor": helper.pid}))
            assert other["done"] and other["name"] == "Zweites Fenster"
            mine = answer_json(server.call("ms_describe", {"editor": os.getpid()}))
            assert mine["done"] and mine["name"] == "Balken"
            helper.close()                                         # one editor goes away
            out = answer_json(server.call("ms_describe", {"editor": helper.pid}))
            assert out["done"] is False and str(helper.pid) in out["message"]
            out = answer_json(server.call("ms_describe"))           # now implied again
            assert out["done"] and out["name"] == "Balken"
            assert server.close() == 0
    finally:
        if server and server.proc.poll() is None:
            server.close()
        if helper and helper.proc.poll() is None:
            helper.close()
        home.close()


def test_self_test_and_version(tmp_path):
    home = Home(tmp_path / "home")
    try:
        r = subprocess.run([sys.executable, "-m", "MechanicsSketches.mcp_server", "--self-test"], env=child_env(),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert r.returncode == 0, r.stderr
        assert "14 tools" in r.stdout and "ms_render" in r.stdout
        r = subprocess.run([sys.executable, "-m", "MechanicsSketches.mcp_server", "--version"], env=child_env(),
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and "1." in r.stdout
    finally:
        home.close()


def test_render_without_an_editor(tmp_path):
    home = Home(tmp_path / "home")
    try:
        core = mcp_server.Core()
        script = ("sketch = create_sketch('Kragarm')\n"
                  "add_fixed_support(sketch, cx=0, cy=0, scale_factor=30)\n"
                  "add_beam(sketch, 0, 0, 240, 0, scale_factor=30)\n"
                  "add_force(sketch, cx=240, cy=0, scale_factor=30, annotation='$F$')\n"
                  "render(sketch, 'ignored.pdf')\n")
        pdf = tmp_path / "kragarm.pdf"
        a = core.call("ms_render", {"script": script, "output": str(pdf), "width": 600})
        assert a.data["done"], a.data
        assert pdf.stat().st_size > 500 and pdf.read_bytes()[:4] == b"%PDF"
        w, h = png_size(base64.b64decode(a.images[0]))
        assert 450 <= w <= 600 and h > 50 and a.data["objects"] == 3
        assert not (tmp_path / "ignored.pdf").exists()
        bad = core.call("ms_render", {"script": "x = 1\nadd_beam(sketch)\n"})
        assert bad.error and bad.data["kind"] == "script" and bad.data["lineno"] == 2
        from MechanicsSketches.document import SketchDocument
        doc = SketchDocument(name="Datei")
        doc.add("beam", {"ax": 0, "ay": 0, "bx": 180, "by": 0, "scale_factor": 30})
        doc.save(str(tmp_path / "f.msketch"))
        common.save_level("look")
        a = core.call("ms_render", {"file": str(tmp_path / "f.msketch")})
        assert a.data["done"] and len(a.images) == 1, a.data
        refused = core.call("ms_render", {"file": str(tmp_path / "f.msketch"), "output": str(tmp_path / "x.png")})
        assert refused.data["refused"] and not (tmp_path / "x.png").exists()
    finally:
        home.close()


def test_start_editor(tmp_path, monkeypatch):
    """ms_start_editor starts the editor detached and waits for its discovery file (a stand-in editor here)."""
    home = Home(tmp_path / "home")
    core = mcp_server.Core()
    try:
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_helper_editor.py")
        monkeypatch.setattr(common, "editor_command",
                            lambda path=None: ([sys.executable, helper, "Gestartet", "--seconds", "60"], child_env()))
        a = core.call("ms_start_editor", {"wait_seconds": 30})
        assert a.data.get("started") and a.data["done"], a.data
        pid = a.data["editor"]
        assert pid == core._started[0][0].pid and a.data["name"] == "Gestartet"
        assert answer_of(core.call("ms_describe", {}))["name"] == "Gestartet"
        rel = core.call("ms_start_editor", {"path": "relative.msketch"})
        assert rel.error and "absolute" in rel.data["message"]
        common.save_level("off")
        off = core.call("ms_start_editor", {})
        assert off.data["refused"] and len(core._started) == 1
    finally:
        core.close()
        for p, _path in core._started:                             # only the processes started here
            p.kill()
            p.wait(15)
        home.close()


def test_start_editor_twice_while_it_is_still_starting(tmp_path, monkeypatch):
    """The first call gave up waiting (a slow machine); the second call opened a second window
    instead of waiting for the first."""
    home = Home(tmp_path / "home")
    core = mcp_server.Core()
    try:
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_helper_editor.py")
        monkeypatch.setattr(common, "editor_command", lambda path=None: (
            [sys.executable, helper, "Langsam", "--delay", "8", "--seconds", "60"], child_env()))
        first = core.call("ms_start_editor", {"wait_seconds": 5})
        assert not first.data["done"] and "call ms_start_editor again" in first.data["message"], first.data
        second = core.call("ms_start_editor", {"wait_seconds": 60})
        assert second.data["done"] and second.data["name"] == "Langsam", second.data
        assert len(core._started) == 1 and second.data["editor"] == core._started[0][0].pid
        assert "still starting" in second.data["message"]
    finally:
        core.close()
        for p, _path in core._started:
            p.kill()
            p.wait(15)
        home.close()


def answer_of(answer):
    return answer.data


if __name__ == "__main__":
    from agent_testkit import main_without_pytest
    sys.exit(main_without_pytest(globals()))
