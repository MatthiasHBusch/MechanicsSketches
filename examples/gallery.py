# -*- coding: utf-8 -*-
"""Contact sheet of ALL elements and primitives of MechanicsSketches.

Every entry of the registry is drawn once with typical parameters in its own
cell, with its type name and German label underneath - to review the visual
language of the library at a glance.

Usage:
    python examples/gallery.py OUTPUT [--dpi N] [--columns N] [--only NAME,NAME]

    OUTPUT     .pdf, .png or .svg file to write (not part of the repository)

Example:
    python examples/gallery.py gallery.png --dpi 150

The second sheet, ``gallery_context.py``, shows the elements new or changed in
1.5 in small exercise scenes.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from MechanicsSketches import add_beam, add_text, add_to_sketch, create_sketch, render  # noqa: E402
from MechanicsSketches import registry  # noqa: E402

S = 30.0             # unit of the sheet: cells are 10 S x 8 S
SF = 0.45 * S        # symbol scale_factor used throughout
FS = 20              # label font size (sketch units)
CELL_W, CELL_H = 10 * S, 8 * S

# Example parameters per element, relative to the cell centre (0, 0).
EXAMPLES = {
    "pinned_support": dict(annotation="$A$"),
    "roller_support": dict(annotation="$B$"),
    "fixed_support": dict(annotation="$A$"),
    "sleeve_support": dict(),
    "ground_hatching": dict(length=5 * S),
    "wall_hatching": dict(length=4 * S),
    "beam": dict(ax=-4 * S, ay=0, bx=4 * S, by=0, facecolor="#e8e8e8", fibre="bottom",
                 annotation="$EI$"),
    "truss": dict(ax=-3.5 * S, ay=-2 * S, bx=3.5 * S, by=2 * S, scale_factor=0.08 * S,
                  annotation="$S_1$"),
    "hinge": dict(annotation="$G$"),
    "arrow": dict(cx=-3 * S, length=5 * S, annotation="$x$"),
    "force": dict(annotation="$F$"),
    "force_pull": dict(cy=1.5 * S, annotation="$F$"),
    "force_normal": dict(annotation="$F_z$"),
    "moment": dict(annotation="$M$"),
    "moment_arrow": dict(annotation="$M_x$"),
    "moment_arrow_pull": dict(cy=1.5 * S, annotation="$M_t$"),
    "distributed_load": dict(length=7 * S, distribution="-0.5", tip_at_surface=True,
                             annotation="$q_0$", cy=-1.5 * S),
    "shear_distributed_load": dict(length=7 * S, annotation=r"$\tau_0$"),
    "pressure": dict(annotation="$p$"),
    "gear_cut": dict(r_i=0.6 * S, r_a=2.5 * S, b=1.6 * S, scale_factor=S),
    "gear_side": dict(r_i=0.6 * S, r_a=2.5 * S, scale_factor=S),
    "coordinate_system": dict(cx=-1 * S, cy=1 * S, angle_deg=-90, ax1="$z$", ax2="$x$",
                              ax3="$y$", scale_factor=0.6 * S),
    "dimension_arrow": dict(length=6 * S, annotation="$l$", helper_line_1_length=20,
                            helper_line_2_length=20),
    "dimension_thickness": dict(thickness=1.2 * S, angle_deg=90, annotation="$t$"),
    "dimension_arrow_pp": dict(ax=-3 * S, ay=-1 * S, bx=3 * S, by=1 * S, annotation="$a$"),
    "dimension_thickness_pp": dict(ax=-0.6 * S, ay=0, bx=0.6 * S, by=0, annotation="$d$"),
    "angle_arc": dict(cx=-2 * S, cy=-1.5 * S, radius=3 * S, theta1=0, theta2=50,
                      annotation=r"$\varphi$"),
    "right_angle_marker": dict(scale_factor=S),
    "leader_line": dict(x0=-3 * S, y0=-2 * S, x1=3 * S, y1=2 * S, style="squiggle"),
    "spring": dict(ax=0, ay=2.5 * S, bx=0, by=-2.5 * S, annotation="$c$"),
    "torsion_spring": dict(scale_factor=S, annotation="$c_T$"),
    "damper": dict(ax=0, ay=2.5 * S, bx=0, by=-2.5 * S, annotation="$d$"),
    "mass": dict(width=3 * S, height=2 * S, facecolor="lightgray", com_marker=True,
                 annotation="$m$"),
    "center_of_mass": dict(scale_factor=S, annotation="$S$"),
    "point": dict(scale_factor=S, annotation="$P$"),
    "rope": dict(ax=-3 * S, ay=-2 * S, bx=3 * S, by=2 * S, annotation="$S$"),
    "pulley": dict(radius=1.5 * S, mount=True, annotation="$R$", cy=-1 * S),
    "pendulum_support": dict(ax=0, ay=2.5 * S, bx=0, by=-2 * S, ground="b", annotation="$S$"),
    "shear_hinge": dict(annotation="$G$"),
    "normal_force_hinge": dict(annotation="$G$"),
    "parallel_guide": dict(annotation="$A$"),
    "spring_support": dict(cy=1.5 * S, annotation="$c$"),
    "torsion_spring_support": dict(annotation="$c_T$"),
    "rigid_corner": dict(cx=-2 * S, cy=2 * S, angle_deg=-90),
    "cut_forces": dict(),
    "stress_element": dict(size=2.4 * S, scale_factor=0.5 * S, facecolor="lightblue"),
    "cross_section": dict(shape="I", b=2.4 * S, h=3.6 * S, t=0.3 * S, tf=0.45 * S,
                          scale_factor=0.3 * S, hatching=True, facecolor="white",
                          centroid=True, centroid_axes=True),
    "center_line": dict(ax=-4 * S, ay=0, bx=4 * S, by=0),
    "break_line": dict(ax=0, ay=-1.5 * S, bx=0, by=1.5 * S),
    "curved_beam": dict(cy=-2.5 * S, radius=3.5 * S, theta1=10, theta2=170,
                        facecolor="#e8e8e8", annotation="$R$"),
    "deflected_beam": dict(ax=-4 * S, ay=0, bx=4 * S, by=0, amplitude=1 * S, centerline=True,
                           undeformed=True, facecolor="#e8e8e8"),
    "internal_force_diagram": dict(ax=-3.5 * S, ay=1 * S, bx=3.5 * S, by=1 * S, values="1 - 2*t",
                                   scale=1.2 * S, annotation="$Q$", label_start="$A$",
                                   label_end="$-B$"),
    # primitives
    "line": dict(x0=-3 * S, y0=-2 * S, x1=3 * S, y1=2 * S, lw=0.05 * SF),
    "circle": dict(x=0, y=0, r=2 * S, lw=0.05 * SF),
    "arc": dict(x=0, y=0, width=4 * S, height=4 * S, theta1=0, theta2=270, lw=0.05 * SF),
    "polygon": dict(points=[(-3 * S, -2 * S), (3 * S, -2 * S), (0, 2 * S)], lw=0.05 * SF,
                    facecolor="#e8e8e8"),
    "rectangle": dict(x0=-3 * S, y0=-1.5 * S, x1=3 * S, y1=1.5 * S, lw=0.05 * SF),
    "polyline": dict(points=[(-3 * S, -1 * S), (-1 * S, 2 * S), (1 * S, -2 * S), (3 * S, 1 * S)],
                     lw=0.05 * SF, linestyle="dashed"),
    "ellipse": dict(x=0, y=0, rx=3 * S, ry=1.5 * S, angle=20, lw=0.05 * SF),
    "text": dict(x=0, y=0, text=r"$F = m\,a$", fontsize=30),
}

# Elements that read better on a short beam piece.
ON_BEAM = {"shear_hinge": (-3, 3), "normal_force_hinge": (-3, 3), "hinge": (-3, 3),
           "cut_forces": (-4, 0), "parallel_guide": (0, 4), "torsion_spring_support": (0, 4),
           "fixed_support": (0, 4), "sleeve_support": (0, 4), "pinned_support": (-3, 3),
           "roller_support": (-3, 3), "force": (-3, 3), "moment": (-3, 3)}


def element_object(name, ox, oy):
    """The example object of ``name``, placed with its cell centre at (ox, oy)."""
    spec = registry.get_spec(name)
    params = dict(EXAMPLES.get(name, {}))
    if spec.kind == "component":
        params.setdefault("scale_factor", SF)
        if "fontsize" in spec.param_names:
            params.setdefault("fontsize", FS)
    for a, b in spec.anchors:
        params[a] = params.get(a, 0.0) + ox
        params[b] = params.get(b, 0.0) + oy
    if "points" in params:
        params["points"] = [(x + ox, y + oy) for x, y in params["points"]]
    if spec.kind == "component" and not spec.anchors:
        raise RuntimeError(name)
    return registry.create(name, **params)


def build(names, columns):
    sketch = create_sketch("MechanicsSketches gallery")
    for i, name in enumerate(names):
        col, row = i % columns, i // columns
        ox, oy = col * CELL_W, -row * CELL_H
        if name in ON_BEAM:
            x0, x1 = ON_BEAM[name]
            add_beam(sketch, ox + x0 * S, oy, ox + x1 * S, oy, scale_factor=SF)
        if name == "rigid_corner":          # a frame corner: column and girder
            add_beam(sketch, ox - 2 * S, oy - 2.5 * S, ox - 2 * S, oy + 2 * S, scale_factor=SF)
            add_beam(sketch, ox - 2 * S, oy + 2 * S, ox + 3 * S, oy + 2 * S, scale_factor=SF)
        add_to_sketch(sketch, element_object(name, ox, oy))
        spec = registry.get_spec(name)
        add_text(sketch, ox, oy - 3.4 * S, f"{name} ({spec.label_de})", fontsize=13)
    return sketch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", help=".pdf, .png or .svg file to write")
    parser.add_argument("--dpi", type=float, default=150, help="raster resolution (default 150)")
    parser.add_argument("--columns", type=int, default=6, help="cells per row (default 6)")
    parser.add_argument("--only", default="", help="comma-separated element names")
    args = parser.parse_args(argv)
    names = [n.strip() for n in args.only.split(",") if n.strip()] or registry.element_names()
    render(build(names, args.columns), args.output, dpi=args.dpi)
    return 0


if __name__ == "__main__":
    sys.exit(main())
