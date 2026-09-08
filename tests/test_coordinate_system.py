"""
Visual test for coordinate_system label offsets.

Verifies that offset_axN_x/y always act in the unrotated scene frame,
regardless of the coordinate system's angle_deg.

Usage:
    python -m MechanicsSketches.tests.test_coordinate_system
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from MechanicsSketches.base import create_sketch, add_to_sketch, make_text
from MechanicsSketches.elements import add_coordinate_system

OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))


def test_coordinate_system_offsets():
    sketch = create_sketch("Coordinate System Offsets")
    S = 30

    # Row 1: rotation only, no offsets — sanity check
    cy = 0
    for i, ang in enumerate([0, 45, 90, 180, 270]):
        cx = i * 250
        add_coordinate_system(sketch, cx=cx, cy=cy, angle_deg=ang, scale_factor=S)
        add_to_sketch(sketch, make_text(cx, cy - 150, f"angle={ang}°, no offsets",
                                        fontsize=14, ha="center", va="top"))

    # Row 2: identical positive offsets on all 3 labels
    # Expected: each label moved by the SAME (+60, +60) vector regardless of cs rotation
    # (scene-frame translation, i.e. always up-right in screen coordinates).
    cy = -350
    for i, ang in enumerate([0, 45, 90, 180, 270]):
        cx = i * 250
        add_coordinate_system(sketch, cx=cx, cy=cy, angle_deg=ang, scale_factor=S,
                              offset_ax1_x=60, offset_ax1_y=60,
                              offset_ax2_x=60, offset_ax2_y=60,
                              offset_ax3_x=60, offset_ax3_y=60)
        add_to_sketch(sketch, make_text(cx, cy - 150, f"angle={ang}°, all offsets +60,+60",
                                        fontsize=12, ha="center", va="top"))

    # Row 3: per-axis offsets (ax1 only, +90 in scene x)
    # Expected: only the ax1 label shifts right by 90 (scene frame), ax2/ax3 stay put.
    cy = -700
    for i, ang in enumerate([0, 45, 90, 180, 270]):
        cx = i * 250
        add_coordinate_system(sketch, cx=cx, cy=cy, angle_deg=ang, scale_factor=S,
                              offset_ax1_x=90, offset_ax1_y=0)
        add_to_sketch(sketch, make_text(cx, cy - 150, f"angle={ang}°, ax1 +90 in scene x",
                                        fontsize=12, ha="center", va="top"))

    from MechanicsSketches.qt_renderer import render
    out = os.path.join(OUTPUT_DIR, "debug_coordinate_system_offsets_qt.pdf")
    render(sketch, filename=out)
    print(f"Written: {out}")


def test_coordinate_system_abs_lengths():
    """Absolute axis lengths: arrow tips must land at cx + abs_length_ax1 etc.,
    independent of scale_factor."""
    from MechanicsSketches.elements import make_coordinate_system

    for S in [10, 30, 60]:
        prims = make_coordinate_system(cx=100, cy=50, scale_factor=S,
                                       abs_length_ax1=120, abs_length_ax2=90)
        # Arrowhead tips are polygon points; find max extent along x and y.
        xs = [p for o in prims if o["type"] == "polygon" for p, _ in o["points"]]
        ys = [p for o in prims if o["type"] == "polygon" for _, p in o["points"]]
        # Tip = shaft end + arrowhead (0.5 local units * S past the shaft)
        assert abs(max(xs) - (100 + 120 + 0.5 * S)) < 1e-6, f"S={S}: ax1 tip {max(xs)}"
        assert abs(max(ys) - (50 + 90 + 0.5 * S)) < 1e-6, f"S={S}: ax2 tip {max(ys)}"

    # Default behaviour unchanged: length 3.0 * scale_factor
    prims = make_coordinate_system(cx=0, cy=0, scale_factor=30)
    xs = [p for o in prims if o["type"] == "polygon" for p, _ in o["points"]]
    assert abs(max(xs) - (3.0 * 30 + 0.5 * 30)) < 1e-6


def test_coordinate_system_abs_lengths_visual():
    sketch = create_sketch("Coordinate System Absolute Lengths")
    S = 30
    for i, (l1, l2) in enumerate([(None, None), (60, 60), (150, 90), (90, 180)]):
        cx = i * 300
        add_coordinate_system(sketch, cx=cx, cy=0, scale_factor=S,
                              abs_length_ax1=l1, abs_length_ax2=l2)
        add_to_sketch(sketch, make_text(cx, -120, f"abs: ax1={l1}, ax2={l2}",
                                        fontsize=12, ha="center", va="top"))

    from MechanicsSketches.qt_renderer import render
    out = os.path.join(OUTPUT_DIR, "debug_coordinate_system_abs_length_qt.pdf")
    render(sketch, filename=out)
    print(f"Written: {out}")


if __name__ == "__main__":
    test_coordinate_system_offsets()
    test_coordinate_system_abs_lengths()
    test_coordinate_system_abs_lengths_visual()
