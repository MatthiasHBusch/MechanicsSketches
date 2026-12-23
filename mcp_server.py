"""MCP server of MechanicsSketches (stdio): an agent looks at, steers and edits the sketch in a running editor.

    python -m MechanicsSketches.mcp_server            (what an MCP client starts; see docs_mcp.md)
    mechanicssketches-mcp                             (the console script, same thing)
    python -m MechanicsSketches.mcp_server --version
    python -m MechanicsSketches.mcp_server --self-test  (build the server, list the tools, exit 0; no stdio)

The server is a separate process started by the MCP client (Claude Code,
Claude Desktop, ...). It finds the running editors through their discovery
files (``agent_common``), connects to the agent bridge inside each editor
(``agent_bridge``) and forwards the tool calls; the bridge enforces the agent
level the user set in the editor's Agent panel. Tools that need no editor
(catalogue, help, starting the editor, rendering headless) follow the level
saved in the settings. Nothing in this process imports Qt; rendering without
an editor runs in a child process (``mcp_render``). Nothing but protocol
messages reaches stdout; logs go to stderr.

Supported MCP SDK versions: the 1.x low-level API with decorators (tested with
1.25.0) and the 2.x low-level API with ``on_*`` handlers (tested with 2.3.0, the
version the Windows installer bundles). ``build_server`` picks the right one.

The tools live in :class:`Core` (plain Python, returning :class:`Answer`), so
that tests call them without MCP; :func:`build_server` wraps them.
"""

import argparse
import base64
import copy
import inspect
import io
import itertools
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time

from . import __version__
from . import agent_common as common
from .agent_api import LEVELS, level_allows
from .platform_util import MCP_MUTEX, app_data_dir, hold_named_mutex

log = logging.getLogger("MechanicsSketches.mcp")

#: Most characters of the text of one answer (about 12,000 tokens of the agent's context).
MAX_CHARS = 50_000
#: Most characters of one call of ms_help.
DOC_CHARS = 20_000
#: Seconds to wait for an editor's answer (longer than the bridge's own limits).
REQUEST_TIMEOUT = 660.0
CONNECT_TIMEOUT = 10.0
DOCS_URL = "https://github.com/MatthiasHBusch/MechanicsSketches/blob/main/"
URI_PREFIX = "mechanics-sketches://"

INSTRUCTIONS = """\
MechanicsSketches draws 2D engineering-mechanics sketches (beams, supports, forces, moments, distributed loads, \
dimensions, coordinate systems, springs, trusses, ...) for lectures and exercises. These tools work in the editor \
window the user has open: you see what the user sees, point at things, and edit the sketch beside the user.

Workflow: ms_status (editors, file, revision, objects, your level) and ms_picture -> ms_describe (ids and \
parameters) and ms_catalogue (element types and their parameters) -> ms_edit (JSON operations with the revision \
you read and a short label; one undo step) or ms_run_script (Python, for loops and computed geometry) -> \
ms_picture again to check your work -> ms_show to select, zoom, mark and leave a note that points the user at the \
result.

Conventions: coordinates in sketch units with x to the right and y UP; angles in degrees, counter-clockwise; a \
good scale is S = 30 (a beam 6*S..12*S long, supports and forces with scale_factor S, dimensions 2.8*S below the \
beam with scale_factor 0.5*S and fontsize_scale 2). Forces, moments and distributed loads on a beam take the point \
ON the beam axis (cy = the beam's y): their arrows end a little above the beam by themselves. scale_factor means \
different things per element (symbol size for supports and forces, line width for truss members: 0.06*S..0.1*S, \
hinges 0.3*S..0.4*S): read ms_catalogue(names=[...]) before using an element type for the first time. Labels take \
LaTeX ($F_1$, $q_0$). Ids like "e7" stay valid until the object is removed or another file is opened.

Every change is shown in the window, listed in the editor's Agent panel under your name, and is one undo step \
"Agent: <label>" that the user can undo; ms_undo takes back only your own steps. The user sets in the editor's \
Agent panel what you may do: off, look (read, pictures), steer (also selection, view, marks, notes), edit (also \
change the sketch, run scripts, save, export, open files). Each tool names the level it needs; a refused call \
changes nothing: tell the user which level it needs and let them decide; never work around it. No request can \
change the level.

No editor running: ms_start_editor opens one (optionally with a file); ms_render draws a script or a sketch file \
to a picture or a PDF/SVG/PNG without any window. ms_help has the operation reference, scripting notes and the \
library manual."""


# ===================================================================================== answers
class Answer:
    """What a tool returns: a JSON object (shown as text), pictures (PNG, base64) and extra plain texts."""

    def __init__(self, data, images=(), texts=(), error=False):
        self.data = data
        self.images = list(images)
        self.texts = list(texts)
        self.error = error

    def text(self):
        return render(self.data)

    def content(self):
        """The MCP content blocks as wire dicts: the JSON text first, then extra texts, then the images."""
        blocks = [{"type": "text", "text": self.text()}] if self.data is not None else []
        budget = MAX_CHARS - (len(blocks[0]["text"]) if blocks else 0)
        for t in self.texts:
            if len(t) > budget:
                t = t[:max(0, budget - 200)] + (f"\n[... cut: the answer may hold at most {MAX_CHARS:,} "
                                               "characters; ask for less (fewer ids, an offset)]")
            budget -= len(t)
            blocks.append({"type": "text", "text": t})
        for png in self.images:
            blocks.append({"type": "image", "data": png, "mimeType": "image/png"})
        return blocks

    def wire(self):
        return {"content": self.content(), "isError": bool(self.error)}


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


def _largest(obj, path=""):
    """(path, container, key, size) of the largest list (of more than one item) or long string inside obj."""
    best = (None, None, None, 0)
    items = obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else ()
    for k, v in items:
        sub = f"{path}.{k}" if isinstance(k, str) else f"{path}[{k}]"
        sub = sub.lstrip(".")
        if isinstance(v, list) and len(v) > 1 or isinstance(v, str) and len(v) > 2000:
            size = len(_dumps(v))
            if size > best[3]:
                best = (sub, obj, k, size)
        if isinstance(v, (dict, list)):
            inner = _largest(v, sub)
            if inner[3] > best[3] and inner[1] is not v:
                best = inner
    return best


def render(obj, budget=MAX_CHARS):
    """JSON text of an answer within ``budget`` characters: the largest lists and strings are shortened first,
    and a ``cut`` note at the start says what is missing and how to ask for less."""
    text = _dumps(obj)
    if len(text) <= budget or not isinstance(obj, dict):
        return text if len(text) <= budget else text[:budget - 60] + f" ... [cut at {budget:,} characters]"
    obj = copy.deepcopy(obj)
    notes = []
    for _ in range(60):
        path, container, key, size = _largest(obj)
        if container is None:
            break
        value = container[key]
        excess = len(text) - (budget - 600)
        if isinstance(value, list):
            n = len(value)
            keep = max(1, min(n - 1, int(n * (1 - excess / max(size, 1)) * 0.95)))
            container[key] = value[:keep]
            notes.append(f"{path}: {keep} of {n} items shown")
        else:
            keep = max(200, len(value) - excess - 100)
            container[key] = value[:keep] + " [...]"
            notes.append(f"{path}: first {keep:,} of {len(value):,} characters shown")
        text = _dumps(obj)
        if len(text) <= budget - 600:
            break
    out = {"cut": notes + [f"the answer was shortened to stay under {budget:,} characters; ask for less (fewer "
                           "ids, a smaller part, an offset)"]}
    out.update(obj)
    text = _dumps(out)
    return text if len(text) <= budget else text[:budget - 60] + f" ... [cut at {budget:,} characters]"


def _error(message, **extra):
    data = {"done": False, "error": message, "message": message}
    data.update(extra)
    return Answer(data, error=True)


# ===================================================================================== the tools
EDITOR_ARG = {"type": "integer", "minimum": 1,
              "description": "pid of the editor to use, from ms_status; omit it when one editor runs (with several "
                             "running and none given, the answer lists them)"}
IDS = {"type": "array", "items": {"type": "string", "pattern": "^e[0-9]+$"}, "maxItems": 1000}
RECT = {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
        "description": "[x0, y0, x1, y1] in sketch units (y up), with x1 > x0 and y1 > y0"}
PICTURE_AFTER = {"type": "string", "enum": ["none", "view", "sketch"], "default": "none",
                 "description": "also return a picture of the result: \"view\" (what the user sees) or \"sketch\" "
                                "(everything); default none"}
REVISION = {"type": "integer", "minimum": 0,
            "description": "the sketch's revision as you last read it (ms_status, ms_describe or your previous "
                           "edit's answer); if the sketch changed since, nothing is applied"}
LABEL = {"type": "string", "minLength": 1, "maxLength": 80,
         "description": "a few words for the undo history and the Agent panel, in the user's language, e.g. "
                        "\"Streckenlast ergänzt\"; shown as \"Agent: <label>\""}
OPS = ["add", "update", "remove", "move", "rotate", "scale", "duplicate", "reorder", "group", "ungroup", "rename",
       "set_sketch", "replace"]
HELP_TOPICS = {
    "workflow": "How to work with the editor through these tools: the steps, conventions and typical sizes",
    "operations": "The JSON operations of ms_edit with examples, references inside a batch, errors",
    "scripting": "Python scripts for ms_run_script and ms_render: what the code sees, examples, cautions",
    "manual": "The library manual (docs.md): every element and parameter, LaTeX labels, rendering",
    "document_api": "The editing layer behind the operations (docs_document_api.md): ids, revisions, undo",
    "agents": "Agents and MCP (docs_mcp.md): levels, what the user sees, security, connecting clients",
}


class Tool:
    """One MCP tool: its schema, annotations, the level it needs and how it is carried out."""

    def __init__(self, name, title, level, description, properties=None, required=(), read_only=False,
                 destructive=False, idempotent=False, command=None, editor=True):
        self.name, self.title, self.level = name, title, level
        self.description = description
        props = dict(properties or {})
        if editor:
            props["editor"] = EDITOR_ARG
        self.schema = {"type": "object", "properties": props, "required": list(required),
                       "additionalProperties": False}
        self.annotations = {"title": title, "readOnlyHint": read_only, "destructiveHint": destructive,
                            "idempotentHint": idempotent, "openWorldHint": False}
        self.command = command
        self.editor = editor

    def wire(self):
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": self.schema, "annotations": self.annotations}


def _tools():
    from . import registry
    n_comp = len(registry.element_names(kind="component"))
    n_prim = len(registry.element_names(kind="primitive"))
    categories = list(registry.catalogue(summary_only=True)["categories"])
    return [
        Tool("ms_status", "Editors and what they show", "any",
             "Level: any (also off). Start here. Which MechanicsSketches editors run and, for each (or only "
             "`editor`): its pid, the file, the sketch name, unsaved changes (dirty), the revision (give it to "
             "ms_edit), the top-level objects as [id, type, name] (at most 100), the selection, the visible "
             "rectangle `view` {x0, y0, x1, y1, pixels_per_unit} in sketch units (y up), the active tool, your "
             "marks, what Undo and Redo would take back and who made that step (undo_by: user or agent), the agent "
             "level the user set and the tools it allows now. Without a running editor: that none runs, how to "
             "start one, and the level saved in the settings. At level off it says only that the user switched "
             "agents off. Read-only.",
             read_only=True, idempotent=True),
        Tool("ms_describe", "The sketch's objects", "look",
             "Level: look. The sketch's objects: id, kind, type, name, parameters (anchors, rotation and every "
             "parameter that differs from its default; all with verbose) and bounding box bbox [x0, y0, x1, y1], "
             "with the children of groups; plus the sketch's bounds, its revision and the selection. Numbers are "
             "sketch units (y up) and degrees. `ids` limits it to these objects (nested ids allowed). "
             "format \"python\" returns instead a Python script that rebuilds the sketch (or those objects) with "
             "the library API - often the most compact overview of a large sketch. What each parameter means: "
             "ms_catalogue. Read-only.",
             {"ids": dict(IDS, description="only these objects, e.g. [\"e1\", \"e4\"]; default all top-level "
                                           "objects"),
              "verbose": {"type": "boolean", "default": False,
                          "description": "list every parameter, also those at their default"},
              "format": {"type": "string", "enum": ["json", "python"], "default": "json",
                         "description": "json (objects with ids) or python (a script with the library API)"}},
             read_only=True, idempotent=True, command="describe"),
        Tool("ms_picture", "Picture of the sketch", "look",
             "Level: look. A PNG picture (image content) of the sketch as the editor draws it, to check your "
             "work or to see what the user sees. what: \"view\" (exactly the user's viewport, default), "
             "\"sketch\" (everything, fitted) or \"rect\" (the rectangle `rect`); `ids` frames these objects with "
             "a 15 % margin instead. width 200..2000 pixels (default 1000; the height follows the shape). "
             "show_ids writes each top-level object's id next to it (to match the picture with ms_describe); "
             "show_grid draws a coordinate grid labelled in sketch units (to read off positions); the selection "
             "frames and your marks are drawn unless switched off. The text part gives width, height, the sketch "
             "rectangle covered (pixel to sketch: x = x0 + px/width*(x1-x0), y = y1 - py/height*(y1-y0)) and the "
             "revision. Read-only.",
             {"what": {"type": "string", "enum": ["view", "sketch", "rect"], "default": "view",
                       "description": "view (the user's viewport), sketch (everything) or rect"},
              "rect": dict(RECT, description="for what=\"rect\": [x0, y0, x1, y1] in sketch units"),
              "ids": dict(IDS, description="frame these objects (overrides what and rect)"),
              "width": {"type": "integer", "minimum": 200, "maximum": 2000, "default": 1000,
                        "description": "picture width in pixels"},
              "show_ids": {"type": "boolean", "default": False, "description": "write the ids of the objects"},
              "show_grid": {"type": "boolean", "default": False,
                            "description": "draw a coordinate grid labelled in sketch units"},
              "show_selection": {"type": "boolean", "default": True, "description": "draw the selection frames"},
              "show_marks": {"type": "boolean", "default": True, "description": "draw your marks"}},
             read_only=True, idempotent=True, command="picture"),
        Tool("ms_catalogue", "Elements and their parameters", "look",
             f"Level: look (the level saved in the settings; no editor needed). The elements the library draws: "
             f"{n_comp} components (beam, pinned_support, roller_support, fixed_support, force, moment, "
             f"distributed_load, dimension_arrow_pp, coordinate_system, spring, truss, ...) and {n_prim} primitives "
             f"(line, circle, arc, "
             f"polygon, text, ...). Without `names`: an index - name, English and German label, category, a "
             f"one-line summary - and the drawing conventions (about 15,000 characters). With `names`: every "
             f"parameter of those elements with kind, default, bounds and a one-sentence doc with its unit, exactly "
             f"as the \"params\" of ms_edit's add and update operations take them (about 3,000 characters per "
             f"element). Names also accept the German label or the add_/make_ function name. Read-only.",
             {"names": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 15,
                        "description": "element names, e.g. [\"beam\", \"pinned_support\", \"force\"]"},
              "category": {"type": "string", "enum": categories, "description": "only this category (index)"},
              "kind": {"type": "string", "enum": ["component", "primitive"], "description": "only this kind"}},
             read_only=True, idempotent=True, editor=False),
        Tool("ms_help", "Documentation", "look",
             "Level: look (the level saved in the settings; no editor needed). Documentation for agents and users "
             "as Markdown, at most 20,000 characters per call (the end says how to continue with `offset`). "
             "Topics: " + "; ".join(f"{k}: {v}" for k, v in HELP_TOPICS.items()) + ". The same pages are MCP "
             f"resources {URI_PREFIX}help/<topic>. Read-only.",
             {"topic": {"type": "string", "enum": list(HELP_TOPICS), "default": "workflow",
                        "description": "the page"},
              "offset": {"type": "integer", "minimum": 0, "default": 0,
                         "description": "character to start from, for long pages"}},
             read_only=True, idempotent=True, editor=False),
        Tool("ms_show", "Show the user something", "steer",
             "Level: steer. Change what the user sees, to show them something. Every part is optional; they are "
             "applied in this order: `select` (exactly these ids; [] clears; the property panel follows), `view` "
             "({\"fit\": true} the whole sketch, {\"rect\": [x0, y0, x1, y1]} or {\"ids\": [...]}, with an "
             "optional \"margin\" 0..2, default 0.15), `marks` (highlights drawn over the sketch, never exported, "
             "dismissable by the user: each {\"target\": id} frames an object, or {\"point\": [x, y]}, or "
             "{\"rect\": [x0, y0, x1, y1]}, with an optional \"text\" of at most 200 characters and \"color\"; "
             "they replace your previous marks unless add_marks is true; [] clears them), `note` (a message to the "
             "user in the Agent panel and the status bar, at most 500 characters). All ids are checked first; if "
             "one is unknown nothing changes. picture: true also returns a picture of the view afterwards. "
             "Answers what was applied, the visible rectangle and the marks as stored (with their ids). Example: "
             "{\"select\": [\"e4\"], \"view\": {\"ids\": [\"e4\"]}, \"marks\": [{\"target\": \"e4\", \"text\": "
             "\"q0 = 5 kN/m\"}], \"note\": \"I added the line load q0.\"}",
             {"select": dict(IDS, description="select exactly these objects; [] clears the selection"),
              "view": {"type": "object", "description": "{\"fit\": true}, {\"rect\": [x0, y0, x1, y1]} or "
                                                        "{\"ids\": [...]}, optional \"margin\" 0..2",
                       "properties": {"fit": {"type": "boolean"}, "rect": RECT, "ids": IDS,
                                      "margin": {"type": "number", "minimum": 0, "maximum": 2}},
                       "additionalProperties": False},
              "marks": {"type": "array", "maxItems": 50,
                        "description": "marks to show; [] clears them",
                        "items": {"type": "object", "additionalProperties": False,
                                  "properties": {"target": {"type": "string", "pattern": "^e[0-9]+$"},
                                                 "point": {"type": "array", "items": {"type": "number"},
                                                           "minItems": 2, "maxItems": 2},
                                                 "rect": RECT, "text": {"type": "string", "maxLength": 200},
                                                 "color": {"type": "string", "maxLength": 30},
                                                 "id": {"type": "string", "maxLength": 40}}}},
              "add_marks": {"type": "boolean", "default": False,
                            "description": "keep your earlier marks and add these"},
              "note": {"type": "string", "minLength": 1, "maxLength": 500, "description": "a message to the user"},
              "picture": {"type": "boolean", "default": False,
                          "description": "also return a picture of the view afterwards"}},
             idempotent=False, command="show"),
        Tool("ms_edit", "Edit the sketch", "edit",
             "Level: edit. Change the sketch: `operations` (1 to 500) are applied in order as ONE undo step "
             "labelled \"Agent: <label>\", which the user sees in the Edit menu and the Agent panel and can undo. "
             "All or nothing: if any operation fails, nothing changes and every failing operation is listed with "
             "its index (from 0) and the reason. `revision` must be the revision you last read; if the sketch "
             "changed since, nothing is applied and the answer gives the current revision and what changed. "
             "Operations (all keys: ms_help topic operations): "
             "{\"op\": \"add\", \"type\": \"beam\", \"params\": {\"ax\": 0, \"ay\": 0, \"bx\": 180, \"by\": 0, "
             "\"scale_factor\": 30}, \"ref\": \"b\"} (params as ms_catalogue lists them; \"ref\" lets later "
             "operations of the same batch name the new object \"@b\"); "
             "{\"op\": \"update\", \"id\": \"e3\", \"params\": {\"angle_deg\": 90}}; "
             "{\"op\": \"remove\", \"ids\": [\"e3\"]}; {\"op\": \"move\", \"ids\": [...], \"dx\": 10, \"dy\": 0}; "
             "{\"op\": \"rotate\", \"ids\": [...], \"angle_deg\": 90, \"cx\": 0, \"cy\": 0}; "
             "{\"op\": \"scale\", \"ids\": [...], \"factor\": 1.5} (about \"cx\", \"cy\"; keeps proportions); "
             "{\"op\": \"duplicate\", \"ids\": [...], \"dx\": 30, \"dy\": 0}; "
             "{\"op\": \"reorder\", \"ids\": [...], \"to\": \"front\"}; {\"op\": \"group\", \"ids\": [...], "
             "\"name\": \"...\"}; {\"op\": \"ungroup\", \"id\": \"e9\"}; {\"op\": \"rename\", \"id\": \"e3\", "
             "\"name\": \"F1\"}; {\"op\": \"set_sketch\", \"name\": \"...\"}. Sketch units, y up, angles in "
             "degrees counter-clockwise. The answer has the new revision, the ids created per operation, the "
             "added, changed and removed ids and the new state of the added and changed objects; `picture` adds "
             "a picture of the result.",
             {"revision": REVISION,
              "operations": {"type": "array", "minItems": 1, "maxItems": 500,
                             "description": "the operations, applied in order as one step",
                             "items": {"type": "object", "required": ["op"],
                                       "properties": {"op": {"type": "string", "enum": OPS}}}},
              "label": LABEL, "picture": PICTURE_AFTER},
             required=("revision", "operations", "label"), destructive=True, command="edit"),
        Tool("ms_run_script", "Run Python against the sketch", "edit",
             "Level: edit. Run Python code against the open sketch; on success its result replaces the sketch as "
             "ONE undo step \"Agent: <label>\" (objects that survive keep their ids; on any error nothing "
             "changes). The code sees the whole library API (as after `from MechanicsSketches import *`), math, "
             "`sketch` (a working copy of the sketch dict with ids) and `doc` (a SketchDocument on that copy: "
             "doc.find(type=\"force\"), doc.update(\"e7\", {...}), doc.add(\"hinge\", {...}), doc.get(\"e3\")); "
             "add_*(sketch, ...) calls add objects; render() and save_sketch() calls are ignored. Use it for loops "
             "and computed geometry (trusses, rows of loads); for a few objects ms_edit is clearer. print() output "
             "comes back (at most 20,000 characters). The editor window is frozen while the code runs; a script still "
             "running after 30 s is stopped (nothing changes). WARNING: the code runs inside the user's editor process "
             "with the user's rights; it is NOT a sandbox (it could read, change or delete files). Send only code that "
             "does what the user asked. `revision` and `label` as in ms_edit. Example: "
             "\"for i in range(5): add_force(sketch, cx=30*i, cy=0, scale_factor=30, annotation=f'$F_{i+1}$')\"",
             {"code": {"type": "string", "minLength": 1, "maxLength": 200_000, "description": "Python source"},
              "revision": REVISION, "label": LABEL, "picture": PICTURE_AFTER},
             required=("code", "revision", "label"), destructive=True, command="script"),
        Tool("ms_undo", "Undo your last step", "edit",
             "Level: edit. Undo your own last step (redo: true redoes your own last undone step). Only steps made "
             "by an agent are taken: if the user's step is on top of the history, nothing is done and the answer "
             "names that step - then ask the user, or reverse your change with ms_edit. Optional `revision` (as "
             "last read) makes sure nothing else happened in between. Answers the new revision and the ids added, "
             "changed or removed.",
             {"redo": {"type": "boolean", "default": False, "description": "redo instead of undo"},
              "revision": dict(REVISION, description="optional: the revision you last read")},
             destructive=True, command="undo"),
        Tool("ms_save", "Save the sketch", "edit",
             "Level: edit. Save the sketch like File > Save: without `path` to its file (refused if it was never "
             "saved: then give a path), with `path` like Save As (absolute path ending in .msketch, or .json; "
             "without an extension .msketch is added; an existing file is replaced). Never opens a dialog. "
             "Answers the path written.",
             {"path": {"type": "string", "minLength": 3,
                       "description": "absolute path, e.g. C:\\Users\\name\\Documents\\beam.msketch"}},
             destructive=True, idempotent=True, command="save"),
        Tool("ms_export", "Export as PDF, SVG or PNG", "edit",
             "Level: edit. Export the sketch like File > Export, without selection frames, grid or marks: `path` "
             "is absolute and ends in .pdf or .svg (vector graphics) or .png or .jpg (raster at `dpi`, 30 to "
             "1200, default 300); an existing file is replaced. Answers the path and the size in bytes. To look at "
             "the sketch yourself use ms_picture.",
             {"path": {"type": "string", "minLength": 3,
                       "description": "absolute path ending in .pdf, .svg, .png or .jpg"},
              "dpi": {"type": "integer", "minimum": 30, "maximum": 1200, "default": 300,
                      "description": "resolution of .png and .jpg"}},
             required=("path",), destructive=True, idempotent=True, command="export"),
        Tool("ms_open", "Open a file or start a new sketch", "edit",
             "Level: edit. Open a sketch file in the editor (`path`: absolute, .msketch or .json) or start an "
             "empty sketch (`new`: true, optional `name`). Refused when the current sketch has unsaved changes: "
             "save it first (ms_save) or ask the user to save or discard them. Replaces the window's sketch and "
             "its undo history; ids of the old sketch are no longer valid. Answers the new revision, the objects "
             "and, for an old file, what was repaired while loading.",
             {"path": {"type": "string", "minLength": 3, "description": "absolute path of a .msketch or .json file"},
              "new": {"type": "boolean", "default": False, "description": "start an empty sketch instead"},
              "name": {"type": "string", "maxLength": 100, "description": "name of the new sketch"}},
             destructive=True, command="open"),
        Tool("ms_start_editor", "Start the editor", "any but off",
             "Level: any but off (the level saved in the settings; no editor needed). Start the MechanicsSketches "
             "editor window of this installation, optionally with a sketch file (`path`, absolute), and wait until "
             "it is ready for agents (`wait_seconds`, 5 to 120, default 40). Use it when ms_status finds no "
             "editor and the user wants to work in the window; several editors may run at once. Answers the new "
             "editor's pid and state.",
             {"path": {"type": "string", "minLength": 3, "description": "absolute path of a sketch to open"},
              "wait_seconds": {"type": "integer", "minimum": 5, "maximum": 120, "default": 40,
                               "description": "how long to wait for the window to be ready"}},
             editor=False),
        Tool("ms_render", "Draw without an editor", "look/edit",
             "Level: look to draw a sketch file into a picture; edit when it runs a script or writes a file (the "
             "level saved in the settings; no editor needed). Draws a sketch without any editor window, in a "
             "separate process with the editor's renderer, from `script` (Python code that builds a sketch with "
             "the library, e.g. sketch = create_sketch(\"Beam\"); add_beam(sketch, 0, 0, 180, 0, "
             "scale_factor=30); the sketch of the last render() call, else the variable `sketch`, is drawn, and "
             "render() itself writes nothing) or from `file` (absolute path of a .msketch or .json sketch). "
             "Returns a PNG picture (`picture`, default true; `width` 200 to 2000 pixels) and/or writes `output` "
             "(absolute path ending in .pdf, .svg, .png or .jpg; `dpi` 30 to 1200 for raster files; an existing "
             "file is replaced). A script runs with the user's rights (not a sandbox). Takes a few seconds "
             "(`timeout_seconds` 10 to 300, default 90).",
             {"script": {"type": "string", "minLength": 1, "maxLength": 200_000,
                         "description": "Python code that builds a sketch"},
              "file": {"type": "string", "minLength": 3, "description": "absolute path of a .msketch/.json file"},
              "output": {"type": "string", "minLength": 3,
                         "description": "absolute path of a .pdf, .svg, .png or .jpg to write"},
              "picture": {"type": "boolean", "default": True, "description": "return a picture"},
              "width": {"type": "integer", "minimum": 200, "maximum": 2000, "default": 1000,
                        "description": "picture width in pixels"},
              "dpi": {"type": "integer", "minimum": 30, "maximum": 1200, "default": 300,
                      "description": "resolution of a .png/.jpg output"},
              "timeout_seconds": {"type": "integer", "minimum": 10, "maximum": 300, "default": 90,
                                  "description": "give up after this many seconds"}},
             destructive=True, idempotent=True, editor=False),
    ]


#: Level of each tool that the bridge checks (the others check the saved level here).
TOOL_LEVEL = {"ms_status": "any", "ms_describe": "look", "ms_picture": "look", "ms_catalogue": "look",
              "ms_help": "look", "ms_show": "steer", "ms_edit": "edit", "ms_run_script": "edit", "ms_undo": "edit",
              "ms_save": "edit", "ms_export": "edit", "ms_open": "edit", "ms_start_editor": "look",
              "ms_render": "look"}


def tools_at(level):
    """The tools a level allows (ms_render: drawing files; scripts and outputs need edit)."""
    if level == "off":
        return ["ms_status"]
    return [t for t, lv in TOOL_LEVEL.items() if lv == "any" or level_allows(level, lv)]


# ===================================================================================== editors
class EditorGone(Exception):
    """The editor cannot be reached (any more). ``stale``: nobody listens at its address at all (the discovery
    file belongs to an ended editor whose pid another process has taken over)."""

    def __init__(self, message, stale=False):
        super().__init__(message)
        self.stale = stale


class Link:
    """The connection to one editor's bridge; reconnects once when it finds the connection closed."""

    def __init__(self, record, agent):
        self.record = record
        self.agent = agent
        self.conn = None
        self.hello = None
        self.lock = threading.Lock()
        self.ids = itertools.count(1)

    @property
    def pid(self):
        return self.record["pid"]

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:  # noqa: BLE001
                pass
        self.conn = None

    def _connect(self):
        try:
            conn = common.connect(self.record["address"])
        except FileNotFoundError as exc:
            raise EditorGone(f"cannot connect to the editor (pid {self.pid}): {exc}", stale=True) from None
        except (OSError, ValueError) as exc:
            raise EditorGone(f"cannot connect to the editor (pid {self.pid}): {exc}") from None
        try:
            common.handshake_client(conn, self.record["token"], CONNECT_TIMEOUT)
            n = next(self.ids)
            common.send(conn, {"id": n, "cmd": "hello",
                               "args": {"agent": self.agent(), "pid": os.getpid(), "version": __version__,
                                        "protocol": common.PROTOCOL}})
            reply = common.recv(conn, CONNECT_TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            raise EditorGone(f"the editor (pid {self.pid}) did not accept the connection: "
                             f"{type(exc).__name__}: {exc}") from None
        self.conn = conn
        self.hello = reply.get("answer") or {}

    def request(self, cmd, args, timeout=REQUEST_TIMEOUT):
        """Send one command and return the bridge's answer (a dict). Raises EditorGone."""
        with self.lock:
            for attempt in (1, 2):
                if self.conn is None:
                    self._connect()
                n = next(self.ids)
                try:
                    common.send(self.conn, {"id": n, "cmd": cmd, "args": args})
                except (OSError, EOFError, ValueError) as exc:
                    self.close()                    # not delivered: an old connection; try a new one once
                    if attempt == 2:
                        raise EditorGone(f"the editor (pid {self.pid}) does not answer: {exc}") from None
                    continue
                try:
                    while True:
                        msg = common.recv(self.conn, timeout)
                        if msg.get("id") == n:
                            answer = msg.get("answer")
                            if not isinstance(answer, dict):
                                raise common.ProtocolError("answer without a result")
                            return answer
                except TimeoutError:
                    self.close()
                    raise EditorGone(f"the editor (pid {self.pid}) did not answer within {timeout:g} s; it may "
                                     "be busy. Check with ms_status.") from None
                except (OSError, EOFError, common.ProtocolError) as exc:
                    self.close()
                    raise EditorGone(f"the editor (pid {self.pid}) closed the connection during the request "
                                     f"({type(exc).__name__}); it may have been closed. Check with ms_status "
                                     "whether the request took effect.") from None
        raise EditorGone("unreachable")  # pragma: no cover


# ===================================================================================== core
class Core:
    """The tools as plain Python: ``call(name, arguments) -> Answer``. Thread-safe."""

    def __init__(self):
        self.tools = _tools()
        self.by_name = {t.name: t for t in self.tools}
        self.client = "MCP client"
        self._links = {}
        self._lock = threading.Lock()
        self._started = []                  # editor processes this server started (kept so Popen does not warn)
        self._validators = {}

    # -- plumbing -------------------------------------------------------------------------------
    def set_client(self, name):
        if name:
            self.client = str(name)[:80]

    def close(self):
        with self._lock:
            links, self._links = list(self._links.values()), {}
        for link in links:
            link.close()

    def _link(self, record):
        with self._lock:
            link = self._links.get(record["pid"])
            if link is None or link.record.get("token") != record.get("token"):
                if link is not None:
                    link.close()
                link = Link(record, lambda: self.client)
                self._links[record["pid"]] = link
            return link

    def _forget(self, pid):
        with self._lock:
            link = self._links.pop(pid, None)
        if link is not None:
            link.close()

    def _validate(self, tool, args):
        """Every way the arguments miss the tool's schema (empty list: fine)."""
        try:
            import jsonschema
        except ImportError:                 # pragma: no cover - the MCP SDK depends on jsonschema
            props = tool.schema["properties"]
            probs = [f"unknown argument {k!r}" for k in args if k not in props]
            probs += [f"missing argument {k!r}" for k in tool.schema["required"] if k not in args]
            return probs
        v = self._validators.get(tool.name)
        if v is None:
            cls = jsonschema.validators.validator_for(tool.schema)
            v = self._validators[tool.name] = cls(tool.schema)
        out = []
        for e in sorted(v.iter_errors(args), key=lambda e: list(e.absolute_path)):
            where = "/".join(str(p) for p in e.absolute_path) or "arguments"
            out.append(f"{where}: {e.message}")
        return out

    def call(self, name, args):
        """Carry out one tool call; never raises."""
        tool = self.by_name.get(name)
        if tool is None:
            return _error(f"unknown tool {name!r}; the tools are {', '.join(self.by_name)}")
        args = dict(args or {})
        problems = self._validate(tool, args)
        if problems:
            return _error("The arguments do not fit the tool, nothing was done: " + "; ".join(problems[:20]),
                          problems=problems[:20])
        try:
            if tool.editor and tool.command:
                return self._editor_tool(tool, args)
            return getattr(self, "_t_" + tool.name[3:])(args)
        except Exception as exc:  # noqa: BLE001 - the agent gets the reason, the server keeps running
            log.exception("tool %s failed", name)
            return _error(f"internal error of the MCP server: {type(exc).__name__}: {exc}")

    # -- level -------------------------------------------------------------------------------------
    @staticmethod
    def _saved_level_refusal(needed, what):
        level = common.load_level()
        if level == "off":
            return Answer({"done": False, "refused": True, "needs": needed, "level": "off",
                           "message": "The user has switched agents off (saved level off). Nothing was done. Only "
                                      "the user can change the level, in the editor's Agent panel."})
        if needed and not level_allows(level, needed):
            return Answer({"done": False, "refused": True, "needs": needed, "level": level,
                           "message": f"Refused: {what} needs the agent level \"{needed}\"; the level saved in the "
                                      f"settings is \"{level}\". Nothing was done. Only the user can change it, in "
                                      "the editor's Agent panel. Ask the user whether this step is wanted."})
        return None

    # -- editors -----------------------------------------------------------------------------------
    @staticmethod
    def _not_running():
        level = common.load_level()
        if level == "off":
            msg = ("No MechanicsSketches editor is running, and the user has switched agents off (saved level off).")
        else:
            msg = ("No MechanicsSketches editor is running. Start one with ms_start_editor (opens a window, "
                   "optionally with a file), or ask the user to start it (MechanicsSketches in the Start menu, or "
                   "python -m MechanicsSketches.app). Without a window, ms_render draws a script or a sketch file.")
        return Answer({"done": False, "app_running": False, "level_saved": level, "message": msg})

    @staticmethod
    def _editor_list(editors):
        return [{"editor": e["pid"], "file": e.get("file"), "started": e.get("started_text")} for e in editors]

    def _choose(self, args):
        """(record, None) of the editor to use, or (None, Answer) when there is none or a choice is needed."""
        editors = common.list_editors()
        sel = args.pop("editor", None)
        if not editors:
            return None, self._not_running()
        if sel is None:
            if len(editors) > 1:
                pids = ", ".join(str(e["pid"]) for e in editors)
                return None, Answer({"done": False, "choose_editor": True, "editors": self._editor_list(editors),
                                     "message": f"{len(editors)} editors are running; call again with editor set "
                                                f"to one of {pids} (ms_status shows what each one holds)."})
            return editors[0], None
        for e in editors:
            if e["pid"] == sel:
                return e, None
        pids = ", ".join(str(e["pid"]) for e in editors)
        return None, _error(f"no editor with pid {sel} is running; running: {pids}. ms_status lists them.",
                            editors=self._editor_list(editors))

    def _request(self, record, cmd, args):
        """The bridge's answer as a dict, or an Answer for an editor that cannot be reached."""
        link = self._link(record)
        try:
            return link.request(cmd, args)
        except EditorGone as exc:
            self._forget(record["pid"])
            if exc.stale or not common.pid_alive(record["pid"]):
                common.remove_discovery(record["pid"])
                if not common.list_editors():
                    answer = self._not_running()
                else:
                    answer = _error(f"The editor (pid {record['pid']}) has been closed. ms_status lists the "
                                    "editors running now.")
                answer.data["stale"] = True
                return answer
            return _error(str(exc))

    def _editor_tool(self, tool, args):
        record, answer = self._choose(args)
        if answer is not None:
            return answer
        picture_after = args.pop("picture", None)
        reply = self._request(record, tool.command, args)
        if isinstance(reply, Answer):
            return reply
        reply = dict(reply)
        reply.setdefault("editor", record["pid"])
        images, texts = [], []
        if tool.command == "picture" and reply.get("png_base64"):
            images.append(reply.pop("png_base64"))
        if tool.command == "describe" and "python" in reply:
            texts.append(reply.pop("python"))
            reply["python"] = "(the script follows as the next text block)"
        want = {"none": None, None: None, False: None, True: "view"}.get(picture_after, picture_after)
        if want and reply.get("done"):
            pic = self._request(record, "picture", {"what": want, "width": 1000})
            if isinstance(pic, dict) and pic.get("png_base64"):
                images.append(pic.pop("png_base64"))
                reply["picture"] = {k: pic.get(k) for k in ("width", "height", "rect")}
            else:
                reply["picture"] = {"error": (pic.data if isinstance(pic, Answer) else pic).get("message")}
        failed = not reply.get("done") and not reply.get("refused") and not reply.get("not_yours")
        return Answer(reply, images, texts, error=failed and bool(reply.get("error") or reply.get("problems")
                                                                   or reply.get("conflict")))

    # -- the tools without a bridge command ----------------------------------------------------------
    def _t_status(self, args):
        editors = common.list_editors()
        level = common.load_level()
        base = {"version": __version__, "level_saved": level, "data_folder": app_data_dir()}
        if not editors:
            out = self._not_running().data
            out.update(base)
            out["done"] = True
            out["tools_now"] = tools_at(level) if level == "off" else \
                [t for t in tools_at(level) if t in ("ms_status", "ms_catalogue", "ms_help", "ms_start_editor",
                                                     "ms_render")]
            return Answer(out)
        sel = args.get("editor")
        if sel is not None and all(e["pid"] != sel for e in editors):
            return _error(f"no editor with pid {sel} is running; running: "
                          f"{', '.join(str(e['pid']) for e in editors)}", editors=self._editor_list(editors))
        chosen = [e for e in editors if sel is None or e["pid"] == sel]
        states = []
        for e in chosen:
            reply = self._request(e, "status", {})
            if isinstance(reply, Answer):
                if not reply.data.get("stale"):            # an editor that has ended is not listed
                    states.append({"editor": e["pid"], "error": reply.data.get("message")})
                continue
            reply = dict(reply)
            reply.setdefault("editor", e["pid"])
            lv = reply.get("level")
            if lv in LEVELS:
                reply["tools_now"] = tools_at(lv)
            states.append(reply)
        if not states:                                     # every discovery file was stale
            return self._t_status(args) if common.list_editors() != editors else Answer(
                dict(self._not_running().data, **base, done=True))
        out = dict(base, done=True, app_running=True, editors=states)
        if len(editors) > 1 and sel is None:
            out["message"] = (f"{len(editors)} editors are running (pids "
                              f"{', '.join(str(e['pid']) for e in editors)}); tools that work in an editor need "
                              "editor=<pid>.")
        else:
            out["message"] = states[0].get("message") or states[0].get("error")
        return Answer(out)

    def _t_catalogue(self, args):
        from . import registry
        refused = self._saved_level_refusal("look", "reading the catalogue")
        if refused:
            return refused
        names = args.get("names")
        try:
            data = registry.catalogue(names=names, kind=args.get("kind"), summary_only=not names)
        except (KeyError, ValueError) as exc:
            text = str(exc.args[0]) if exc.args else str(exc)
            return _error(f"{text}. ms_catalogue without names lists every element.")
        if args.get("category"):
            data["elements"] = [e for e in data["elements"] if e.get("category") == args["category"]]
        if not names:
            data["how"] = ("This is the index. Call ms_catalogue with names (up to 15) for the parameters of "
                           "elements; they go into ms_edit as {\"op\": \"add\", \"type\": <name>, \"params\": {...}}.")
        data["done"] = True
        return Answer(data)

    def _t_help(self, args):
        refused = self._saved_level_refusal("look", "reading the documentation")
        if refused:
            return refused
        topic = args.get("topic", "workflow")
        text = help_page(topic)
        offset = int(args.get("offset", 0))
        part = text[offset:offset + DOC_CHARS]
        if not part and offset:
            return _error(f"offset {offset} is past the end of the page ({len(text):,} characters)")
        end = offset + len(part)
        if end < len(text):
            part += (f"\n\n[characters {offset:,}-{end:,} of {len(text):,}; ms_help(topic=\"{topic}\", "
                     f"offset={end}) continues]")
        return Answer(None, texts=[part])

    def _t_start_editor(self, args):
        refused = self._saved_level_refusal(None, "starting the editor")
        if refused:
            return refused
        path = args.get("path")
        if path is not None:
            path = os.path.expanduser(path)
            if not os.path.isabs(path):
                return _error(f"path must be absolute, got {args['path']!r}")
            if not os.path.isfile(path):
                return _error(f"no such file: {path}")
            if os.path.splitext(path)[1].lower() not in (".msketch", ".json"):
                return _error("path must be a .msketch or .json sketch file")
        wait = int(args.get("wait_seconds", 40))
        before = {e["pid"] for e in common.list_editors()}
        # An editor this server started for the same file that is still starting (its first
        # call gave up waiting): wait for that one instead of opening a second window.
        for old, old_path in list(self._started):
            if (old.poll() is None and old_path == path and old.pid not in before
                    and not os.path.exists(common.discovery_path(old.pid))):
                return self._wait_for_editor(old, before - {old.pid}, wait, None,
                                             note="An editor started before is still starting; waited for it. ")
        argv, env = common.editor_command(path)
        logs = os.path.join(app_data_dir(), "logs")
        os.makedirs(logs, exist_ok=True)
        log_path = os.path.join(logs, time.strftime("editor-%Y%m%d-%H%M%S.log"))
        cwd = os.path.dirname(path) if path else os.path.expanduser("~")
        kw = {}
        if sys.platform == "win32":
            # own process group; breakaway from the client's job, so that closing the client keeps the window
            kw["creationflags"] = 0x00000200 | 0x01000000      # CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB
        else:
            kw["start_new_session"] = True
        with open(log_path, "ab") as log_file:
            try:
                proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log_file, stderr=log_file, cwd=cwd,
                                        env=env, close_fds=True, **kw)
            except OSError:
                if sys.platform != "win32":
                    raise
                kw["creationflags"] = 0x00000200                # the job does not allow breakaway
                proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log_file, stderr=log_file, cwd=cwd,
                                        env=env, close_fds=True, **kw)
        self._started.append((proc, path))
        log.info("started the editor: pid %d, %s", proc.pid, subprocess.list2cmdline(argv))
        return self._wait_for_editor(proc, before, wait, log_path)

    def _wait_for_editor(self, proc, before, wait, log_path, note=""):
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            new = [e for e in common.list_editors(clean=False) if e["pid"] not in before]
            mine = [e for e in new if e["pid"] == proc.pid] or new
            if mine:
                reply = self._request(mine[0], "status", {})
                data = reply.data if isinstance(reply, Answer) else dict(reply)
                data["started"] = True
                data["editor"] = mine[0]["pid"]
                data["message"] = (f"{note}Started the editor (pid {mine[0]['pid']}); it is ready. "
                                   + str(data.get("message") or ""))
                return Answer(data)
            code = proc.poll()
            if code is not None and not new:
                return _error(f"the editor exited at once with code {code}. Its output: "
                              f"{_tail(log_path) if log_path else '(see its log in the logs folder)'}", log=log_path)
            time.sleep(0.25)
        return Answer({"done": False, "started": True, "editor_pid": proc.pid, "log": log_path,
                       "message": f"Started the editor (pid {proc.pid}), but it was not ready for agents within "
                                  f"{wait} s. It may still be starting: call ms_start_editor again with the same "
                                  f"path to wait for it (no second window is opened), or check ms_status. "
                                  f"Its output so far: {(_tail(log_path) if log_path else '') or '(none)'}"})

    def _t_render(self, args):
        script, file, output = args.get("script"), args.get("file"), args.get("output")
        want_picture = bool(args.get("picture", True))
        if (script is None) == (file is None):
            return _error("give exactly one of script (Python code) or file (a sketch file)")
        if not want_picture and not output:
            return _error("nothing to do: set picture true or give output")
        needed = "edit" if (script is not None or output) else "look"
        refused = self._saved_level_refusal(needed, "running a script or writing a file" if needed == "edit"
                                            else "drawing a sketch file")
        if refused:
            return refused
        job = {"picture": None, "outputs": []}
        if file is not None:
            file = os.path.expanduser(file)
            if not os.path.isabs(file) or not os.path.isfile(file):
                return _error(f"file must be the absolute path of an existing sketch file, got {args['file']!r}")
            job["file"] = file
        else:
            job["script"] = script
        if output:
            output = os.path.expanduser(output)
            ext = os.path.splitext(output)[1].lower()
            if not os.path.isabs(output):
                return _error(f"output must be an absolute path, got {args['output']!r}")
            if ext not in (".pdf", ".svg", ".png", ".jpg", ".jpeg"):
                return _error("output must end in .pdf, .svg, .png or .jpg")
            if not os.path.isdir(os.path.dirname(output)):
                return _error(f"the folder {os.path.dirname(output)} does not exist")
            job["outputs"].append({"path": output, "dpi": int(args.get("dpi", 300))})
        timeout = int(args.get("timeout_seconds", 90))
        with tempfile.TemporaryDirectory(prefix="ms-render-", ignore_cleanup_errors=True) as tmp:
            if want_picture:
                job["picture"] = {"path": os.path.join(tmp, "picture.png"), "width": int(args.get("width", 1000))}
            job["result"] = os.path.join(tmp, "result.json")
            job_path = os.path.join(tmp, "job.json")
            with open(job_path, "w", encoding="utf-8") as f:
                json.dump(job, f)
            argv, env = common.python_command("MechanicsSketches.mcp_render")
            env["QT_QPA_PLATFORM"] = "offscreen"
            kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}   # CREATE_NO_WINDOW
            t0 = time.monotonic()
            try:
                proc = subprocess.run(argv + [job_path], stdin=subprocess.DEVNULL, capture_output=True, cwd=tempfile.gettempdir(),
                                      env=env, timeout=timeout, **kw)
            except subprocess.TimeoutExpired:
                return _error(f"drawing took longer than {timeout} s and was stopped; simplify the script or raise "
                              "timeout_seconds")
            result = common.read_json(job["result"])
            if result is None:
                err = (proc.stderr or b"").decode("utf-8", "replace")[-3000:]
                return _error(f"the drawing process failed (exit code {proc.returncode}): {err.strip() or '(no output)'}")
            if not result.get("ok"):
                result.update(done=False, message=f"Not drawn: {result.get('error')}")
                result.pop("ok", None)
                return Answer(result, error=True)
            images = []
            if want_picture and os.path.isfile(job["picture"]["path"]):
                with open(job["picture"]["path"], "rb") as f:
                    images.append(base64.b64encode(f.read()).decode("ascii"))
            result.pop("ok", None)
            result["done"] = True
            result["seconds"] = round(time.monotonic() - t0, 2)
            what = []
            if images:
                what.append(f"a picture of {result.get('picture', {}).get('width')} x "
                            f"{result.get('picture', {}).get('height')} px")
            what += [f"{o['path']} ({o['bytes']:,} bytes)" for o in result.get("outputs", [])]
            result["message"] = f"Drew {result.get('objects')} objects: " + ", ".join(what) + "."
            return Answer(result, images)


def _tail(path, chars=1500):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return ""
    return data[-chars:].decode("utf-8", "replace").strip()


# ===================================================================================== help pages
WORKFLOW = """\
# Working with the MechanicsSketches editor through MCP

## The loop
1. **Look.** `ms_status` - which editors run, the file, the revision, the objects (id, type, name), the selection,
   the visible rectangle, your level. `ms_picture` shows the sketch as the user sees it (`what: "sketch"` for
   everything, `show_ids: true` to match the picture with ids, `show_grid: true` to read off coordinates).
2. **Understand.** `ms_describe` gives each object's parameters (only those that differ from the defaults);
   `ms_describe(format="python")` the whole sketch as a short script. `ms_catalogue()` lists the element types,
   `ms_catalogue(names=[...])` their parameters with units and defaults.
3. **Change.** `ms_edit(revision, operations, label)` - JSON operations, one undo step "Agent: <label>", all or
   nothing. `ms_run_script(code, revision, label)` for loops and computed geometry. Give the revision you read; if
   the user changed the sketch meanwhile, nothing happens and the answer tells you the new revision.
4. **Check.** `ms_picture` again (or `picture: "sketch"` on the edit itself): overlaps, label positions, sizes.
   Fix what is wrong with another edit, or take your step back with `ms_undo`.
5. **Show.** `ms_show` - select what you made, zoom to it, put marks with short texts on it, and leave a note
   that tells the user what you did and what to check.

## Conventions
- Sketch units; x to the right, **y up**. Angles in degrees, counter-clockwise. A force with `angle_deg` 0 points
  down (onto a horizontal beam); supports with angle 0 sit below a horizontal beam.
- Scale: S = 30 works well. A beam from (0, 0) to (L*S, 0) with L = 6..12 and `scale_factor` S; supports and
  forces with `scale_factor` S; moments with 0.7*S and `fontsize_scale` 1.4; dimension arrows
  (`dimension_arrow_pp`) 2.8*S below the beam with `scale_factor` 0.5*S and `fontsize_scale` 2 (a second row at
  4.5*S); a coordinate system at the lower left. Space forces at least 3*S apart.
- Loads on a beam: `force`, `moment` and `distributed_load` take their point ON the beam axis (`cy` = the
  beam's y); with `tip_at_surface` false (the default) the arrow tips stop 0.5*scale_factor short of that point,
  just above a beam drawn with the same scale_factor. Do not put them on the beam's top edge: they would float.
- A uniform load on a beam: `distributed_load` with `cx` = middle of the span, `cy` = the beam axis, `length` =
  the span, `distribution` -0.5 (negative: arrows towards the beam).
- `scale_factor` is the symbol size for most elements, but the line width for a truss member (`truss`,
  0.06*S..0.1*S) and the size of a hinge circle (0.3*S..0.4*S). Read `ms_catalogue(names=[...])` first.
- A support's label sits left of the support; for the right-hand support of a beam, `offsetx` = 3.3*S moves it
  to the right.
- Labels are LaTeX: `"annotation": "$F_1$"`, `"$q_0$"`, `"$M_A$"`. A label that collides with a symbol moves with
  `offsetx`/`offsety` (sketch units).
- Ids (`"e7"`) are stable while the object exists; they are never reused. Children of a component (the lines of a
  support) have no ids: change the component's parameters instead.

## Levels
The user sets in the editor's Agent panel what you may do: **off** (nothing), **look** (read, pictures), **steer**
(also selection, view, marks, notes), **edit** (also change, scripts, save, export, open). A refused call changes
nothing and says which level it needs; tell the user and let them decide - do not try another way around it.

## Several editors, no editor
With several editors running, give `editor=<pid>` (from `ms_status`). With none, `ms_start_editor` opens one,
and `ms_render` draws a script or a file without a window (picture and/or PDF/SVG/PNG).

## Good manners
- Prefer small, named steps the user can follow in the undo history ("Lager ergänzt", "Maße korrigiert").
- Do not save, export or open files unless the user asked for it.
- After a change, point the user at it (`ms_show` with a mark and a note) instead of only describing it.
"""

OPERATIONS = """\
# The operations of ms_edit

`ms_edit(revision, operations, label)` applies a list of operations in order as ONE undo step
"Agent: <label>". All or nothing: if one fails, nothing changes and the answer lists every failing operation
with its index (counted from 0). Coordinates in sketch units (y up), angles in degrees counter-clockwise.

| op | keys | creates |
|---|---|---|
| add | `type` + `params` (+ `name`, `index`, `parent`, `ref`) | 1 id |
| add | `object` (a whole object dict, e.g. from a file) | ids |
| update | `id`, `params` and/or `name` | - |
| remove | `ids` | - |
| move | `ids`, `dx`, `dy` | - |
| rotate | `ids`, `angle_deg`, optional `cx`, `cy` (default: centre of their bounding box) | - |
| scale | `ids`, `factor` (> 0), optional `cx`, `cy` (fixed point; default: centre of their bounding box) | - |
| duplicate | `ids`, `dx`, `dy` (+ `ref` for the first copy) | ids |
| reorder | `ids`, `to`: "front", "back", "up", "down" or an index | - |
| group | `ids`, `name` (+ `ref`) | 1 id |
| ungroup | `id`, `explode` (true turns a component into plain primitives) | child ids |
| rename | `id`, `name` | - |
| set_sketch | `name` and/or `parameters` | - |
| replace | `sketch` (a whole sketch dict; ids that still exist are kept) | - |

`params` are the element's parameters as `ms_catalogue(names=[type])` lists them; unknown names and values out
of range are refused with a suggestion ("unknown parameter 'cX' (did you mean 'cx'?)"). `update` changes only
the parameters given.

`scale` makes objects larger or smaller in proportion: positions, lengths, text heights and line widths. Elements
stay elements; their `scale_factor` and every parameter in sketch units (coordinates, `length`, `radius`, `fontsize`,
label offsets ...) are multiplied, angles, counts and values in units of scale_factor (`arrow_length`, `width` of a
spring ...) stay. Give `cx`, `cy` to keep a point where it is, e.g. the hinge of a support. To change one size
only, `update` that parameter; to enlarge only the symbol of a beam, `update` its `scale_factor`.

**References inside a batch.** `"ref": "b"` on an add, duplicate or group lets later operations of the same batch
name the new object `"@b"`:

```json
[{"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0, "bx": 240, "by": 0, "scale_factor": 30}, "ref": "beam"},
 {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0, "scale_factor": 30}, "ref": "A"},
 {"op": "add", "type": "roller_support", "params": {"cx": 240, "cy": 0, "scale_factor": 30}, "ref": "B"},
 {"op": "group", "ids": ["@beam", "@A", "@B"], "name": "Träger"}]
```

**Example: a simply supported beam with a uniform load and dimensions** (S = 30, L = 8*S = 240):

```json
[{"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0, "bx": 240, "by": 0, "scale_factor": 30}},
 {"op": "add", "type": "pinned_support", "params": {"cx": 0, "cy": 0, "scale_factor": 30, "annotation": "$A$"}},
 {"op": "add", "type": "roller_support", "params": {"cx": 240, "cy": 0, "scale_factor": 30, "annotation": "$B$",
                                                     "offsetx": 100}},
 {"op": "add", "type": "distributed_load", "params": {"cx": 120, "cy": 0, "length": 240, "scale_factor": 30,
                                                       "distribution": -0.5, "annotation": "$q_0$"}},
 {"op": "add", "type": "dimension_arrow_pp", "params": {"ax": 0, "ay": -84, "bx": 240, "by": -84,
                                                         "scale_factor": 15, "fontsize_scale": 2, "annotation": "$l$"}}]
```

The distributed load is placed by the middle of its span (`cx`, `cy`) and its `length`; `cy` = 0 is the beam
axis - the arrows stop by themselves just above the beam (`tip_at_surface` false), as a force's arrow does; a load
on the beam's top edge (`cy` = 12) would float 15 units above it. `distribution` -0.5 draws a uniform load with the
arrows pointing towards the beam (positive values point away from it; a list or a formula in t gives a varying
load). A label that collides with a symbol moves with `offsetx`/`offsety` (here B, which would sit left of the
roller, on the beam); check the picture after every edit. `ms_catalogue(names=[...])` lists every parameter of a type with its unit.

**Errors.** A stale `revision` answers `conflict: true` with the current revision and the steps made since:
read again (`ms_describe`) and resend with the new revision. A failing batch answers `problems: [{index, op,
message}]` for every failing operation; nothing was applied, so fix them and send the whole batch again. An
unknown id lists the ids that exist.
"""

SCRIPTING = """\
# Python scripts: ms_run_script and ms_render

**ms_run_script(code, revision, label)** runs code against the sketch open in the editor (level edit). The code sees

- the library API, as after `from MechanicsSketches import *` (`add_beam`, `add_force`, `make_line`, ...), and `math`;
- `sketch`: a working copy of the sketch dict, with the ids of its objects;
- `doc`: a SketchDocument on that same copy - `doc.find(type="force")`, `doc.get("e3")`, `doc.update("e3",
  {"angle_deg": 45})`, `doc.add("hinge", {"cx": 60, "cy": 0})` (returns the new id), `doc.remove(["e5"])`,
  `doc.bounds()`. After a `doc` call re-read `sketch["objects"]` instead of keeping an old list.
- Objects added with `add_*(sketch, ...)` can be found and changed through `doc` in the same script
  (`doc.find(type="hinge")` lists them), but the ids they have inside the script are provisional: the ids they
  keep are in the answer's `added` list. Use `doc.add(type, params)` when the script needs to work with the id.

On success the result replaces the sketch as ONE undo step "Agent: <label>": objects that survive keep their ids,
untouched objects stay identical, new objects get new ids. On any error nothing changes and the answer gives the
line. `render(...)` and `save_sketch(...)` calls are ignored. `print()` output comes back in `output`.

The code runs on the editor window's thread: the user's window does not react until it ends. Keep scripts short;
one still running after 30 s is stopped (an endless loop) and changes nothing. Never wait or sleep in a script.

```python
S = 30
for fid in doc.find(type="force"):       # make the forces already there a bit smaller
    doc.update(fid, {"scale_factor": 0.8 * S})
for i in range(4):                       # and add a row of forces along the beam
    add_force(sketch, cx=(i + 1) * 2 * S, cy=0, scale_factor=S, annotation=f"$F_{i + 1}$")
```

**ms_render(script=...)** draws a script without an editor (level edit): the script builds its own sketch with
`sketch = create_sketch("Name")`; the sketch passed to the last `render()` call is drawn, else the variable
`sketch`. Scripts exported by the editor (File > Export as Python) work unchanged.

**Caution.** Both run ordinary Python with the user's rights - **not a sandbox**: code could read, change or
delete files. Send only code that does what the user asked; prefer `ms_edit` for plain changes.
"""


def _doc_file(name):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return (f"# {name}\n\nThis page is not part of this installation. It is online at {DOCS_URL}{name}\n")


def help_page(topic):
    """The text of a help topic (see HELP_TOPICS)."""
    if topic == "workflow":
        return WORKFLOW
    if topic == "operations":
        return OPERATIONS
    if topic == "scripting":
        return SCRIPTING
    if topic == "manual":
        return _doc_file("docs.md")
    if topic == "document_api":
        return _doc_file("docs_document_api.md")
    if topic == "agents":
        return _doc_file("docs_mcp.md")
    raise ValueError(f"unknown topic {topic!r}; topics: {', '.join(HELP_TOPICS)}")


def resources():
    """The MCP resources: the help pages and the catalogue index."""
    out = [{"uri": f"{URI_PREFIX}help/{t}", "name": f"help-{t}", "title": f"MechanicsSketches help: {t}",
            "description": d, "mimeType": "text/markdown"} for t, d in HELP_TOPICS.items()]
    out.append({"uri": f"{URI_PREFIX}catalogue", "name": "catalogue", "title": "MechanicsSketches elements",
                "description": "Index of the elements (name, labels, category, summary) and the drawing conventions",
                "mimeType": "application/json"})
    return out


def read_resource(uri):
    """(text, mime type) of a resource; ValueError for an unknown one."""
    uri = str(uri)
    if uri == f"{URI_PREFIX}catalogue":
        from . import registry
        return _dumps(registry.catalogue(summary_only=True)), "application/json"
    if uri.startswith(f"{URI_PREFIX}help/"):
        return help_page(uri[len(f"{URI_PREFIX}help/"):]), "text/markdown"
    raise ValueError(f"unknown resource {uri}; resources/list names them")


# ===================================================================================== MCP wiring
def _client_name(ctx):
    """The MCP client's display name (its ``title``, else its ``name``; no version number - the editor
    shows it to the user) from a request context (SDK 1.x and 2.x), or None."""
    try:
        params = ctx.session.client_params
        info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
        return str(getattr(info, "title", None) or info.name).strip() or None
    except Exception:  # noqa: BLE001
        return None


def sdk_version():
    try:
        from importlib.metadata import version
        return version("mcp")
    except Exception:  # noqa: BLE001
        return "unknown"


def build_server(core=None):
    """The MCP server (low-level API of the installed SDK, 1.x or 2.x) around a :class:`Core`.

    The core is available as ``server.ms_core`` (tests).
    """
    import anyio
    import mcp.types as types
    from mcp.server.lowlevel import Server

    core = core or Core()
    tools = [types.Tool.model_validate(t.wire()) for t in core.tools]
    res = [types.Resource.model_validate(r) for r in resources()]

    async def call(name, arguments, client):
        core.set_client(client)
        answer = await anyio.to_thread.run_sync(lambda: core.call(name, arguments or {}))
        return types.CallToolResult.model_validate(answer.wire())

    def read(uri):
        text, mime = read_resource(uri)
        return text, mime

    if "on_call_tool" in inspect.signature(Server.__init__).parameters:        # SDK 2.x
        async def on_list_tools(ctx, params):
            return types.ListToolsResult(tools=tools)

        async def on_call_tool(ctx, params):
            return await call(params.name, params.arguments, _client_name(ctx))

        async def on_list_resources(ctx, params):
            return types.ListResourcesResult(resources=res)

        async def on_read_resource(ctx, params):
            text, mime = read(params.uri)
            return types.ReadResourceResult.model_validate(
                {"contents": [{"uri": str(params.uri), "mimeType": mime, "text": text}]})

        server = Server(common.SERVER_NAME, version=__version__, title="MechanicsSketches",
                        instructions=INSTRUCTIONS, on_list_tools=on_list_tools, on_call_tool=on_call_tool,
                        on_list_resources=on_list_resources, on_read_resource=on_read_resource)
    else:                                                                       # SDK 1.x
        from mcp.server.lowlevel.helper_types import ReadResourceContents

        server = Server(common.SERVER_NAME, version=__version__, instructions=INSTRUCTIONS)

        @server.list_tools()
        async def _list_tools():
            return tools

        @server.call_tool(validate_input=False)
        async def _call_tool(name, arguments):
            return await call(name, arguments, _client_name(server.request_context))

        @server.list_resources()
        async def _list_resources():
            return res

        @server.read_resource()
        async def _read_resource(uri):
            text, mime = read(uri)
            return [ReadResourceContents(content=text, mime_type=mime)]

    server.ms_core = core
    return server


async def _serve_stdio(server):
    import anyio
    from mcp.server.stdio import stdio_server

    stdin = anyio.wrap_file(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace"))
    stdout = anyio.wrap_file(io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n"))
    sys.stdout = sys.stderr            # a stray print must never reach the protocol channel
    async with stdio_server(stdin, stdout) as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def self_test():
    """Build the server and list its tools (the installer's check). Returns the exit code."""
    server = build_server()
    core = server.ms_core
    names = [t.name for t in core.tools]
    missing = [t.name for t in core.tools if not t.description.startswith("Level:")]
    try:
        import jsonschema
        for t in core.tools:
            jsonschema.validators.validator_for(t.schema).check_schema(t.schema)
    except ImportError:  # pragma: no cover
        pass
    from . import registry
    beam = registry.catalogue(names=["beam"])["elements"][0]["name"]
    pages = [t for t in HELP_TOPICS if not help_page(t).strip()]
    if missing or beam != "beam" or pages:
        print(f"self-test FAILED: tools without a level: {missing}; empty help pages: {pages}")
        return 1
    print(f"{common.SERVER_NAME} MCP server {__version__} (mcp {sdk_version()}, Python "
          f"{sys.version.split()[0]}): {len(names)} tools: {', '.join(names)}")
    return 0


def main(argv=None):
    """Entry point of ``python -m MechanicsSketches.mcp_server`` and of the console script mechanicssketches-mcp."""
    ap = argparse.ArgumentParser(prog="mechanicssketches-mcp",
                                 description="MCP server (stdio) of MechanicsSketches: an agent looks at, steers and "
                                             "edits the sketch in a running editor, as far as the agent level set in "
                                             "the editor's Agent panel allows. See docs_mcp.md.")
    ap.add_argument("--version", action="version", version=f"{common.SERVER_NAME} MCP server {__version__}")
    ap.add_argument("--self-test", action="store_true",
                    help="build the server, list its tools and exit (0 = fine); does not use stdin/stdout for MCP")
    ap.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                    help="logging on stderr (default INFO)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(stream=sys.stderr, level=getattr(logging, args.log_level),
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        import mcp  # noqa: F401
    except ImportError:
        print("The MCP SDK is not installed: pip install \"MechanicsSketches[mcp]\" (or: pip install mcp)",
              file=sys.stderr)
        return 2
    if args.self_test:
        return self_test()
    hold_named_mutex(os.environ.get(common.ENV_MCP_MUTEX) or MCP_MUTEX)
    import anyio

    server = build_server()
    log.info("MechanicsSketches MCP server %s (mcp %s) on stdio; data folder %s", __version__, sdk_version(),
             app_data_dir())
    try:
        anyio.run(_serve_stdio, server)
    except KeyboardInterrupt:
        pass
    finally:
        server.ms_core.close()
    log.info("stdin closed; MCP server ends")
    return 0


if __name__ == "__main__":
    sys.exit(main())
