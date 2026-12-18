"""The agent bridge over its real transport (named pipe / Unix socket, handshake, JSON messages).

Host calls run on the connection threads here (invoke=lambda fn: fn()); test_agent_qt.py covers the default
marshalling to the Qt GUI thread. Every test has its own MECHANICSSKETCHES_HOME.
"""
import json
import os
import threading
import time

import pytest

from agent_testkit import (BridgeClient, FakeHost, beam_doc, dead_pid, png_size, running_bridge, wait_for)
from MechanicsSketches import agent_bridge, agent_common as common
from MechanicsSketches.agent_api import LEVELS, level_allows
from MechanicsSketches.agent_bridge import COMMANDS, create_bridge
from MechanicsSketches.document import SketchDocument

# In the editor, Qt is loaded on the GUI thread long before an agent runs a script. Here the host runs on the
# connection threads, and running a script loads the Qt renderer (codegen neutralises its render()); load it now
# on the main thread, as the editor would, so that no QApplication is created on a connection thread.
import MechanicsSketches.qt_renderer  # noqa: E402,F401


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MECHANICSSKETCHES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MECHANICSSKETCHES_MCP_MUTEX", f"MechanicsSketchesMCP-test-{os.getpid()}")
    return tmp_path / "home"


def agent_step(doc):
    """Give the document an agent step on top of the history (something ms_undo may take)."""
    doc.apply([{"op": "add", "type": "hinge", "params": {"cx": 90, "cy": 0}}], label="Agent: Gelenk",
              author="agent")


def valid_args(cmd, doc, tmp_path):
    rev = doc.revision
    return {
        "status": {},
        "describe": {},
        "picture": {"what": "sketch", "width": 300},
        "show": {"select": ["e1"], "view": {"ids": ["e1"]}, "marks": [{"target": "e1", "text": "hier"}],
                 "note": "Schau hier"},
        "edit": {"revision": rev, "label": "Kraft", "operations": [
            {"op": "add", "type": "force", "params": {"cx": 90, "cy": 0, "scale_factor": 30}}]},
        "script": {"revision": rev, "label": "Skript", "code": "add_hinge(sketch, 30, 0)"},
        "undo": {},
        "save": {"path": str(tmp_path / "saved.msketch")},
        "export": {"path": str(tmp_path / "export.pdf")},
        "open": {"new": True, "name": "Neu"},
    }[cmd]


def snapshot(host, tmp_path):
    return {"revision": host.document.revision, "doc": host.document is host.document and id(host.document),
            "selection": list(host.selection), "marks": list(host.marks), "notes": list(host.notes),
            "view": dict(host.view), "files": sorted(os.listdir(tmp_path))}


# --------------------------------------------------------------------------------------------- levels
def test_level_matrix_every_command_at_every_level(tmp_path):
    """Allowed or refused exactly as agent_api.level_allows says; a refused call changes nothing."""
    out = tmp_path / "out"
    out.mkdir()
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            for level in LEVELS:
                bridge.set_level(level)
                for cmd, spec in COMMANDS.items():
                    host._doc = beam_doc()
                    host.document.save(str(tmp_path / "clean.msketch"))   # clean, so that open may proceed
                    agent_step(host.document)                              # something of the agent's to undo
                    host.selection, host.marks, host.notes = [], [], []
                    for f in os.listdir(out):
                        os.unlink(out / f)
                    before = snapshot(host, out)
                    calls_before = len(host.mutating_calls())
                    answer = client.request(cmd, valid_args(cmd, host.document, out))
                    allowed = level_allows(level, spec.level)
                    if allowed:
                        assert not answer.get("refused"), (level, cmd, answer)
                    else:
                        assert answer["refused"] is True and answer["done"] is False, (level, cmd, answer)
                        assert answer["needs"] == spec.level and answer["level"] == level
                        assert "Agent panel" in answer["message"]
                        if level == "off":
                            assert "switched agents off" in answer["message"]
                        else:
                            assert f"needs the agent level \"{spec.level}\"" in answer["message"]
                        assert snapshot(host, out) == before, (level, cmd)
                        assert len(host.mutating_calls()) == calls_before, (level, cmd)
                    entry = bridge.activity()[-1]
                    assert entry["tool"] == cmd and entry["level"] == spec.level
                    assert entry["outcome"] == ("refused" if not allowed else entry["outcome"])
        finally:
            client.close()


def test_level_is_persisted_and_only_set_by_the_ui(home):
    seen = []
    with running_bridge() as (bridge, host):
        bridge.subscribe(seen.append)
        assert bridge.level == "edit"                         # agent_api.DEFAULT_LEVEL on a new installation
        bridge.set_level("look")
        assert common.load_level() == "look"
        assert json.load(open(os.path.join(home, "agent_settings.json")))["level"] == "look"
        assert "level" in seen
        with pytest.raises(ValueError):
            bridge.set_level("admin")
        client = BridgeClient()
        try:
            assert client.hello["level"] == "look"
            for cmd in ("set_level", "level"):                 # there is no such command
                answer = client.request(cmd, {"level": "edit"})
                assert answer["done"] is False and "unknown command" in answer["error"]
            assert bridge.level == "look"
        finally:
            client.close()
    bridge2 = create_bridge(FakeHost(), lambda fn: fn())
    assert bridge2.level == "look"


def test_off_answers_only_that_agents_are_off():
    with running_bridge(level="off") as (bridge, host):
        client = BridgeClient()
        try:
            assert client.hello["level"] == "off" and "switched agents off" in client.hello["message"]
            answer = client.request("status")
            assert answer["refused"] and "switched agents off" in answer["message"]
            assert "name" not in answer and "file" not in answer
            assert json.load(open(common.discovery_path()))["file"] is None
        finally:
            client.close()


# --------------------------------------------------------------------------------------------- commands
def test_edit_is_one_agent_undo_step_and_logged():
    with running_bridge() as (bridge, host):
        client = BridgeClient(agent="claude-code 9.9")
        try:
            rev = host.document.revision
            answer = client.request("edit", {"revision": rev, "label": "Lager ergänzt", "operations": [
                {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0}, "ref": "A"},
                {"op": "add", "type": "roller_support", "params": {"cx": 180, "cy": 0}},
                {"op": "rename", "id": "@A", "name": "Lager A"}]})
            assert answer["done"] and answer["revision"] == rev + 1
            assert answer["created"] == [["e2"], ["e3"], []] and answer["added"] == ["e2", "e3"]
            assert {o["id"] for o in answer["objects"]} == {"e2", "e3"}
            assert answer["undo_label"] == "Agent: Lager ergänzt"
            top = host.document.undo_stack_labels()[-1]
            assert top == {"label": "Agent: Lager ergänzt", "author": "agent", "revision": rev + 1}
            entry = bridge.activity()[-1]
            assert entry["agent"] == "claude-code 9.9" and entry["outcome"] == "done"
            assert entry["revision"] == rev + 1 and "Lager ergänzt" in entry["summary"]
            assert set(entry) == {"time", "agent", "tool", "summary", "level", "outcome", "revision"}
        finally:
            client.close()


def test_conflict_answer_names_current_revision_and_what_changed():
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            stale = host.document.revision
            host.document.move(["e1"], 10, 0, label="Balken verschoben")   # the user, meanwhile
            answer = client.request("edit", {"revision": stale, "label": "x", "operations": [
                {"op": "remove", "ids": ["e1"]}]})
            assert answer["done"] is False and answer["conflict"] is True
            assert answer["revision"] == stale + 1 and answer["your_revision"] == stale
            assert any("Balken verschoben" in s for s in answer["changes_since"])
            assert f"revision {stale + 1}" in answer["message"]
            assert host.document.has("e1")
            assert bridge.activity()[-1]["outcome"] == "error"
        finally:
            client.close()


def test_failed_batch_lists_every_failing_operation_and_changes_nothing():
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            rev = host.document.revision
            answer = client.request("edit", {"revision": rev, "label": "x", "operations": [
                {"op": "add", "type": "force", "params": {"cX": 1}},
                {"op": "add", "type": "hinge", "params": {"cx": 0}},
                {"op": "update", "id": "e99", "params": {"cx": 1}},
                {"op": "teleport"}]})
            assert answer["done"] is False
            assert [p["index"] for p in answer["problems"]] == [0, 2, 3]
            assert "did you mean 'cx'" in answer["problems"][0]["message"]
            assert "e99" in answer["problems"][1]["message"]
            assert answer["problems"][2]["op"] == "teleport"
            assert "nothing was changed" in answer["message"]
            assert host.document.revision == rev and host.document.ids() == ["e1"]
        finally:
            client.close()


def test_undo_takes_only_the_agents_own_step():
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            doc = host.document
            assert client.request("undo")["message"] == "There is nothing to undo."
            r = client.request("edit", {"revision": doc.revision, "label": "Kraft", "operations": [
                {"op": "add", "type": "force", "params": {"cx": 90, "cy": 0}}]})
            answer = client.request("undo", {"revision": r["revision"]})
            assert answer["done"] and answer["step"] == "Agent: Kraft" and answer["removed"] == [r["added"][0]]
            assert not doc.has(r["added"][0])
            answer = client.request("undo", {"redo": True})
            assert answer["done"] and doc.has(r["added"][0])
            doc.move(["e1"], 5, 0, label="Verschieben")                 # the user's step on top
            rev = doc.revision
            answer = client.request("undo")
            assert answer["done"] is False and answer["not_yours"] and "Verschieben" in answer["message"]
            assert doc.revision == rev
        finally:
            client.close()


def test_script_runs_as_one_agent_step_with_output_and_errors():
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            doc = host.document
            answer = client.request("script", {"revision": doc.revision, "label": "Kräfte", "code":
                                               "for i in range(3):\n    add_force(sketch, cx=30*i, cy=0)\n"
                                               "print('made', len(sketch['objects']) - 1)\n"})
            assert answer["done"] and len(answer["added"]) == 3 and answer["output"].strip() == "made 3"
            assert doc.undo_stack_labels()[-1]["author"] == "agent"
            rev = doc.revision
            answer = client.request("script", {"revision": rev, "label": "kaputt",
                                               "code": "x = 1\nraise ValueError('nope')\n"})
            assert answer["done"] is False and answer["line"] == 2 and "nope" in answer["error"]
            assert doc.revision == rev
        finally:
            client.close()


def test_script_with_an_endless_loop_is_stopped(monkeypatch):
    """ms_run_script runs on the editor's GUI thread: an endless loop must not freeze the window for good."""
    monkeypatch.setattr(agent_bridge, "SCRIPT_TIMEOUT", 0.5)
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            rev = host.document.revision
            t0 = time.monotonic()
            answer = client.request("script", {"revision": rev, "label": "Schleife",
                                               "code": "add_hinge(sketch, 1, 1)\nwhile True:\n    pass\n"})
            assert time.monotonic() - t0 < 10
            assert answer["done"] is False and "longer than 0.5 s" in answer["error"], answer
            assert host.document.revision == rev
            answer = client.request("status")                  # the editor still answers
            assert answer["done"]
        finally:
            client.close()


def test_look_and_steer_commands(tmp_path):
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            st = client.request("status")
            assert st["done"] and st["editor"] == os.getpid() and st["level"] == "edit"
            assert st["objects"] == [["e1", "beam", host.document.get("e1")["name"]]]
            assert "view" in st and st["agents"] == ["pytest"]
            d = client.request("describe", {"ids": ["e1"], "verbose": True})
            assert d["objects"][0]["params"]["bx"] == 180 and d["revision"] == host.document.revision
            py = client.request("describe", {"format": "python"})
            assert "add_beam(sketch" in py["python"]
            bad = client.request("describe", {"ids": ["e7"]})
            assert bad["done"] is False and "e7" in bad["error"] and "e1" in bad["error"]
            pic = client.request("picture", {"ids": ["e1"], "width": 400})
            import base64
            assert png_size(base64.b64decode(pic["png_base64"]))[0] == 400
            assert pic["rect"]["x0"] < 0 < 180 < pic["rect"]["x1"]
            shown = client.request("show", {"select": ["e1"], "marks": [{"point": [90, 0], "text": "Mitte"}],
                                            "note": "Hallo"})
            assert shown["done"] and host.selection == ["e1"] and host.notes == ["Hallo"]
            assert shown["marks"][0]["id"] and host.marks[0]["text"] == "Mitte"
            more = client.request("show", {"marks": [{"target": "e1"}], "add_marks": True})
            assert len(more["marks"]) == 2
            before = (list(host.selection), list(host.marks), list(host.notes))
            bad = client.request("show", {"select": ["e1"], "marks": [{"target": "e5"}], "note": "x"})
            assert bad["done"] is False and "e5" in bad["error"]
            assert (host.selection, host.marks, host.notes) == before        # nothing applied
        finally:
            client.close()


def test_file_commands(tmp_path):
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            rel = client.request("save", {"path": "relative.msketch"})
            assert rel["done"] is False and "absolute" in rel["error"]
            never = client.request("save")
            assert never["done"] is False and "never saved" in never["error"]
            saved = client.request("save", {"path": str(tmp_path / "a.msketch")})
            assert saved["done"] and os.path.isfile(saved["path"])
            exp = client.request("export", {"path": str(tmp_path / "a.pdf"), "dpi": 150})
            assert exp["done"] and exp["bytes"] > 0 and host.exports[-1][1] == 150
            wrong = client.request("export", {"path": str(tmp_path / "a.docx")})
            assert wrong["done"] is False and ".pdf" in wrong["error"]
            host.document.move(["e1"], 1, 0)                                  # unsaved change
            refused = client.request("open", {"new": True})
            assert refused["done"] is False and "unsaved" in refused["message"] and "ms_save" in refused["message"]
            client.request("save")
            other = SketchDocument(name="Andere")
            other.add("hinge", {"cx": 5})
            other.save(str(tmp_path / "b.msketch"))
            opened = client.request("open", {"path": str(tmp_path / "b.msketch")})
            assert opened["done"] and opened["name"] == "Andere" and opened["objects"][0][1] == "hinge"
            assert json.load(open(common.discovery_path()))["file"] == str(tmp_path / "b.msketch")
            missing = client.request("open", {"path": str(tmp_path / "none.msketch")})
            assert missing["done"] is False and "no such file" in missing["error"]
        finally:
            client.close()


# --------------------------------------------------------------------------------------------- activity, agents
def test_activity_is_bounded_and_clearable():
    seen = []
    with running_bridge() as (bridge, host):
        bridge.subscribe(seen.append)
        bridge.subscribe(lambda kind: 1 / 0)                       # a broken subscriber must not matter
        client = BridgeClient()
        try:
            for _ in range(agent_bridge.ACTIVITY_MAX + 15):
                client.request("status")
            act = bridge.activity()
            assert len(act) == agent_bridge.ACTIVITY_MAX
            assert all(e["outcome"] == "done" for e in act)
            bridge.clear_activity()
            assert bridge.activity() == []
            assert seen.count("activity") >= agent_bridge.ACTIVITY_MAX
        finally:
            client.close()


def test_connected_agents_follow_connections():
    with running_bridge() as (bridge, host):
        a = BridgeClient(agent="claude-code 1")
        b = BridgeClient(agent="Claude Desktop 2")
        try:
            names = sorted(x["name"] for x in bridge.connected_agents())
            assert names == ["Claude Desktop 2", "claude-code 1"]
            a.request("status")
            a.request("status")
            calls = {x["name"]: x["calls"] for x in bridge.connected_agents()}
            assert calls["claude-code 1"] == 2
            a.close()
            wait_for(lambda: [x["name"] for x in bridge.connected_agents()] == ["Claude Desktop 2"],
                     what="the closed agent to disappear")
        finally:
            a.close()
            b.close()


# --------------------------------------------------------------------------------------------- transport
def test_wrong_token_is_refused_and_others_keep_working():
    with running_bridge() as (bridge, host):
        record = common.list_editors()[0]
        with pytest.raises(common.AuthenticationError):
            BridgeClient(record, token="0" * 64)
        assert bridge.connected_agents() == []
        good = BridgeClient()
        try:
            assert good.request("status")["done"]
        finally:
            good.close()


def test_malformed_messages_get_an_error_and_the_connection_stays():
    with running_bridge() as (bridge, host):
        client = BridgeClient()
        try:
            for raw in (b"not json", b"[1, 2]", "\u00e4".encode("latin-1")):
                client.conn.send_bytes(raw)
                msg = common.recv(client.conn, 10)
                assert msg["answer"]["done"] is False and "malformed" in msg["answer"]["error"]
            bad_args = client.request("status", None)
            assert bad_args["done"]
            client.n += 1
            common.send(client.conn, {"id": client.n, "cmd": "edit", "args": [1]})
            assert "args must be a JSON object" in common.recv(client.conn, 10)["answer"]["error"]
            assert client.request("status")["done"]
        finally:
            client.close()


def test_oversized_message_closes_that_connection_only(monkeypatch):
    monkeypatch.setattr(common, "MAX_MESSAGE", 64 * 1024)
    with running_bridge() as (bridge, host):
        big = BridgeClient()
        other = BridgeClient(agent="other")
        try:
            with pytest.raises((EOFError, OSError)):           # the send itself may already break
                big.conn.send_bytes(b"{" + b" " * (200 * 1024) + b"}")
                big.conn.recv_bytes()
            assert other.request("status")["done"]
            wait_for(lambda: [a["name"] for a in bridge.connected_agents()] == ["other"], what="big to be dropped")
        finally:
            big.close()
            other.close()


def test_silent_peer_times_out_without_blocking_others(monkeypatch):
    monkeypatch.setattr(common, "HANDSHAKE_TIMEOUT", 0.5)
    with running_bridge() as (bridge, host):
        record = common.list_editors()[0]
        silent = common.connect(record["address"])            # connects, never answers the challenge
        try:
            t0 = time.monotonic()
            client = BridgeClient()                             # served while the silent peer waits
            assert client.request("status")["done"]
            client.close()
            assert time.monotonic() - t0 < 5
            silent.recv_bytes()                                 # the challenge
            with pytest.raises((EOFError, OSError)):
                if silent.poll(5):
                    silent.recv_bytes()
                raise EOFError("closed or nothing more")
        finally:
            silent.close()


def test_peer_vanishing_mid_request():
    host = FakeHost(beam_doc())
    with running_bridge(host) as (bridge, host):
        client = BridgeClient()
        host.delay = 0.5
        client.n += 1
        common.send(client.conn, {"id": client.n, "cmd": "edit", "args": {
            "revision": host.document.revision, "label": "weg", "operations": [{"op": "remove", "ids": ["e1"]}]}})
        client.close()                                          # gone before the answer
        wait_for(lambda: bridge.activity() and bridge.activity()[-1]["tool"] == "edit", what="the edit")
        host.delay = 0
        wait_for(lambda: bridge.connected_agents() == [], what="the agent to be dropped")
        again = BridgeClient()
        try:
            st = again.request("status")
            assert st["done"] and st["objects"] == []             # the edit took place; the bridge lives on
        finally:
            again.close()


def test_concurrent_clients():
    with running_bridge() as (bridge, host):
        errors, done = [], []

        def work(k):
            try:
                c = BridgeClient(agent=f"agent {k}")
                try:
                    for i in range(15):
                        assert c.request("status")["done"]
                        for _attempt in range(50):
                            rev = c.request("describe")["revision"]
                            a = c.request("edit", {"revision": rev, "label": f"{k}-{i}", "operations": [
                                {"op": "add", "type": "hinge", "params": {"cx": i, "cy": k}}]})
                            if a.get("conflict"):
                                continue
                            assert a["done"], a
                            done.append(a["revision"])
                            break
                        else:
                            raise AssertionError("too many conflicts")
                finally:
                    c.close()
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        threads = [threading.Thread(target=work, args=(k,)) for k in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        assert not errors, errors
        assert len(done) == 75 and len(set(done)) == 75
        assert len(host.document.ids()) == 76


# --------------------------------------------------------------------------------------------- discovery, lifecycle
def test_discovery_file_and_stale_files(home):
    folder = common.editors_dir()
    stale = dead_pid()
    with open(os.path.join(folder, f"{stale}.json"), "w") as f:
        json.dump({"pid": stale, "address": r"\\.\pipe\gone", "token": "x"}, f)
    with open(os.path.join(folder, f"{dead_pid()}.json"), "w") as f:
        f.write("{ broken")
    with open(os.path.join(folder, "notes.txt"), "w") as f:
        f.write("not ours")
    with running_bridge() as (bridge, host):
        record = json.load(open(common.discovery_path()))
        assert record["pid"] == os.getpid() and record["protocol"] == common.PROTOCOL
        assert len(record["token"]) == 64 and record["address"]
        assert [e["pid"] for e in common.list_editors()] == [os.getpid()]
        assert sorted(os.listdir(folder)) == sorted([f"{os.getpid()}.json", "notes.txt"])
    assert common.list_editors() == []
    assert not os.path.exists(common.discovery_path())


def test_start_stop_repeated_leaves_nothing_behind():
    before = {t.name for t in threading.enumerate()}
    host = FakeHost(beam_doc())
    bridge = create_bridge(host, lambda fn: fn())
    for _ in range(3):
        bridge.start()
        bridge.start()                                          # safe to call twice
        assert bridge.error is None
        record = common.list_editors()[0]
        c = BridgeClient(record)
        assert c.request("status")["done"]
        c.close()
        bridge.stop()
        bridge.stop()
        assert common.list_editors() == []
        with pytest.raises(Exception):
            BridgeClient(record)                                # nobody listens any more
    for _ in range(3):
        with running_bridge() as (b, h):
            assert len(common.list_editors()) == 1
    wait_for(lambda: not ({t.name for t in threading.enumerate() if "MechanicsSketches" in t.name} - before),
             what="bridge threads to end")


def test_second_bridge_in_one_process_reports_instead_of_raising():
    with running_bridge() as (bridge, host):
        second = create_bridge(FakeHost(), lambda fn: fn())
        second.start()
        assert second.error and "one per" in second.error
        assert len(common.list_editors()) == 1
        second.stop()                                           # harmless


def test_mcp_command(monkeypatch, tmp_path):
    cmd = create_bridge(FakeHost(), lambda fn: fn()).mcp_command()
    assert os.path.basename(cmd["command"]).lower() != "pythonw.exe"
    assert cmd["args"][-2:] == ["-m", "MechanicsSketches.mcp_server"]
    entry = json.loads(cmd["json"])["mcpServers"]["mechanics-sketches"]
    assert entry["command"] == cmd["command"] and entry["args"] == cmd["args"]
    assert entry.get("env", {}) == cmd["env"]
    assert cmd["env"]["MECHANICSSKETCHES_HOME"] == os.environ["MECHANICSSKETCHES_HOME"]
    assert cmd["claude_code"].startswith("claude mcp add mechanics-sketches --scope user ")
    assert " -- " in cmd["claude_code"] and cmd["claude_code"].endswith("-m MechanicsSketches.mcp_server")
    # a source checkout outside the interpreter's folders needs PYTHONPATH (this worktree is one)
    assert cmd["env"]["PYTHONPATH"] == common.package_parent() and not cmd["installed"]
    # an installed copy: -I and no PYTHONPATH
    monkeypatch.setattr(common, "is_installed", lambda: True)
    monkeypatch.delenv("MECHANICSSKETCHES_HOME")
    inst = common.mcp_command()
    assert inst["args"] == ["-I", "-m", "MechanicsSketches.mcp_server"] and inst["env"] == {} and inst["installed"]
    assert "env" not in json.loads(inst["json"])["mcpServers"]["mechanics-sketches"]
    # pythonw.exe of the running editor becomes python.exe
    fake = tmp_path / "rt"
    fake.mkdir()
    for n in ("python.exe", "pythonw.exe"):
        (fake / n).write_bytes(b"")
    assert common.console_python(str(fake / "pythonw.exe")) == str(fake / "python.exe")
    assert common.window_python(str(fake / "python.exe")) == str(fake / "pythonw.exe")
    argv, env = common.editor_command(r"C:\x\y.msketch")
    assert argv[-3:] == ["-m", "MechanicsSketches.app", r"C:\x\y.msketch"] and argv[1] == "-I"
    assert "QT_QPA_PLATFORM" not in env
