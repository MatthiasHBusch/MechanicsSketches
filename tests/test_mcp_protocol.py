"""The MCP server through an in-memory MCP client: tool set, schemas, annotations, levels, instructions, answers.

Runs with the installed MCP SDK, 1.x or 2.x. No pytest import: also runnable as a script
(``python tests/test_mcp_protocol.py``), e.g. with the Python of the Windows installer's build (mcp 2.3).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_testkit import Home, mcp_memory_session, png_size, run_async, running_bridge  # noqa: E402
from MechanicsSketches import agent_common as common, mcp_server  # noqa: E402
from MechanicsSketches.agent_api import LEVELS, level_allows  # noqa: E402

TOOLS = {"ms_status", "ms_describe", "ms_picture", "ms_catalogue", "ms_help", "ms_show", "ms_edit", "ms_run_script",
         "ms_undo", "ms_save", "ms_export", "ms_open", "ms_start_editor", "ms_render"}
READ_ONLY = {"ms_status", "ms_describe", "ms_picture", "ms_catalogue", "ms_help"}
EDITOR_TOOLS = TOOLS - {"ms_catalogue", "ms_help", "ms_start_editor", "ms_render"}
LEVEL_WORDS = {"ms_status": "Level: any", "ms_start_editor": "Level: any but off", "ms_render": "Level: look",
               "ms_catalogue": "Level: look", "ms_help": "Level: look"}


def text_json(result, i=0):
    return json.loads(result["content"][i]["text"])


def test_tools_schemas_annotations_and_instructions(tmp_path):
    home = Home(tmp_path / "home")
    try:
        server = mcp_server.build_server()

        async def session():
            async with mcp_memory_session(server) as s:
                assert s.server_info["name"] == "mechanics-sketches"
                ins = s.instructions
                assert ins and "Workflow" in ins and "y UP" in ins and "Agent panel" in ins
                assert "ms_start_editor" in ins and "undo" in ins
                tools = {t["name"]: t for t in await s.tools()}
                assert set(tools) == TOOLS
                for name, t in tools.items():
                    d = t["description"]
                    level = mcp_server.TOOL_LEVEL[name]
                    assert d.startswith(LEVEL_WORDS.get(name, f"Level: {level}.")), (name, d[:40])
                    a = t["annotations"]
                    assert a["readOnlyHint"] == (name in READ_ONLY), name
                    assert a["openWorldHint"] is False and a["title"]
                    if name in READ_ONLY:
                        assert a["idempotentHint"] is True
                    if name in ("ms_edit", "ms_run_script", "ms_undo", "ms_save", "ms_export", "ms_open"):
                        assert a["destructiveHint"] is True, name
                    if name == "ms_show":
                        assert a["destructiveHint"] is False
                    sch = t["inputSchema"]
                    assert sch["type"] == "object" and sch["additionalProperties"] is False
                    assert ("editor" in sch["properties"]) == (name in EDITOR_TOOLS), name
                    for p, spec in sch["properties"].items():
                        assert spec.get("description"), (name, p)
                assert tools["ms_edit"]["inputSchema"]["required"] == ["revision", "operations", "label"]
                assert tools["ms_run_script"]["inputSchema"]["required"] == ["code", "revision", "label"]
                assert tools["ms_picture"]["inputSchema"]["properties"]["what"]["enum"] == ["view", "sketch", "rect"]
                width = tools["ms_picture"]["inputSchema"]["properties"]["width"]
                assert (width["minimum"], width["maximum"]) == (200, 2000)
                ops = tools["ms_edit"]["inputSchema"]["properties"]["operations"]["items"]["properties"]["op"]
                assert "add" in ops["enum"] and "update" in ops["enum"]
                assert "NOT a sandbox" in tools["ms_run_script"]["description"]
                assert "sketch units, y up" in tools["ms_edit"]["description"].lower()

                uris = {r["uri"] for r in await s.resources()}
                assert f"{mcp_server.URI_PREFIX}catalogue" in uris
                assert {f"{mcp_server.URI_PREFIX}help/{t}" for t in mcp_server.HELP_TOPICS} <= uris
                page = await s.read(f"{mcp_server.URI_PREFIX}help/operations")
                assert "@b" in page["contents"][0]["text"]

        run_async(session)
    finally:
        home.close()


def test_tools_without_an_editor(tmp_path):
    home = Home(tmp_path / "home")
    try:
        server = mcp_server.build_server()

        async def session():
            async with mcp_memory_session(server) as s:
                r = await s.call("ms_status")
                out = text_json(r)
                assert not r.get("isError") and out["done"] and out["app_running"] is False
                assert "ms_start_editor" in out["message"] and out["level_saved"] == "edit"
                for name, args in (("ms_describe", {}), ("ms_edit", {"revision": 0, "label": "x",
                                                                     "operations": [{"op": "remove", "ids": ["e1"]}]})):
                    r = await s.call(name, args)
                    out = text_json(r)
                    assert out == {"done": False, "app_running": False, "level_saved": "edit",
                                   "message": out["message"]} and not r.get("isError")
                r = await s.call("ms_catalogue", {"names": ["beam", "Festlager"]})
                assert [e["name"] for e in text_json(r)["elements"]] == ["beam", "pinned_support"]
                r = await s.call("ms_catalogue")
                index = text_json(r)
                assert len(index["elements"]) > 40 and "how" in index and len(r["content"][0]["text"]) < 50_000
                r = await s.call("ms_catalogue", {"names": ["no_such_thing"]})
                assert r["isError"] and "without names" in text_json(r)["message"]
                r = await s.call("ms_help", {"topic": "manual"})
                assert r["content"][0]["text"].startswith("#") and "offset=" in r["content"][0]["text"]
                r = await s.call("ms_edit", {"revision": -1, "operations": [], "label": "", "colour": 1})
                out = text_json(r)
                assert r["isError"] and len(out["problems"]) == 4 and "nothing was done" in out["message"]
                r = await s.call("ms_render", {"picture": False})
                assert r["isError"] and "exactly one" in text_json(r)["message"]
                common.save_level("off")
                r = await s.call("ms_catalogue")
                out = text_json(r)
                assert out["refused"] and "switched agents off" in out["message"] and not r.get("isError")
                r = await s.call("ms_status")
                assert "switched agents off" in text_json(r)["message"]
                assert text_json(r)["tools_now"] == ["ms_status"]
                common.save_level("look")
                r = await s.call("ms_render", {"script": "sketch = create_sketch('x')"})
                out = text_json(r)
                assert out["refused"] and out["needs"] == "edit" and out["level"] == "look"

        run_async(session)
    finally:
        home.close()


def test_working_with_an_editor(tmp_path):
    """A short realistic session against a bridge on a FakeHost in this process."""
    home = Home(tmp_path / "home")
    try:
        with running_bridge() as (bridge, host):
            server = mcp_server.build_server()

            async def session():
                async with mcp_memory_session(server) as s:
                    r = await s.call("ms_status")
                    st = text_json(r)
                    ed = st["editors"][0]
                    assert ed["editor"] == os.getpid() and ed["level"] == "edit" and "ms_edit" in ed["tools_now"]
                    assert ed["objects"][0][:2] == ["e1", "beam"]
                    rev = ed["revision"]
                    r = await s.call("ms_edit", {"revision": rev, "label": "Lager", "picture": "sketch", "operations": [
                        {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0, "scale_factor": 30}},
                        {"op": "add", "type": "roller_support", "params": {"cx": 180, "cy": 0, "scale_factor": 30}}]})
                    out = text_json(r)
                    assert out["done"] and out["revision"] == rev + 1 and out["added"] == ["e2", "e3"]
                    imgs = [c for c in r["content"] if c["type"] == "image"]
                    assert len(imgs) == 1 and imgs[0]["mimeType"] == "image/png" and out["picture"]["width"] == 1000
                    agents = [a["name"] for a in bridge.connected_agents()]
                    assert len(agents) == 1 and agents[0] not in ("", "MCP client"), agents
                    r = await s.call("ms_edit", {"revision": rev, "label": "x", "operations": [
                        {"op": "remove", "ids": ["e2"]}]})
                    out = text_json(r)
                    assert r["isError"] and out["conflict"] and out["revision"] == rev + 1
                    r = await s.call("ms_picture", {"what": "rect", "rect": [0, -50, 200, 50], "width": 400})
                    import base64
                    png = base64.b64decode([c for c in r["content"] if c["type"] == "image"][0]["data"])
                    assert png_size(png) == (400, 200)
                    assert text_json(r)["rect"] == {"x0": 0, "y0": -50, "x1": 200, "y1": 50}
                    r = await s.call("ms_describe", {"format": "python"})
                    assert len(r["content"]) == 2 and "add_roller_support" in r["content"][1]["text"]
                    r = await s.call("ms_show", {"select": ["e2"], "marks": [{"target": "e2", "text": "A"}],
                                                 "note": "Festlager links", "picture": True})
                    assert text_json(r)["done"] and host.selection == ["e2"] and host.notes == ["Festlager links"]
                    assert [c["type"] for c in r["content"]] == ["text", "image"]
                    r = await s.call("ms_undo")
                    assert text_json(r)["done"] and not host.document.has("e3")
                    bridge.set_level("look")
                    r = await s.call("ms_edit", {"revision": host.document.revision, "label": "x",
                                                 "operations": [{"op": "remove", "ids": ["e1"]}]})
                    out = text_json(r)
                    assert out["refused"] and out["needs"] == "edit" and out["level"] == "look"
                    assert not r.get("isError") and host.document.has("e1")
                    r = await s.call("ms_status")
                    assert set(text_json(r)["editors"][0]["tools_now"]) == {
                        t for t, lv in mcp_server.TOOL_LEVEL.items() if lv == "any" or level_allows("look", lv)}
                    r = await s.call("ms_describe", {"editor": 1})
                    assert r["isError"] and "no editor with pid 1" in text_json(r)["message"]

            run_async(session)
    finally:
        home.close()


def test_discovery_file_of_a_reused_pid_is_dropped(tmp_path):
    """A discovery file whose pid now belongs to another live process, but whose pipe is gone, is deleted."""
    import subprocess
    home = Home(tmp_path / "home")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        path = os.path.join(common.editors_dir(), f"{other.pid}.json")
        record = common.discovery_record(r"\\.\pipe\MechanicsSketches-gone" if sys.platform == "win32"
                                         else str(tmp_path / "gone" / "s"), "ab" * 32)
        record["pid"] = other.pid
        common.write_json_atomic(path, record)
        core = mcp_server.Core()
        out = core.call("ms_status", {}).data
        assert out["app_running"] is False and not os.path.exists(path), out
        with running_bridge():
            common.write_json_atomic(path, record)
            out = core.call("ms_status", {}).data
            assert [e["editor"] for e in out["editors"]] == [os.getpid()] and not os.path.exists(path)
            common.write_json_atomic(path, record)
            out = core.call("ms_describe", {"editor": other.pid}).data
            assert out["done"] is False and "has been closed" in out["message"] and not os.path.exists(path)
        core.close()
    finally:
        other.kill()
        other.wait(15)
        home.close()


def test_docs_name_every_tool_and_level():
    text = mcp_server.help_page("agents")
    assert "not part of this installation" not in text
    for name in TOOLS:
        assert f"| `{name}` |" in text, name
    for level in LEVELS:
        assert f"**{level}**" in text, level
    for topic in mcp_server.HELP_TOPICS:
        assert mcp_server.help_page(topic).startswith("#"), topic


def test_answers_are_capped():
    big = {"done": True, "rows": [{"i": i, "text": "x" * 50} for i in range(5000)], "code": "y" * 80_000}
    text = mcp_server.render(big)
    assert len(text) <= mcp_server.MAX_CHARS
    out = json.loads(text)
    assert list(out)[0] == "cut" and out["done"] is True and any("ask for less" in c for c in out["cut"])
    assert mcp_server.render({"a": 1}) == '{"a": 1}'
    assert LEVELS[0] == "off"


def test_operations_example_puts_the_loads_onto_the_beam():
    """The help told agents to put loads on the beam's top edge (cy = 12): the arrows then floated 15 units
    above the beam, because loads keep a gap of 0.5*scale_factor to their point by themselves."""
    import re
    from MechanicsSketches.document import SketchDocument
    page = mcp_server.help_page("operations")
    blocks = re.findall(r"```json\n(.*?)```", page, re.S)
    example = json.loads(blocks[-1])
    doc = SketchDocument()
    doc.apply(example, label="example")
    beam = doc.find(type="beam")[0]
    top = doc.describe([beam])["objects"][0]["bbox"][3]
    for kind in ("distributed_load",):
        for oid in doc.find(type=kind):
            bottom = doc.describe([oid])["objects"][0]["bbox"][1]
            assert 0 <= bottom - top <= 0.2 * 30, (kind, bottom, top)
    assert "cy = 12" not in mcp_server.help_page("workflow").replace("(`cy` = 12)", "")
    assert "ON the beam axis" in mcp_server.INSTRUCTIONS


if __name__ == "__main__":
    from agent_testkit import main_without_pytest
    sys.exit(main_without_pytest(globals()))
