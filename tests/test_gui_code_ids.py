# -*- coding: utf-8 -*-
"""codegen.run_script with a script that rebuilds the sketch (the code panel's case).

An edited ``to_python`` script starts with ``sketch = create_sketch(...)``,
so its objects carry no ids. Objects that line up with the current ones keep
their ids; only what the edit really changed is reported as changed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches.codegen import run_script, to_python  # noqa: E402
from MechanicsSketches.document import SketchDocument  # noqa: E402


def _doc():
    doc = SketchDocument(name="Balken")
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    a = doc.add("pinned_support", {"cx": 0, "cy": 0, "scale_factor": 13.5})
    f = doc.add("force", {"cx": 150, "cy": 0, "scale_factor": 13.5, "annotation": "$F$"})
    g = doc.group([a], name="Lager")
    return doc, b, a, f, g


def test_unchanged_script_changes_nothing():
    doc, *_ = _doc()
    rev = doc.revision
    r = run_script(doc, to_python(doc), author="user")
    assert r.event is None and doc.revision == rev


def test_edited_parameter_keeps_all_ids():
    doc, b, a, f, g = _doc()
    code = to_python(doc).replace("cx=150", "cx=100")
    events = []
    doc.subscribe(events.append)
    run_script(doc, code, author="user", label="Apply code")
    ev = events[-1]
    assert ev.changed == [f] and not ev.added and not ev.removed
    assert doc.ids() == [b, g, f]
    assert doc.get(f)["c_params"]["cx"] == 100
    assert doc.get(a)["c_type"] == "pinned_support"      # child of the group kept its id


def test_inserted_object_gets_a_new_id_others_keep_theirs():
    doc, b, a, f, g = _doc()
    code = to_python(doc).replace("add_force(", "add_hinge(sketch, cx=50, cy=0)\nadd_force(", 1)
    events = []
    doc.subscribe(events.append)
    run_script(doc, code)
    ev = events[-1]
    assert len(ev.added) == 1 and not ev.removed and not ev.changed
    assert doc.get(ev.added[0])["c_type"] == "hinge"


def test_invalid_parameters_of_new_or_changed_components_are_refused():
    import pytest
    from MechanicsSketches.codegen import ScriptError
    doc, b, a, f, g = _doc()
    rev = doc.revision
    code = "x = 1\nadd_force(sketch, cx=0, cy=0, scale_factor=-3)\n"
    with pytest.raises(ScriptError) as info:
        run_script(doc, code)
    assert info.value.lineno == 2 and "scale_factor" in str(info.value) and "line 2" in str(info.value)
    assert doc.revision == rev
    with pytest.raises(ScriptError, match="scale_factor"):           # changed through doc.update? no:
        run_script(doc, f"sketch['objects'][2]['c_params']['scale_factor'] = 0\n")   # edited directly
    assert doc.revision == rev
    # an object that already holds an out-of-range value and is not touched is not checked
    doc._undo.clear()
    obj = doc.get(f)
    bad = dict(obj, c_params=dict(obj["c_params"], scale_factor=-1))
    doc.replace({"name": "Balken", "objects": [doc.get(b), doc.get(g), bad]})
    run_script(doc, "add_hinge(sketch, cx=1, cy=1)\n")
    assert len(doc.ids()) == 4


def test_removed_object_is_reported_removed():
    doc, b, a, f, g = _doc()
    code = "\n".join(line for line in to_python(doc).splitlines()
                     if not line.startswith("add_force("))
    events = []
    doc.subscribe(events.append)
    run_script(doc, code)
    ev = events[-1]
    assert ev.removed == [f] and not ev.added and not ev.changed
