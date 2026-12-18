# -*- coding: utf-8 -*-
"""SketchDocument: ids, operations, atomic batches, undo/redo, events, file I/O, queries."""
import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import base, elements, registry  # noqa: E402
from MechanicsSketches.document import (ConflictError, DocumentError, OperationError,  # noqa: E402
                                        SketchDocument, UnknownIdError, object_bounds)

S = 30.0


def beam_doc():
    doc = SketchDocument(name="Balken")
    with doc.transaction("Setup"):
        b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 10 * S, "by": 0, "scale_factor": 13.5})
        a = doc.add("pinned_support", {"cx": 0, "cy": 0, "scale_factor": 13.5})
        f = doc.add("force", {"cx": 5 * S, "cy": 0, "scale_factor": 13.5, "annotation": "$F$"})
    return doc, b, a, f


def test_ids_unique_and_never_reused():
    doc, b, a, f = beam_doc()
    assert (b, a, f) == ("e1", "e2", "e3")
    doc.remove(f)
    g = doc.add("hinge")
    assert g == "e4"
    doc.undo()
    doc.undo()
    assert doc.has(f)
    assert doc.add("hinge") == "e5"


def test_batch_is_atomic_and_lists_all_problems():
    doc, b, a, f = beam_doc()
    rev = doc.revision
    with pytest.raises(OperationError) as exc:
        doc.apply([{"op": "move", "ids": [b], "dx": 5, "dy": 0},
                   {"op": "update", "id": "e99", "params": {"cx": 1}},
                   {"op": "update", "id": f, "params": {"cX": 1, "scale_factor": -1}},
                   {"op": "frobnicate"}], author="agent")
    probs = dict(exc.value.problems)
    assert set(probs) == {1, 2, 3}
    assert "e99" in probs[1] and "did you mean 'cx'" in probs[2] and "scale_factor" in probs[2]
    assert "unknown operation" in probs[3]
    assert doc.revision == rev
    assert registry.anchor_points(doc.get(b)) == [(0, 0), (300.0, 0)]


def test_refs_inside_batch():
    doc = SketchDocument()
    r = doc.apply([{"op": "add", "type": "beam", "params": {"ax": 0, "ay": 0, "bx": 100, "by": 0},
                    "ref": "b"},
                   {"op": "add", "type": "hinge", "params": {"cx": 50}, "ref": "h"},
                   {"op": "group", "ids": ["@b", "@h"], "name": "Teil", "ref": "g"},
                   {"op": "rename", "id": "@g", "name": "Teil 1"}], author="agent")
    assert r.created == [["e1"], ["e2"], ["e3"], []]
    assert doc.get("e3")["name"] == "Teil 1" and doc.parent_of("e1") == "e3"
    assert len(doc.undo_stack_labels()) == 1


def test_revision_and_conflict():
    doc, b, a, f = beam_doc()
    rev = doc.revision
    doc.apply({"op": "move", "ids": [f], "dx": 10, "dy": 0}, expect_revision=rev)
    assert doc.revision == rev + 1
    with pytest.raises(ConflictError) as exc:
        doc.apply({"op": "move", "ids": [f], "dx": 10, "dy": 0}, expect_revision=rev)
    assert exc.value.revision == rev + 1 and "expect_revision" in str(exc.value)
    doc.undo()
    doc.redo()
    assert doc.revision == rev + 3


def test_undo_redo_labels_authors_and_dirty(tmp_path):
    doc, b, a, f = beam_doc()
    assert doc.dirty
    path = doc.save(str(tmp_path / "beam"))
    assert path.endswith(".msketch") and not doc.dirty
    doc.update(f, {"angle_deg": 90}, author="agent")
    doc.move([a, b], 0, 30, label="Hoch")
    assert [e["label"] for e in doc.undo_stack_labels()] == ["Setup", "Edit parameters", "Hoch"]
    assert doc.undo_stack_labels()[1]["author"] == "agent"
    assert doc.dirty
    doc.undo()
    doc.undo()
    assert not doc.dirty          # back at the saved state
    assert [e["label"] for e in doc.redo_stack_labels()] == ["Edit parameters", "Hoch"]
    doc.redo()
    assert doc.dirty and doc.get(f)["c_params"]["angle_deg"] == 90
    doc.add("hinge")
    assert not doc.can_redo


def test_events_report_ids_and_order():
    doc, b, a, f = beam_doc()
    events = []
    off = doc.subscribe(events.append)
    doc.update(f, {"annotation": "$F_1$"}, author="agent")
    doc.reorder([b], "front")
    doc.remove([a])
    doc.undo()
    off()
    doc.add("hinge")
    assert [e.kind for e in events] == ["apply", "apply", "apply", "undo"]
    assert events[0].changed == [f] and events[0].author == "agent" and not events[0].order_changed
    assert events[1].order_changed and events[1].changed == []
    assert events[2].removed == [a]
    assert events[3].added == [a] and events[3].revision == doc.revision - 1


def test_subscriber_errors_do_not_break_changes():
    doc = SketchDocument()
    doc.subscribe(lambda e: 1 / 0)
    with pytest.warns(RuntimeWarning):
        i = doc.add("hinge")
    assert doc.has(i)


def test_transaction_rolls_back_on_error():
    doc, b, a, f = beam_doc()
    rev, ids = doc.revision, doc.ids()
    with pytest.raises(ZeroDivisionError):
        with doc.transaction("kaputt"):
            doc.add("hinge")
            doc.move(b, 1, 1)
            1 / 0
    assert doc.revision == rev and doc.ids() == ids
    with pytest.raises(DocumentError):
        with doc.transaction():
            with doc.transaction():
                pass


def test_update_move_rotate_components_and_primitives():
    doc = SketchDocument()
    line = doc.add("line", {"x0": 0, "y0": 0, "x1": 10, "y1": 0, "edgecolor": "red"})
    f = doc.add("force", {"cx": 10, "cy": 0, "scale_factor": 10})
    doc.update(line, {"x1": 20, "lw": 2})
    assert doc.get(line)["x"] == [0.0, 20.0] and doc.get(line)["lw"] == 2
    doc.rotate([f], 90, cx=0, cy=0)
    p = doc.get(f)["c_params"]
    assert math.isclose(p["cy"], 10) and p["angle_deg"] == 90
    doc.move([line, f], 5, 5)
    assert doc.get(line)["x"] == [5.0, 25.0]
    assert math.isclose(doc.get(f)["c_params"]["cy"], 15)
    doc.update(f, name="F1")
    assert doc.get(f)["name"] == "F1"
    with pytest.raises(OperationError, match="plain groups have no parameters"):
        g = doc.group([line], "g")
        doc.update(g, {"cx": 1})


def test_duplicate_group_ungroup_reorder():
    doc, b, a, f = beam_doc()
    (copy_id,) = doc.duplicate([f], dx=30)
    assert doc.ids() == [b, a, f, copy_id]
    assert doc.get(copy_id)["c_params"]["cx"] == 5 * S + 30
    g = doc.group([a, f], "Lasten")
    assert doc.ids() == [b, g, copy_id] and doc.ids(nested=True) == [b, g, a, f, copy_id]
    doc.move(g, 10, 0)                   # moves the components inside the group
    assert doc.get(a)["c_params"]["cx"] == 10
    kids = doc.ungroup(g)
    assert kids == [a, f] and doc.ids() == [b, a, f, copy_id]
    doc.reorder([b], "front")
    assert doc.ids()[-1] == b
    doc.reorder([b], 0)
    assert doc.ids()[0] == b
    doc.reorder([copy_id], "down")
    assert doc.ids() == [b, a, copy_id, f]
    with pytest.raises(OperationError, match="explode"):
        doc.ungroup(f)
    parts = doc.ungroup(f, explode=True)
    assert all(doc.get(p)["type"] != "group" for p in parts)


def test_add_object_and_parent():
    doc = SketchDocument()
    g = doc.add("group", name="Gruppe A")
    obj = registry.create("hinge", cx=3)
    obj["id"] = "e1"                                    # ids in the input are ignored
    h = doc.add_object(obj, parent=g)
    assert h != "e1" and doc.parent_of(h) == g
    with pytest.raises(OperationError, match="not a plain group"):
        doc.add("hinge", parent=h)


def test_set_sketch_and_replace_preserves_ids():
    doc, b, a, f = beam_doc()
    doc.set_sketch(name="Neu", parameters={"L": 300})
    assert doc.name == "Neu" and doc.parameters == {"L": 300}
    data = doc.to_sketch()
    data["objects"][2]["c_params"]["angle_deg"] = 45          # stale objects, new c_params
    del data["objects"][1]
    data["objects"].append(registry.create("hinge", cx=99))
    events = []
    doc.subscribe(events.append)
    doc.replace(data, author="script")
    ev = events[-1]
    assert ev.removed == [a] and ev.changed == [f] and len(ev.added) == 1
    assert doc.get(f)["c_params"]["angle_deg"] == 45
    fresh = registry.create("force", cx=5 * S, cy=0, scale_factor=13.5, annotation="$F$",
                            angle_deg=45)
    assert json.dumps(doc.get(f)["objects"]) == json.dumps(fresh["objects"])  # regenerated
    assert doc.get(b) is not None and b not in ev.changed


def test_save_load_roundtrip_and_old_files(tmp_path):
    doc, b, a, f = beam_doc()
    path = doc.save(str(tmp_path / "x.msketch"))
    raw = json.load(open(path, encoding="utf-8"))
    assert raw["format"] == 2 and raw["next_id"] == 4
    assert base.load_sketch(path)["objects"][0]["c_type"] == "beam"   # base API reads it
    doc2 = SketchDocument.load(path)
    assert doc2.ids() == [b, a, f] and not doc2.dirty and doc2.add("hinge") == "e4"
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]

    # a 1.1 file: no ids, incomplete c_params, unknown c_type, typeless group, garbage
    old = base.create_sketch("alt")
    g = elements.add_force(old, 10, 0, scale_factor=30)
    del g["c_params"]["arrow_length"]
    old["objects"].append({"type": "group", "name": "X", "c_type": "future_thing",
                           "c_params": {"q": 1}, "objects": [base.make_line(0, 0, 1, 1)]})
    old["objects"].append({"name": "loose", "objects": [base.make_circle(0, 0, 1)]})
    old["objects"].append(42)
    p = tmp_path / "old.json"
    p.write_text(json.dumps(old), encoding="utf-8")
    doc3 = SketchDocument.load(str(p))
    report = "\n".join(doc3.load_report)
    assert "arrow_length" in report and "future_thing" in report and "non-object" in report
    assert doc3.get("e1")["c_params"]["arrow_length"] == 3.0
    kinds = [registry.object_kind(o) for o in doc3.objects()]
    assert kinds == ["component", "unknown_component", "group"]
    assert len(doc3.ids(nested=True)) == 5          # children of plain/unknown groups addressable


def test_load_rejects_non_sketch(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(DocumentError, match="invalid JSON"):
        SketchDocument.load(str(p))


def test_load_accepts_a_byte_order_mark(tmp_path):
    doc, b, a, f = beam_doc()
    text = json.dumps(doc.to_sketch())
    p = tmp_path / "bom.msketch"
    p.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))      # e.g. saved by Notepad/PowerShell
    assert SketchDocument.load(str(p)).ids() == [b, a, f]
    p.write_bytes(b"\xff\xfe{")                               # UTF-16 garbage: a clear refusal
    with pytest.raises(DocumentError, match="not a sketch file"):
        SketchDocument.load(str(p))


def test_load_replaces_parameter_values_an_element_cannot_draw(tmp_path):
    """A text where a number belongs crashed the code panel (and the editor); a negative
    scale_factor loaded silently and drew with Qt pen warnings. Such values are replaced
    by the defaults and listed in the load report; valid values stay untouched."""
    doc, b, a, f = beam_doc()
    sk = doc.to_sketch()
    sk["objects"][2]["c_params"]["scale_factor"] = "big"
    sk["objects"][2]["c_params"]["angle_deg"] = float("nan")
    sk["objects"][1]["c_params"]["scale_factor"] = -13.5
    sk["objects"][0]["c_params"]["ax"] = "zero"                  # required: kept, reported
    p = tmp_path / "bad_values.msketch"
    p.write_text(json.dumps(sk), encoding="utf-8")
    doc2 = SketchDocument.load(str(p))
    report = "\n".join(doc2.load_report)
    assert "scale_factor: expected a number" in report and "scale_factor: -13.5" in report
    assert "angle_deg" in report and "ax" in report, report
    force = doc2.get(f)["c_params"]
    assert force["scale_factor"] == 1.0 and force["angle_deg"] == 0.0
    assert force["annotation"] == "$F$" and force["cx"] == 5 * S       # untouched
    assert doc2.get(a)["c_params"]["scale_factor"] == 1.0
    assert doc2.get(f)["objects"]                                     # regenerated
    from MechanicsSketches.codegen import to_python
    code = to_python(doc2)                                            # used to raise TypeError
    assert "add_force(" in code


def test_load_drops_primitives_without_usable_geometry(tmp_path):
    sk = base.create_sketch("prims")
    sk["objects"] += [base.make_line(0, 0, 10, 10),
                      {"type": "line", "x0": 0, "y0": 0, "x1": 1, "y1": 1},   # not the stored form
                      {"type": "circle", "x": 0, "y": 0},                      # no radius
                      dict(base.make_circle(5, 5, 2), lw="thick"),
                      {"type": "spline", "pts": [[0, 0]]}]                     # unknown: kept
    p = tmp_path / "prims.json"
    p.write_text(json.dumps(sk), encoding="utf-8")
    doc = SketchDocument.load(str(p))
    types = [o["type"] for o in doc.objects()]
    assert types == ["line", "circle", "spline"], types
    report = "\n".join(doc.load_report)
    assert "dropped a line" in report and "dropped a circle" in report and "lw" in report
    assert doc.objects()[1]["lw"] == 1.0
    assert doc.bounds() is not None


def test_load_refuses_groups_nested_too_deeply(tmp_path):
    from MechanicsSketches.document import MAX_NESTING
    def nested(depth):
        root = cur = {"type": "group", "name": "g0", "objects": []}
        for i in range(1, depth):
            nxt = {"type": "group", "name": f"g{i}", "objects": []}
            cur["objects"].append(nxt)
            cur = nxt
        cur["objects"].append(base.make_line(0, 0, 10, 10))
        return {"format": 2, "name": "deep", "objects": [root]}
    p = tmp_path / "deep.msketch"
    p.write_text(json.dumps(nested(MAX_NESTING)), encoding="utf-8")
    doc = SketchDocument.load(str(p))
    assert doc.bounds() == (0, 0, 10, 10) or doc.bounds() is not None
    from MechanicsSketches.codegen import to_python
    assert "make_line" in to_python(doc)
    p.write_text(json.dumps(nested(MAX_NESTING + 1)), encoding="utf-8")
    with pytest.raises(DocumentError, match="nested"):
        SketchDocument.load(str(p))
    n = 5000                                                          # deeper than json's own limit
    p.write_text('{"objects": [' + '{"type": "group", "objects": [' * n + "]}" * n + "]}",
                 encoding="utf-8")
    with pytest.raises(DocumentError, match="nested"):
        SketchDocument.load(str(p))


def test_queries_find_describe_bounds():
    doc, b, a, f = beam_doc()
    assert doc.find(type="force") == [f]
    assert doc.find(name="festlager") == [a]
    assert doc.find(kind="component") == [b, a, f]
    d = doc.describe()
    json.dumps(d)
    entry = d["objects"][2]
    assert entry["id"] == f and entry["type"] == "force"
    assert entry["params"]["annotation"] == "$F$" and "fontsize_scale" not in entry["params"]
    assert "fontsize_scale" in doc.describe([f], verbose=True)["objects"][0]["params"]
    xmin, ymin, xmax, ymax = doc.bounds([b])
    assert (xmin, xmax) == (0.0, 300.0) and math.isclose(ymax, 0.4 * 13.5)
    with pytest.raises(UnknownIdError):
        doc.get("e42")


def test_object_bounds_exact_shapes():
    e = base.make_ellipse(0, 0, 2, 1, angle_deg=90)
    assert object_bounds(e) == pytest.approx((-1, -2, 1, 2))
    arc = base.make_arc(0, 0, 4, 4, 0, 90)
    assert object_bounds(arc) == pytest.approx((0, 0, 2, 2))
    arc = base.make_arc(0, 0, 4, 4, 45, 135)
    b = object_bounds(arc)
    assert b[3] == pytest.approx(2) and b[0] == pytest.approx(-math.sqrt(2))
    t = base.make_text(0, 0, "$F$", fontsize=20, ha="left", va="bottom")
    tb = object_bounds(t)
    assert tb[0] == 0 and tb[1] == 0 and tb[3] == 20 and tb[2] > 5
    assert object_bounds(base.make_group([], "g")) is None


def test_invalid_author_and_op_keys():
    doc = SketchDocument()
    with pytest.raises(DocumentError, match="author"):
        doc.add("hinge", author="robot")
    with pytest.raises(OperationError, match="unknown key"):
        doc.apply({"op": "move", "ids": ["e1"], "dz": 1})


def test_move_equals_regenerating_every_element():
    """move translates components instead of regenerating them (speed); the result must be what
    regenerating from the moved anchors gives, name included, for every element type."""
    import copy as _copy
    from test_registry import sample_params
    doc = SketchDocument()
    originals = {}
    for c_type in registry.element_names(kind="component"):
        spec = registry.get_spec(c_type)
        params = dict(sample_params(spec), scale_factor=13.5)
        if "annotation" in spec.param_names:
            params["annotation"] = "$F$"
        oid = doc.add(c_type, params)
        originals[oid] = _copy.deepcopy(doc.get(oid))
    g = doc.group(list(originals)[:3], name="G")
    doc.move(doc.ids(), 37.25, -12.5)

    def norm(o):
        return json.loads(json.dumps(o), parse_float=lambda s: round(float(s), 6))
    for oid, before in originals.items():
        expected = registry.translate_component(before, 37.25, -12.5)
        got = doc.get(oid)
        assert norm(got["objects"]) == norm(expected["objects"]), before["c_type"]
        assert norm(got["c_params"]) == norm(expected["c_params"]), before["c_type"]
        assert got["name"] == expected["name"], before["c_type"]
    assert doc.parent_of(list(originals)[0]) == g
    doc.undo()
    for oid, before in originals.items():
        assert doc.get(oid)["c_params"] == before["c_params"] and doc.get(oid)["name"] == before["name"]


def test_queries_and_batches_do_not_walk_the_tree_per_object(monkeypatch):
    """get/has/parent_of walked the whole tree per call and remove re-walked after every removal:
    selecting 3000 objects in the editor took 47 s, deleting them 22 s."""
    from MechanicsSketches import document as docmod
    doc = SketchDocument()
    doc.apply([{"op": "add", "type": "hinge", "params": {"cx": i, "cy": 0}} for i in range(300)])
    ids = doc.ids()
    g = doc.group(ids[:10], name="G")
    walks = []
    real_walk = docmod._walk

    def counting_walk(objects, parent=None, path=()):
        if parent is None and not path:
            walks.append(1)
        return real_walk(objects, parent, path)
    monkeypatch.setattr(docmod, "_walk", counting_walk)
    for i in ids:
        assert doc.has(i) and doc.get(i)["id"] == i
        doc.parent_of(i)
    assert len(walks) <= 2, len(walks)
    del walks[:]
    doc.move(doc.ids(), 5, 0)
    doc.remove(doc.ids())
    assert len(walks) <= 12, len(walks)          # a few per batch, not one per object
    assert doc.ids() == []
    doc.undo()
    assert doc.parent_of(ids[0]) == g and len(doc.ids()) == 291
    # removing a group and then one of its children is still refused (as before)
    with pytest.raises(OperationError):
        doc.remove([g, ids[0]])
    doc.remove([ids[0], g])            # the child first, then its group: fine
    assert not doc.has(g) and not doc.has(ids[0])
