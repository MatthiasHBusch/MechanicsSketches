# MechanicsSketches

A Python library for creating and rendering technical sketches for engineering mechanics — beams, supports, forces, moments, dimensions, and more.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

## Features

- **Programmatic API** — Build sketches from primitives (lines, circles, polygons, arcs, text) and pre-built mechanical components
- **Qt-based renderer** — High-quality PDF, PNG, and SVG output with automatic headless mode
- **Matplotlib fallback** — Alternative rendering via matplotlib with LaTeX support *(deprecated — text scaling issues)*
- **Graphical editor** — Element library and property forms generated from the registry, undo/redo, snapping,
  a live Python view of the sketch that can be edited and applied; see [docs_editor.md](docs_editor.md)
- **Agents in the editor (MCP)** — An MCP server lets an AI agent see the sketch (pictures included), point things
  out to the user and edit it as labelled undo steps, within the level the user allows; see [docs_mcp.md](docs_mcp.md)
- **Transformations** — Translate, rotate, and scale any primitive or group (non-destructive)
- **Files** — Sketches are JSON (`.msketch`, older `.json` files load too)
- **Editing layer** — `registry` (every element and parameter with kind, default, unit),
  `SketchDocument` (stable ids, atomic operations, undo/redo, change events, `.msketch` files)
  and `to_python` / `from_python` / `run_script` (lossless sketch ⇄ script round trip);
  see [docs_document_api.md](docs_document_api.md)
- **OpenClaw AgentSkill** — Let AI agents generate sketches autonomously via the bundled [OpenClaw](https://openclaw.ai) skill

## Installation

**Windows, editor included:** download `MechanicsSketches-Setup-<version>.exe` from the
[releases page](https://github.com/MatthiasHBusch/MechanicsSketches/releases) and run it. It installs for the current
user without administrator rights, brings its own Python, and registers `.msketch` files. Neither Python nor LaTeX has
to be installed. What the Setup contains and how it is built: [installer/README.md](installer/README.md).

**As a Python library:** the repository folder is the package. Clone it into a folder that is on your `PYTHONPATH`,
or install it:

```bash
pip install "MechanicsSketches[all] @ git+https://github.com/MatthiasHBusch/MechanicsSketches"
```

The extras are `editor` (Qt 6 through PySide6, needed for the default renderer and the editor), `pyqt5` (Qt 5 instead),
`mcp` (the MCP server) and `all`. Figures look the same with either; if both are installed, PyQt5 is used unless the
environment variable `MECHANICSSKETCHES_QT` says `pyside6`.
Labels written as `$...$` are typeset with LaTeX when a LaTeX distribution (TeX Live, MiKTeX) is installed, otherwise
with matplotlib's built-in math text.

## Editor

```bash
python -m MechanicsSketches.app [file.msketch]
```

Everything the editor does goes through the same `SketchDocument` operations that scripts and agents use, so every
change is an undo step and the Code panel always shows the sketch as a Python script you can edit and apply.
Manual: [docs_editor.md](docs_editor.md).

## Agents (MCP)

The MCP server is a separate process that an MCP client starts; it finds the running editor on the same computer.

```bash
claude mcp add mechanics-sketches -- python -m MechanicsSketches.mcp_server
```

The editor's Agent panel has copy buttons with the exact command for your installation (also as JSON for Claude
Desktop) and the switch for what agents may do: `off`, `look`, `steer` (select, zoom, mark, leave notes) or `edit`
(change the sketch, run scripts against it, save and export). Agent edits are labelled undo steps and are shown in
the panel's activity list. Without a running editor the server can still list the elements, render a script to a
picture and start the editor. Details and security notes: [docs_mcp.md](docs_mcp.md).

## Quick Start

```python
from MechanicsSketches import *
import os

sketch = create_sketch("Simply Supported Beam")
S = 30.0  # Scale factor

# Beam
add_beam(sketch, ax=0, ay=0, bx=10*S, by=0, scale_factor=S)

# Supports
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)

# Force with LaTeX label
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$F$")

# Render to PDF
script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "beam.pdf"), dpi=300)
```

## Examples

### Simply Supported Beam with Dimensions

```python
from MechanicsSketches import *
S = 30.0

sketch = create_sketch("Simply Supported Beam")
add_beam(sketch, ax=0, ay=0, bx=10*S, by=0, scale_factor=S)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$F$")

add_dimension_arrow_pp(sketch, ax=0, ay=-2.8*S, bx=5*S, by=-2.8*S,
                       scale_factor=S*0.5, annotation=r"$a$", fontsize_scale=2.0)
add_dimension_arrow_pp(sketch, ax=5*S, ay=-2.8*S, bx=10*S, by=-2.8*S,
                       scale_factor=S*0.5, annotation=r"$b$", fontsize_scale=2.0)
add_dimension_arrow_pp(sketch, ax=0, ay=-4.5*S, bx=10*S, by=-4.5*S,
                       scale_factor=S*0.5, annotation=r"$L$", fontsize_scale=2.0)
add_coordinate_system(sketch, cx=-2.5*S, cy=-4*S, scale_factor=S*0.5,
                      ax1=r"$x$", ax2=r"$z$", ax3=r"$y$",
                      last_axis_out_of_image=True, fontsize_scale=2.0)

render(sketch, filename="beam.png", dpi=200)
```

![Simply Supported Beam](examples/best_01_simply_supported.png)

### Cantilever with Moment

```python
sketch = create_sketch("Cantilever Beam")
add_fixed_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_beam(sketch, ax=0, ay=0, bx=8*S, by=0, scale_factor=S)
add_force(sketch, cx=8*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$P$")
add_moment(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S*0.7,
           annotation=r"$M_A$", fontsize_scale=1.4)
add_dimension_arrow_pp(sketch, ax=0, ay=-2.5*S, bx=8*S, by=-2.5*S,
                       scale_factor=S*0.5, annotation=r"$L$", fontsize_scale=2.0)
render(sketch, filename="cantilever.png", dpi=200)
```

![Cantilever Beam](examples/best_02_cantilever.png)

### Truss Structure

```python
sketch = create_sketch("Simple Truss")
t = S * 0.08  # truss line thickness
add_truss(sketch, ax=0, ay=0, bx=4*S, by=0, scale_factor=t)
add_truss(sketch, ax=4*S, ay=0, bx=8*S, by=0, scale_factor=t)
add_truss(sketch, ax=0, ay=0, bx=4*S, by=3*S, scale_factor=t)
add_truss(sketch, ax=4*S, ay=3*S, bx=8*S, by=0, scale_factor=t)
add_truss(sketch, ax=4*S, ay=0, bx=4*S, by=3*S, scale_factor=t)
for cx, cy in [(0,0), (4*S,0), (8*S,0), (4*S,3*S)]:
    add_hinge(sketch, cx=cx, cy=cy, scale_factor=S)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=8*S, cy=0, angle_deg=0, scale_factor=S)
add_force(sketch, cx=4*S, cy=3*S, angle_deg=0, scale_factor=S, annotation=r"$F$")
render(sketch, filename="truss.png", dpi=200)
```

![Truss Structure](examples/best_04_truss.png)

### Distributed Load

```python
sketch = create_sketch("Distributed Load")
Sf = S * 0.4  # smaller arrows for distributed load
beam_top = 0.4 * S

add_beam(sketch, ax=0, ay=0, bx=10*S, by=0, scale_factor=S)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)

# Place arrows at beam top surface so arrowheads don't overlap the beam
for i in range(1, 8):
    add_force(sketch, cx=i*10*S/8, cy=beam_top, angle_deg=0, scale_factor=Sf)

# Connect arrow tops and label
arrow_top_y = beam_top + 3.5 * Sf
add_to_sketch(sketch, make_line(10*S/8, arrow_top_y, 7*10*S/8, arrow_top_y, 0.05*S, 8))
add_to_sketch(sketch, make_text(5*S, arrow_top_y + 0.8*S, r"$q_0$", fontsize=S, layer=10))
render(sketch, filename="distributed.png", dpi=200)
```

![Distributed Load](examples/best_06_distributed_load.png)

> **More examples** — See [`examples/best_practices.py`](examples/best_practices.py) for 10 fully documented templates including frames, inclined beams, two-span beams, and vertical columns.

## Visual Benchmarks

These reference images are generated by [`examples/best_practices.py`](examples/best_practices.py) and tested by [`tests/test_visual_benchmarks.py`](tests/test_visual_benchmarks.py). They serve as visual regression tests — any code change that breaks rendering or causes overlaps will be caught.

Regenerate with:

```bash
QT_QPA_PLATFORM=offscreen python examples/best_practices.py
```

Run the automated tests with:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests/test_visual_benchmarks.py -v
```

| | | |
|:---:|:---:|:---:|
| **Simply Supported Beam** | **Cantilever with Moment** | **Propped Cantilever** |
| ![](examples/best_01_simply_supported.png) | ![](examples/best_02_cantilever.png) | ![](examples/best_03_propped_cantilever.png) |
| **Truss Structure** | **L-Frame** | **Distributed Load** |
| ![](examples/best_04_truss.png) | ![](examples/best_05_frame.png) | ![](examples/best_06_distributed_load.png) |
| **Beam with Moments** | **Inclined Beam** | **Two-Span Beam** |
| ![](examples/best_07_moments.png) | ![](examples/best_08_inclined.png) | ![](examples/best_09_two_span.png) |
| **Vertical Column** | | |
| ![](examples/best_10_column.png) | | |

## Available Components

| Component | Function | Description |
|-----------|----------|-------------|
| **Supports** | | |
| Pinned support (Festlager) | `add_pinned_support()` | Triangle with hinge circle and hatched ground; (cx, cy) = hinge point; angle 0 = below a horizontal beam. |
| Roller support (Loslager) | `add_roller_support()` | Pinned support with sliding gap above the ground; (cx, cy) = hinge point; angle 0 = below a horizontal beam. |
| Fixed support (Einspannung) | `add_fixed_support()` | Clamped wall with hatching; with length and angle also any free-standing ground or wall; (cx, cy) = where the beam meets the wall (its centre); angle 0 = vertical wall, hatching on the left, beam to the right. |
| Sliding sleeve (Verschiebehülse) | `add_sleeve_support()` | Moment-only support: pi-shaped sleeve plus wall; (cx, cy) = beam end; angle 0 = support on the left, beam to the right. |
| Ground hatching (Bodenschraffur) | `add_ground_hatching()` | Free-standing baseline with 45-degree hatching (ground); (cx, cy) = centre of the baseline; angle 0 = horizontal, hatching below. |
| Wall hatching (Wandschraffur) | `add_wall_hatching()` | Free-standing vertical baseline with hatching (wall); (cx, cy) = centre; angle 0 = vertical, hatching on the left. |
| Pendulum support (Pendelstütze) | `add_pendulum_support()` | Two-force member: slim bar from A to B with hinges at both ends, optionally grounded at A or B. |
| Parallel guide (Parallelführung) | `add_parallel_guide()` | Beam end plate on two rollers along a hatched wall: free along the wall, resists force along the beam and moment; angle 0 = wall on the left. |
| Spring support (Federlager) | `add_spring_support()` | Linear spring from (cx, cy) to a hatched ground; angle 0 = spring below the point. |
| Torsion-spring support (Drehfederlager) | `add_torsion_spring_support()` | Beam end hinged at (cx, cy) with a spiral spring to a hatched wall (elastic clamping); angle 0 = wall on the left. |
| **Members** | | |
| Beam (Balken) | `add_beam()` | Rectangular beam from A to B; thickness 0.8*scale_factor or 'height'. |
| Truss member (Stab) | `add_truss()` | Thick line from A to B (Dehnstab / Fachwerkstab); line width = scale_factor. |
| Mass (block) (Masse) | `add_mass()` | Rigid block centred at (cx, cy), optionally with centre-of-mass marker and label. |
| Rope (Seil) | `add_rope()` | Thin straight rope/cable from A to B (line width 0.05*scale_factor). |
| Curved beam (arch) (Bogenträger) | `add_curved_beam()` | Beam along a circular arc around (cx, cy) from theta1 to theta2. |
| Deflected beam (Verformter Balken) | `add_deflected_beam()` | Beam from A to B whose axis is displaced by amplitude*f(t) to the right of A->B (buckled column, bending line). |
| **Joints** | | |
| Hinge (Gelenk) | `add_hinge()` | Small white circle (radius 0.4*scale_factor) at an internal hinge; (cx, cy) = centre. |
| Shear-force hinge (Querkraftgelenk) | `add_shear_hinge()` | Q = 0 joint: two strokes across the beam axis at (cx, cy); masks the beam between them. |
| Normal-force hinge (Normalkraftgelenk) | `add_normal_force_hinge()` | N = 0 joint: the left beam part ends at (cx, cy) inside a sleeve of the right part. |
| Rigid corner (Biegesteife Ecke) | `add_rigid_corner()` | Black triangle in the inner corner where two members meet rigidly at (cx, cy). |
| **Loads** | | |
| Arrow (Pfeil) | `add_arrow()` | General straight arrow with filled head(s); (cx, cy) = tail; angle 0 = pointing right. |
| Force (Kraft) | `add_force()` | Force arrow pointing at (cx, cy) (hollow head, tip near the point); angle 0 = pointing down. |
| Pulling force (Zugkraft) | `add_force_pull()` | Force arrow starting at (cx, cy) and pointing away from it (tension); angle 0 = pulling down. |
| Force normal to plane (Kraft senkrecht zur Ebene) | `add_force_normal()` | Circle with dot (out of the plane) or cross (into the plane); (cx, cy) = centre. |
| Moment (Moment) | `add_moment()` | Curved moment arrow around (cx, cy), radius 2*scale_factor; angle 0 = arc on the right, clockwise. |
| Moment vector (Momentenpfeil) | `add_moment_arrow()` | Straight arrow with double head pointing at (cx, cy); angle 0 = pointing down. |
| Moment vector (pulling) (Momentenpfeil (Zug)) | `add_moment_arrow_pull()` | Double-headed moment arrow starting at (cx, cy), pointing away; angle 0 = down. |
| Distributed load (Streckenlast) | `add_distributed_load()` | Row of arrows with connecting line; (cx, cy) = centre of the loaded span; angle 0 = load above a horizontal beam. f > 0: arrows point away from the beam, f < 0: towards it (use -0.5 for a downward load). |
| Shear load (Schubstreckenlast) | `add_shear_distributed_load()` | Row of arrows parallel to the surface (tangential load); (cx, cy) = centre of the span; angle 0 = horizontal, f > 0 points right. |
| Pressure symbol (Druck) | `add_pressure()` | n radial arrows around a central label; (cx, cy) = centre. |
| **Internal forces & stresses** | | |
| Internal forces at a cut (Schnittgrößen) | `add_cut_forces()` | N, Q, M arrows at a cut face (positive by the German convention, z down); (cx, cy) = centre of the face, angle = beam axis. |
| Internal-force diagram (Schnittgrößenverlauf) | `add_internal_force_diagram()` | One field of an N, Q, M (or w, sigma, tau) diagram over the axis A->B: hatched, with circled signs and value labels; positive values on the right of A->B (below a member drawn left to right). Fields side by side give jumps. |
| Plane stress element (Spannungselement) | `add_stress_element()` | Square element with sigma_x, sigma_y (normal) and tau_xy (shear) arrows, rotatable. |
| **Springs & dampers** | | |
| Spring (Feder) | `add_spring()` | Linear spring (zigzag or helix) from A to B with straight leads. |
| Torsion spring (Drehfeder) | `add_torsion_spring()` | Spiral around (cx, cy), e.g. around a hinge. |
| Damper (Dämpfer) | `add_damper()` | Viscous damper from A to B: rod with piston in a cylinder open towards A. |
| **Machine elements** | | |
| Gear (section) (Zahnrad (Schnitt)) | `add_gear_cut()` | Gear cross-section: hatched body above and below the shaft; (cx, cy) = centre; angle 0 = axis horizontal. |
| Gear (side view) (Zahnrad (Seitenansicht)) | `add_gear_side()` | Gear seen along its axis: tooth polygon and bore; (cx, cy) = centre. |
| Pulley (Rolle) | `add_pulley()` | Disc with axle hinge at (cx, cy), optionally mounted to a hatched ceiling/wall. |
| **Cross-sections** | | |
| Cross-section (Querschnitt) | `add_cross_section()` | Rectangle, circle, tube, box, I, T, U or L section centred on its bounding box, optional hatching, centroid and centroid axes. |
| **Dimensions & annotation** | | |
| Coordinate system (Koordinatensystem) | `add_coordinate_system()` | Two axis arrows (and optional third axis dot/cross) at origin (cx, cy); angle 0 = ax1 right, ax2 up. Beam convention: angle -90 with ax1='$z$', ax2='$x$', ax3='$y$'. |
| Dimension (Bemaßung) | `add_dimension_arrow()` | Double-headed dimension arrow centred at (cx, cy); angle 0 = horizontal with label above, 180 = label below. |
| Thickness dimension (Dickenbemaßung) | `add_dimension_thickness()` | Two inward arrows measuring a thickness, centred at (cx, cy); angle 0 = horizontal, label right. |
| Dimension (two points) (Bemaßung (Punkt-Punkt)) | `add_dimension_arrow_pp()` | Dimension arrow from A to B; label on the left of A->B (above if A is left of B). |
| Thickness dimension (two points) (Dickenbemaßung (Punkt-Punkt)) | `add_dimension_thickness_pp()` | Inward arrows measuring the distance A-B; label beyond B. |
| Angle arc (Winkelbogen) | `add_angle_arc()` | Circular arc from theta1 to theta2 around the vertex (cx, cy) with arrow head(s) and label. |
| Right-angle marker (Rechter Winkel) | `add_right_angle_marker()` | Quarter arc with dot (or small square) between two perpendicular directions at the vertex (cx, cy). |
| Leader line (Zeigelinie) | `add_leader_line()` | Thin pointer line from a feature (x0, y0) to a label position (x1, y1). |
| Centre of mass (Schwerpunkt) | `add_center_of_mass()` | Quartered circle (two black quarters) marking a centre of mass at (cx, cy). |
| Point (Punkt) | `add_point()` | Small dot (radius 0.15*scale_factor) marking a point, with optional label. |
| Centre line (Mittellinie) | `add_center_line()` | Thin long-dash-dot line from A to B (symmetry axis, beam axis). |
| Break line (Bruchlinie) | `add_break_line()` | Straight line from A to B with a Z-kink in the middle (member continues). |

Each component has a `make_*` variant that returns primitives without adding to a sketch.
All elements take `color` and `linewidth_scale`; most take the label parameters
`annotation`, `fontsize_scale`, `fontsize`, `offsetx`, `offsety`, `rotate_annotation`.
The complete, always-current list with every parameter, unit and default comes from
the registry: `from MechanicsSketches import registry; registry.catalogue()`.
`python examples/gallery.py gallery.png` renders all of them on one sheet;
`python examples/gallery_context.py context.png` shows the newer ones in small realistic scenes.

## OpenClaw Integration

This library includes an [OpenClaw](https://openclaw.ai) AgentSkill, so AI agents can generate mechanics sketches autonomously. To install:

```bash
cp -r skills/mechanics-sketches ~/.openclaw/skills/
```

See [`skills/mechanics-sketches/SKILL.md`](skills/mechanics-sketches/SKILL.md) for details.

## Project Structure

```
MechanicsSketches/
├── __init__.py       # Package exports
├── base.py           # Primitives, transformations, sketch management
├── elements.py       # Pre-built mechanical components (make_* / add_*)
├── expressions.py    # Safe formula strings for distributions ("0.5 - t")
├── registry.py       # Catalogue of all elements and parameters
├── handles.py        # Drag handles of every element (pure Python)
├── document.py       # SketchDocument: ids, operations, undo/redo, files
├── codegen.py        # Sketch <-> Python script, run_script
├── qt_renderer.py    # Qt-based renderer (default)
├── renderer.py       # Matplotlib renderer (fallback)
├── gui/              # The editor: scene items (= the Qt renderer), window, panels, tools
├── editor.py         # Old import names of the editor (compatibility)
├── app.py            # Start of the editor: python -m MechanicsSketches.app
├── agent_api.py      # Contract between editor window and agent bridge
├── agent_bridge.py   # Editor side of the agent connection (levels, activity)
├── mcp_server.py     # MCP server (stdio): python -m MechanicsSketches.mcp_server
├── mcp_render.py     # Rendering without a window, for the MCP server
├── platform_util.py  # Data folder, named mutexes
├── docs.md           # Full API documentation
├── docs_document_api.md  # Editing layer (registry, SketchDocument, codegen)
├── docs_editor.md    # Manual of the editor
├── docs_mcp.md       # Agents: connecting, levels, tools, security
├── installer/        # Windows Setup (embedded Python, Inno Setup)
├── examples/
│   ├── best_practices.py   # 10 golden template sketches
│   └── gallery.py          # All elements on one sheet
├── tests/            # pytest suite (golden geometry, registry, document, codegen, ...)
└── skills/           # OpenClaw AgentSkill
    └── mechanics-sketches/
        ├── SKILL.md
        ├── scripts/generate_sketch.py
        └── references/api_reference.md
```

## Documentation

- [docs.md](docs.md) — the complete API reference: all function signatures, parameters, orientation conventions, examples
- [docs_editor.md](docs_editor.md) — manual of the editor
- [docs_mcp.md](docs_mcp.md) — agents in the editor (MCP)
- [docs_document_api.md](docs_document_api.md) — the editing layer for developers
- [installer/README.md](installer/README.md) — the Windows Setup

## License

The source code of this project is licensed under the [MIT License](LICENSE).

The Windows Setup bundles Qt and PySide6 (LGPL v3) as separate files that you may replace; the notices and the sources
of the bundled components are listed in the installation (`THIRD_PARTY_NOTICES.txt`).
