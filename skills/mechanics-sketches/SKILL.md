---
name: mechanics-sketches
description: >
  Generate technical engineering mechanics sketches (beams, supports, forces,
  moments, dimensions, coordinate systems) as PDF/PNG/SVG using the
  MechanicsSketches Python library. Use this skill when asked to create
  free-body diagrams, structural sketches, or mechanical engineering figures.
license: MIT
homepage: https://github.com/MatthiasHBusch/MechanicsSketches
metadata: {"author": "MatthiasHBusch", "version": "1.5.0"}
files: ["scripts/*", "references/*"]
---

# MechanicsSketches Skill

You can generate engineering mechanics sketches programmatically using the **MechanicsSketches** Python library.

## Setup

Install the library via pip:

```bash
pip install git+https://github.com/MatthiasHBusch/MechanicsSketches.git
```

Or install dependencies manually and add to `PYTHONPATH`:

```bash
pip install matplotlib PySide6-Essentials    # nothing for Qt if PyQt5 is there already
export PYTHONPATH="/path/to/parent/of/MechanicsSketches:$PYTHONPATH"
```

## Quick Start — Writing a Script

Create a Python script that builds a sketch and renders it:

```python
from MechanicsSketches import *
import os

sketch = create_sketch("My Sketch")
S = 30.0  # Scale factor (recommended: 20-40)

# Add components
add_beam(sketch, ax=0, ay=0, bx=10*S, by=0, scale_factor=S)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$F$")

# Render
script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "output.pdf"), dpi=300)
```

Then run: `python my_sketch.py`

## Quick Start — Using the Helper Script

Alternatively, use the bundled helper to render from JSON:

```bash
python scripts/generate_sketch.py input.json output.pdf
```

## Key Concepts

### Scale Factor (`S`)

All positions and sizes should be multiples of `S` (typically 30.0). This keeps proportions consistent across components.

### Angle Convention

All components are designed so that `angle_deg=0` works for a **horizontal beam**:

- **Forces**: point **downward** toward the beam (angle_deg=0)
- **Supports** (pinned, roller): sit **below** the beam (angle_deg=0)
- **Fixed support**: **vertical wall** with hatching to the left (angle_deg=0)
- **Dimensions**: **horizontal** (angle_deg=0)
- **Arrows**: point **rightward** (angle_deg=0)
- **Moments**: arc on the right, **clockwise** (angle_deg=0; `sense="ccw"` for counterclockwise)
- Positive angles rotate **counterclockwise**

### Available Components

Every element is an `add_<name>(sketch, ...)` / `make_<name>(...)` pair. Point elements are placed with `cx, cy`, two-point elements with `ax, ay, bx, by`. Full signatures: `references/api_reference.md`; every parameter with unit and default: `registry.catalogue(["<name>"])`.

- **Supports**: `add_pinned_support`, `add_roller_support`, `add_fixed_support`, `add_sleeve_support`, `add_ground_hatching`, `add_wall_hatching`, `add_pendulum_support`, `add_parallel_guide`, `add_spring_support`, `add_torsion_spring_support`
- **Members**: `add_beam`, `add_truss`, `add_mass`, `add_rope`, `add_curved_beam`, `add_deflected_beam`
- **Joints**: `add_hinge`, `add_shear_hinge`, `add_normal_force_hinge`, `add_rigid_corner`
- **Loads**: `add_arrow`, `add_force`, `add_force_pull`, `add_force_normal`, `add_moment`, `add_moment_arrow`, `add_moment_arrow_pull`, `add_distributed_load`, `add_shear_distributed_load`, `add_pressure`
- **Internal forces & stresses**: `add_cut_forces`, `add_stress_element`, `add_internal_force_diagram`
- **Springs & dampers**: `add_spring`, `add_torsion_spring`, `add_damper`
- **Machine elements**: `add_gear_cut`, `add_gear_side`, `add_pulley`
- **Cross-sections**: `add_cross_section`
- **Dimensions & annotation**: `add_coordinate_system`, `add_dimension_arrow`, `add_dimension_thickness`, `add_dimension_arrow_pp`, `add_dimension_thickness_pp`, `add_angle_arc`, `add_right_angle_marker`, `add_leader_line`, `add_center_of_mass`, `add_point`, `add_center_line`, `add_break_line`
- **Text**: `add_text(sketch, x, y, text, fontsize, name, rotation)`

Common to all elements: `color`, `linewidth_scale`; most take the annotation parameters below. Loads take `distribution` as a number, a list, a formula string (`"-0.5*(1-t)"`) or a callable.

### Annotation Parameters

Loads, dimensions, supports, hinge, beam, truss and most new elements accept:
- `annotation` — LaTeX string (e.g., `r"$F$"`, `r"$M_A$"`)
- `fontsize_scale` — relative font size (default 1.0)
- `fontsize` — absolute label height in sketch units (default None = use fontsize_scale), independent of scale_factor.
- `offsetx`, `offsety` — label position offset
- `rotate_annotation` — absolute label rotation in degrees (default 0 = upright)

### Primitives

For custom shapes, use:
- `make_line(x0, y0, x1, y1, linewidth, layer, edgecolor, linestyle)`
- `make_circle(x, y, r, linewidth, layer, facecolor, edgecolor, linestyle)`
- `make_polygon(points, linewidth, layer, facecolor, edgecolor, linestyle)`
- `make_polyline(points, linewidth, layer, edgecolor, linestyle)`
- `make_arc(x, y, width, height, theta1, theta2, angle, linewidth, layer, edgecolor, linestyle)`
- `make_ellipse(cx, cy, rx, ry, angle_deg, linewidth, layer, facecolor, edgecolor, linestyle)`
- `make_text(x, y, text, fontsize, layer, color, ha, va, rotation)`
- `make_rectangle(x0, y0, x1, y1, ...)`

`linestyle`: `"solid"`, `"dashed"`, `"dotted"`, `"dashdot"` or a dash tuple such as `(6, 4)`.

Add to sketch via `add_to_sketch(sketch, primitive)`.

### Transformations

- `translate(obj, dx, dy)` — move by offset
- `rotate(obj, cx, cy, angle_deg)` — rotate around point
- `scale(obj, cx, cy, factor)` — scale from center

All return new objects (non-destructive). Can be chained.

### Rendering

```python
render(sketch, filename="output.pdf", dpi=300)  # Qt renderer (default, recommended)
mpl_render(sketch, filename="output.pdf")        # Matplotlib fallback (deprecated, text scaling issues)
```

Supported formats: `.pdf`, `.png`, `.jpg`, `.svg`

## Tips for the Agent

1. Always define `S = 30.0` as the scale factor
2. Place beams first, then supports at endpoints, then loads
3. Use LaTeX for annotations: `r"$F$"`, `r"$M_0$"`, `r"$\ell$"`
4. For detailed API signatures, see `references/api_reference.md`
5. The `render()` function requires a filename — it does not display interactively
6. Do **not** use `mpl_render()` — it is deprecated due to text scaling issues. Always use `render()`.
7. Prefer the dedicated elements over hand-built primitives: `cut_forces` for N/Q/M at a cut,
   `internal_force_diagram` for N/Q/M diagrams (one call per field, e.g.
   `add_internal_force_diagram(sk, 0, -3*S, 8*S, -3*S, values="4*t*(1-t)", scale=1.2*S,
   scale_factor=0.45*S, annotation="$M$", label_extremum=r"$\frac{q_0 l^2}{8}$")`; positive
   values below a left-to-right axis; `fill="arrows"` for a stress distribution, `"solid"`
   for shear flow on a wall), `stress_element`, `cross_section` (with `centroid=True`), `deflected_beam` for bending lines
   or buckled columns, `center_line` for symmetry axes, `point` / `center_of_mass` for marked points,
   `add_beam(..., facecolor="lightgray", height=...)` for filled beams of a given height.
8. Draw `shear_hinge`, `normal_force_hinge` and `rigid_corner` after the beams they sit on.
   For a frame corner draw both members from the corner point outwards; `rigid_corner`
   closes the joint.
9. To turn a sketch back into code: `to_python(sketch)`; `python examples/gallery.py out.png`
   shows every element, `python examples/gallery_context.py out.png` the 1.5 elements in
   small exercise scenes (good templates).
10. Zero directions differ by element family (supports below the point, walls on the left,
   pushing loads from above, arrows along +x): see the conventions table in
   `references/api_reference.md`.

## External Endpoints

This skill makes **no network requests**. All processing is done locally.

## Security & Privacy

- **No data leaves your machine.** The skill only reads local JSON files and writes local image/PDF output.
- No API keys or credentials are required.
- No telemetry or analytics.
- The helper script (`scripts/generate_sketch.py`) only reads the input file specified by the user and writes to the specified output path.

## Trust Statement

This skill is developed and maintained by [MatthiasHBusch](https://github.com/MatthiasHBusch). The source code is fully open under the MIT license. All functionality runs locally with no external dependencies beyond standard Python packages (matplotlib, PySide6 or PyQt5).
