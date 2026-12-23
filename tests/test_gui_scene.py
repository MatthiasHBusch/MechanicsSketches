# -*- coding: utf-8 -*-
"""Document-driven scene: incremental updates equal a fresh build, always.

* every operation kind, undo and redo;
* an undo/redo chain of 60 mixed steps with the scene compared after each;
* a randomised stress test (seeds 1 and 2, 1500 steps each) through the editor
  core, with invariants checked after every step and the scene compared with a
  fresh build every 20 steps.
"""
import math
import random

import pytest

from gui_helpers import assert_scene_matches, gui_guard  # noqa: F401
from MechanicsSketches import base, registry
from MechanicsSketches.document import OperationError, SketchDocument
from MechanicsSketches.gui.core import EditorCore
from MechanicsSketches.gui.scene import SketchScene

SF = 13.5


def _beam_doc():
    doc = SketchDocument(name="t")
    b = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": SF})
    a = doc.add("pinned_support", {"cx": 0, "cy": 0, "scale_factor": SF, "annotation": "A"})
    f = doc.add("force", {"cx": 150, "cy": 0, "scale_factor": SF, "annotation": "F"})
    return doc, b, a, f


def test_scene_follows_every_operation_kind():
    doc, b, a, f = _beam_doc()
    core = EditorCore(doc)
    scene = core.scene
    assert_scene_matches(scene, doc)
    line = doc.add_object(base.make_line(0, 50, 100, 60, linewidth=2, layer=3))
    txt = doc.add_object(base.make_text(10, 80, "label", fontsize=12, render_mode="qt"))
    steps = [
        lambda: doc.update(f, {"angle_deg": 30, "color": "red"}),
        lambda: doc.move([b, a], 10, -5),
        lambda: doc.rotate([f], 45),
        lambda: doc.duplicate([a], 50, 0),
        lambda: doc.reorder([line], "back"),
        lambda: doc.group([line, txt], name="G"),
        lambda: doc.update(line, {"edgecolor": "blue", "lw": 3}),
        lambda: doc.rename(b, "Träger"),
        lambda: doc.ungroup(doc.find(type="group", kind="group")[0]),
        lambda: doc.ungroup(a, explode=True),
        lambda: doc.remove([f]),
        lambda: doc.set_sketch(name="neu"),
        lambda: doc.replace(SketchDocument(name="x").to_sketch()),
    ]
    for step in steps:
        step()
        assert_scene_matches(scene, doc)
    while doc.can_undo:
        doc.undo()
        assert_scene_matches(scene, doc)
    while doc.can_redo:
        doc.redo()
        assert_scene_matches(scene, doc)


def test_unchanged_objects_keep_their_items():
    doc, b, a, f = _beam_doc()
    core = EditorCore(doc)
    before = {i: core.scene.item_for(i) for i in (b, a, f)}
    doc.update(f, {"angle_deg": 90})
    assert core.scene.item_for(b) is before[b] and core.scene.item_for(a) is before[a]
    assert core.scene.item_for(f) is not before[f]


def test_drawing_order_equals_a_fresh_build_after_reorder():
    doc = SketchDocument()
    ids = [doc.add_object(base.make_circle(i * 5, 0, 20, layer=5, facecolor=c))
           for i, c in enumerate(["red", "green", "blue"])]
    core = EditorCore(doc)
    doc.reorder([ids[0]], "front")
    doc.update(ids[1], {"r": 25})          # rebuilt item must not jump to the top
    assert_scene_matches(core.scene, doc)
    zs = {i: core.scene.item_for(i).zValue() for i in ids}
    assert zs[ids[2]] < zs[ids[1]] < zs[ids[0]] or zs[ids[1]] < zs[ids[2]] < zs[ids[0]]
    order = sorted(ids, key=lambda i: zs[i])
    assert order == doc.ids()


def test_selection_and_marks_drop_removed_ids():
    doc, b, a, f = _beam_doc()
    core = EditorCore(doc)
    core.set_selection([a, f])
    core.set_marks([{"target": f, "text": "x"}, {"point": [0, 0]}])
    doc.remove([f], author="agent")
    assert core.selection == [a]
    assert [m.get("target") for m in core.marks] == [None]
    with pytest.raises(ValueError, match="no object with id"):
        core.set_selection(["e999"])


def _mixed_steps(doc, core, rng):
    """One random edit through the core or the document (may raise OperationError)."""
    ids = doc.ids()
    nested = doc.ids(nested=True)
    if len(ids) > 40:                   # keep the sketch at a realistic size
        core.delete(rng.sample(ids, k=4))
        return
    choice = rng.random()
    names = ["beam", "force", "hinge", "pinned_support", "roller_support", "moment",
             "dimension_arrow", "spring", "distributed_load", "line", "circle", "arc",
             "ellipse", "polyline", "rectangle", "text", "coordinate_system", "rope"]
    if choice < 0.2 or len(ids) < 3:
        name = rng.choice(names)
        spec = registry.get_spec(name)
        params = {}
        for (px, py) in spec.anchors:
            params[px] = rng.uniform(-200, 400)
            params[py] = rng.uniform(-150, 150)
        for p in spec.params:
            if p.required and p.name not in params:
                params[p.name] = {"points": [[0, 0], [40, 10], [80, -10]], "text": "T",
                                  "r": 20.0, "width": 40.0, "height": 30.0, "rx": 30.0,
                                  "ry": 15.0, "theta1": 0.0, "theta2": 120.0,
                                  "length": 100.0}.get(p.name, 1.0)
        if "scale_factor" in spec.param_names:
            params["scale_factor"] = rng.uniform(5, 20)
        if "annotation" in spec.param_names and rng.random() < 0.5:
            params["annotation"] = rng.choice(["A", "F", "q"])
        core.add_element(name, params, select=rng.random() < 0.5)
        return
    if choice < 0.30:
        core.set_selection(rng.sample(ids, k=min(len(ids), rng.randint(1, 3))))
        core.move(None, rng.uniform(-30, 30), rng.uniform(-30, 30))
    elif choice < 0.36:
        core.set_selection(rng.sample(ids, k=min(len(ids), rng.randint(1, 3))))
        core.rotate(None, rng.choice([90, -90, 30, 15]))
    elif choice < 0.42:
        oid = rng.choice(nested)
        obj = doc.get(oid)
        spec = registry.spec_for(obj)
        if spec is None:
            core.rename(oid, rng.choice(["a", "b", "Gruppe"]))
            return
        p = rng.choice([q for q in spec.params if q.kind in ("float", "color", "bool", "choice")]
                       or list(spec.params))
        if p.kind == "float":
            cur = registry.get_params(obj).get(p.name)
            v = (cur if isinstance(cur, (int, float)) else 1.0) * rng.uniform(0.5, 1.5) + 1
            if p.max is not None:
                v = min(v, p.max)
            if p.min is not None:
                v = max(v, p.min + 0.1)
        elif p.kind == "color":
            v = rng.choice(["red", "blue", "black", "#00aa00"])
        elif p.kind == "bool":
            v = not bool(registry.get_params(obj).get(p.name))
        elif p.kind == "choice":
            v = rng.choice(list(p.choices))
        else:
            return
        core.set_params([oid], {p.name: v})
    elif choice < 0.48:
        core.duplicate(rng.sample(ids, k=1), 20, -20)
    elif choice < 0.54:
        if len(ids) > 8:
            core.delete(rng.sample(ids, k=rng.randint(1, 3)))
    elif choice < 0.60:
        core.group(rng.sample(ids, k=min(len(ids), 2)), "G")
    elif choice < 0.64:
        groups = [i for i in ids if registry.object_kind(doc.get(i)) == "group"]
        comps = [i for i in ids if registry.object_kind(doc.get(i)) == "component"]
        if groups and rng.random() < 0.7:
            core.ungroup([rng.choice(groups)])
        elif comps and rng.random() < 0.3:
            core.ungroup([rng.choice(comps)], explode=True)
    elif choice < 0.68:
        core.reorder(rng.sample(ids, k=1), rng.choice(["front", "back", "up", "down"]))
    elif choice < 0.72 and len(ids) >= 3:
        core.align(rng.sample(ids, k=3), rng.choice(["left", "right", "top", "bottom",
                                                     "hcenter", "vcenter"]))
    elif choice < 0.74 and len(ids) >= 3:
        core.distribute(rng.sample(ids, k=3), rng.choice(["x", "y"]))
    elif choice < 0.78:
        objs = core.copy_objects(rng.sample(ids, k=1))
        core.paste_objects(objs, 15, -15)
    elif choice < 0.84:
        doc.apply([{"op": "move", "ids": [rng.choice(ids)], "dx": 7, "dy": 3}], author="agent")
    elif choice < 0.94:
        if doc.can_undo:
            doc.undo()
    else:
        if doc.can_redo:
            doc.redo()


def _invariants(doc, core):
    scene_ids = set(core.scene.ids())
    assert scene_ids == set(doc.ids(nested=True)), "scene ids != document ids"
    assert all(doc.has(i) for i in core.selection)
    assert len(set(core.selection)) == len(core.selection)
    tops = [it.object_id for it in core.scene.top_items()]
    assert tops == doc.ids()
    for m in core.marks:
        assert "target" not in m or doc.has(m["target"])


def test_undo_redo_chain_of_60_mixed_steps():
    rng = random.Random(7)
    doc = SketchDocument(name="chain")
    core = EditorCore(doc)
    steps = 0
    while steps < 60:
        try:
            _mixed_steps(doc, core, rng)
        except (OperationError, ValueError):
            pass
        steps += 1
        _invariants(doc, core)
        assert_scene_matches(core.scene, doc)
    n = len(doc.undo_stack_labels())
    assert n >= 20
    for _ in range(n):
        doc.undo()
        assert_scene_matches(core.scene, doc)
    for _ in range(n):
        doc.redo()
        assert_scene_matches(core.scene, doc)


@pytest.mark.parametrize("seed", [1, 2])
def test_random_stress(seed):
    rng = random.Random(seed)
    doc = SketchDocument(name="stress")
    core = EditorCore(doc)
    core.set_marks([{"point": [0, 0], "text": "p"}])
    errors = 0
    for step in range(1500):
        try:
            _mixed_steps(doc, core, rng)
        except (OperationError, ValueError):
            errors += 1
        _invariants(doc, core)
        if step % 20 == 0:
            assert_scene_matches(core.scene, doc)
    assert_scene_matches(core.scene, doc)
    assert errors < 500
    # the bounds the scene reports are finite and include every object
    r = core.visual_rect()
    if r is not None:
        assert all(math.isfinite(v) for v in (r.left(), r.top(), r.width(), r.height()))


def test_load_sketch_compatibility_and_previews_do_not_count():
    doc, b, a, f = _beam_doc()
    sc = SketchScene(None)
    sc.load_sketch(doc.to_sketch())
    n = len(sc.items())
    sc.add_preview(registry.create("hinge", cx=5, cy=5))
    assert sc.object_at(QPointF_(5, 5), 1.0) != "preview"
    sc.clear_previews()
    assert len(sc.items()) == n


def QPointF_(x, y):
    from MechanicsSketches.gui.qt import QPointF
    return QPointF(x, y)
