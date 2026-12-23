# MechanicsSketches Documentation

**MechanicsSketches** is a Python library for creating, editing, and rendering technical sketches for engineering mechanics. It provides a programmatic API for building sketches composed of primitives and pre-built mechanical components, a Qt-based renderer (with matplotlib fallback) supporting PDF/PNG/SVG output, and a graphical editor built with Qt (PySide6 or PyQt5).

---

## Table of Contents

1. [Installation & Requirements](#installation--requirements)
2. [Project Structure](#project-structure)
3. [Quick Start](#quick-start)
4. [Core Concepts](#core-concepts)
   - [Sketch Data Structure](#sketch-data-structure)
   - [Primitives](#primitives)
   - [Transformations](#transformations)
   - [Groups & Components](#groups--components)
5. [Module Reference](#module-reference)
   - [base.py](#basepy)
   - [elements.py](#elementspy)
   - [renderer.py (matplotlib)](#rendererpy)
   - [qt_renderer.py (default)](#qt_rendererpy)
   - [editor.py](#editorpy)
6. [API Reference](#api-reference)
   - [Sketch Management](#sketch-management)
   - [Primitives](#primitives-api)
   - [Transformations](#transformations-api)
   - [Mechanical Elements](#mechanical-elements-api)
   - [Common Element Parameters](#common-element-parameters)
   - [New Elements (1.5)](#new-elements-15)
   - [Internal-Force Diagrams](#internal-force-diagrams)
   - [Conventions: angle_deg = 0 and labels](#conventions-angle_deg--0-and-labels)
7. [Examples](#examples)
8. [JSON Format](#json-format)
9. [Editing Layer: registry, SketchDocument, codegen](#editing-layer-registry-sketchdocument-codegen)

---

## Installation & Requirements

### Dependencies

- **Python 3.7+**
- **matplotlib** – For rendering sketches to images
- **PySide6** or **PyQt5** – For `render()` and the graphical editor (optional)

### Installation

```bash
# Install dependencies
pip install matplotlib PySide6-Essentials    # nothing for Qt if PyQt5 is there already

# Add MechanicsSketches to your Python path or install locally
```

### LaTeX Rendering (Optional)

For high-quality text rendering with LaTeX, ensure you have a LaTeX distribution installed (e.g., TeX Live, MiKTeX). `mpl_render` uses LaTeX when a `latex` executable is on the PATH and falls back to matplotlib's mathtext otherwise (see [renderer.py](#rendererpy)); the Qt renderer `render` typesets labels itself.

---

## Project Structure

```
MechanicsSketches/
├── __init__.py          # Package initialization, exports all public APIs
├── base.py              # Core primitives, transformations, sketch structure
├── elements.py          # Pre-built mechanical components (make_* / add_*)
├── expressions.py       # Safe formula strings for load distributions ("0.5 - t")
├── registry.py          # Catalogue of every element/primitive and its parameters
├── handles.py           # Drag handles of every element: position, and what a drag changes
├── document.py          # SketchDocument: ids, operations, undo/redo, .msketch files
├── codegen.py           # Sketch <-> Python script (to_python, from_python, run_script)
├── qt_renderer.py       # Qt-based rendering engine (default, supports PDF/PNG/SVG)
├── renderer.py          # Matplotlib-based rendering engine (fallback)
├── editor.py            # Qt graphical editor
├── docs_document_api.md # Developer guide to the editing layer
└── examples/gallery.py  # Renders every element on one sheet
```

---

## Quick Start

### Creating a Simple Sketch Programmatically

```python
from MechanicsSketches import *
import os

# Create a new sketch
sketch = create_sketch("Simple Beam Example")

# Define scale factor (recommended: 20-40)
S = 30.0

# Add a beam from (0, 0) to (10*S, 0)
add_beam(sketch, ax=0, ay=0, bx=10*S, by=0, scale_factor=S)

# Add supports (angle_deg=0 means pointing upward)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)

# Add a force (angle_deg=0 means pointing downward, 180 means upward)
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$F$")

# Render and save (Qt renderer is default)
script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "beam_example.pdf"), dpi=300)
```

### Using the Graphical Editor

```bash
python -c "from MechanicsSketches.editor import *; import sys; from MechanicsSketches.gui.qt import QApplication; app = QApplication(sys.argv); win = MainWindow(); win.show(); app.exec()"
```

---

## Core Concepts

### Sketch Data Structure

A sketch is a Python dictionary with the following structure:

```python
{
    "name": "Sketch Name",
    "objects": [...],       # List of primitives and groups
    "parameters": {...}     # Optional user-defined parameters
}
```

### Primitives

Primitives are the basic building blocks:

| Type       | Description                          | Key Properties                              |
|------------|--------------------------------------|---------------------------------------------|
| `line`     | A line segment                       | `x: [x0, x1]`, `y: [y0, y1]`                |
| `polyline` | An open polyline (no fill)           | `points: [(x0,y0), (x1,y1), ...]`           |
| `circle`   | A circle                             | `x`, `y` (center), `r` (radius)             |
| `ellipse`  | A rotatable, fillable ellipse        | `x`, `y` (center), `rx`, `ry`, `angle`      |
| `polygon`  | A closed polygon                     | `points: [(x0,y0), (x1,y1), ...]`           |
| `arc`      | An arc segment                       | `x`, `y`, `width`, `height`, `theta1`, `theta2`, `angle` |
| `text`     | Text annotation (supports LaTeX)     | `x`, `y`, `text`, `fontsize`, `rotation`    |

All primitives share common properties:
- `lw` – Line width (default: 1.0)
- `l` – Layer/z-order (higher = on top)
- `edgecolor` – Edge color (default: "black")
- `facecolor` – Fill color (default: "white" or "none")
- `linestyle` – `"solid"` (default), `"dashed"`, `"dotted"`, `"dashdot"`, or a
  custom dash tuple `(on, off, ...)` in units of linewidth (all line-based
  primitives: line, polyline, circle, ellipse, polygon, arc)

### Transformations

Three transformation functions operate on primitives or lists of primitives:

- **`translate(obj, dx, dy)`** – Move by offset (dx, dy)
- **`rotate(obj, cx, cy, angle_deg)`** – Rotate around center (cx, cy)
- **`scale(obj, cx, cy, factor, scale_linewidth=False)`** – Scale relative to center

Transformations return new objects (non-destructive).

### Groups & Components

Groups combine multiple primitives into a named collection:

```python
group = make_group(primitives, "Group Name")
```

**Components** are specialized groups with metadata for regeneration:
- `c_type` – Component type identifier (e.g., `"pinned_support"`)
- `c_params` – Parameters used to create the component

---

## Module Reference

### base.py

Core functionality for sketch creation and manipulation.

#### Sketch Management Functions

| Function | Description |
|----------|-------------|
| `create_sketch(name, parameters)` | Create a new empty sketch |
| `add_to_sketch(sketch, obj)` | Add a primitive or group to sketch |
| `make_group(objects, name)` | Create a named group from objects |
| `save_sketch(sketch, filename)` | Save sketch to JSON file |
| `load_sketch(filename)` | Load sketch from JSON file |

#### Primitive Factory Functions

| Function | Description |
|----------|-------------|
| `make_line(x0, y0, x1, y1, linewidth, layer, edgecolor, linestyle)` | Create a line |
| `make_polyline(points, linewidth, layer, edgecolor, linestyle)` | Create an open polyline (no fill, dash patterns run continuously across joints) |
| `make_circle(x, y, r, linewidth, layer, facecolor, edgecolor, linestyle)` | Create a circle |
| `make_ellipse(cx, cy, rx, ry, angle_deg, linewidth, layer, facecolor, edgecolor, linestyle)` | Create a rotatable, fillable ellipse |
| `make_arc(x, y, width, height, theta1, theta2, angle, linewidth, layer, edgecolor, linestyle)` | Create an arc |
| `make_polygon(points, linewidth, layer, facecolor, edgecolor, linestyle)` | Create a polygon |
| `make_rectangle(x0, y0, x1, y1, linewidth, layer, facecolor, edgecolor, linestyle)` | Create a rectangle (polygon) |
| `make_text(x, y, text, fontsize, layer, color, ha, va, rotation, render_mode)` | Create text |

`linestyle` accepts `"solid"` (default), `"dashed"`, `"dotted"`, `"dashdot"`, or a custom dash tuple such as `(4, 2)` or `(4, 2, 1, 2)` (on/off lengths in units of linewidth).

#### Transformation Functions

| Function | Description |
|----------|-------------|
| `translate(obj_or_list, dx, dy)` | Translate objects by (dx, dy) |
| `rotate(obj_or_list, cx, cy, angle_deg, ignore_text=False)` | Rotate around point (cx, cy) |
| `scale(obj_or_list, cx, cy, factor, scale_linewidth=False)` | Scale from center point |

---

### elements.py

Pre-built mechanical components for engineering diagrams.

#### Support Elements

| Function | German Name | Description | Orientation (angle_deg=0) |
|----------|-------------|-------------|---------------------------|
| `make_pinned_support(cx, cy, angle_deg, scale_factor)` | Festlager | Pinned support with triangle and hatching | Below beam, supporting upward |
| `add_pinned_support(sketch, ..., name="")` | | Add to sketch with group wrapper | |
| `make_roller_support(cx, cy, angle_deg, scale_factor)` | Loslager | Roller support with sliding gap | Below beam, supporting upward |
| `add_roller_support(sketch, ..., name="")` | | Add to sketch with group wrapper | |
| `make_fixed_support(cx, cy, angle_deg, scale_factor, length=1.0, abs_length=None, side="left")` | Einspannung | Fixed/clamped support with wall hatching. `abs_length` overrides `length` with an absolute scene-unit size (scale-independent). `side="right"` mirrors the hatching. | Vertical wall, hatching left |
| `add_fixed_support(sketch, ..., length=1.0, abs_length=None, name="", side="left")` | | Add to sketch with group wrapper | |
| `make_sleeve_support(cx, cy, angle_deg, scale_factor)` | Verschiebehülse | Moment-only support (π-shape + fixed wall behind). Resists rotation, allows translation in both directions. | π with vertical crossbar left, legs pointing right; wall further left with hatching |
| `add_sleeve_support(sketch, ..., name="")` | | Add to sketch with group wrapper | |
| `make_hinge(cx, cy, scale_factor)` | Gelenk | Hinge joint (simple circle) | N/A (no angle param) |
| `add_hinge(sketch, ..., name="")` | | Add to sketch with group wrapper | |

#### Hatching (free-standing ground/wall)

Same visual style as the hatching under the support symbols — for spring foundations, guides, and rigid environments not covered by a support component.

`add_fixed_support` draws the same with `abs_length`, `angle_deg` and `side` (ground: `angle_deg=90`; ceiling: `angle_deg=90, side="right"`), and the editor's library offers only that one element for all three. The functions below stay for scripts and files that use them.

| Function | German Name | Description | Orientation (angle_deg=0) |
|----------|-------------|-------------|---------------------------|
| `make_ground_hatching(cx, cy, length, angle_deg, scale_factor, up=False)` | Bodenschraffur | Horizontal baseline + 45° hatching strokes. `length` in coordinate units (divided by scale_factor). `up=True` mirrors the strokes above the line. | Horizontal line, strokes below |
| `add_ground_hatching(sketch, ..., name="")` | | Add to sketch with group wrapper | |
| `make_wall_hatching(cx, cy, length, angle_deg, scale_factor, side="left")` | Wandschraffur | Vertical baseline + 45° hatching strokes. `side="left"` (default, like `add_fixed_support`) or `"right"`. | Vertical line, strokes left |
| `add_wall_hatching(sketch, ..., name="")` | | Add to sketch with group wrapper | |

#### Structural Elements

| Function | German Name | Description |
|----------|-------------|-------------|
| `make_beam(ax, ay, bx, by, scale_factor)` | Balken | Rectangular beam between two points |
| `add_beam(sketch, ...)` | | Add to sketch with group wrapper |
| `make_truss(ax, ay, bx, by, scale_factor)` | Dehnstab | Truss member (line) between two points |
| `add_truss(sketch, ...)` | | Add to sketch with group wrapper |
| `make_gear_cut(cx, cy, r_i, r_a, b, tooth_fraction, angle_deg, scale_factor)` | Zahnrad (geschnitten) | Gear cross-section: background rectangle + two hatched body rectangles |
| `add_gear_cut(sketch, ...)` | | Add to sketch with group wrapper |
| `make_gear_side(cx, cy, r_i, r_a, n_teeth, tooth_fraction, angle_deg, scale_factor)` | Zahnrad (Seitenansicht) | Gear side view: outer tooth polygon + inner bore circle |
| `add_gear_side(sketch, ...)` | | Add to sketch with group wrapper |

#### Loads & Annotations

| Function | Description | Orientation (angle_deg=0) |
|----------|-------------|---------------------------|
| `make_arrow(cx, cy, length, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Generic arrow | Points rightward (+x) |
| `add_arrow(sketch, ..., name="")` | Add arrow to sketch | |
| `make_force(cx, cy, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation, tip_at_surface)` | Force arrow pointing toward the application point | Points downward (toward beam) |
| `add_force(sketch, ..., name="")` | Add force to sketch | |
| `make_force_pull(cx, cy, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Pulling force anchored at structure contact point | Arrowhead points away (e.g. downward) |
| `add_force_pull(sketch, ..., name="")` | Add pulling force to sketch | |
| `make_force_normal(cx, cy, scale_factor, inward=False, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Force perpendicular to image plane (circle with dot or cross) | `inward=False`: dot (out of plane); `inward=True`: cross (into plane) |
| `add_force_normal(sketch, ..., name="")` | Add normal force to sketch | |
| `make_moment(cx, cy, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Curved moment arrow | Counterclockwise |
| `add_moment(sketch, ..., name="")` | Add moment to sketch | |
| `make_moment_arrow(cx, cy, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation, tip_at_surface)` | Straight arrow with double arrowhead (>>) | Points downward (same as force) |
| `add_moment_arrow(sketch, ..., name="")` | Add moment arrow to sketch | |
| `make_moment_arrow_pull(cx, cy, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Pulling moment arrow (double arrowhead) anchored at structure contact point | Double arrowhead points away (e.g. downward) |
| `add_moment_arrow_pull(sketch, ..., name="")` | Add pulling moment arrow to sketch | |
| `make_distributed_load(cx, cy, length, angle_deg, scale_factor, distribution, annotation, fontsize_scale, fontsize, ..., show_distribution_line, tip_at_surface)` | Distributed load (multiple arrows + connecting line) | Downward, uniform |
| `add_distributed_load(sketch, ..., name="")` | Add distributed load to sketch | |
| `make_shear_distributed_load(cx, cy, length, angle_deg, scale_factor, distribution, annotation, fontsize_scale, fontsize, ..., show_distribution_line, tip_at_surface)` | Shear distributed load (arrows parallel to surface) | Rightward, uniform |
| `add_shear_distributed_load(sketch, ..., name="")` | Add shear distributed load to sketch | |
| `make_pressure(cx, cy, scale_factor, n=8, annotation, fontsize_scale, fontsize, ..., angle_deg, inward=False)` | Pressure symbol (n radial arrows around a central label) | Arrows point outward by default (positive pressure) |
| `add_pressure(sketch, ..., name="")` | Add pressure symbol to sketch | |

**Annotation Parameters** (common to all functions with annotations):
- `fontsize_scale` – Relative font size multiplier (default: 1.0). Scaled with `scale_factor`.
- `fontsize` – Absolute font size in points (default: None). When set, the final rendered text will be exactly this size regardless of `scale_factor`. Overrides `fontsize_scale`.
- `offsetx`, `offsety` – Position offset for the annotation label.
- `rotate_annotation` – Rotation angle for the annotation text in degrees.

#### Dimensions & Coordinate Systems

| Function | Description | Orientation (angle_deg=0) |
|----------|-------------|---------------------------|
| `make_coordinate_system(cx, cy, angle_deg, scale_factor, ax1, ax2, ax3, last_axis_out_of_image, fontsize_scale, fontsize, rotate_annotation, abs_length_ax1, abs_length_ax2)` | x-y-z coordinate system. `abs_length_ax1/2` set the absolute axis-arrow lengths in scene units (independent of `scale_factor`) | ax1→right, ax2→up |
| `add_coordinate_system(sketch, ..., name="")` | Add coordinate system to sketch | |
| `make_dimension_arrow(cx, cy, length, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Double-headed dimension arrow | Horizontal |
| `add_dimension_arrow(sketch, ..., name="")` | Add dimension to sketch | |
| `make_dimension_thickness(cx, cy, thickness, angle_deg, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Thickness dimension (inward arrows) | Horizontal |
| `add_dimension_thickness(sketch, ..., name="")` | Add thickness dimension to sketch | |
| `add_dimension_arrow_pp(sketch, ax, ay, bx, by, scale_factor, annotation, fontsize_scale, fontsize, ...)` | Dimension arrow between two points (computes center, length, angle) | A→B direction |
| `add_dimension_thickness_pp(sketch, ax, ay, bx, by, scale_factor, annotation, fontsize_scale, fontsize, ...)` | Thickness dimension between two points (computes center, distance, angle) | A→B direction |

#### Springs

| Function | German Name | Description |
|----------|-------------|-------------|
| `make_spring(ax, ay, bx, by, scale_factor, coils=6, width=1.2, lead=0.5, style="zigzag", linewidth=None, layer=5, annotation, fontsize_scale, fontsize, offsetx, offsety, rotate_annotation)` | Feder (linear) | Linear tension/compression spring A→B (endpoint form like `add_dimension_arrow_pp`): straight lead, `coils` full oscillations, straight lead. Both ends land exactly on A and B. `coils` = full oscillations (a zigzag coil has **two** apexes). `width` = peak-to-peak width, `lead` = length of the straight end pieces, both in units of `scale_factor`; `lead` is clamped to L/4 for short springs. `style`: `"zigzag"` (default, triangular wave) or `"helix"` (sinusoidal, 24 samples per coil). `linewidth=None` → `0.05 * scale_factor`, an explicit value overrides it (as in `make_line`). Label (e.g. `"$c$"`) beside the spring at mid-length, upright. |
| `add_spring(sketch, ..., name="")` | | Add to sketch with group wrapper |

#### Angle & Pointer Annotations

| Function | German Name | Description |
|----------|-------------|-------------|
| `make_angle_arc(cx, cy, radius, theta1, theta2, scale_factor, annotation, arrow="end", fontsize_scale, fontsize, offsetx, offsety)` | Winkelbogen | Angle arc between two directions (CCW from theta1 to theta2, in degrees). `radius` in coordinate units (divided by scale_factor). `arrow`: `"end"` (default), `"start"`, `"both"`, `"none"`. Label placed radially outside the arc at mid-angle. |
| `add_angle_arc(sketch, ..., name="")` | | Add to sketch with group wrapper |
| `make_right_angle_marker(cx, cy, angle_deg, scale_factor, style="arc_dot")` | Rechter Winkel | Right-angle marker at a corner point. `style="arc_dot"` (default): quarter arc + dot on the bisector; `style="square"`: small square corner. Marker spans from `angle_deg` to `angle_deg + 90`. |
| `add_right_angle_marker(sketch, ..., name="")` | | Add to sketch with group wrapper |
| `make_torsion_spring(cx, cy, turns=2.5, r0=0.18, dr=0.16, angle_deg=90, scale_factor, annotation, fontsize_scale, fontsize, offsetx, offsety)` | Drehfeder | Torsion spring (CCW spiral) around a point, e.g. a hinge. `r0` = start radius, `dr` = radius growth per turn (both in local units, multiplied by scale_factor). Label (e.g. `"$c$"`) placed to the lower right. |
| `add_torsion_spring(sketch, ..., name="")` | | Add to sketch with group wrapper |
| `make_leader_line(x0, y0, x1, y1, style="straight", scale_factor, amplitude=0.3, waves=1.5, curvature=0.35)` | Zeigelinie | Thin pointer line from a feature point (x0, y0) to a label position (x1, y1). `style`: `"straight"`, `"squiggle"` (sinusoidal), `"bezier"` (smooth curve). |
| `add_leader_line(sketch, ..., name="")` | | Add to sketch with group wrapper |

#### Text

| Function | Description |
|----------|-------------|
| `add_text(sketch, x, y, text, fontsize=10, name="", rotation=0)` | Add text annotation to sketch |

---

### qt_renderer.py

**Default renderer** – Qt-based rendering engine supporting PDF, PNG, JPG, and SVG output.

#### Features

- **Automatic headless mode**: Sets `QT_QPA_PLATFORM=offscreen` when imported as a library
- **Vector output**: Native PDF and SVG export
- **Consistent rendering**: Same rendering engine as the editor GUI

#### Main Function

```python
def render(sketch, filename=None, dpi=300, margin=0.05):
    """
    Render a sketch dictionary to file without opening a GUI.
    
    Args:
        sketch: Sketch dictionary from create_sketch()
        filename: Output path. Format determined by extension:
                  - .pdf → Vector PDF
                  - .png/.jpg/.jpeg → Raster image
                  - .svg → Vector SVG
        dpi: Dots per inch for raster output (default 300)
        margin: Border margin as fraction of content size (default 0.05)
    
    Raises:
        ValueError: If filename is None
        RenderError: If rendering fails
    """
```

---

### renderer.py

Matplotlib-based rendering engine (fallback, deprecated: line widths and font sizes are
in points and depend on `figsize`). Use `mpl_render()` to access this renderer.

#### Configuration

Since 1.5 the text settings apply only inside `mpl_render` (a `matplotlib.rc_context`);
importing the package no longer switches `text.usetex` on for your own figures.

```python
LATEX_RC = {"text.usetex": True, "font.family": "serif",
            "font.serif": ["Computer Modern Roman"]}          # as before 1.5
MATHTEXT_RC = {"text.usetex": False, "mathtext.fontset": "cm",
               "font.family": "serif", "font.serif": ["DejaVu Serif"]}   # without LaTeX
```

The serif font family is still set globally at import (the editor's label
typesetting relies on it); only `text.usetex` moved into the context.

#### Main Function

```python
def mpl_render(sketch, figsize=(5,5), filename=None, dpi=300, usetex=None):
    """
    Renders a hierarchical sketch (objects + groups) using matplotlib.

    Args:
        sketch: The sketch dictionary to render
        figsize: Figure size in inches (width, height)
        filename: Output filename (PDF, PNG, SVG, etc.). If None, displays interactively.
        dpi: Resolution for raster output
        usetex: None (default) = LaTeX if `latex` is on the PATH, otherwise mathtext;
            if LaTeX fails, warn and render again with mathtext. True / False force one.
    """
```

`renderer.latex_available()` tells whether LaTeX will be used; `renderer.text_rc(usetex)`
returns the settings dictionary.

The renderer handles all primitive types:
- **Lines / Polylines** → `ax.plot()`
- **Circles** → `plt.Circle` patch
- **Ellipses** → `patches.Ellipse` patch
- **Polygons** → `plt.Polygon` patch
- **Arcs** → `patches.Arc` patch
- **Text** → `ax.text()` with LaTeX support

Groups are recursively processed to render nested objects.

---

### editor.py

A full-featured graphical editor built with Qt (PySide6 or PyQt5).

#### Features

- **Interactive Canvas**: Pan, zoom, select, and move objects
- **Drawing Tools**: Line, circle, rectangle, text
- **Component Library**: Click to place pre-built mechanical elements
- **Object Tree**: Hierarchical view of sketch structure
- **Property Editor**: Modify object properties in real-time
- **File Operations**: New, Open (JSON), Save (JSON), Export (PDF/PNG)

#### Key Classes

| Class | Description |
|-------|-------------|
| `MainWindow` | Main application window with menus, toolbar, docks |
| `SketchScene` | QGraphicsScene handling drawing and interaction |
| `GLine`, `GCircle`, `GPolygon`, `GArc`, `GText`, `GGroup` | QGraphicsItem wrappers for primitives |
| `SketchItemMixin` | Shared behavior for graphics items (selection, sync) |

#### Editor Modes

```python
class EditorMode(Enum):
    SELECT = auto()         # Select and move objects
    DRAW_LINE = auto()      # Draw lines
    DRAW_CIRCLE = auto()    # Draw circles
    DRAW_RECT = auto()      # Draw rectangles
    DRAW_TEXT = auto()      # Place text
    PLACE_COMPONENT = auto() # Place library components
```

#### Launching the Editor

```python
from MechanicsSketches.editor import MainWindow
from MechanicsSketches.gui.qt import QApplication
import sys

app = QApplication(sys.argv)
window = MainWindow()
window.show()
sys.exit(app.exec_())
```

---

## API Reference

### Sketch Management

```python
# Create a new sketch
sketch = create_sketch(name="My Sketch", parameters={})

# Add objects
add_to_sketch(sketch, obj)

# Save and load
save_sketch(sketch, "sketch.json")
sketch = load_sketch("sketch.json")
```

### Primitives API

```python
# Line from (0,0) to (5,0)
line = make_line(0, 0, 5, 0, linewidth=1.0, layer=5, edgecolor="black")

# Dashed line (also: "dotted", "dashdot", or custom tuple like (4, 2))
dashed = make_line(0, 0, 5, 0, linewidth=1.0, linestyle="dashed")

# Open polyline (e.g. deflection curve); dashes run continuously across joints
curve = make_polyline([(0,0), (1,0.5), (2,0.8), (3,0.9)], linewidth=1.0, linestyle="dashed")

# Circle at (2,3) with radius 1
circle = make_circle(2, 3, 1, linewidth=1.0, layer=5, facecolor="white", edgecolor="black")

# Dashed circle outline (hidden contour)
hidden = make_circle(2, 3, 1, facecolor="none", linestyle="dashed")

# Rotated filled ellipse (e.g. axonometric disc), semi-axes rx=2, ry=0.8
ell = make_ellipse(0, 0, 2, 0.8, angle_deg=30, facecolor="#e8e8e8")

# Rectangle from (0,0) to (4,2)
rect = make_rectangle(0, 0, 4, 2)

# Polygon with custom points
poly = make_polygon([(0,0), (1,2), (3,1)], facecolor="lightgray")

# Dashed polygon outline (hidden edges)
poly_h = make_polygon([(0,0), (1,2), (3,1)], facecolor="none", linestyle="dashed")

# Arc centered at (0,0)
arc = make_arc(0, 0, width=4, height=4, theta1=0, theta2=90)

# Dashed arc
arc_d = make_arc(0, 0, width=4, height=4, theta1=0, theta2=90, linestyle="dashed")

# Text with LaTeX
text = make_text(0, 0, r"$F = ma$", fontsize=20, ha="center", va="center")

# Text with rotation
text = make_text(0, 0, "Label", fontsize=20, rotation=90)
```

### Transformations API

```python
# Translate by (dx, dy)
moved = translate(obj, 5, 3)

# Rotate 45° around (0, 0)
rotated = rotate(obj, 0, 0, 45)

# Scale by factor 2.0 from origin
scaled = scale(obj, 0, 0, 2.0)

# Chain transformations
result = translate(rotate(scale(obj, 0, 0, 0.5), 0, 0, 30), 10, 5)
```

### Mechanical Elements API

#### Supports

```python
# Pinned support at (0, 0), supporting from below (angle_deg=0 default)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)

# Roller support at (10*S, 0), supporting from below
add_roller_support(sketch, cx=10*S, cy=0, angle_deg=0, scale_factor=S)

# Fixed support (wall) at (0, 0)
# angle_deg=0: vertical wall with hatching to the left
# angle_deg=90: horizontal wall with hatching below
# length: multiplier for the wall length (default 1.0)
add_fixed_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)

# Fixed support with custom length (e.g. 1.5x longer)
add_fixed_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S, length=1.5)

# Hinge connection at joint
add_hinge(sketch, cx=5*S, cy=0, scale_factor=S)
```

#### Structural Elements

```python
# Beam from point A to point B
add_beam(sketch, ax=0, ay=0, bx=10, by=0, scale_factor=1.0)

# Truss member (line) from A to B
add_truss(sketch, ax=0, ay=0, bx=5, by=3, scale_factor=1.0)
```

#### Forces & Moments

```python
# Force at (5*S, 0)
# angle_deg=0: pointing downward (toward beam, designed for horizontal beams)
# angle_deg=180: pointing upward
# angle_deg=90: pointing rightward
# angle_deg=-90: pointing leftward
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, 
          annotation=r"$F$", fontsize_scale=1.0, offsetx=0, offsety=0)

# Force with tip directly at (cx, cy) - no gap (for plate surfaces)
add_force(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S,
          annotation=r"$F$", tip_at_surface=True)

# Force perpendicular to image plane (out of plane = dot)
add_force_normal(sketch, cx=5*S, cy=0, scale_factor=S,
                 inward=False, annotation=r"$F_z$")

# Force perpendicular to image plane (into plane = cross)
add_force_normal(sketch, cx=6*S, cy=0, scale_factor=S,
                 inward=True, annotation=r"$F_z$")

# Pulling force (tension) anchored at the beam
# (cx, cy) is where the force attaches to the structure
# Arrowhead points AWAY from structure in the pull direction
# angle_deg=0: pulls downward, 90: pulls rightward, 180: pulls upward
add_force_pull(sketch, cx=10*S, cy=0, angle_deg=90, scale_factor=S,
               annotation=r"$F$")

# Moment at (3*S, 0) with label
# angle_deg=0: counterclockwise
add_moment(sketch, cx=3*S, cy=0, angle_deg=0, scale_factor=S,
           annotation=r"$M$", fontsize_scale=1.0)

# Moment arrow (double-headed straight arrow) at (7*S, 0)
# angle_deg=0: pointing downward onto the point, like a force
# Useful for moment vectors in 3D free body diagrams
add_moment_arrow(sketch, cx=7*S, cy=0, angle_deg=0, scale_factor=S,
                 annotation=r"$M_x$", fontsize_scale=1.0)

# Distributed load (uniform, default distribution=lambda t: 0.5)
add_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                     scale_factor=S, annotation=r"$q_0$")

# Triangular distributed load (linear, growing left to right)
add_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                     scale_factor=S, distribution=lambda t: t,
                     annotation=r"$q(x)$")

# Sign-changing load (positive on left, negative on right)
# Positive values: arrows away from structure (tension)
# Negative values: arrows toward structure (compression)
add_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                     scale_factor=S, distribution=lambda t: 0.5 - t)

# Shear distributed load (arrows parallel to surface, tangential)
# Positive f(t): arrows point rightward, negative: leftward
add_shear_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                           scale_factor=S, annotation=r"$\tau_0$")

# Triangular shear load
add_shear_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                           scale_factor=S, distribution=lambda t: t,
                           annotation=r"$\tau(x)$")

# Distributed load without connecting line
add_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                     scale_factor=S, show_distribution_line=False)

# Distributed load with tips at surface (no gap)
add_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                     scale_factor=S, tip_at_surface=True)

# Shear load without distribution line and vertical end lines
add_shear_distributed_load(sketch, cx=5*S, cy=0, length=10*S,
                           scale_factor=S, show_distribution_line=False)
```

#### Dimensions

```python
# Dimension arrow: centered at (cx, cy), spans 'length' units (in coord space, not scaled)
# angle_deg=0: horizontal, angle_deg=90: vertical (label above)
add_dimension_arrow(sketch, cx=2.5*S, cy=-S, length=5*S, angle_deg=0,
                    scale_factor=S*0.6, annotation=r"$L$", fontsize_scale=1.0)

# Thickness dimension (arrows pointing inward)
add_dimension_thickness(sketch, cx=0, cy=0, thickness=2*S, angle_deg=90,
                        scale_factor=S, annotation=r"$t$", fontsize_scale=1.0)

# Point-to-point dimension arrow (convenience: specify endpoints instead of center)
add_dimension_arrow_pp(sketch, ax=0, ay=-S, bx=5*S, by=-S,
                       scale_factor=S*0.6, annotation=r"$a$")

# Point-to-point thickness dimension
add_dimension_thickness_pp(sketch, ax=-S, ay=0, bx=S, by=0,
                           scale_factor=S, annotation=r"$d$")

# Coordinate system
# angle_deg=0: ax1 points right (+x), ax2 points up (+y)
# angle_deg=180: ax1 points left, ax2 points down (inverted)
# angle_deg=-90: ax1 points down, ax2 points right
# last_axis_out_of_image=True: dot (coming out), False: cross (going in)
add_coordinate_system(sketch, cx=-2*S, cy=-2*S, scale_factor=S,
                      ax1=r"$x$", ax2=r"$y$", ax3=r"$z$",
                      last_axis_out_of_image=True)
```

#### Hatching, Angles & Pointers

```python
# Free-standing ground hatching (e.g. under a spring), centered at (cx, cy)
add_ground_hatching(sketch, cx=2*S, cy=-3*S, length=5*S, scale_factor=S)

# Ground above the line (guide from above)
add_ground_hatching(sketch, cx=2*S, cy=3*S, length=5*S, scale_factor=S, up=True)

# Wall hatching (vertical line, material on the left — like add_fixed_support)
add_wall_hatching(sketch, cx=0, cy=0, length=5*S, scale_factor=S)
add_wall_hatching(sketch, cx=10*S, cy=0, length=5*S, scale_factor=S, side="right")

# Angle arc phi from the +x axis (0°) to 50°, arrowhead at the end, label outside
add_angle_arc(sketch, cx=0, cy=0, radius=3*S, theta1=0, theta2=50,
              scale_factor=S, annotation=r"$\varphi$")

# Angle arc with arrows at both ends / no arrow
add_angle_arc(sketch, cx=0, cy=0, radius=3*S, theta1=0, theta2=90,
              scale_factor=S, annotation=r"$\alpha$", arrow="both")

# Right-angle marker between two perpendicular legs starting at angle_deg
add_right_angle_marker(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_right_angle_marker(sketch, cx=5*S, cy=0, angle_deg=0, scale_factor=S, style="square")

# Linear spring from a body down to the ground hatching
add_spring(sketch, 0, 0, 0, -6*S, scale_factor=S, coils=7, annotation=r"$c$")
add_ground_hatching(sketch, 0, -6*S, length=4*S, scale_factor=S*0.5)

# Sinusoidal "Schraubenfeder" look, wider, in any direction
add_spring(sketch, 0, 0, 5*S, 3*S, scale_factor=S, coils=5,
           style="helix", width=1.6)

# Sheet working in printed pt: keep the API geometry, pull the linewidth
add_spring(sketch, 0, 0, 0, -45, scale_factor=S, coils=7, linewidth=0.75)

# Torsion spring around a hinge with spring-constant label
add_torsion_spring(sketch, cx=0, cy=0, scale_factor=S, annotation=r"$c$")

# Leader line from a feature point to a label
add_leader_line(sketch, 0, 0, 3*S, 2.5*S, style="squiggle", scale_factor=S)
add_to_sketch(sketch, make_text(3.4*S, 2.6*S, r"$P$", fontsize=30, ha="left"))
```

### Common Element Parameters

Every element accepts

- `color="black"` – colour of lines, filled arrow heads and the label (CSS name or `"#rrggbb"`),
- `linewidth_scale=1.0` – factor on all line widths (standard width is `0.05*scale_factor`).

Most elements (all loads, dimensions, supports, hinge, beam, truss and most new
elements) accept the label parameters `annotation`, `fontsize_scale`,
`fontsize` (absolute label height in sketch units), `offsetx`, `offsety` and
`rotate_annotation` (absolute label rotation in degrees).

Further additions to existing elements:

```python
# Filled beam of a given height, dashed (hidden) beam, beam with dashed reference fibre
add_beam(sketch, 0, 0, 10*S, 0, scale_factor=S, height=0.6*S, facecolor="lightgray")
add_beam(sketch, 0, -3*S, 10*S, -3*S, scale_factor=S, linestyle="dashed")
add_beam(sketch, 0, -6*S, 10*S, -6*S, scale_factor=S, fibre="bottom")

add_pinned_support(sketch, 0, 0, scale_factor=S, hatching=False, annotation=r"$A$")
add_moment(sketch, 5*S, 0, scale_factor=S, sense="ccw", annotation=r"$M_0$")
add_moment(sketch, 5*S, 0, scale_factor=S, radius=3.0)          # arc radius (default 2)
add_moment_arrow(sketch, 7*S, 0, scale_factor=S, arrow_length=5.0)   # default 3
add_arrow(sketch, 0, 0, length=3*S, heads="both", linestyle="dashed")

# Trapezoidal load with the end values as labels (annotation stays the name)
add_distributed_load(sketch, 5*S, 0.4*S, 10*S, scale_factor=0.5*S,
                     distribution="-(0.3 + 0.4*t)", label_start=r"$q_0$", label_end=r"$q_1$")

# Distribution: number, list (piecewise linear), formula string or callable
add_distributed_load(sketch, 5*S, 0.4*S, 10*S, scale_factor=0.5*S, distribution=-0.5)
add_distributed_load(sketch, 5*S, 0.4*S, 10*S, scale_factor=0.5*S, distribution=[0, -1])
add_distributed_load(sketch, 5*S, 0.4*S, 10*S, scale_factor=0.5*S,
                     distribution="-0.5*sin(pi*t)", n_arrows=9)
```

Formula strings may use `t` (0..1 along the span), `+ - * / **`, the functions
`sin cos tan asin acos atan atan2 sinh cosh tanh exp log log10 sqrt abs min max
floor ceil sign` and the constants `pi e tau`. Unlike a `lambda`, a formula stays
editable in the saved file and in the editor; a callable is stored sampled.

### New Elements (1.5)

All new elements follow the same conventions (`scale_factor` scales the
symbol, coordinates stay as given; `angle_deg` rotates CCW). Optional sizes
given as `None` default to a multiple of `scale_factor`.

```python
S = 30.0

# Supports
add_pendulum_support(sketch, 0, 2.5*S, 0, -2*S, scale_factor=0.45*S, ground="b")   # Pendelstütze
add_parallel_guide(sketch, 0, 0, scale_factor=0.45*S)              # Parallelführung, wall left
add_spring_support(sketch, 0, 0, scale_factor=0.45*S, annotation=r"$c$")   # Federlager below
add_torsion_spring_support(sketch, 0, 0, scale_factor=0.45*S, annotation=r"$c_T$")

# Members
add_mass(sketch, 0, 0, width=3*S, height=2*S, facecolor="lightgray", com_marker=True,
         annotation=r"$m$")
add_rope(sketch, 0, 0, 3*S, 2*S, scale_factor=S)
add_curved_beam(sketch, 0, 0, radius=3.5*S, theta1=10, theta2=170, scale_factor=S)
add_deflected_beam(sketch, 0, 0, 8*S, 0, scale_factor=S, deflection="sin(pi*t)",
                   amplitude=S, centerline=True, undeformed=True)   # bending line / buckling

# Joints (draw them AFTER the beams; they mask the beam locally)
add_shear_hinge(sketch, 4*S, 0, scale_factor=S)          # Querkraftgelenk (Q = 0)
add_normal_force_hinge(sketch, 4*S, 0, scale_factor=S)   # Normalkraftgelenk (N = 0)
# biegesteife Ecke: both members drawn from the corner outwards, the corner closes the joint
add_beam(sketch, 0, 0, 0, 4*S, scale_factor=S)
add_beam(sketch, 0, 4*S, 6*S, 4*S, scale_factor=S)
add_rigid_corner(sketch, 0, 4*S, angle_deg=-90, scale_factor=S)

# Internal forces and stresses
add_cut_forces(sketch, 4*S, 0, scale_factor=0.6*S, face="positive")   # N, Q, M at a cut
add_stress_element(sketch, 0, 0, size=2.4*S, scale_factor=0.5*S, tau="negative")
add_stress_element(sketch, 0, 0, size=2.4*S, scale_factor=0.5*S,       # with increments
                   label_sigma_x=r"$\sigma_x+\mathrm{d}\sigma_x$", label_sigma_x_neg=r"$\sigma_x$")
add_internal_force_diagram(sketch, 0, -3*S, 8*S, -3*S, values="4*t*(1-t)", scale=1.2*S,
                           scale_factor=0.45*S, annotation=r"$M$")   # see below

# Springs & dampers, machine elements
add_damper(sketch, 0, 2.5*S, 0, -2.5*S, scale_factor=0.45*S, annotation=r"$d$",
           cylinder=0.4)                       # cylinder length as a fraction of A-B
add_pulley(sketch, 0, 0, radius=1.5*S, scale_factor=0.45*S, mount=True)

# Cross-sections (rectangle, circle, tube, box, I, T, U, L) with centroid
add_cross_section(sketch, 0, 0, shape="I", b=2.4*S, h=3.6*S, t=0.3*S, tf=0.45*S,
                  scale_factor=0.3*S, hatching=True, centroid=True, centroid_axes=True)

# Annotation
add_point(sketch, 0, 0, scale_factor=0.45*S, annotation=r"$P$")
add_center_of_mass(sketch, 0, 0, scale_factor=0.45*S, annotation=r"$S$")
add_center_line(sketch, -4*S, 0, 4*S, 0, scale_factor=0.45*S, overhang=0.5*S)
add_break_line(sketch, 0, -1.5*S, 0, 1.5*S, scale_factor=0.45*S)
# shortened member: two break lines across a vertical beam, member masked between them
add_break_line(sketch, -0.9*S, 0, 0.9*S, 0, scale_factor=0.45*S, double=True)
```

`python examples/gallery.py gallery.png` renders every element of the library
(old and new) on one sheet; `--only cut_forces,stress_element` restricts it.
`python examples/gallery_context.py context.png` shows the elements new or
changed in 1.5 in twelve small exercise scenes (beam with Q and M diagrams, a
cut with both faces, frame corner, oscillator, stress distribution beside a
cross-section, shear flow, buckled column, arch, shaft) - good templates.
The exact parameter list of any element, with units and defaults, is
`registry.catalogue(["cut_forces"])`. Every parameter also has a form label in
English and German (`registry.get_spec("force").param("angle_deg").label_for("de")`
gives the German form label).

### Internal-Force Diagrams

`add_internal_force_diagram(sketch, ax, ay, bx, by, values=..., scale=...)` draws
one field of an N, Q or M diagram over the axis A -> B (also a stress or shear
flow distribution along a wall).

- `values`: like `distribution` - a number, a list (piecewise linear, e.g.
  `[0, 1, 0]`), a formula in `t` (0 at A, 1 at B; `"4*t*(1-t)"`) or a callable.
- Ordinate = `scale * value`; `scale=None` means `2*scale_factor` per unit value.
- `side="right"` (default): positive values to the right of A -> B, i.e. **below a
  left-to-right axis** (German convention, z down); `"left"` draws them above.
- `fill`: `"hatch"` (default, lines perpendicular to the axis, `spacing` in units of
  scale_factor), `"solid"` (`facecolor`), `"arrows"` (stress distribution: arrows
  from the axis to the curve), `"none"`.
- `signs=True`: a circled + or - (always upright) in every area large enough.
- `baseline`: `"line"`, `"arrow"` (axis with arrowhead beyond B) or `"none"`.
- `label_start`, `label_end`, `label_extremum`: values at the end ordinates and
  at the largest absolute value, placed outside the area; `annotation` is the
  diagram name, before A.

One call draws one field. For a jump, draw two fields side by side: their end
ordinates meet at the common point and show the jump.

```python
L = 8*S
add_internal_force_diagram(sketch, 0, -2*S, L, -2*S, values="1 - 2*t", scale=S,
                           scale_factor=0.45*S, annotation=r"$Q$",
                           label_start=r"$\frac{q_0 l}{2}$", label_end=r"$-\frac{q_0 l}{2}$")
add_internal_force_diagram(sketch, 0, -5*S, L, -5*S, values="4*t*(1-t)", scale=1.2*S,
                           scale_factor=0.45*S, annotation=r"$M$",
                           label_extremum=r"$\frac{q_0 l^2}{8}$")
# stress distribution beside a cross-section (axis = cut face, top to bottom)
add_internal_force_diagram(sketch, 10*S, 2*S, 10*S, -2*S, values="2*t - 1", scale=1.5*S,
                           scale_factor=0.45*S, side="left", fill="arrows")
```

### Conventions: angle_deg = 0 and labels

The zero direction of `angle_deg` differs by element family; positive angles
always rotate counterclockwise. These conventions are kept for compatibility:

| angle_deg = 0 | elements |
|---|---|
| symbol below the point (support under a beam) | pinned_support, roller_support, spring_support, ground_hatching |
| wall on the left, member to the right | fixed_support, sleeve_support, parallel_guide, torsion_spring_support, wall_hatching |
| arrow from above, tip at/near the point (push) | force, moment_arrow, distributed_load, shear_distributed_load |
| arrow from the point downwards (pull) | force_pull, moment_arrow_pull |
| along +x | arrow, coordinate_system (ax1), dimension_arrow (label above), dimension_thickness, cut_forces (beam axis, positive face), shear_hinge, normal_force_hinge, rigid_corner (first member), stress_element, mass, cross_section |
| A -> B (no angle) | beam, truss, rope, spring, damper, pendulum_support, deflected_beam, center_line, break_line, internal_force_diagram |

`moment` starts its arc on the right of the point; `angle_arc` measures
`theta1`/`theta2` from +x.

Labels of the elements new in 1.5, and of the label parameters new in 1.5 on
supports, hinge, beam, truss and the end values of `distributed_load`, sit
beside the symbol and are aligned away from it, so they keep clear of the strokes
at any absolute `fontsize` and do not jump when the element is rotated. Labels
that existed in 1.4 (forces, moments, loads, dimensions, springs, ...) keep their
positions so that existing scripts look the same; their offset is relative to
`scale_factor`, so large absolute `fontsize` values may need `offsetx`/`offsety`.

---

## Examples

### Example 1: Simply Supported Beam with Point Load

```python
from MechanicsSketches import *
import os

sketch = create_sketch("Simply Supported Beam")
S = 30.0  # Scale factor

# Beam
add_beam(sketch, ax=0, ay=0, bx=12*S, by=0, scale_factor=S)

# Supports (angle_deg=0 = upward)
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=12*S, cy=0, angle_deg=0, scale_factor=S)

# Point load at midspan (angle_deg=0 = downward push force)
add_force(sketch, cx=6*S, cy=0, angle_deg=0, scale_factor=S, annotation=r"$P$")

# Dimensions
add_dimension_arrow(sketch, cx=3*S, cy=-S, length=6*S, scale_factor=S*0.6, annotation=r"$a$")
add_dimension_arrow(sketch, cx=9*S, cy=-S, length=6*S, scale_factor=S*0.6, annotation=r"$b$")

# Coordinate system (angle_deg=-90: z down, x right; for beam bending convention)
add_coordinate_system(sketch, cx=-2*S, cy=S, scale_factor=S*0.6,
                      ax1=r"$z$", ax2=r"$x$", ax3=r"$y$")

script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "simply_supported_beam.pdf"))
```

### Example 2: Cantilever Beam with Distributed Load

```python
from MechanicsSketches import *
import os

sketch = create_sketch("Cantilever Beam")
S = 30.0

# Fixed support on the left (angle_deg=0 = vertical wall with hatching left)
add_fixed_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)

# Beam
add_beam(sketch, ax=0, ay=0, bx=8*S, by=0, scale_factor=S)

# Multiple forces to simulate distributed load (angle_deg=0 = downward)
for i in range(1, 8):
    add_force(sketch, cx=i*S, cy=0, angle_deg=0, scale_factor=S*0.5)

# Moment at support
add_moment(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S, annotation=r"$M_A$")

script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "cantilever.pdf"))
```

### Example 3: Truss Structure

```python
from MechanicsSketches import *
import os

sketch = create_sketch("Simple Truss")
S = 30.0

# Bottom chord (using make_line for thin truss members)
add_to_sketch(sketch, make_line(0, 0, 4*S, 0, linewidth=0.1*S))
add_to_sketch(sketch, make_line(4*S, 0, 8*S, 0, linewidth=0.1*S))

# Top chord
add_to_sketch(sketch, make_line(4*S, 3*S, 0, 0, linewidth=0.1*S))
add_to_sketch(sketch, make_line(4*S, 3*S, 8*S, 0, linewidth=0.1*S))

# Vertical
add_to_sketch(sketch, make_line(4*S, 0, 4*S, 3*S, linewidth=0.1*S))

# Joints
add_hinge(sketch, 0, 0, scale_factor=S)
add_hinge(sketch, 4*S, 0, scale_factor=S)
add_hinge(sketch, 8*S, 0, scale_factor=S)
add_hinge(sketch, 4*S, 3*S, scale_factor=S)

# Supports
add_pinned_support(sketch, cx=0, cy=0, angle_deg=0, scale_factor=S)
add_roller_support(sketch, cx=8*S, cy=0, angle_deg=0, scale_factor=S)

# Load at top (angle_deg=0 = downward force)
add_force(sketch, cx=4*S, cy=3*S, angle_deg=0, scale_factor=S, annotation=r"$F$")

script_dir = os.path.dirname(os.path.abspath(__file__))
render(sketch, filename=os.path.join(script_dir, "truss.pdf"))
```

---

## JSON Format

Sketches are stored as JSON with the following structure:

```json
{
    "format": 2,
    "next_id": 4,
    "name": "Sketch Name",
    "parameters": {},
    "objects": [
        {
            "type": "line",
            "id": "e1",
            "x": [0.0, 5.0],
            "y": [0.0, 0.0],
            "lw": 1.0,
            "l": 5,
            "edgecolor": "black"
        },
        {
            "type": "circle",
            "id": "e2",
            "x": 2.5,
            "y": 0.0,
            "r": 0.4,
            "lw": 1.0,
            "l": 7,
            "facecolor": "white",
            "edgecolor": "black"
        },
        {
            "type": "group",
            "id": "e3",
            "name": "Festlager (0, 0, 0°)",
            "c_type": "pinned_support",
            "c_params": {
                "cx": 0.0,
                "cy": 0.0,
                "angle_deg": 0.0,
                "scale_factor": 1.0
            },
            "objects": [...]
        }
    ]
}
```

`format`, `next_id` and the `id`s are written by `SketchDocument.save` (format 2,
extension `.msketch`); `save_sketch` writes the same structure without them
(format 1). Both load everywhere: `SketchDocument.load` adds missing ids and
repairs old files (missing parameters, matplotlib linestyle shorthands,
unknown component types kept as plain groups) and lists the repairs in
`doc.load_report`. The primitives inside a component carry no ids.

### Component Regeneration

Components store their creation parameters in `c_type` and `c_params`. The
registry rebuilds them from these parameters, validated, for any element:

```python
from MechanicsSketches import registry

obj = registry.create("force", cx=150, cy=0, scale_factor=30, annotation="$F$")
obj2 = registry.set_params(obj, {"angle_deg": 90})   # validated, regenerated copy
registry.regenerate(obj)                             # rebuild in place from c_params
```

---

## License

This library is provided for educational and research purposes.

---

## Contributing

Contributions are welcome! Please ensure any new components follow the existing patterns:

1. Create a `make_*` function that returns a list of primitives
2. Create an `add_*` wrapper that adds the group to a sketch with `c_type` and `c_params`
3. Register it in `registry.py` with `_component(...)` (labels, category, summary,
   anchors, rotation parameter, kind and doc with unit for every new parameter);
   `tests/test_registry.py` fails until the registry matches the `make_*` signature
4. Add an example to `examples/gallery.py` and render it

## Editing Layer: registry, SketchDocument, codegen

The editor, the code panel and agents (MCP) change sketches through one API.
See [docs_document_api.md](docs_document_api.md) for the full guide.

```python
from MechanicsSketches import SketchDocument, to_python, from_python, run_script

doc = SketchDocument(name="Kragarm")
with doc.transaction("Aufbau"):                   # one undo step
    beam = doc.add("beam", {"ax": 0, "ay": 0, "bx": 300, "by": 0, "scale_factor": 13.5})
    doc.add("fixed_support", {"scale_factor": 13.5})
    f = doc.add("force", {"cx": 300, "scale_factor": 13.5, "annotation": "$F$"})
doc.update(f, {"angle_deg": 30})                  # validated, regenerated
doc.apply([{"op": "move", "ids": [f], "dx": -50, "dy": 0}], author="agent")
doc.undo(); doc.save("kragarm.msketch")

print(to_python(doc))                             # readable script, ends with render(...)
run_script(doc, "add_hinge(sketch, 150, 0, scale_factor=13.5)")   # one undo step
```

