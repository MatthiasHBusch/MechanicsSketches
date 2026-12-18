# -*- coding: utf-8 -*-
"""Second gallery sheet: the elements new or changed in 1.5, each in a small exercise scene.

Where ``gallery.py`` shows every element alone, this sheet puts the new and
reworked ones into the situations they are made for (a beam with its N/Q/M
diagrams, a free body at a cut, a mass-spring-damper system, a frame corner,
a stress distribution beside a cross-section ...), so their proportions can be
judged against the beams, supports and labels around them.

Usage:
    python examples/gallery_context.py OUTPUT [--dpi N] [--renderer qt|mpl]

    OUTPUT     .pdf, .png or .svg file to write (not part of the repository)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import *  # noqa: E402,F401,F403

S = 30.0              # unit of the sheet
SF = 0.45 * S         # symbol scale_factor (beam height 0.8*SF)
H = 0.4 * SF          # beam half height
FS = 20               # label size (sketch units)
CELL_W, CELL_H = 14 * S, 12 * S


def beam_diagrams(sk, ox, oy):
    """Simply supported beam under q0 with its Q and M diagrams."""
    L = 8 * S
    x0 = ox - L / 2
    y = oy + 4 * S
    add_beam(sk, x0, y, x0 + L, y, scale_factor=SF)
    add_pinned_support(sk, x0, y - H, scale_factor=SF, annotation="$A$", fontsize=FS)
    add_roller_support(sk, x0 + L, y - H, scale_factor=SF, annotation="$B$", fontsize=FS)
    add_distributed_load(sk, ox, y + H, length=L, scale_factor=SF, distribution=-0.4,
                         tip_at_surface=True, annotation="$q_0$", fontsize=FS)
    add_internal_force_diagram(sk, x0, oy + 0.3 * S, x0 + L, oy + 0.3 * S, values="1 - 2*t",
                               scale=1.0 * S, scale_factor=SF, annotation="$Q$",
                               label_start=r"$\frac{q_0 l}{2}$", label_end=r"$-\frac{q_0 l}{2}$",
                               fontsize=FS)
    add_internal_force_diagram(sk, x0, oy - 2.7 * S, x0 + L, oy - 2.7 * S, values="4*t*(1-t)",
                               scale=1.2 * S, scale_factor=SF, annotation="$M$",
                               label_extremum=r"$\frac{q_0 l^2}{8}$", fontsize=FS)


def jumps(sk, ox, oy):
    """Cantilever with a force: Q with a jump (two fields), M linear, axis arrow.

    Clamp on the left, z downward: Q = +F left of the force, M = -F (l/2 - x).
    """
    L = 8 * S
    x0 = ox - L / 2
    y = oy + 3.5 * S
    add_beam(sk, x0, y, x0 + L, y, scale_factor=SF)
    add_fixed_support(sk, x0, y, scale_factor=SF, abs_length=1.6 * S)
    add_force(sk, x0 + 0.5 * L, y + H, scale_factor=SF, annotation="$F$", fontsize=FS,
              tip_at_surface=True)
    yq = oy - 0.3 * S
    add_internal_force_diagram(sk, x0, yq, x0 + 0.5 * L, yq, values=1, scale=0.7 * S,
                               scale_factor=SF, annotation="$Q$", label_start="$F$", fontsize=FS)
    add_internal_force_diagram(sk, x0 + 0.5 * L, yq, x0 + L, yq, values=0, scale=0.7 * S,
                               scale_factor=SF, baseline="arrow", fontsize=FS)
    ym = oy - 4.6 * S
    add_internal_force_diagram(sk, x0, ym, x0 + 0.5 * L, ym, values=[-1, 0], scale=1.2 * S,
                               scale_factor=SF, annotation="$M$", label_start=r"$-\frac{Fl}{2}$",
                               fontsize=FS)
    add_internal_force_diagram(sk, x0 + 0.5 * L, ym, x0 + L, ym, values=0, scale=1.2 * S,
                               scale_factor=SF, baseline="arrow", fontsize=FS)


def free_body(sk, ox, oy):
    """Cut forces at both faces of a cut (positive by the German convention)."""
    y = oy + 0.5 * S
    add_beam(sk, ox - 6.8 * S, y, ox - 3.4 * S, y, scale_factor=SF)
    add_cut_forces(sk, ox - 3.4 * S, y, scale_factor=SF, fontsize=FS, cut_line=True)
    add_beam(sk, ox + 3.4 * S, y, ox + 6.8 * S, y, scale_factor=SF)
    add_cut_forces(sk, ox + 3.4 * S, y, scale_factor=SF, face="negative", fontsize=FS,
                   cut_line=True)
    add_coordinate_system(sk, ox - 5.5 * S, oy - 3 * S, angle_deg=-90, scale_factor=0.5 * S,
                          ax1="$z$", ax2="$x$", ax3="$y$", fontsize=FS)
    add_text(sk, ox + 2 * S, oy - 3 * S, "positives / negatives Schnittufer", fontsize=14)


def joints(sk, ox, oy):
    """Beam with shear-force and normal-force hinge between a clamp and a roller."""
    L = 11 * S
    x0 = ox - L / 2
    add_beam(sk, x0, oy, x0 + L, oy, scale_factor=SF, fibre="bottom")
    add_fixed_support(sk, x0, oy, scale_factor=SF, annotation="$A$", fontsize=FS)
    add_shear_hinge(sk, x0 + 3.5 * S, oy, scale_factor=SF, annotation="$G_Q$", fontsize=FS)
    add_normal_force_hinge(sk, x0 + 7 * S, oy, scale_factor=SF, annotation="$G_N$", fontsize=FS)
    add_roller_support(sk, x0 + L, oy - H, scale_factor=SF, annotation="$B$", fontsize=FS)
    add_spring_support(sk, x0 + 8.6 * S, oy - H, scale_factor=SF, annotation="$c$", fontsize=FS)
    add_moment(sk, x0 + 5.25 * S, oy, scale_factor=SF, radius=1.4, annotation="$M_0$",
               fontsize=FS)


def frame(sk, ox, oy):
    """Frame: rigid corner, pendulum support, parallel guide, torsion-spring support."""
    xa, ya = ox - 4 * S, oy - 3.5 * S
    xb, yb = xa, oy + 2.5 * S
    xc = ox + 3 * S
    add_beam(sk, xa, ya, xb, yb, scale_factor=SF)
    add_beam(sk, xb, yb, xc, yb, scale_factor=SF)
    add_rigid_corner(sk, xb, yb, angle_deg=-90, corner_angle=90, scale_factor=SF)
    add_torsion_spring_support(sk, xa, ya, angle_deg=90, scale_factor=SF, annotation="$c_T$",
                               fontsize=FS)
    add_pendulum_support(sk, xc, yb, xc, yb - 4 * S, scale_factor=SF, ground="b",
                         annotation="$S$", fontsize=FS)
    add_parallel_guide(sk, xc + 3 * S, yb, angle_deg=180, scale_factor=SF, annotation="$C$",
                       fontsize=FS)
    add_beam(sk, xc, yb, xc + 3 * S, yb, scale_factor=SF)
    add_hinge(sk, xc, yb, scale_factor=SF)
    add_distributed_load(sk, (xb + xc) / 2, yb + H, length=xc - xb, scale_factor=SF,
                         distribution="-(0.25 + 0.35*t)", tip_at_surface=True,
                         label_start="$q_0$", label_end="$q_1$", fontsize=FS)


def vibration(sk, ox, oy):
    """Mass on a spring and a damper in parallel; a rope over a pulley."""
    yg = oy - 3.5 * S
    add_ground_hatching(sk, ox - 3 * S, yg, 4 * S, scale_factor=SF)
    xm, ym = ox - 3 * S, oy + 1 * S
    add_mass(sk, xm, ym, width=3.5 * S, height=1.8 * S, scale_factor=SF, facecolor="#e8e8e8",
             com_marker=True, annotation="$m$", fontsize=FS)
    add_spring(sk, xm - 1 * S, ym - 0.9 * S, xm - 1 * S, yg, scale_factor=SF, coils=5,
               annotation="$c$", fontsize=FS)
    add_damper(sk, xm + 1 * S, ym - 0.9 * S, xm + 1 * S, yg, scale_factor=SF, annotation="$d$",
               fontsize=FS, offsetx=0)
    r = 1.4 * S
    px, py = xm + r, oy + 3.6 * S
    add_pulley(sk, px, py, radius=r, scale_factor=SF, mount=True)
    add_rope(sk, xm, ym + 0.9 * S, xm, py, scale_factor=SF)
    add_rope(sk, px + r, py, px + r, oy - 1.0 * S, scale_factor=SF, annotation="$S$",
             fontsize=FS)
    add_mass(sk, px + r, oy - 1.8 * S, width=1.4 * S, height=1.4 * S, scale_factor=SF,
             annotation="$m_2$", fontsize=FS)
    add_arrow(sk, xm - 2.6 * S, ym - 0.4 * S, length=1.2 * S, angle_deg=-90, scale_factor=SF,
              annotation="$x(t)$", fontsize=FS)


def stresses(sk, ox, oy):
    """Stress element with increments, and a rotated one."""
    add_stress_element(sk, ox - 3 * S, oy, size=2.6 * S, scale_factor=SF,
                       label_sigma_x=r"$\sigma_x+\mathrm{d}\sigma_x$",
                       label_sigma_y=r"$\sigma_y+\mathrm{d}\sigma_y$",
                       label_tau=r"$\tau+\mathrm{d}\tau$", label_sigma_x_neg=r"$\sigma_x$",
                       label_sigma_y_neg=r"$\sigma_y$", label_tau_neg=r"$\tau$", fontsize=16)
    add_stress_element(sk, ox + 3.5 * S, oy, size=2 * S, angle_deg=30, scale_factor=SF,
                       sigma_y="compression", tau="none", facecolor="#e8eef8",
                       label_sigma_x=r"$\sigma_1$", label_sigma_y=r"$\sigma_2$", fontsize=FS)
    add_angle_arc(sk, ox + 3.5 * S, oy, 2.2 * S, 0, 30, scale_factor=0.6 * SF,
                  annotation=r"$\varphi$", fontsize=FS)


def section_stress(sk, ox, oy):
    """I section with centroid axes and the linear bending stress beside it."""
    add_cross_section(sk, ox - 3 * S, oy, shape="I", b=2.6 * S, h=4.5 * S, t=0.3 * S,
                      tf=0.45 * S, scale_factor=0.6 * SF, hatching=True, facecolor="white",
                      centroid=True, centroid_axes=True, fontsize=FS)
    add_dimension_arrow(sk, ox - 3 * S, oy - 2.25 * S - 0.6 * S, length=2.6 * S, angle_deg=180,
                        scale_factor=0.6 * SF, annotation="$b$", fontsize=FS,
                        helper_line_1_length=10, helper_line_2_length=10)
    # sagging moment: compression at the top, tension at the bottom; the axis is the
    # cut face, positive (tension) values drawn to the right, i.e. away from it
    add_internal_force_diagram(sk, ox + 1.5 * S, oy + 2.25 * S, ox + 1.5 * S, oy - 2.25 * S,
                               values="2*t - 1", scale=1.6 * S, scale_factor=SF, side="left",
                               fill="arrows", spacing=0.9, label_start=r"$\sigma_{\min}$",
                               label_end=r"$\sigma_{\max}$", fontsize=FS)
    add_center_line(sk, ox - 6 * S, oy, ox + 5 * S, oy, scale_factor=SF)
    add_text(sk, ox + 4.6 * S, oy + 0.4 * S, "$y$", fontsize=FS)


def shear_flow(sk, ox, oy):
    """Shear flow along the walls of a U profile (solid diagrams on the centre line)."""
    b, h = 3.2 * S, 4.4 * S
    xw, yt, yb = ox - 1.5 * S, oy + h / 2, oy - h / 2
    for a, c in (((xw, yt), (xw + b, yt)), ((xw, yb), (xw + b, yb)), ((xw, yt), (xw, yb))):
        add_beam(sk, a[0], a[1], c[0], c[1], scale_factor=0.5 * SF, facecolor="#d0d0d0")
    add_internal_force_diagram(sk, xw + b, yt, xw, yt, values=[0, 1], scale=0.8 * S,
                               scale_factor=SF, side="right", fill="solid", signs=False,
                               facecolor="#cfe0f3", label_end=r"$\tau_1$", fontsize=FS)
    add_internal_force_diagram(sk, xw, yb, xw + b, yb, values=[1, 0], scale=0.8 * S,
                               scale_factor=SF, side="right", fill="solid", signs=False,
                               facecolor="#cfe0f3", fontsize=FS)
    add_internal_force_diagram(sk, xw, yt, xw, yb, values="1 + 0.6*4*t*(1-t)", scale=0.8 * S,
                               scale_factor=SF, side="right", fill="solid", facecolor="#cfe0f3",
                               signs=False, label_extremum=r"$\tau_{\max}$", fontsize=FS)


def buckling(sk, ox, oy):
    """Buckled column (Euler case 2), a long member shortened by a double break line."""
    ya, yb = oy - 3.5 * S, oy + 3.5 * S
    x = ox - 3 * S
    add_deflected_beam(sk, x, ya, x, yb, deflection="-sin(pi*t)", amplitude=0.8 * S,
                       scale_factor=SF, centerline=True, undeformed=True, facecolor="#e8e8e8")
    add_pinned_support(sk, x, ya, scale_factor=SF)
    add_roller_support(sk, x, yb, angle_deg=90, scale_factor=SF)
    add_force(sk, x, yb, scale_factor=SF, annotation="$F$", fontsize=FS)
    xb = ox + 2.5 * S
    add_beam(sk, xb, ya, xb, yb, scale_factor=SF)
    add_break_line(sk, xb - 0.9 * S, oy, xb + 0.9 * S, oy, scale_factor=SF, double=True)
    add_fixed_support(sk, xb, ya, angle_deg=90, scale_factor=SF)
    add_center_line(sk, xb, ya - 0.5 * S, xb, yb + 0.5 * S, scale_factor=SF)


def arch(sk, ox, oy):
    """Three-pinned arch: curved beams, hinges, supports, moment with radius."""
    cx, cy, r = ox, oy - 3 * S, 5 * S
    add_curved_beam(sk, cx, cy, radius=r, theta1=90, theta2=180, scale_factor=SF,
                    fibre="inner", annotation="$R$", fontsize=FS)
    add_curved_beam(sk, cx, cy, radius=r, theta1=0, theta2=90, scale_factor=SF)
    add_hinge(sk, cx, cy + r, scale_factor=SF, annotation="$G$", fontsize=FS)
    add_pinned_support(sk, cx - r, cy, scale_factor=SF, annotation="$A$", fontsize=FS)
    add_pinned_support(sk, cx + r, cy, scale_factor=SF, annotation="$B$", fontsize=FS)
    rf = r + H
    add_force(sk, cx + rf * 0.7071, cy + rf * 0.7071, angle_deg=-45, scale_factor=SF,
              annotation="$F$", fontsize=FS, tip_at_surface=True)
    add_point(sk, cx, cy, scale_factor=SF, annotation="$M$", fontsize=FS)


def torsion(sk, ox, oy):
    """Shaft with moment vectors of chosen length and a section with centre of mass."""
    L = 7 * S
    x0 = ox - 5.5 * S
    add_beam(sk, x0, oy, x0 + L, oy, scale_factor=SF, height=1.2 * S, facecolor="#e8e8e8")
    add_fixed_support(sk, x0, oy, scale_factor=SF, abs_length=2 * S)
    add_moment_arrow_pull(sk, x0 + L, oy, angle_deg=90, scale_factor=SF, arrow_length=2.5,
                          annotation="$M_T$", fontsize=FS)
    add_moment_arrow_pull(sk, x0 + 0.5 * L, oy + 0.6 * S, angle_deg=180, scale_factor=SF,
                          arrow_length=2.2, annotation="$M_1$", fontsize=FS)
    add_center_line(sk, x0 - 0.3 * S, oy, x0 + L + 0.3 * S, oy, scale_factor=SF)
    add_cross_section(sk, ox + 5.2 * S, oy, shape="tube", b=3.2 * S, t=0.35 * S,
                      scale_factor=0.6 * SF, hatching=True, facecolor="white")
    add_center_of_mass(sk, ox + 5.2 * S, oy, scale_factor=SF, annotation="$S$", fontsize=FS)


SCENES = [("Q und M (Felder, Vorzeichen, Werte)", beam_diagrams),
          ("Sprung im Q-Verlauf, Achse als Pfeil", jumps),
          ("Schnittgrößen am Schnitt", free_body),
          ("Querkraft-/Normalkraftgelenk, Federlager", joints),
          ("Rahmen: Ecke, Pendelstütze, Führung, Drehfeder", frame),
          ("Masse, Feder, Dämpfer, Rolle, Seil", vibration),
          ("Spannungselemente", stresses),
          ("Querschnitt und Biegespannung", section_stress),
          ("Schubfluss im U-Profil", shear_flow),
          ("Knickstab, Bruchlinie, Mittellinie", buckling),
          ("Dreigelenkbogen", arch),
          ("Welle: Momentenpfeile, Rohrquerschnitt", torsion)]


def build(columns=3):
    sketch = create_sketch("MechanicsSketches gallery: 1.5 elements in context")
    for i, (title, scene) in enumerate(SCENES):
        ox, oy = (i % columns) * CELL_W, -(i // columns) * CELL_H
        scene(sketch, ox, oy)
        add_text(sketch, ox, oy - 5.4 * S, title, fontsize=15)
    return sketch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", help=".pdf, .png or .svg file to write")
    parser.add_argument("--dpi", type=float, default=150, help="raster resolution (default 150)")
    parser.add_argument("--renderer", choices=("qt", "mpl"), default="qt",
                        help="qt = render (default), mpl = mpl_render")
    args = parser.parse_args(argv)
    sketch = build()
    if args.renderer == "qt":
        render(sketch, args.output, dpi=args.dpi)
    else:
        mpl_render(sketch, figsize=(3 * CELL_W / 72 * 1.1, 4 * CELL_H / 72 * 1.1),
                   filename=args.output, dpi=args.dpi)
    return 0


if __name__ == "__main__":
    sys.exit(main())
