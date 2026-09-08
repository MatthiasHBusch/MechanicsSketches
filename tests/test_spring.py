# -*- coding: utf-8 -*-
"""
Visual + regression test for the linear spring (make_spring / add_spring).

Checks:
  * the polyline starts exactly at A and ends exactly at B (any direction),
  * the number of points matches the analytic count
    (zigzag: 4 + 2*coils, helix: 4 + 24*coils - 1),
  * the peak-to-peak width equals `width * scale_factor`,
  * the straight lead pieces have the requested length,
  * `linewidth=None` gives 0.05 * scale_factor, an explicit value wins,
  * `add_spring` registers c_type="spring" and round-trips through
    the editor's COMPONENT_FACTORIES registry.

Renders one overview sheet with both renderers:
  tests/debug_spring_qt.pdf
  tests/debug_spring_mpl.pdf

Run directly:  py tests/test_spring.py
Or via pytest: py -m pytest tests/test_spring.py -x -q
"""
import math
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import (                                   # noqa: E402
    create_sketch, add_to_sketch, make_text, make_line,
    make_spring, add_spring,
    add_ground_hatching, add_beam, add_hinge,
)

OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))
S = 30.0


# ----------------------------------------------------------------- helpers --
def _pts(prims):
    """The point list of the (single) polyline in a spring primitive list."""
    lines = [p for p in prims if p["type"] == "polyline"]
    assert len(lines) == 1, f"expected 1 polyline, got {len(lines)}"
    return lines[0]["points"]


def _close(a, b, tol=1e-9):
    return abs(a - b) <= tol


# ------------------------------------------------------------------- tests --
def test_endpoints_and_counts():
    """Endpoints, point count, width and lead — horizontal, vertical, angled."""
    cases = [
        (0.0, 0.0, 300.0, 0.0),        # horizontal
        (0.0, 0.0, 0.0, -240.0),       # vertical, downward (the usual case)
        (10.0, 20.0, 190.0, 200.0),    # 45 degrees
        (500.0, 100.0, 200.0, -50.0),  # pointing back/down
    ]
    for ax, ay, bx, by in cases:
        for coils in (3, 6, 8):
            prims = make_spring(ax, ay, bx, by, scale_factor=S, coils=coils)
            pts = _pts(prims)

            # endpoints exactly on A and B
            assert _close(pts[0][0], ax, 1e-6) and _close(pts[0][1], ay, 1e-6), \
                f"start {pts[0]} != A ({ax}, {ay})"
            assert _close(pts[-1][0], bx, 1e-6) and _close(pts[-1][1], by, 1e-6), \
                f"end {pts[-1]} != B ({bx}, {by})"

            # 2 lead points at each end + 2 apexes per coil
            assert len(pts) == 4 + 2 * coils, \
                f"zigzag coils={coils}: {len(pts)} points, expected {4 + 2 * coils}"

            # total polyline length >= straight distance
            total = math.hypot(bx - ax, by - ay)
            plen = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
                       for i in range(len(pts) - 1))
            assert plen > total, "zigzag must be longer than the straight distance"
    print("  OK  endpoints / point count / length")


def test_width_and_lead():
    """Peak-to-peak width and lead length in a horizontal spring."""
    width, lead, coils = 1.2, 0.5, 6
    prims = make_spring(0, 0, 300, 0, scale_factor=S, coils=coils,
                        width=width, lead=lead)
    pts = _pts(prims)

    ys = [p[1] for p in pts]
    assert _close(max(ys) - min(ys), width * S, 1e-6), \
        f"width {max(ys) - min(ys)} != {width * S}"

    assert _close(pts[1][0] - pts[0][0], lead * S, 1e-6), \
        f"start lead {pts[1][0] - pts[0][0]} != {lead * S}"
    assert _close(pts[-1][0] - pts[-2][0], lead * S, 1e-6), \
        f"end lead {pts[-1][0] - pts[-2][0]} != {lead * S}"

    # both leads on the axis
    assert _close(pts[1][1], 0.0, 1e-9) and _close(pts[-2][1], 0.0, 1e-9)
    print("  OK  width / lead")


def test_short_spring_lead_clamped():
    """A very short spring must not turn inside out (lead clamped to L/4)."""
    prims = make_spring(0, 0, 20, 0, scale_factor=S, coils=4, lead=0.5)
    pts = _pts(prims)
    assert _close(pts[0][0], 0.0, 1e-6) and _close(pts[-1][0], 20.0, 1e-6)
    assert pts[1][0] < pts[-2][0], "lead pieces overlap — clamping failed"
    assert _close(pts[1][0], 5.0, 1e-6), f"clamped lead {pts[1][0]} != 5.0 (= L/4)"
    print("  OK  short spring / lead clamping")


def test_helix_style():
    """The helix style samples 24 points per coil and stays inside `width`."""
    coils = 4
    prims = make_spring(0, 0, 0, -300, scale_factor=S, coils=coils,
                        style="helix", width=1.2)
    pts = _pts(prims)
    assert len(pts) == 4 + 24 * coils - 1, \
        f"helix: {len(pts)} points, expected {4 + 24 * coils - 1}"
    assert _close(pts[0][1], 0.0, 1e-6) and _close(pts[-1][1], -300.0, 1e-6)
    xs = [p[0] for p in pts]
    assert max(xs) - min(xs) <= 1.2 * S + 1e-6
    print("  OK  helix style")


def test_linewidth():
    """Default linewidth = 0.05 * scale_factor; explicit value wins."""
    prims = make_spring(0, 0, 300, 0, scale_factor=S)
    assert _close(_lw(prims), 0.05 * S, 1e-9), f"{_lw(prims)} != {0.05 * S}"

    prims = make_spring(0, 0, 300, 0, scale_factor=S, linewidth=0.75)
    assert _close(_lw(prims), 0.75, 1e-9), f"{_lw(prims)} != 0.75"
    print("  OK  linewidth default / override")


def _lw(prims):
    return [p for p in prims if p["type"] == "polyline"][0]["lw"]


def test_bad_style():
    try:
        make_spring(0, 0, 100, 0, style="wobbly")
    except ValueError:
        print("  OK  unknown style raises ValueError")
        return
    raise AssertionError("unknown style did not raise")


def test_add_spring_component():
    """add_spring stores c_type/c_params and regenerates via the editor."""
    sketch = create_sketch("spring component")
    group = add_spring(sketch, 0, 0, 0, -240, scale_factor=S, coils=5,
                       annotation="$c$")
    assert group["c_type"] == "spring"
    assert group["c_params"]["coils"] == 5

    from MechanicsSketches.editor import COMPONENT_FACTORIES, COMPONENT_ADD_FUNCTIONS
    assert "spring" in COMPONENT_FACTORIES and "spring" in COMPONENT_ADD_FUNCTIONS
    regenerated = COMPONENT_FACTORIES["spring"](**group["c_params"])
    assert len(regenerated) == len(group["objects"])
    print("  OK  add_spring component / editor registry")


def test_annotation():
    """The annotation is a text primitive and stays upright by default."""
    prims = make_spring(0, 0, 0, -240, scale_factor=S, annotation="$c$")
    texts = [p for p in prims if p["type"] == "text"]
    assert len(texts) == 1 and texts[0]["text"] == "$c$"
    assert _close(texts[0].get("rotation", 0.0), 0.0, 1e-9), "label must be upright"
    print("  OK  annotation")


# ------------------------------------------------------------ visual sheet --
def build_demo_sketch():
    sketch = create_sketch("Spring Demo")

    def label(x, y, text):
        add_to_sketch(sketch, make_text(x, y, text, fontsize=0.55 * S,
                                        ha="center", va="center"))

    # Row 1: zigzag, coil counts
    for i, coils in enumerate((3, 6, 10)):
        x = i * 340
        add_spring(sketch, x, 0, x, -300, scale_factor=S, coils=coils)
        add_ground_hatching(sketch, x, -300, length=4 * S, scale_factor=S * 0.5)
        label(x, 40, f"zigzag, coils={coils}")

    # Row 2: helix + width/lead variants
    for i, (style, width, lead) in enumerate(
            (("helix", 1.2, 0.5), ("helix", 2.0, 1.0), ("zigzag", 2.0, 0.2))):
        x = i * 340
        y = -520
        add_spring(sketch, x, y, x, y - 300, scale_factor=S, coils=6,
                   style=style, width=width, lead=lead)
        add_ground_hatching(sketch, x, y - 300, length=4 * S, scale_factor=S * 0.5)
        label(x, y + 40, f"{style} w={width} lead={lead}")

    # Row 3: arbitrary directions with annotation
    y = -1100
    for i, ang in enumerate((0, 45, 135, 225)):
        cx = 130 + i * 330
        a = math.radians(ang)
        bx, by = cx + 240 * math.cos(a), y + 240 * math.sin(a)
        add_to_sketch(sketch, make_line(cx, y, cx, y, 0.5, 3))
        add_spring(sketch, cx, y, bx, by, scale_factor=S, coils=5,
                   annotation="$c$")
        label(cx, y - 80, f"{ang} deg")

    # Row 4: practical use — mass on a spring, spring pulling a beam
    y = -1700
    add_beam(sketch, 0, y, 400, y, scale_factor=S)
    add_hinge(sketch, 0, y, scale_factor=S)
    add_spring(sketch, 400, y, 400, y - 280, scale_factor=S, coils=5,
               linewidth=0.9, annotation="$c$")
    add_ground_hatching(sketch, 400, y - 280, length=5 * S, scale_factor=S * 0.5)
    label(200, y + 90, "Balken mit Feder (linewidth=0.9)")

    return sketch


def render_demo():
    sketch = build_demo_sketch()

    from MechanicsSketches.qt_renderer import render
    qt_file = os.path.join(OUTPUT_DIR, "debug_spring_qt.pdf")
    render(sketch, filename=qt_file)
    assert os.path.getsize(qt_file) > 0
    print(f"  OK  Qt renderer -> {qt_file}")

    from MechanicsSketches.renderer import mpl_render
    mpl_file = os.path.join(OUTPUT_DIR, "debug_spring_mpl.pdf")
    mpl_render(sketch, figsize=(12, 16), filename=mpl_file, dpi=200)
    assert os.path.getsize(mpl_file) > 0
    print(f"  OK  matplotlib renderer -> {mpl_file}")

    png_file = os.path.join(OUTPUT_DIR, "debug_spring.png")
    mpl_render(sketch, figsize=(12, 16), filename=png_file, dpi=130)
    assert os.path.getsize(png_file) > 0
    print(f"  OK  PNG -> {png_file}")


def test_render():
    render_demo()


if __name__ == "__main__":
    print("make_spring / add_spring")
    test_endpoints_and_counts()
    test_width_and_lead()
    test_short_spring_lead_clamped()
    test_helix_style()
    test_linewidth()
    test_bad_style()
    test_add_spring_component()
    test_annotation()
    render_demo()
    print("All spring tests passed.")
