# Editing layer: registry, SketchDocument, codegen

For whoever builds the GUI editor, the code panel or the MCP server. All three
modules are pure Python (no Qt) and fully tested (`tests/test_registry.py`,
`tests/test_document.py`, `tests/test_codegen.py`). Every public function has a
docstring with an example; this page is the map.

```
registry.py   what exists: elements, primitives, parameters (validate, create, regenerate)
handles.py    drag handles of every element: position, and what dragging one changes
document.py   the one editable sketch: ids, operations, undo/redo, revisions, events, files
codegen.py    sketch <-> Python script; run code against a document
expressions.py safe formula strings for 'expr' parameters ("0.5 - t", "sin(pi*t)")
```

Rule: **the GUI, the code panel and the MCP server change a sketch only through
`SketchDocument`**. The dicts it hands out are read-only by convention.

---

## 1. registry

```python
from MechanicsSketches import registry

registry.element_names(kind=None, category=None)  # ["pinned_support", ...]; kind "component"/"primitive"
registry.element_names(library=True)               # only what the editor offers (spec.in_library)
spec = registry.get_spec("force")                 # also "Kraft", "add_force", "make_force"
spec.label_en, spec.label_de, spec.category, spec.summary
spec.params            # tuple of ParamSpec in make_* signature order
spec.anchors           # (("cx","cy"),) or (("ax","ay"),("bx","by")) - moved by translate
spec.rotation_param    # "angle_deg" or None - changed by rotate
spec.make, spec.add    # the functions;  spec.stored_type ("polygon" for rectangle)

p = spec.param("angle_deg")
p.kind      # float int bool str text choice color linestyle points expr
p.default, p.required, p.optional, p.none_means   # optional: None allowed, none_means explains it
p.choices, p.min, p.max, p.min_exclusive, p.step
p.role      # x y angle length scale offset fontsize annotation color style shape count layer
            #   - for handles, snapping and form widgets
p.scaling   # "position" | "length" | "" - what a uniform scaling does to the value (see scale_params)
p.group     # Geometry | Annotation | Style | Advanced  (property form sections)
p.doc       # one sentence with the unit ("Direction in degrees, CCW; 0 = pointing down ...")
p.check(value) -> (normalised, problem_or_None)

registry.catalogue(names=None, kind=None, compact=True, summary_only=False)
    # JSON for an LLM (51 elements + 8 primitives): all ~120 KB, one element ~3 KB,
    # summary_only ~15 KB -> send the summary first, details on demand
registry.validate_params(c_type, params, partial=False)
    # -> normalised dict; ValueError listing ALL problems ("unknown parameter 'cX'
    #    (did you mean 'cx'?)", "scale_factor: must be > 0, got -1", ...)
registry.create(c_type, name="", **params)   # new object dict (component group or primitive)
registry.get_params(obj)                     # uniform: components AND primitives
registry.set_params(obj, changes)            # new object, validated + regenerated, auto name updated
registry.regenerate(obj)                     # rebuild primitives from c_params (in place)
registry.default_name(c_type, params)        # the automatic display name
registry.object_kind(obj)                    # "component" | "primitive" | "group" | "unknown_component" | "unknown"
registry.anchor_points(obj); registry.translate_component(obj, dx, dy)
registry.rotate_component(obj, angle_deg, cx, cy)
registry.scale_component(obj, factor, cx, cy)       # still a component (base.scale gives a plain group)
registry.scale_params(c_type, params, factor, cx, cy)  # only the parameters that change

for h in registry.handles(obj):                     # what the editor lets the user drag
    h.name, h.kind, h.x, h.y                        # "tip", "end", 90.0, 0.0
    h.params, h.fixed, h.value                      # parameters a drag changes; the point that stays; size
changes = registry.drag_handle(obj, "tip", 60, 60)  # {"length": ..., "angle_deg": ..., "cx": ...}
doc.update(oid, changes)
registry.connection_points(obj)                     # points that snap onto other objects
registry.reference_point(obj)                       # the one point an element hangs on, or None
registry.direction(obj)                             # angle an object is turned by, or None
```

Notes

* Primitives are in the same registry under their stored keys (`lw`, `l`,
  `edgecolor` ...); a line additionally has the virtual parameters
  `x0, y0, x1, y1`. `ParamSpec.arg` names the make_* argument where it differs
  (`l` -> `layer`, `lw` -> `linewidth`).
* `expr` parameters (`distribution` of the loads, `deflection` of
  `deflected_beam`) accept a number, a list of values (piecewise linear over
  t in [0, 1]), a formula string over `t` (`"0.5*(1-t)"`, functions
  `sin cos tan exp log sqrt abs min max ...`, constants `pi e tau`) or, in
  scripts, a callable. Callables are stored sampled (101 points, compressed
  to a constant or two points when possible), so the file stays JSON.
* Handles: kinds `anchor` (a defining point), `end` (the other end stays; length,
  angle and the stored point follow), `point` (polygon corner), `size` and
  `angle` (one number; `drag_handle(..., snap=f)` rounds it). The functions are
  exact inverses of the drawing: dragging a handle onto its own place changes
  nothing, and an impossible drag is limited to valid parameters. Useful for an
  agent, too: "make the arrow end at (120, 40)" needs no trigonometry.
* `spec.in_library` is False for `ground_hatching` and `wall_hatching`
  (`spec.superseded_by` = `"fixed_support"`): the editor's library and Insert
  menu leave them out; everything else - scripts, files, `create`, the
  catalogue, agents - treats them like any element.
* Plain groups have no parameters; unknown `c_type`s (files from newer
  versions) are treated as plain groups and are never dropped.
* A drift test keeps the registry equal to the `make_*` signatures: adding a
  parameter to a `make_*` function without registering kind and doc fails
  `tests/test_registry.py`.

---

## 2. SketchDocument

```python
from MechanicsSketches import SketchDocument

doc = SketchDocument(name="Balken")              # or SketchDocument(sketch_dict)
doc = SketchDocument.load("x.msketch")           # .json too; old files repaired -> doc.load_report
doc.save("x.msketch")                            # atomic (temp file + os.replace)
```

**Ids.** Every object - including children of plain groups, not the
primitives generated by a component - has an id `"e<n>"`. Ids are stored in
the file (`format: 2`, `next_id`) and never reused, not even after undo.

**Operations** - methods (GUI) and JSON (MCP) are the same thing:

| method | JSON op | returns |
|---|---|---|
| `add(type, params, name, index, parent)` | `{"op":"add","type":"force","params":{...}}` or `"object": {...}` | new id |
| `add_object(obj, index, parent)` | `{"op":"add","object":{...}}` | new id |
| `update(id, params, name)` | `{"op":"update","id":"e7","params":{"angle_deg":90}}` | - |
| `remove(ids)` | `{"op":"remove","ids":["e7"]}` | - |
| `move(ids, dx, dy)` | `{"op":"move","ids":[...],"dx":10,"dy":0}` | - |
| `rotate(ids, angle_deg, cx, cy)` | `{"op":"rotate",...}` (centre default: bbox centre) | - |
| `scale(ids, factor, cx, cy)` | `{"op":"scale","ids":[...],"factor":1.5}` (fixed point default: bbox centre) | - |
| `duplicate(ids, dx, dy)` | `{"op":"duplicate",...}` | new ids |
| `reorder(ids, to)` | `to`: `"front"`, `"back"`, `"up"`, `"down"`, index | - |
| `group(ids, name)` / `ungroup(id, explode=False)` | `explode` turns a component into primitives | group id / child ids |
| `rename(id, name)` | | - |
| `set_sketch(name, parameters)` | | - |
| `replace(sketch)` | keeps ids that still exist; unchanged objects stay identical | - |

`scale` scales everything the objects draw, text heights and line widths
included. An element stays an element: its coordinates move, `scale_factor`
and every parameter in sketch units are multiplied; multiples of
`scale_factor` (`arrow_length`, spring `width` ...), angles and counts stay
(`ParamSpec.scaling`; `tests/test_scale.py` checks every element).

Every method also takes `label=`, `author=` (`"user"`, `"agent"`,
`"script"`) and `expect_revision=`.

```python
r = doc.apply([{"op": "add", "type": "beam", "params": {...}, "ref": "b"},
               {"op": "add", "type": "hinge", "params": {"cx": 150}},
               {"op": "group", "ids": ["@b"], "name": "Träger"}],
              label="Träger", author="agent", expect_revision=doc.revision)
r.created      # [["e1"], ["e2"], ["e3"]]  (ids per op);  r.revision;  r.event
```

* A batch is atomic and ONE undo step. If anything fails, nothing changes and
  `OperationError.problems` lists `(index, message)` for **every** failing op.
* `with doc.transaction("Label", author="user"):` groups method calls into one
  undo step (all or nothing; queries inside see the working state).
* `doc.revision` grows by 1 per change, undo and redo.
  `expect_revision` mismatch -> `ConflictError` (message says what to do).
* `undo()`, `redo()`, `can_undo`, `can_redo`, `undo_stack_labels()`,
  `redo_stack_labels()` -> `[{"label", "author", "revision"}]`.
* `doc.dirty` - compared with the state at load/save (undo back to it = clean).

**Events.** `off = doc.subscribe(callback)`; the callback gets a
`ChangeEvent(revision, kind, label, author, added, removed, changed,
order_changed, sketch_changed, dirty)` after every change (`kind`: apply,
undo, redo, save). A group whose child changed is in `changed` too. Exceptions
in callbacks become warnings. Typical GUI use: rebuild only the scene items of
`added`/`changed`, delete `removed`, re-sort on `order_changed`; keep the
selection outside the document and drop ids that were removed.

**Queries.** `get(id)`, `has(id)`, `objects()`, `ids(nested=False)`,
`parent_of(id)`, `find(type=, name=, kind=, nested=True, predicate=)`,
`bounds(ids=None)` / `object_bounds(obj)` (exact for all primitives incl.
rotated ellipses and arcs; text estimated), `describe(ids=None,
verbose=False)` (compact JSON for an LLM: id, type, name, non-default
params, bbox, children), `to_sketch()` (deep copy as stored in a file).

Selection and view (zoom, pan) are deliberately NOT part of the document.

---

## 3. codegen

```python
from MechanicsSketches import to_python, from_python, run_script

code = to_python(doc_or_sketch, output=None)   # readable script, ends with render(sketch, "<name>.pdf")
sketch = from_python(code, filename="<sketch script>")
result = run_script(doc, code, author="script", label="Run script", expect_revision=None)
```

* `to_python` writes only non-default parameters (anchors always), numbers
  with 12 significant digits (`0.1+0.2` -> `0.3`), components as `add_*`,
  primitives as `add_to_sketch(sketch, make_*(...))`, plain groups as
  `make_group` blocks. `from_python(to_python(s))` reproduces `s` up to ids
  (tested for every element with default and with varied parameters, and
  for all 248 scripts of the Mechanik II exercise collection).
* `from_python` runs the script with `render`, `mpl_render` and
  `save_sketch` neutralised (also via `import MechanicsSketches as ms` or
  submodule imports), restores `sys.path` and the working directory, and
  returns the last rendered sketch, else the variable `sketch`, else the only
  created sketch. Errors: `ScriptError` with `lineno`, `line` and a message
  `"<file>, line 3: TypeError: ..."`.
* `run_script` gives the code `sketch` (working copy with ids) and `doc` (a
  SketchDocument on that copy) plus the whole library API. On success the
  result replaces the document as ONE undo step: surviving objects keep
  their ids, untouched objects stay identical (not reported as changed),
  components whose `c_params` were edited directly are regenerated. On any
  error nothing changes.
* This is plain `exec` with full access to the computer - **not a sandbox**.

---

## 4. File format (version 2)

```json
{"format": 2, "next_id": 12, "name": "Balken", "parameters": {},
 "objects": [{"type": "group", "id": "e1", "name": "Balken (...)", "c_type": "beam",
              "c_params": {"ax": 0, ...}, "objects": [<primitives without ids>]}]}
```

Version-1 files (no `format`) load fine: ids are assigned, missing
`c_params` are completed from the defaults (and the component regenerated),
matplotlib linestyle shorthands (`"--"`) are normalised, unknown `c_type`s
are kept as plain groups, junk entries are dropped - each repair is listed in
`doc.load_report`. `base.load_sketch` still reads version-2 files (the extra
keys are ignored).
