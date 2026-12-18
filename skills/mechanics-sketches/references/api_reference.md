# MechanicsSketches API Reference

Condensed reference for all public functions. For full documentation, see [docs.md](../../../docs.md).

---

## Sketch Management (`base.py`)

```python
create_sketch(name="", parameters={})
# Returns: dict with keys "name", "objects", "parameters"

add_to_sketch(sketch, obj)
# Adds a primitive or group to sketch["objects"]

make_group(objects, name="")
# Returns: group dict with type="group"

save_sketch(sketch, filename)
# Saves sketch to JSON file

load_sketch(filename)
# Returns: sketch dict from JSON file
```

---

## Primitives (`base.py`)

```python
make_line(x0, y0, x1, y1, linewidth=1.0, layer=5, edgecolor="black", linestyle="solid")
# Returns: line dict

make_circle(x, y, r, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid")
# Returns: circle dict

make_arc(x, y, width, height, theta1, theta2, angle=0.0, linewidth=1.0, layer=5,
         edgecolor="black", linestyle="solid")
# Returns: arc dict

make_polygon(points, linewidth=1.0, layer=5, facecolor="white", edgecolor="black", linestyle="solid")
# points: list of (x, y) tuples
# Returns: polygon dict

make_rectangle(x0, y0, x1, y1, linewidth=1.0, layer=5, facecolor="white", edgecolor="black",
               linestyle="solid")
# Returns: polygon dict (rectangle is a special case of polygon)

make_polyline(points, linewidth=1.0, layer=5, edgecolor="black", linestyle="solid")
# Open polyline (no fill), e.g. a deflection curve.

make_ellipse(cx, cy, rx, ry, angle_deg=0.0, linewidth=1.0, layer=5, facecolor="white",
             edgecolor="black", linestyle="solid")
# Filled, rotatable ellipse.

make_text(x, y, text, fontsize=75, layer=10, color="black", ha="center", va="center",
          rotation=0.0, render_mode=None)
# Returns: text dict. fontsize = text height in sketch units.

# linestyle: "solid", "dashed", "dotted", "dashdot" (also "-", "--", ":", "-.")
# or a dash pattern in units of the line width, e.g. (6, 4) or (12, 3, 2, 3).
```

---

## Transformations (`base.py`)

```python
translate(obj_or_list, dx, dy)
# Returns: new translated object(s)

rotate(obj_or_list, cx, cy, angle_deg, ignore_text=False)
# Returns: new rotated object(s). Rotates around (cx, cy).

scale(obj_or_list, cx, cy, factor, scale_linewidth=False)
# Returns: new scaled object(s). Scales from center (cx, cy).
```

All transformations are non-destructive (return new objects).

---

## Mechanical Elements (`elements.py`)

All `add_*` functions take `sketch` as first argument and call `add_to_sketch` internally.
All `make_*` functions return a list of primitives without adding to a sketch.

Since 1.5 every element also accepts `color="black"` (lines, filled heads and
label) and `linewidth_scale=1.0` (factor on all line widths), and supports,
hinge, beam and truss accept the label parameters `annotation, fontsize_scale,
fontsize, offsetx, offsety, rotate_annotation` (`<label params>` below).
The authoritative list of every parameter with kind, default and unit is the
registry: `from MechanicsSketches import registry; registry.catalogue(["force"])`.

### Supports

```python
add_pinned_support(sketch, cx, cy, angle_deg=0, scale_factor=1.0, name="")
# Pinned support (Festlager). angle_deg=0 → triangle points upward.

add_roller_support(sketch, cx, cy, angle_deg=0, scale_factor=1.0, name="")
# Roller support (Loslager). angle_deg=0 → points upward with sliding gap.

add_fixed_support(sketch, cx, cy, angle_deg=0, scale_factor=1.0, length=1.0, abs_length=None, name="")
# Fixed/clamped support (Einspannung). angle_deg=0 → vertical wall, hatching left.
# length: relative size multiplier (default 1.0).
# abs_length: absolute wall length in scene units (overrides length, scale-independent).

add_hinge(sketch, cx, cy, scale_factor=1.0, name="")
# Hinge joint (Gelenk). Simple circle, no angle parameter.

add_sleeve_support(sketch, cx, cy, angle_deg=0, scale_factor=1.0, name="")
# Sliding sleeve support (Verschiebehülse) — transmits only a moment,
# allows translation in both directions. Rendered as a π-shape (vertical
# crossbar on the left, two horizontal legs pointing right toward the
# beam) plus a fixed wall behind it (parallel to the crossbar).
# (cx, cy) is the beam end; at angle_deg=0 the beam extends to the right.
```

### Structural Elements

```python
add_beam(sketch, ax, ay, bx, by, scale_factor=1.0, name="", height=None, facecolor="white",
         linestyle="solid", fibre="none", <label params>, color="black", linewidth_scale=1.0)
# Rectangular beam from (ax, ay) to (bx, by), thickness 0.8*scale_factor.
# height: absolute thickness in sketch units (e.g. a drawn cross-section height).
# facecolor: e.g. "lightgray" / "#e8e8e8" for filled beams; linestyle="dashed" for hidden beams.
# fibre: "bottom" / "top" draws the dashed reference fibre (gestrichelte Faser).

add_truss(sketch, ax, ay, bx, by, scale_factor=1.0, name="", linestyle="solid",
          <label params>, color="black", linewidth_scale=1.0)
# Truss member (line) from (ax, ay) to (bx, by); line width = scale_factor.

add_pinned_support(..., hatching=True) / add_roller_support(..., hatching=True)
# hatching=False: support without ground hatching.
```

### Gears

```python
add_gear_cut(sketch, cx, cy, r_i=12.0, r_a=45.0, b=30.0, tooth_fraction=0.15,
             angle_deg=0, scale_factor=1.0, name="")
# Cut gear (cross-section view). Three rectangles:
#   - Background: full radial extent (incl. tooth tips), layer 4 (behind shaft).
#   - Two body rectangles above/below the shaft, hatched at half lw, layer 6.
# r_i, r_a, b are in scene units. tooth_fraction sets tooth height / r_a.
# At angle_deg=0, the gear axis is horizontal (along x).

add_gear_side(sketch, cx, cy, r_i=12.0, r_a=45.0, n_teeth=24, tooth_fraction=0.15,
              angle_deg=0, scale_factor=1.0, name="")
# Side-view gear (looking along the rotation axis).
# Outer polygon for the tooth profile (50/50 tooth/gap, rectangular teeth)
# and inner circle for the shaft bore.
# r_i, r_a in scene units. tooth_fraction sets tooth height / r_a.
```

### Loads

```python
add_force(sketch, cx, cy, angle_deg=0, scale_factor=1.0,
          annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
          rotate_annotation=False, tip_at_surface=False, name="")
# Force arrow. angle_deg=0 → points downward (toward beam).
# tip_at_surface=True: arrow tip exactly at (cx, cy), no gap.
# tip_at_surface=False (default): small gap between tip and (cx, cy).
# fontsize: absolute font size in points. Final rendered size regardless of scale_factor.

add_moment(sketch, cx, cy, angle_deg=0, scale_factor=1.0, name="",
           annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
           rotate_annotation=0, sense="cw")
# Curved moment arrow, arc on the right at angle_deg=0.
# sense="cw" (default, clockwise) or "ccw" (counterclockwise).

add_arrow(sketch, cx, cy, length=1.0, angle_deg=0.0, scale_factor=1.0, name="", <label params>,
          heads="end", head_scale=1.0, linestyle="solid")
# General arrow with filled head(s) from the tail (cx, cy); heads: "end", "start", "both", "none".

add_moment_arrow(sketch, cx, cy, angle_deg=0, scale_factor=1.0,
                 annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                 rotate_annotation=False, tip_at_surface=False, name="")
# Straight moment arrow with double arrowhead (>>). angle_deg=0 → downward (same as force).
# Two stacked arrowheads at the tip distinguish it from a single-headed force arrow.
# tip_at_surface=True: arrow tip exactly at (cx, cy), no gap.
# tip_at_surface=False (default): small gap between tip and (cx, cy).

add_moment_arrow_pull(sketch, cx, cy, angle_deg=0, scale_factor=1.0,
                      annotation="", fontsize_scale=1.0, fontsize=None,
                      offsetx=0, offsety=0, rotate_annotation=False, name="")
# Pulling moment arrow (double arrowhead) anchored at the structural contact point.
# Unlike moment_arrow, (cx, cy) is the far end of the shaft (the structure side);
# the double arrowhead points AWAY from the structure in direction angle_deg.
# angle_deg=0 → pulls downward (same convention as force_pull).

add_distributed_load(sketch, cx, cy, length, angle_deg=0, scale_factor=1.0,
                     distribution=lambda t: 0.5, annotation="",
                     fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                     rotate_annotation=False, show_distribution_line=True,
                     tip_at_surface=False, name="")
# Distributed load (multiple arrows + connecting line).
# n_arrows=None: auto-computed; an int fixes the number of arrows.
# distribution, t ∈ [0,1]: a number (-0.5 = constant), a list of values
# ([0, -1] = linear), a formula string ("-0.5*(1-t)", "sin(pi*t)") or a
# callable f(t). Callables are stored sampled, strings stay editable.
# Negative values flip the arrows.
# show_distribution_line=False: hides the connecting line.
# tip_at_surface=True: arrow tips exactly at the application line.
# Examples: lambda t: 0.5 (uniform), lambda t: t (triangular).

add_shear_distributed_load(sketch, cx, cy, length, angle_deg=0, scale_factor=1.0,
                           distribution=lambda t: 0.5, annotation="",
                           fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                           rotate_annotation=False, show_distribution_line=True,
                           tip_at_surface=False, name="")
# Shear distributed load (arrows parallel to surface, tangential).
# Arrows have constant gap between tip and next tail, lengths from distribution.
# show_distribution_line=False: hides distribution line and vertical end lines.
# tip_at_surface=True: arrows exactly at the application line.
# distribution: f(t) -> float, t ∈ [0,1]. Positive → rightward, negative → leftward.
# Examples: lambda t: 0.5 (uniform), lambda t: t (triangular).

add_pressure(sketch, cx, cy, scale_factor=1.0, n=8, annotation="",
             fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
             rotate_annotation=False, angle_deg=0, inward=False, name="")
# Pressure symbol: n radial arrows around a central annotation.
# n: number of arrows arranged in a circle (default 8).
# inward=False (default): arrows point outward from the center (positive pressure convention).
# inward=True: arrows point toward the center (negative pressure / external compression).
# angle_deg: rotates the entire arrow ring.
```

### Dimensions

```python
add_dimension_arrow(sketch, cx, cy, length, angle_deg=0, scale_factor=1.0,
                    annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                    rotate_annotation=False, name="")
# Double-headed dimension arrow centered at (cx, cy).
# length is in coordinate space (not scaled). angle_deg=0 → horizontal.
# fontsize: absolute font size in points. Final rendered size regardless of scale_factor.

add_dimension_thickness(sketch, cx, cy, thickness, angle_deg=0, scale_factor=1.0,
                        annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                        rotate_annotation=False, name="")
# Thickness dimension with inward-pointing arrows. angle_deg=0 → horizontal.

add_dimension_arrow_pp(sketch, ax, ay, bx, by, scale_factor=1.0,
                       annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                       rotate_annotation=False, name="")
# Convenience wrapper: dimension arrow from point A to point B.

add_dimension_thickness_pp(sketch, ax, ay, bx, by, scale_factor=1.0,
                           annotation="", fontsize_scale=1.0, fontsize=None, offsetx=0, offsety=0,
                           rotate_annotation=False, name="")
# Convenience wrapper: thickness dimension from point A to point B.
```

### Coordinate Systems

```python
add_coordinate_system(sketch, cx, cy, angle_deg=0, scale_factor=1.0,
                      ax1="$x$", ax2="$y$", ax3="$z$",
                      last_axis_out_of_image=True,
                      fontsize_scale=1.0, fontsize=None, rotate_annotation=False, name="",
                      abs_length_ax1=None, abs_length_ax2=None)
# angle_deg=0 → ax1 points right, ax2 points up.
# last_axis_out_of_image=True → dot (⊙), False → cross (⊗).
# fontsize: absolute font size in points. Final rendered size regardless of scale_factor.
# abs_length_ax1/2: absolute axis-arrow lengths in scene units (final rendered
#                   size, independent of scale_factor). Default: 3.0 * scale_factor.
```

### Springs

```python
add_spring(sketch, ax, ay, bx, by, scale_factor=1.0, coils=6, width=1.2,
           lead=0.5, style="zigzag", linewidth=None, layer=5, annotation="",
           fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0,
           rotate_annotation=0, name="")
# Linear tension/compression spring (Zug-/Druckfeder) from A to B, any
# direction. Straight lead — coils full oscillations — straight lead; the
# endpoints land exactly on A and B, so it attaches to a body and a ground
# hatching without a gap. The length follows from A/B; scale_factor scales
# only width, lead and linewidth.
# coils: full oscillations (Windungen). A zigzag coil has TWO apexes.
# width: peak-to-peak width in units of scale_factor.
# lead:  straight end pieces in units of scale_factor (clamped to L/4).
# style: "zigzag" (default, triangular wave) or "helix" (sinusoidal).
# linewidth: absolute override; default None = 0.05 * scale_factor.
# annotation: spring constant (e.g. r"$c$"), beside the spring at mid-length.

add_torsion_spring(sketch, cx, cy, turns=2.5, r0=0.18, dr=0.16, angle_deg=90.0,
                   scale_factor=1.0, annotation="", fontsize_scale=1,
                   fontsize=None, offsetx=0.0, offsety=0.0, name="")
# Torsion spring (Drehfeder): CCW spiral around a point, e.g. a hinge.
# r0 = start radius, dr = radius growth per turn (local units * scale_factor).
```

### New elements (1.5)

Anchors: `cx, cy` (point elements) or `ax, ay, bx, by` (A -> B elements). `<label params>` = `annotation="", fontsize_scale=1, fontsize=None, offsetx=0.0, offsety=0.0, rotate_annotation=0`. Optional sizes given as `None` default to a multiple of `scale_factor` (see the registry doc of each parameter).

#### Supports

```python
add_pendulum_support(sketch, ax, ay, bx, by, scale_factor=1.0, ground="none",
                     facecolor="white", <label params>, color="black", linewidth_scale=1.0,
                     name="")
# Two-force member: slim bar from A to B with hinges at both ends, optionally grounded at
# A or B.

add_parallel_guide(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, <label params>,
                   color="black", linewidth_scale=1.0, name="")
# Beam end plate on two rollers along a hatched wall: free along the wall, resists force
# along the beam and moment; angle 0 = wall on the left.

add_spring_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0,
                   spring_length=3.0, coils=4, <label params>, color="black",
                   linewidth_scale=1.0, name="")
# Linear spring from (cx, cy) to a hatched ground; angle 0 = spring below the point.

add_torsion_spring_support(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0,
                           turns=2.0, <label params>, color="black", linewidth_scale=1.0,
                           name="")
# Beam end hinged at (cx, cy) with a spiral spring to a hatched wall (elastic clamping);
# angle 0 = wall on the left.
```

#### Members

```python
add_mass(sketch, cx=0.0, cy=0.0, width=None, height=None, angle_deg=0.0, scale_factor=1.0,
         facecolor="white", com_marker=False, <label params>, color="black",
         linewidth_scale=1.0, name="")
# Rigid block centred at (cx, cy), optionally with centre-of-mass marker and label.

add_rope(sketch, ax, ay, bx, by, scale_factor=1.0, linestyle="solid", <label params>,
         color="black", linewidth_scale=1.0, name="")
# Thin straight rope/cable from A to B (line width 0.05*scale_factor).

add_curved_beam(sketch, cx=0.0, cy=0.0, radius=None, theta1=0.0, theta2=90.0,
                scale_factor=1.0, height=None, facecolor="white", linestyle="solid",
                fibre="none", <label params>, color="black", linewidth_scale=1.0, name="")
# Beam along a circular arc around (cx, cy) from theta1 to theta2.

add_deflected_beam(sketch, ax, ay, bx, by, deflection="sin(pi*t)", amplitude=None,
                   scale_factor=1.0, height=None, facecolor="white", linestyle="solid",
                   centerline=False, undeformed=False, color="black", linewidth_scale=1.0,
                   name="")
# Beam from A to B whose axis is displaced by amplitude*f(t) to the right of A->B (buckled
# column, bending line).
```

#### Joints

```python
add_shear_hinge(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, beam_height=None,
                <label params>, color="black", linewidth_scale=1.0, name="")
# Q = 0 joint: two strokes across the beam axis at (cx, cy); masks the beam between them.

add_normal_force_hinge(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0,
                       beam_height=None, <label params>, color="black", linewidth_scale=1.0,
                       name="")
# N = 0 joint: the left beam part ends at (cx, cy) inside a sleeve of the right part.

add_rigid_corner(sketch, cx=0.0, cy=0.0, angle_deg=0.0, corner_angle=90.0, scale_factor=1.0,
                 beam_height=None, size=0.9, color="black", linewidth_scale=1.0, name="")
# Black triangle in the inner corner where two members meet rigidly at (cx, cy).
```

#### Internal forces & stresses

```python
add_cut_forces(sketch, cx=0.0, cy=0.0, angle_deg=0.0, scale_factor=1.0, face="positive",
               n_label="$N$", q_label="$Q$", m_label="$M$", z_down=True, cut_line=False,
               color="black", linewidth_scale=1.0, name="")
# N, Q, M arrows at a cut face (positive by the German convention, z down); (cx, cy) =
# centre of the face, angle = beam axis.

add_stress_element(sketch, cx=0.0, cy=0.0, size=None, angle_deg=0.0, scale_factor=1.0,
                   sigma_x="tension", sigma_y="tension", tau="positive",
                   label_sigma_x=r"$\sigma_x$", label_sigma_y=r"$\sigma_y$",
                   label_tau=r"$\tau_{xy}$", facecolor="white", color="black",
                   linewidth_scale=1.0, name="")
# Square element with sigma_x, sigma_y (normal) and tau_xy (shear) arrows, rotatable.
```

#### Springs & dampers

```python
add_damper(sketch, ax, ay, bx, by, scale_factor=1.0, width=1.2, <label params>,
           color="black", linewidth_scale=1.0, name="")
# Viscous damper from A to B: rod with piston in a cylinder open towards A.
```

#### Machine elements

```python
add_pulley(sketch, cx=0.0, cy=0.0, radius=None, angle_deg=90.0, scale_factor=1.0, axle=True,
           mount=False, facecolor="white", <label params>, color="black",
           linewidth_scale=1.0, name="")
# Disc with axle hinge at (cx, cy), optionally mounted to a hatched ceiling/wall.
```

#### Cross-sections

```python
add_cross_section(sketch, cx=0.0, cy=0.0, shape="rectangle", b=None, h=None, t=None,
                  tf=None, angle_deg=0.0, scale_factor=1.0, facecolor="lightgray",
                  hatching=False, centroid=False, centroid_label="$S$", centroid_axes=False,
                  color="black", linewidth_scale=1.0, name="")
# Rectangle, circle, tube, box, I, T, U or L section centred on its bounding box, optional
# hatching, centroid and centroid axes.
```

#### Dimensions & annotation

```python
add_center_of_mass(sketch, cx=0.0, cy=0.0, scale_factor=1.0, <label params>, color="black",
                   linewidth_scale=1.0, name="")
# Quartered circle (two black quarters) marking a centre of mass at (cx, cy).

add_point(sketch, cx=0.0, cy=0.0, scale_factor=1.0, filled=True, <label params>,
          color="black", linewidth_scale=1.0, name="")
# Small dot (radius 0.15*scale_factor) marking a point, with optional label.

add_center_line(sketch, ax, ay, bx, by, scale_factor=1.0, overhang=0.0, linestyle=[12, 3, 2, 3],
                color="black", linewidth_scale=1.0, name="")
# Thin long-dash-dot line from A to B (symmetry axis, beam axis).

add_break_line(sketch, ax, ay, bx, by, scale_factor=1.0, color="black", linewidth_scale=1.0,
               name="")
# Straight line from A to B with a Z-kink in the middle (member continues).
```

Notes:
- `cut_forces`: `face="positive"` = positive cut face (normal pointing +x along the beam axis), arrows drawn positive by the German convention with z down; `z_down=False` flips Q and M.
- `stress_element`: `sigma_x`/`sigma_y` = `"tension"`, `"compression"` or `"none"`; `tau` = `"positive"`, `"negative"` or `"none"`.
- `cross_section`: `shape` = rectangle, circle, tube, box, I, T, U, L; `b`, `h` outer width/height, `t` wall/web thickness, `tf` flange thickness (sketch units).
- `deflected_beam`: `deflection` is an expression like `distribution` (`"sin(pi*t)"`, `"t**2*(3-2*t)"`, a list, or a callable).
- `shear_hinge` / `normal_force_hinge` / `rigid_corner`: draw them AFTER the beams (they mask the beam locally); `beam_height=None` = beam of the same scale_factor.

### Text

```python
add_text(sketch, x, y, text, fontsize=10, name="", rotation=0, scale_factor=None)
# Adds a plain text primitive at (x, y) (layer 10, centred); height = fontsize * (scale_factor or 1).
```

---

## Rendering

```python
# Qt renderer (default, recommended)
from MechanicsSketches.qt_renderer import render
render(sketch, filename="output.pdf", dpi=300, margin=0.05)
# Formats: .pdf, .png, .jpg, .svg

# Matplotlib renderer (fallback)
from MechanicsSketches.renderer import mpl_render
mpl_render(sketch, figsize=(5, 5), filename="output.pdf", dpi=300)
```

---

## JSON Sketch Format

```json
{
    "name": "Sketch Name",
    "parameters": {},
    "objects": [
        {"type": "line", "x": [0, 5], "y": [0, 0], "lw": 1.0, "l": 5, "edgecolor": "black"},
        {"type": "group", "name": "Support", "c_type": "pinned_support",
         "c_params": {"cx": 0, "cy": 0, "angle_deg": 0, "scale_factor": 30},
         "objects": [...]}
    ]
}
```
