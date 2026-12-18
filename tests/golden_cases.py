# -*- coding: utf-8 -*-
"""Case definitions for the golden-output regression test.

Every case calls one public ``make_*`` (or a special ``add_*``) function with a
fixed set of arguments. ``tests/golden/<function>.json`` stores the primitive
lists that version 1.1.0 of the library produced for these calls (written by
``python tests/make_golden.py`` BEFORE the 1.2 parametrisation audit), and
``tests/test_golden.py`` checks that the current code still produces exactly
the same drawing.

Only add cases here; never change an existing case, or the stored golden
output no longer matches the call.
"""
import math

S = 30.0


def _tri(t):
    return t


def _sin(t):
    return math.sin(math.pi * t)


def _sign_change(t):
    return 0.5 - t


# function name -> list of (case name, kwargs)
CASES = {
    # --- primitives (base.py) -------------------------------------------
    "make_line": [
        ("default", dict(x0=0, y0=0, x1=10, y1=5)),
        ("styled", dict(x0=-3, y0=2, x1=7.5, y1=-1, linewidth=2.5, layer=3,
                        edgecolor="#cc0000", linestyle=(6, 4))),
    ],
    "make_circle": [
        ("default", dict(x=1, y=2, r=3)),
        ("styled", dict(x=0, y=0, r=1.5, linewidth=0.3, layer=9, facecolor="none",
                        edgecolor="gray", linestyle="dashed")),
    ],
    "make_arc": [
        ("default", dict(x=0, y=0, width=4, height=4, theta1=0, theta2=90)),
        ("ellipse", dict(x=1, y=1, width=6, height=2, theta1=-30, theta2=200, angle=25,
                         linewidth=0.5, linestyle="dotted")),
    ],
    "make_polygon": [
        ("default", dict(points=[(0, 0), (1, 2), (3, 1)])),
        ("styled", dict(points=[[0, 0], [4, 0], [4, 1]], linewidth=0.1, facecolor="lightgray",
                        edgecolor="blue", linestyle="dashdot")),
    ],
    "make_rectangle": [
        ("default", dict(x0=0, y0=0, x1=4, y1=2)),
        ("styled", dict(x0=-1, y0=-1, x1=1, y1=3, linewidth=2, layer=1, facecolor="#e8e8e8")),
    ],
    "make_polyline": [
        ("default", dict(points=[(0, 0), (1, 0.5), (2, 0.8)])),
    ],
    "make_ellipse": [
        ("default", dict(cx=0, cy=0, rx=2, ry=1)),
        ("rotated", dict(cx=3, cy=-2, rx=1, ry=0.5, angle_deg=30, facecolor="none")),
    ],
    "make_text": [
        ("default", dict(x=1, y=2, text="$F$")),
        ("styled", dict(x=0, y=0, text="abc", fontsize=20, layer=11, color="red", ha="left",
                        va="bottom", rotation=30, render_mode="qt")),
    ],
    # --- supports -----------------------------------------------------------
    "make_pinned_support": [
        ("default", dict()),
        ("rot_scaled", dict(cx=10, cy=-5, angle_deg=90, scale_factor=S)),
        ("odd_angle", dict(cx=1, cy=2, angle_deg=-37, scale_factor=0.45 * S)),
    ],
    "make_roller_support": [
        ("default", dict()),
        ("rot_scaled", dict(cx=300, cy=0, angle_deg=180, scale_factor=S)),
        ("odd_angle", dict(cx=-4, cy=7, angle_deg=33, scale_factor=13.5)),
    ],
    "make_fixed_support": [
        ("default", dict()),
        ("length", dict(cx=5, cy=5, angle_deg=90, scale_factor=S, length=1.5)),
        ("abs_length", dict(cx=0, cy=0, angle_deg=180, scale_factor=0.45 * S, abs_length=60)),
    ],
    "make_sleeve_support": [
        ("default", dict()),
        ("rot_scaled", dict(cx=100, cy=50, angle_deg=-90, scale_factor=S)),
    ],
    "make_hinge": [
        ("default", dict()),
        ("scaled", dict(cx=150, cy=10, scale_factor=0.4 * S)),
    ],
    "make_ground_hatching": [
        ("default", dict(cx=0, cy=0, length=5)),
        ("up_rot", dict(cx=10, cy=-90, length=4 * S, angle_deg=15, scale_factor=S * 0.5, up=True)),
    ],
    "make_wall_hatching": [
        ("default", dict(cx=0, cy=0, length=5)),
        ("right", dict(cx=300, cy=0, length=5 * S, angle_deg=10, scale_factor=S, side="right")),
    ],
    # --- members -------------------------------------------------------------
    "make_beam": [
        ("default", dict(ax=0, ay=0, bx=10, by=0)),
        ("inclined", dict(ax=0, ay=0, bx=6 * S, by=3 * S, scale_factor=0.45 * S)),
    ],
    "make_truss": [
        ("default", dict(ax=0, ay=0, bx=10, by=5)),
        ("scaled", dict(ax=1, ay=1, bx=-50, by=80, scale_factor=0.06 * S)),
    ],
    "make_gear_cut": [
        ("default", dict()),
        ("custom", dict(cx=10, cy=20, r_i=0.5 * S, r_a=2 * S, b=S, tooth_fraction=0.0,
                        angle_deg=90, scale_factor=S)),
    ],
    "make_gear_side": [
        ("default", dict()),
        ("custom", dict(cx=-10, cy=5, r_i=10, r_a=60, n_teeth=17, tooth_fraction=0.2,
                        angle_deg=12, scale_factor=S)),
    ],
    # --- loads ---------------------------------------------------------------
    "make_arrow": [
        ("default", dict()),
        ("annot", dict(cx=5, cy=5, length=3 * S, angle_deg=30, scale_factor=S, annotation="$x$",
                       fontsize_scale=0.8, offsetx=3, offsety=-2, rotate_annotation=10)),
        ("abs_font", dict(cx=0, cy=0, length=40, angle_deg=-90, scale_factor=0.12 * S,
                          annotation=r"$\tau$", fontsize=20)),
    ],
    "make_force": [
        ("default", dict()),
        ("annot", dict(cx=150, cy=0, angle_deg=0, scale_factor=S, annotation="$F$")),
        ("tip", dict(cx=10, cy=-20, angle_deg=135, scale_factor=0.6 * S, annotation="$F_1$",
                     fontsize=20, offsetx=5, offsety=5, rotate_annotation=15,
                     tip_at_surface=True, arrow_length=4.0)),
    ],
    "make_force_pull": [
        ("default", dict()),
        ("annot", dict(cx=300, cy=0, angle_deg=90, scale_factor=S, annotation="$S$")),
        ("custom", dict(cx=0, cy=0, angle_deg=-120, scale_factor=0.5 * S, annotation="$F$",
                        fontsize=20, offsetx=-3, offsety=2, rotate_annotation=5, arrow_length=2.0)),
    ],
    "make_force_normal": [
        ("default", dict()),
        ("in_annot", dict(cx=50, cy=50, scale_factor=S, inward=True, annotation="$F_z$",
                          offsetx=2, offsety=1)),
        ("out_annot", dict(cx=0, cy=0, scale_factor=0.5 * S, annotation="$P$", fontsize=20,
                           rotate_annotation=30)),
    ],
    "make_moment": [
        ("default", dict()),
        ("annot", dict(cx=180, cy=0, angle_deg=45, scale_factor=S, annotation="$M$")),
        ("custom", dict(cx=0, cy=0, angle_deg=180, scale_factor=0.5 * S, annotation="$M_0$",
                        fontsize=20, offsetx=2, offsety=-3, rotate_annotation=20)),
    ],
    "make_moment_arrow": [
        ("default", dict()),
        ("annot", dict(cx=10, cy=10, angle_deg=90, scale_factor=S, annotation="$M_x$",
                       tip_at_surface=True)),
    ],
    "make_moment_arrow_pull": [
        ("default", dict()),
        ("annot", dict(cx=10, cy=10, angle_deg=-90, scale_factor=0.5 * S, annotation="$M_t$",
                       fontsize=20, offsetx=1, offsety=1)),
    ],
    "make_distributed_load": [
        ("default", dict()),
        ("uniform", dict(cx=150, cy=0, length=6 * S, scale_factor=S, annotation="$q_0$",
                         tip_at_surface=True, distribution=lambda t: -0.5)),
        ("triangle", dict(cx=0, cy=0, length=5 * S, angle_deg=90, scale_factor=0.5 * S,
                          distribution=_tri, annotation="$q(x)$", fontsize=20,
                          show_distribution_line=False)),
        ("sign_change", dict(cx=0, cy=0, length=4 * S, angle_deg=-30, scale_factor=0.4 * S,
                             distribution=_sign_change, offsetx=2, offsety=2,
                             rotate_annotation=10, annotation="$q$")),
        ("sine", dict(cx=0, cy=0, length=200, scale_factor=20, distribution=_sin)),
    ],
    "make_shear_distributed_load": [
        ("default", dict()),
        ("uniform", dict(cx=150, cy=0, length=6 * S, scale_factor=S, annotation=r"$\tau_0$")),
        ("triangle", dict(cx=0, cy=0, length=5 * S, angle_deg=180, scale_factor=0.5 * S,
                          distribution=lambda t: 0.5 * (1 - t), show_distribution_line=False,
                          tip_at_surface=True, annotation="$t$", fontsize=20)),
        ("negative", dict(cx=0, cy=0, length=4 * S, scale_factor=0.4 * S,
                          distribution=lambda t: -0.4)),
    ],
    "make_pressure": [
        ("default", dict()),
        ("custom", dict(cx=5, cy=5, scale_factor=S, n=6, annotation="$p$", angle_deg=15,
                        inward=True, offsetx=1, offsety=1, rotate_annotation=10)),
    ],
    # --- dimensions & annotations -------------------------------------------
    "make_coordinate_system": [
        ("default", dict()),
        ("beam", dict(cx=-60, cy=30, angle_deg=-90, scale_factor=0.5 * S, ax1="$z$", ax2="$x$",
                      ax3="$y$", fontsize=20)),
        ("custom", dict(cx=0, cy=0, angle_deg=180, scale_factor=0.6 * S, ax1="$y$", ax2="$z$",
                        ax3="", last_axis_out_of_image=False, fontsize_scale=0.8,
                        rotate_annotation=5, offset_ax1_x=1, offset_ax1_y=2, offset_ax2_x=-1,
                        offset_ax2_y=0.5, abs_length_ax1=60, abs_length_ax2=45)),
        ("cross", dict(cx=1, cy=1, ax3="$x$", last_axis_out_of_image=False, offset_ax3_x=0.3,
                       offset_ax3_y=-0.2)),
    ],
    "make_dimension_arrow": [
        ("default", dict()),
        ("annot", dict(cx=150, cy=-30, length=10 * S, angle_deg=180, scale_factor=0.6 * S,
                       annotation="$l$", fontsize=20, helper_line_1_length=20,
                       helper_line_2_length=35)),
        ("vertical", dict(cx=0, cy=0, length=3 * S, angle_deg=90, scale_factor=0.4 * S,
                          annotation="$h$", fontsize_scale=1.2, offsetx=-3, offsety=1,
                          rotate_annotation=90)),
    ],
    "make_dimension_thickness": [
        ("default", dict()),
        ("annot", dict(cx=0, cy=0, thickness=0.5 * S, angle_deg=90, scale_factor=0.4 * S,
                       annotation="$t$", fontsize=20, offsetx=1, offsety=-1, rotate_annotation=5)),
    ],
    "make_angle_arc": [
        ("default", dict(cx=0, cy=0, radius=3, theta1=0, theta2=50)),
        ("both", dict(cx=10, cy=10, radius=2 * S, theta1=30, theta2=120, scale_factor=0.5 * S,
                      annotation=r"$\alpha$", arrow="both", fontsize=20, offsetx=1, offsety=1)),
        ("start", dict(cx=0, cy=0, radius=60, theta1=-90, theta2=0, scale_factor=S,
                       arrow="start", annotation=r"$\varphi$")),
        ("none", dict(cx=0, cy=0, radius=60, theta1=0, theta2=45, scale_factor=S, arrow="none")),
    ],
    "make_right_angle_marker": [
        ("default", dict(cx=0, cy=0)),
        ("square", dict(cx=10, cy=5, angle_deg=30, scale_factor=S, style="square")),
    ],
    "make_spring": [
        ("default", dict(ax=0, ay=0, bx=0, by=-6)),
        ("annot", dict(ax=0, ay=0, bx=0, by=-6 * S, scale_factor=S, coils=7, annotation="$c$")),
        ("helix", dict(ax=0, ay=0, bx=5 * S, by=3 * S, scale_factor=S, coils=5, style="helix",
                       width=1.6, lead=0.8, linewidth=0.75, layer=6, annotation="$k$",
                       fontsize=20, offsetx=1, offsety=1, rotate_annotation=10)),
        ("short", dict(ax=0, ay=0, bx=20, by=0, scale_factor=S)),
    ],
    "make_torsion_spring": [
        ("default", dict(cx=0, cy=0)),
        ("annot", dict(cx=10, cy=20, turns=3, r0=0.2, dr=0.2, angle_deg=0, scale_factor=S,
                       annotation="$c_T$", fontsize=20, offsetx=1, offsety=-1)),
    ],
    "make_leader_line": [
        ("default", dict(x0=0, y0=0, x1=30, y1=20)),
        ("squiggle", dict(x0=0, y0=0, x1=90, y1=75, style="squiggle", scale_factor=S,
                          amplitude=0.4, waves=2)),
        ("bezier", dict(x0=0, y0=0, x1=-40, y1=60, style="bezier", scale_factor=S,
                        curvature=-0.3)),
    ],
    # --- add-only helpers (their primitive lists) ------------------------------
    "add_dimension_arrow_pp": [
        ("default", dict(ax=0, ay=-30, bx=150, by=-30)),
        ("annot", dict(ax=0, ay=0, bx=60, by=80, scale_factor=0.5 * S, annotation="$a$",
                       fontsize=20, helper_line_1_length=10, helper_line_2_length=10)),
    ],
    "add_dimension_thickness_pp": [
        ("default", dict(ax=-30, ay=0, bx=30, by=0)),
        ("annot", dict(ax=0, ay=-10, bx=0, by=10, scale_factor=0.4 * S, annotation="$d$")),
    ],
    "add_text": [
        ("default", dict(x=1, y=2, text="$A$")),
        ("scaled", dict(x=10, y=20, text="$F$", fontsize=1.0, rotation=15, scale_factor=S)),
        ("sized", dict(x=0, y=0, text="Lager", fontsize=20, name="label_A")),
    ],
}

# --- Release 1.5: elements and parameters new in 1.5 --------------------------------
# Recorded after the second review pass of 1.5 (December 2026), so that later
# changes of these drawings are noticed. New cases go below; existing ones are
# never changed.
SF = 0.45 * S
CASES_15 = {
    # labels that are new in 1.5 on old elements
    "make_pinned_support": [("label15", dict(cx=0, cy=0, scale_factor=SF, annotation="$A$",
                                             fontsize=20)),
                            ("label15_rot", dict(cx=0, cy=0, angle_deg=150, scale_factor=SF,
                                                 annotation="$A$", hatching=False))],
    "make_roller_support": [("label15", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF,
                                             annotation="$B$", fontsize=20))],
    "make_fixed_support": [("label15", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF,
                                            annotation="$A$", fontsize=20))],
    "make_sleeve_support": [("label15", dict(cx=0, cy=0, scale_factor=SF, annotation="$A$"))],
    "make_hinge": [("label15", dict(cx=0, cy=0, scale_factor=SF, annotation="$G$", fontsize=20))],
    "make_beam": [("label15", dict(ax=0, ay=0, bx=6 * S, by=2 * S, scale_factor=SF, height=12,
                                   facecolor="#e8e8e8", fibre="bottom", annotation="$EI$",
                                   fontsize=20, linestyle="dashed"))],
    "make_truss": [("label15", dict(ax=0, ay=0, bx=6 * S, by=-2 * S, scale_factor=0.08 * S,
                                    annotation="$S_1$", fontsize=20, linestyle="dashed"))],
    "make_moment": [("radius15", dict(cx=0, cy=0, scale_factor=SF, radius=3.0, sense="ccw",
                                      annotation="$M_0$"))],
    "make_moment_arrow": [("length15", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF,
                                            arrow_length=5.0, annotation="$M_x$"))],
    "make_moment_arrow_pull": [("length15", dict(cx=0, cy=0, scale_factor=SF, arrow_length=2.0,
                                                 annotation="$M_t$"))],
    "make_distributed_load": [("labels15", dict(cx=0, cy=0, length=6 * S, scale_factor=SF,
                                                distribution="-(0.3 + 0.4*t)",
                                                tip_at_surface=True, label_start="$q_0$",
                                                label_end="$q_1$", annotation="$q(x)$",
                                                fontsize=20))],
    # elements new in 1.5
    "make_damper": [("default", dict(ax=0, ay=0, bx=0, by=-5 * S, scale_factor=SF,
                                     annotation="$d$")),
                    ("short_rot", dict(ax=0, ay=0, bx=40, by=30, scale_factor=SF, width=1.5,
                                       cylinder=0.6, annotation="$k$", fontsize=20))],
    "make_mass": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$m$")),
                  ("marker", dict(cx=0, cy=0, width=90, height=60, angle_deg=30, scale_factor=SF,
                                  facecolor="lightgray", com_marker=True, annotation="$m$"))],
    "make_center_of_mass": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$S$"))],
    "make_point": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$P$")),
                   ("open", dict(cx=5, cy=5, scale_factor=SF, filled=False))],
    "make_rope": [("default", dict(ax=0, ay=0, bx=0, by=-90, scale_factor=SF, annotation="$S$",
                                   linestyle="dashed"))],
    "make_pulley": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$R$")),
                    ("mount", dict(cx=0, cy=0, radius=30, angle_deg=0, scale_factor=SF,
                                   mount=True, axle=False))],
    "make_pendulum_support": [("ground_b", dict(ax=0, ay=0, bx=0, by=-90, scale_factor=SF,
                                                ground="b", annotation="$S$")),
                              ("ground_a", dict(ax=0, ay=0, bx=90, by=30, scale_factor=SF,
                                                ground="a"))],
    "make_shear_hinge": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$G$")),
                         ("rot", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF, beam_height=20))],
    "make_normal_force_hinge": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$G$")),
                                ("rot", dict(cx=0, cy=0, angle_deg=-45, scale_factor=SF,
                                             beam_height=16))],
    "make_parallel_guide": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$A$")),
                            ("rot", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF))],
    "make_spring_support": [("default", dict(cx=0, cy=0, scale_factor=SF, annotation="$c$")),
                            ("rot", dict(cx=0, cy=0, angle_deg=90, scale_factor=SF,
                                         spring_length=4, coils=6))],
    "make_torsion_spring_support": [("default", dict(cx=0, cy=0, scale_factor=SF,
                                                     annotation="$c_T$")),
                                    ("rot", dict(cx=0, cy=0, angle_deg=180, scale_factor=SF,
                                                 turns=3))],
    "make_rigid_corner": [("default", dict(cx=0, cy=0, scale_factor=SF)),
                          ("acute", dict(cx=0, cy=0, angle_deg=-90, corner_angle=60,
                                         scale_factor=SF, size=1.2))],
    "make_cut_forces": [("positive", dict(cx=0, cy=0, scale_factor=SF, cut_line=True)),
                        ("negative", dict(cx=0, cy=0, scale_factor=SF, face="negative")),
                        ("z_up_rot", dict(cx=0, cy=0, angle_deg=30, scale_factor=SF, z_down=False,
                                          n_label="", fontsize=20))],
    "make_stress_element": [("default", dict(cx=0, cy=0, scale_factor=SF)),
                            ("increments", dict(cx=0, cy=0, size=80, angle_deg=30,
                                                scale_factor=SF, sigma_y="compression",
                                                tau="negative", label_sigma_x_neg=r"$\sigma_x$",
                                                label_sigma_y_neg=r"$\sigma_y$",
                                                label_tau_neg=r"$\tau$", fontsize=20))],
    "make_cross_section": [("I", dict(cx=0, cy=0, shape="I", b=60, h=90, t=8, tf=10,
                                      scale_factor=10, hatching=True, facecolor="white",
                                      centroid=True, centroid_axes=True)),
                           ("T_rot", dict(cx=0, cy=0, shape="T", b=60, h=70, t=10, angle_deg=90,
                                          scale_factor=10, centroid=True)),
                           ("tube", dict(cx=0, cy=0, shape="tube", b=60, t=6, scale_factor=10,
                                         hatching=True))],
    "make_center_line": [("default", dict(ax=0, ay=0, bx=300, by=0, scale_factor=SF,
                                          overhang=1.0))],
    "make_break_line": [("default", dict(ax=0, ay=-20, bx=0, by=20, scale_factor=SF)),
                        ("double", dict(ax=0, ay=-20, bx=10, by=20, scale_factor=SF, size=0.2,
                                        double=True, gap=0.8))],
    "make_curved_beam": [("default", dict(cx=0, cy=0, radius=150, theta1=0, theta2=180,
                                          scale_factor=SF, fibre="inner", annotation="$R$"))],
    "make_deflected_beam": [("default", dict(ax=0, ay=0, bx=240, by=0, scale_factor=SF,
                                             amplitude=20, centerline=True, undeformed=True)),
                            ("list", dict(ax=0, ay=0, bx=0, by=200, deflection=[0, 1, 0.5],
                                          scale_factor=SF))],
    "make_internal_force_diagram": [
        ("parabola", dict(ax=0, ay=0, bx=240, by=0, scale=40, scale_factor=SF,
                          label_extremum=r"$\frac{q_0 l^2}{8}$", annotation="$M$", fontsize=20)),
        ("linear", dict(ax=0, ay=0, bx=240, by=0, values="1 - 2*t", scale=30, scale_factor=SF,
                        label_start="$A$", label_end="$-B$", baseline="arrow")),
        ("solid_rot", dict(ax=0, ay=0, bx=100, by=-80, values=[0, 1, 0.3], scale=30,
                           scale_factor=SF, fill="solid", side="left", signs=False)),
        ("arrows", dict(ax=0, ay=40, bx=0, by=-40, values="1 - 2*t", scale=25, scale_factor=SF,
                        fill="arrows", spacing=0.9, side="left")),
    ],
}
for _f, _cases in CASES_15.items():
    CASES.setdefault(_f, []).extend(_cases)

# Keys that do not influence the drawing (ids and display names).
NON_DRAWING_KEYS = ("id", "name")


def _strip(obj):
    """Copy of a primitive/group without the non-drawing keys."""
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in NON_DRAWING_KEYS}
    if isinstance(obj, (list, tuple)):
        return [_strip(v) for v in obj]
    return obj


def compute(func_name, kwargs):
    """Return the primitive list (JSON-normalised) of one golden case."""
    import json
    import MechanicsSketches as ms

    func = getattr(ms, func_name)
    if func_name.startswith("add_"):
        sketch = ms.create_sketch("golden")
        func(sketch, **kwargs)
        assert len(sketch["objects"]) == 1, func_name
        obj = sketch["objects"][0]
        prims = obj["objects"] if obj.get("type") == "group" else [obj]
    else:
        prims = func(**kwargs)
        if isinstance(prims, dict):
            prims = [prims]
    return json.loads(json.dumps(_strip(prims)))
