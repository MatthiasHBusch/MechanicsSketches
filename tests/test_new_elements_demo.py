# -*- coding: utf-8 -*-
"""
Visual demo + regression test for the new API elements (2026-07):

  P1a: linestyle for make_circle / make_polygon / make_arc
  P1b: make_polyline (open polyline with linestyle)
  P1c: add_ground_hatching / add_wall_hatching
  P2a: add_angle_arc
  P2b: add_right_angle_marker
  P3 : add_torsion_spring, add_leader_line, make_ellipse

Renders ONE sketch containing all new elements with BOTH renderers:
  tests/test_new_elements_demo_qt.pdf   (Qt renderer, default)
  tests/test_new_elements_demo_mpl.pdf  (matplotlib renderer)

Run directly:  py tests/test_new_elements_demo.py
Or via pytest: py -m pytest tests/test_new_elements_demo.py -x -q
"""
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import *  # noqa: F401,F403

S = 30.0
TF = 30.0
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _label(sketch, x, y, text):
    add_to_sketch(sketch, make_text(x, y, text, fontsize=0.6 * TF, ha="left", va="center"))


def build_demo_sketch():
    sketch = create_sketch("New Elements Demo")
    import math

    # =====================================================================
    # Row A (y = 0): linestyle on circle / polygon / arc + ellipse
    # =====================================================================
    _label(sketch, -6 * S, 3 * S, "A: linestyle + ellipse")

    add_to_sketch(sketch, make_circle(0, 0, 1.5 * S, linewidth=0.05 * S,
                                      facecolor="none", linestyle="dashed"))
    add_to_sketch(sketch, make_circle(4 * S, 0, 1.5 * S, linewidth=0.05 * S,
                                      facecolor="none", linestyle="dotted"))
    add_to_sketch(sketch, make_rectangle(6.5 * S, -1.5 * S, 10.5 * S, 1.5 * S,
                                         linewidth=0.05 * S, facecolor="none",
                                         linestyle="dashed"))
    add_to_sketch(sketch, make_polygon([(11.5 * S, -1.5 * S), (14.5 * S, -1.5 * S),
                                        (13 * S, 1.5 * S)],
                                       linewidth=0.05 * S, facecolor="none",
                                       linestyle=(4, 2, 1, 2)))  # custom dash-dot
    add_to_sketch(sketch, make_arc(17 * S, 0, 3 * S, 3 * S, theta1=0, theta2=270,
                                   linewidth=0.05 * S, linestyle="dashed"))
    # Rotated filled ellipse (axonometric disc) + dashed ellipse outline
    add_to_sketch(sketch, make_ellipse(21.5 * S, 0, 2 * S, 0.9 * S, angle_deg=30,
                                       linewidth=0.05 * S, facecolor="#e8e8e8"))
    add_to_sketch(sketch, make_ellipse(26.5 * S, 0, 2 * S, 0.9 * S, angle_deg=-20,
                                       linewidth=0.05 * S, facecolor="none",
                                       linestyle="dashed"))

    # =====================================================================
    # Row B (y = -8S): make_polyline (open, solid / dashed / custom)
    # =====================================================================
    yB = -8 * S
    _label(sketch, -6 * S, yB + 2 * S, "B: polyline")

    zigzag = [(i * S, yB + (1.2 * S if i % 2 else 0)) for i in range(7)]
    add_to_sketch(sketch, make_polyline(zigzag, linewidth=0.05 * S))

    sine = [(8 * S + t / 40 * 6 * S, yB + 1.2 * S * math.sin(2 * math.pi * t / 40))
            for t in range(41)]
    add_to_sketch(sketch, make_polyline(sine, linewidth=0.05 * S, linestyle="dashed"))

    parab = [(16 * S + t / 40 * 6 * S, yB + 1.5 * S * (t / 40) ** 2)
             for t in range(41)]
    add_to_sketch(sketch, make_polyline(parab, linewidth=0.05 * S, linestyle=(5, 3)))

    # =====================================================================
    # Row C (y = -16S): ground / wall hatching
    # =====================================================================
    yC = -16 * S
    _label(sketch, -6 * S, yC + 2 * S, "C: hatching")

    add_ground_hatching(sketch, 2.5 * S, yC, length=5 * S, scale_factor=S)
    add_ground_hatching(sketch, 9.5 * S, yC, length=5 * S, scale_factor=S, up=True)
    add_wall_hatching(sketch, 14.5 * S, yC, length=5 * S, scale_factor=S)          # left
    add_wall_hatching(sketch, 18.5 * S, yC, length=5 * S, scale_factor=S, side="right")
    add_ground_hatching(sketch, 24 * S, yC, length=5 * S, angle_deg=30, scale_factor=S)

    # =====================================================================
    # Row D (y = -26S): angle arcs + right-angle markers
    # =====================================================================
    yD = -26 * S
    _label(sketch, -6 * S, yD + 4 * S, "D: angle arc / right angle")

    import math as m

    # Angle arc with arrow at end + label
    add_to_sketch(sketch, make_line(0, yD, 4.5 * S, yD, linewidth=0.04 * S))
    add_to_sketch(sketch, make_line(0, yD, 4.5 * S * m.cos(m.radians(50)),
                                    yD + 4.5 * S * m.sin(m.radians(50)),
                                    linewidth=0.04 * S))
    add_angle_arc(sketch, 0, yD, radius=3 * S, theta1=0, theta2=50, scale_factor=S,
                  annotation=r"$\varphi$", fontsize_scale=TF / S)

    # Angle arc with arrows at both ends
    add_to_sketch(sketch, make_line(8 * S, yD, 12.5 * S, yD, linewidth=0.04 * S))
    add_to_sketch(sketch, make_line(8 * S, yD, 8 * S, yD + 4.5 * S, linewidth=0.04 * S))
    add_angle_arc(sketch, 8 * S, yD, radius=3 * S, theta1=0, theta2=90, scale_factor=S,
                  annotation=r"$\alpha$", arrow="both", fontsize_scale=TF / S)

    # Angle arc with arrow at start / without arrow
    add_angle_arc(sketch, 15 * S, yD, radius=3 * S, theta1=20, theta2=120, scale_factor=S,
                  annotation=r"$\beta$", arrow="start", fontsize_scale=TF / S)
    add_angle_arc(sketch, 20 * S, yD, radius=2.5 * S, theta1=-30, theta2=60, scale_factor=S,
                  arrow="none")

    # Right-angle markers
    add_to_sketch(sketch, make_line(24 * S, yD, 28 * S, yD, linewidth=0.04 * S))
    add_to_sketch(sketch, make_line(24 * S, yD, 24 * S, yD + 4 * S, linewidth=0.04 * S))
    add_right_angle_marker(sketch, 24 * S, yD, angle_deg=0, scale_factor=S)

    add_to_sketch(sketch, make_line(30 * S, yD, 34 * S, yD, linewidth=0.04 * S))
    add_to_sketch(sketch, make_line(30 * S, yD, 30 * S, yD + 4 * S, linewidth=0.04 * S))
    add_right_angle_marker(sketch, 30 * S, yD, angle_deg=0, scale_factor=S, style="square")

    # =====================================================================
    # Row E (y = -36S): torsion spring + leader lines
    # =====================================================================
    yE = -36 * S
    _label(sketch, -6 * S, yE + 3 * S, "E: torsion spring / leader")

    # Torsion spring around a hinge at the base of a bar (Knick style)
    add_to_sketch(sketch, make_line(2 * S, yE, 2 * S, yE + 5 * S, linewidth=0.08 * S, layer=6))
    add_hinge(sketch, 2 * S, yE, scale_factor=S * 0.7)
    add_torsion_spring(sketch, 2 * S, yE, scale_factor=S, annotation=r"$c$",
                       fontsize_scale=TF / S)

    # Leader lines: straight / squiggle / bezier, pointing to labels
    for i, style in enumerate(("straight", "squiggle", "bezier")):
        x0 = (8 + 6 * i) * S
        add_to_sketch(sketch, make_circle(x0, yE, 0.12 * S, linewidth=0.03 * S,
                                          facecolor="black"))
        add_leader_line(sketch, x0, yE, x0 + 3 * S, yE + 2.5 * S, style=style,
                        scale_factor=S)
        add_to_sketch(sketch, make_text(x0 + 3.4 * S, yE + 2.6 * S, r"$P$",
                                        fontsize=TF, ha="left", va="center"))

    return sketch


def test_qt_render():
    """Render the demo sketch with the Qt renderer (default render())."""
    sketch = build_demo_sketch()
    out = os.path.join(SCRIPT_DIR, "test_new_elements_demo_qt.pdf")
    render(sketch, filename=out, dpi=300)
    assert os.path.exists(out) and os.path.getsize(out) > 0


def test_mpl_render():
    """Render the demo sketch with the matplotlib renderer."""
    sketch = build_demo_sketch()
    out = os.path.join(SCRIPT_DIR, "test_new_elements_demo_mpl.pdf")
    mpl_render(sketch, figsize=(16, 12), filename=out, dpi=300)
    assert os.path.exists(out) and os.path.getsize(out) > 0


if __name__ == "__main__":
    test_qt_render()
    print("Qt renderer OK")
    test_mpl_render()
    print("matplotlib renderer OK")
