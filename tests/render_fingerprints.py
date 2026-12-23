# -*- coding: utf-8 -*-
"""Geometry fingerprints of the editor renderer (the Qt items), for
tests/test_gui_render_regression.py.

    python render_fingerprints.py --write
        build the case sketches with the library (golden_gui/cases.json) and
        store the fingerprints of the current renderer (golden_gui/fingerprints.json)
    python render_fingerprints.py --check PACKAGE_PARENT
        fingerprint the stored cases with another copy of the package (e.g. an
        old release exported with git archive) and list the cases that differ

A fingerprint lists every drawing item of a scene: its class, the scene
geometry of its line/path/polygon/ellipse (rounded to 0.01 sketch units),
pen colour, width and style, and brush. Text items are recorded by content
and anchor only: their glyph geometry depends on the installed fonts and on
LaTeX, which differ between machines.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden_gui")
CASES = os.path.join(GOLDEN, "cases.json")
PRINTS = os.path.join(GOLDEN, "fingerprints.json")


def _r(v):
    v = round(float(v), 2)
    return 0.0 if v == 0 else v


def _int(member):
    """Number of a Qt enum member (PyQt5: an int, PySide6: an Enum)."""
    return int(getattr(member, "value", member))


def _pen(it):
    out = []
    if hasattr(it, "pen"):
        pen = it.pen()
        out += [pen.color().name(), _r(pen.widthF()), _int(pen.style()), _int(pen.capStyle()),
                _int(pen.joinStyle()), [_r(d) for d in pen.dashPattern()] if _int(pen.style()) > 1 else []]
    if hasattr(it, "brush"):
        b = it.brush()
        out.append(b.color().name() + ("@%d" % b.color().alpha()) if _int(b.style()) else "none")
    return out


def _geometry(it):
    t = it.sceneTransform()
    if hasattr(it, "line"):
        ln = it.line()
        a, b = t.map(ln.p1()), t.map(ln.p2())
        return [_r(a.x()), _r(a.y()), _r(b.x()), _r(b.y())]
    if hasattr(it, "path"):
        p = t.map(it.path())
        return [[_int(p.elementAt(i).type), _r(p.elementAt(i).x), _r(p.elementAt(i).y)]
                for i in range(p.elementCount())]
    if hasattr(it, "polygon"):
        return [[_r(q.x()), _r(q.y())] for q in t.map(it.polygon())]
    if hasattr(it, "rect"):
        r = it.rect()
        corners = (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft(), r.topLeft())
        out = [[_r(q.x()), _r(q.y())] for q in map(t.map, corners)]
        if hasattr(it, "spanAngle"):
            out.append([it.startAngle(), it.spanAngle()])
        return out
    return []


def fingerprint(scene):
    """Canonical (sorted) list of the drawing items of a scene."""
    rows = []
    for it in scene.items():
        name = type(it).__name__
        if name == "GGroup" or (it.flags() & it.GraphicsItemFlag.ItemHasNoContents):
            continue
        if name == "GText":
            d = getattr(it, "data_obj", None) or getattr(it, "text_data", None) or {}
            rows.append(["GText", str(d.get("text")), _r(d.get("x", 0)), _r(d.get("y", 0)),
                         _r(d.get("rotation", 0) or 0), str(d.get("ha", "")), str(d.get("va", "")),
                         _r(d.get("fontsize", 0) or 0), str(d.get("color", ""))])
            continue
        rows.append([name, it.isVisible(), _geometry(it), _pen(it)])
    rows.sort(key=lambda r: json.dumps(r))
    return rows


def digest(rows):
    return {"items": len(rows), "sha1": hashlib.sha1(json.dumps(rows).encode()).hexdigest()}


def scene_of(sketch):
    from MechanicsSketches.editor import SketchScene      # also exists in old releases
    sc = SketchScene()
    sc.load_sketch(json.loads(json.dumps(sketch)))
    return sc


def build_cases():
    """Case sketches: every element (sample and varied parameters), primitives
    in all variants, groups, rotated arcs and ellipses."""
    sys.path.insert(0, HERE)
    from MechanicsSketches import base, registry
    from test_codegen import varied_params
    from test_registry import sample_params
    cases = {}
    for name in registry.element_names():
        spec = registry.get_spec(name)
        for tag, params in (("sample", sample_params(spec)), ("varied", varied_params(spec))):
            obj = registry.create(name, **params)
            objs = obj if isinstance(obj, list) else [obj]
            cases[f"{name}:{tag}"] = {"name": name, "objects": json.loads(json.dumps(objs))}
    prim = base.create_sketch("primitives")
    for ang in (0, 30, 90):
        prim["objects"] += [base.make_arc(0, 0, 60, 30, 10, 200, angle=ang),
                            base.make_arc(100, 0, 40, 40, -30, 120, angle=ang),
                            base.make_ellipse(200, 0, 30, 15, angle_deg=ang),
                            base.make_line(0, 100, 50, 100 + ang, linewidth=2, edgecolor="#0055aa",
                                           linestyle="dashed"),
                            base.make_polygon([[0, 0], [30, 10], [10, 40]], facecolor="#ffcc00",
                                              edgecolor="red")]
    cases["primitives"] = prim
    grp = base.create_sketch("groups")
    inner = base.make_group([base.make_circle(0, 0, 10), base.make_line(0, 0, 20, 20)], "innen")
    grp["objects"].append(base.make_group([inner, base.make_polyline([[0, 0], [10, 5], [20, 0]])],
                                          "aussen"))
    cases["groups"] = grp
    return cases


def compute(cases):
    return {k: digest(fingerprint(scene_of(s))) for k, s in cases.items()}


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if "--write" in sys.argv:
        sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
        from MechanicsSketches.gui.qtutil import ensure_qapp
        ensure_qapp()
        cases = build_cases()
        os.makedirs(GOLDEN, exist_ok=True)
        with open(CASES, "w", encoding="utf-8") as f:
            json.dump(cases, f, separators=(",", ":"), sort_keys=True)
        with open(PRINTS, "w", encoding="utf-8") as f:
            json.dump(compute(cases), f, indent=1, sort_keys=True)
        print(f"{len(cases)} cases written")
    elif "--check" in sys.argv:
        sys.path.insert(0, sys.argv[sys.argv.index("--check") + 1])
        try:
            from MechanicsSketches.gui.qt import QApplication
        except ImportError:                               # releases up to 1.5
            from PyQt5.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])  # noqa: F841
        import MechanicsSketches
        print("package:", MechanicsSketches.__file__)
        cases = json.load(open(CASES, encoding="utf-8"))
        stored = json.load(open(PRINTS, encoding="utf-8"))
        now = compute(cases)
        diff = [k for k in cases if now[k] != stored.get(k)]
        print(f"{len(cases) - len(diff)} of {len(cases)} cases equal; differ: {diff}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
