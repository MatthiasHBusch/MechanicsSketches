# The MechanicsSketches editor

The editor draws engineering-mechanics sketches - beams, supports, loads, dimensions, coordinate systems and
the like - with the mouse. It uses the same elements and the same renderer as the Python library: what you
see is what `render()` puts into a PDF, and every sketch can be saved as a Python script and back.

- [Start](#start)
- [The window](#the-window)
- [Placing elements](#placing-elements)
- [Selecting, moving, rotating, resizing](#selecting-moving-rotating-resizing)
- [The property panel](#the-property-panel)
- [Arranging](#arranging)
- [The code panel](#the-code-panel)
- [Undo and history](#undo-and-history)
- [Files](#files)
- [Agents](#agents)
- [Settings and language](#settings-and-language)
- [Keyboard and mouse](#keyboard-and-mouse)
- [Troubleshooting](#troubleshooting)
- [For developers](#for-developers)

---

## Start

From the Start menu (Windows installation), or

```
python -m MechanicsSketches.app [file]
```

`file` may be a sketch (`.msketch`, `.json`) or a Python script that builds a sketch (`.py`). Several windows
may run at once. If the editor was not closed properly last time, it offers to recover the unsaved sketch.

`python -m MechanicsSketches.app file --smoke-test out.pdf` loads the file without opening a window and exports
it (PDF, SVG, PNG or JPG) - a quick check that an installation works.

## The window

| Where | What |
|---|---|
| middle | the **canvas**: the sketch, y axis up, with an optional grid |
| left | **Library** (every element by category, with a search field) and **Objects** (the object tree) |
| right | **Properties** of the selection and the **Agent** panel |
| bottom | **Code** (the sketch as a Python script) and **History** (the undo steps) |
| status bar | messages, connected agent, cursor position in sketch units, zoom |

Panels can be closed, moved and docked elsewhere; View > Panels brings them back. The layout is kept.

## Placing elements

Click an element in the **Library** (or use the Insert menu, or the toolbar buttons for line, rectangle,
circle, polyline and text), then click in the canvas:

- **Point elements** (supports, forces, moments, hinges, ...): one click places the element at that point.
  Circles, ellipses, arcs and angle arcs: drag to set their size. **Distributed loads**:
  drag from one end of the span to the other - left to right puts the load above the line, pointing down
  onto it; a click places a span of four scale factors. Put loads on the beam's axis: their arrows stop just
  above the beam by themselves.
- **Fixed support, ground, wall**: one element, **Fixed support**. Click for the usual symbol, or drag along the
  wall to give it length and direction - left to right draws the ground (material below), downwards a wall with
  the material on the left. *Material side* in the property panel puts the hatching on the other side. Sketches
  and scripts with the former ground and wall hatchings still open and can be edited; the library does not
  offer them any more (searching for them finds the fixed support).
- **Two-point elements** (beams, rods, springs, lines, ...): drag from start to end, or click the start and
  then the end.
- **Dimensions**: click the two points to measure (or drag from one to the other), then click where the
  dimension line should be. The line stands off from the object, and two extension lines reach back exactly to
  the measured points. It waits at a distance of one scale factor, on the side where the mouse is; once the
  mouse has reached it, it follows, further out or closer in. The extension lines keep to the grid, so that
  dimensions placed one after the other line up; hold Alt for any distance. Clicking the second point twice
  places the dimension as it is shown. The thickness dimension has no extension lines: click its two points.
- **Polylines and polygons**: click the points one after the other; a **right click** finishes, so do Enter and
  a double-click (which adds its point first). Backspace removes the last point, Esc starts over. A box next to
  the mouse says so while you draw. A polygon needs three points, a polyline two; if there are too few, the
  editor says so and you can go on. Without any point, a right click leaves the tool. Dragging with the right
  button still moves the view.
- **Text**: click where the text goes; the property panel opens with the text field selected. Text between
  `$...$` is typeset as mathematics (LaTeX if it is installed, otherwise matplotlib's built-in mathtext).

While placing, a preview follows the mouse. Esc cancels. After placing, the new element is selected and the
select tool is active again - unless **Keep Tool Active** (below the library) is checked.

You can also drag an element from the library onto the canvas, or double-click it to place it in the middle
of the view. New elements get the scale factor, text height and line width set under **New elements** in the
property panel (shown when nothing is selected): 30, 30 and 1.5 unless you change them. The scale factor sets
the size of supports, forces, labels and so on; sizes that a single click has to choose (the radius of a
circle, the length of an arrow) follow it. For a truss member the scale factor is the width of its line, so a
new one gets a tenth of the value. The library function `add_...()` keeps its own default of 1: scripts are not
affected by this setting.

### Snapping

Points snap to the grid (View > Snap to Grid) and to the points of other objects - ends of beams and loads,
support points, polygon corners, measured points of dimensions (View > Snap to Objects). Hold **Shift** while
drawing a two-point element to keep its direction to multiples of 15°. Hold **Alt** to place freely. A small
marker shows where a point snapped to.

**Snap to Grid** covers angles and sizes as well:

- rotating stops at multiples of 15° - of the resulting angle for a single element, of the turn for several;
- the end of an arrow, force, load, wall or thickness dimension keeps to directions in steps of 15° from its
  other end, and to round lengths (in horizontal and vertical direction: to the grid lines);
- the end angles of arcs stop at multiples of 15°;
- a radius, a width and the like take round values: the grid spacing, or a half, a fifth, a tenth ... of it when
  you zoom in.

The ends of beams, rods, lines and dimensions are points to be met: they snap to grid points, whatever the angle
(with Shift: 15° steps). A point of another object within reach always wins. **Alt** suspends all of this while
you hold it; **Shift** gives 15° steps also when snapping is off.

## Selecting, moving, rotating, resizing

- **Click** an object to select it; **Shift+click** or **Ctrl+click** adds or removes objects; click on empty
  canvas to clear the selection; Esc clears it, too.
- **Drag on empty canvas** draws a selection rectangle (rubber band); every object it touches is selected.
- **Double-click** an object inside a group to select that object alone.
- The **Objects** tree shows the same selection; selecting there selects in the canvas. Double-click a name to
  rename it; drag rows to change the drawing order.

What a drag does depends on where it starts; the cursor and the status bar say so before you press:

- **The object itself: move.** Its nearest point snaps - the hinge of a support, the point a force acts on, an
  end of a beam - wherever you grab it.
- **The dashed frame: resize**, with the proportions kept, line widths and labels included. A single support,
  force, moment, hinge, wheel or another element placed with one click keeps its **reference point**: a support
  stays on its beam end, a force on the point it acts on. Anything else - beams and other elements between two
  points, dimensions, circles, rectangles, text, groups, several objects - keeps the **opposite corner**. Hold
  **Shift** for the other choice (for objects without a reference point: their centre). A dot marks the point that
  stays, and the status bar names it. The size follows the distance of the mouse from that point, in even steps,
  with **Alt** freely. With several objects selected, the dashed frame around all of them resizes them together.
- **The round knob above the frame: rotate.** A single element placed with one click (support, force, moment, ...)
  turns about its point, anything else about the middle.
- **A white square: a point or an end.** Drag one end and the other one stays: length and direction follow. That
  holds for beams, rods, springs and lines and also for arrows, forces, moment vectors, loads, walls and the
  thickness dimension (the squares are at its arrow tips). At a **dimension** the squares are the two measured
  points; the dimension line follows at the same distance. The square in the middle of a support, hinge, wheel or
  circle moves it.
- **A light blue square: a corner** of a polygon or polyline. A rectangle stays a rectangle: a corner changes
  both sides, the diamonds on its edges one.
- **A yellow diamond: one size or angle**, for example

  | Element | Diamonds |
  |---|---|
  | gears | bore radius, pitch radius, width (section) |
  | pulley, circle, moment | radius |
  | mass, cross-section | width, height, wall and flange thickness (the opposite edge stays) |
  | curved beam, angle arc, arc | radius, start angle, end angle |
  | ellipse | the two semi-axes |
  | spring, damper | width; cylinder length |
  | coordinate system | length of each axis |
  | dimension | distance of the dimension line (across the object: to its other side) |
  | deflected beam, internal-force diagram | height of the curve |
  | leader line (curved), torsion spring, stress element, rigid corner | bend, outer radius, size |

  The hint names the parameter; while you drag, the status bar shows its value.

Handles that would cover one another are left out, and very small objects show none: zoom in to get them. A mere
click on a handle or on the frame selects the object that lies there. Esc or a right click cancels a drag.

**Arrow keys** move the selection by one grid step (Shift: ten steps, Ctrl: a tenth). Arrange > Rotate rotates
by 90° or by any angle.

Each drag is one undo step, made when you release the mouse.

## The property panel

The panel shows every parameter of the selected element, in sections (Geometry, Annotation, Style, Advanced).
Hover over a name for what it means and its unit.

- Numbers accept arithmetic and a decimal comma: `1.5*30`, `180/4`, `pi/6`, `1,5`. Up/Down (or the mouse wheel
  while the field has the focus) steps the value. A change is applied when you press Enter or leave the field.
- Invalid values are refused with a red message under the field; the sketch keeps the old value.
- Parameters with an **auto** box (for example `fontsize`) follow another parameter while it is checked.
- With **several objects** selected, the panel shows the parameters they have in common; a field with
  different values says *(mixed)*. A change sets it for all of them in one undo step.
- **Name** is the name shown in the object tree and kept in the file.
- With nothing selected: the sketch's name, its free parameters (Sketch Settings) and the defaults for new
  elements.

## Arranging

The Arrange menu (and the canvas context menu, right click) has:

- **Bring to Front / Forward / Backward / Send to Back** - the drawing order;
- **Group** (Ctrl+G) and **Ungroup** (Ctrl+Shift+G); **Explode Component** turns an element into its lines,
  circles and texts (it is then no longer editable as an element);
- **Align** left, right, top, bottom or centred, and **Distribute** evenly - by the drawn extent of the objects;
- **Rotate** 90° either way or by a given angle; **Duplicate** (Ctrl+D) places a copy one grid step away.

Copy, cut and paste work between editor windows.

## The code panel

The **Code** panel shows the sketch as a Python script that uses the library (`add_beam(sketch, ...)`). It is
updated after every change.

You can edit the script and press **Apply** (or Ctrl+Enter): the script runs and its result replaces the
sketch - as one undo step. Objects you did not change keep their identity (and their selection). Loops and
computed positions are handy here:

```python
for i in range(5):
    add_force(sketch, cx=60 * i, cy=0, scale_factor=30, annotation=f"$F_{i + 1}$")
```

If the script fails, nothing changes; the error is shown below the code, the line is highlighted, and the
script stays as you typed it. **Revert** throws your edits away. The script runs with your rights in the
editor's process - it is ordinary Python, not a sandbox.

While a script runs, the window does not react (the mouse shows a wait cursor). A script that is still
running after 30 seconds - usually an endless loop - is stopped, nothing changes, and the line it was in is
highlighted. To change the limit, add a line such as `"script_timeout_seconds": 120,` to `editor_settings.json`
in the data folder (the file holds only settings that differ from the defaults); it applies to Import Python
Script, too. A script that waits inside the operating system (for example
`time.sleep(1000)`) cannot be stopped this way: end the editor in the Task Manager - the recovery file (see
[Files](#files)) brings the unsaved sketch back at the next start.

## Undo and history

Every change - yours, from the code panel or from an agent - is one step in Edit > Undo / Redo (Ctrl+Z,
Ctrl+Y or Ctrl+Shift+Z). The menu names the step ("Undo Move Force"). The **History** panel lists all steps,
agent steps marked as such; click a step to go back (or forward) to it.

## Files

- **File > Save** writes a `.msketch` file (JSON, format 2; `.json` works too). The title bar shows the file
  name and a `*` while there are unsaved changes. Before discarding changes (New, Open, closing the window) the
  editor asks.
- **File > Open** reads `.msketch` and `.json` files, also those of older versions. If something had to be
  repaired (missing parameters, unknown element types, broken entries), a message lists it; unknown elements
  are kept and saved again unchanged. You can also drop a file onto the window. **Open Recent** lists the last
  ten files. If the drive or server of a file does not answer within five seconds, the editor says so and offers
  to take the file off that list.
- **File > Export** (Ctrl+E) writes **PDF** or **SVG** (vector) or **PNG** / **JPG** (300 dpi), without
  selection, grid or marks - exactly what `render()` produces.
- **Export Python Script** writes the script of the code panel (ending in `render(sketch, "<name>.pdf")`).
  **Import Python Script** (or opening a `.py` file) runs a script and shows the sketch it builds; `render()`
  and `save_sketch()` calls in it are ignored, so it writes no files.
- Unsaved work is saved every minute to a recovery file in the data folder; it is offered at the next start
  if the editor ends without closing properly.

## Agents

An AI agent such as Claude can work in the open window with you: read the sketch, show you things (select,
zoom, mark, leave a note) and change it - each change one undo step labelled "Agent: ...". The **Agent** panel
sets how far it may go (off / look / steer / edit), lists what agents did, undoes the last agent step and has
copy buttons for connecting a client. At **edit** - the level of a new installation - an agent may also save,
export and open files (a file it overwrites cannot be restored with Undo) and run Python scripts inside the
editor with your rights; that is not a sandbox. Choose **steer** if an agent should only point at things. Marks from an agent are drawn in orange with a small x to dismiss them;
they are never exported. Details: [docs_mcp.md](docs_mcp.md).

## Settings and language

View has the grid and snapping switches, the grid spacing and **Language** (English or German; applied at the
next start). Sketch Settings (File menu) holds the sketch's name and free parameters.

The editor keeps its settings, recent files, recovery files and logs in the data folder:
`%LOCALAPPDATA%\MechanicsSketches` on Windows, `~/Library/Application Support/MechanicsSketches` on macOS,
`~/.local/share/MechanicsSketches` elsewhere. The environment variable `MECHANICSSKETCHES_HOME` points it
elsewhere.

## Keyboard and mouse

| Keys | Action |
|---|---|
| Ctrl+N, Ctrl+O, Ctrl+S, Ctrl+Shift+S | New, Open, Save, Save As |
| Ctrl+E | Export |
| Ctrl+Z, Ctrl+Y / Ctrl+Shift+Z | Undo, Redo |
| Ctrl+X, Ctrl+C, Ctrl+V, Ctrl+D | Cut, Copy, Paste, Duplicate |
| Del, Backspace | Delete the selection |
| Ctrl+A, Ctrl+Shift+A | Select all, select none |
| Esc | Cancel the current drag or placement; clear the selection |
| Enter | Finish the polygon or polyline being drawn; place the dimension as shown |
| Arrow keys (Shift, Ctrl) | Move the selection one grid step (ten, a tenth) |
| Ctrl+R, Ctrl+Shift+R | Rotate 90° counter-clockwise, clockwise |
| Ctrl+] / Ctrl+[ | Forward, backward in the drawing order |
| Ctrl+Shift+] / Ctrl+Shift+[ | To front, to back |
| Ctrl+G, Ctrl+Shift+G | Group, ungroup |
| Ctrl+0, Ctrl+9, Ctrl+1 | Zoom to fit, to the selection, actual size |
| Ctrl++ / Ctrl+- | Zoom in, out |
| V, L, R, C, P, T | Select tool; line, rectangle, circle, polyline, text |
| Ctrl+Enter (code panel) | Apply the script |
| F1 | This manual |

| Mouse | Action |
|---|---|
| Ctrl+wheel | Zoom at the cursor |
| Wheel, Shift+wheel | Scroll up/down, left/right |
| Right or middle button drag, Space+drag | Pan |
| Right click | Context menu; while drawing a polygon or polyline: finish it; during a drag: cancel it |
| Drag the dashed frame | Resize, proportions kept |
| Shift while drawing, rotating or dragging an end | 15° steps |
| Shift while dragging the frame | Swap the point that stays: reference point (or centre) and opposite corner |
| Alt while placing or dragging | No snapping, no steps |

## Troubleshooting

- **Labels show `$F$` or look different from the PDF of the library.** `$...$` labels use LaTeX when it is
  installed (MiKTeX, TeX Live); without it the editor uses matplotlib's mathtext in Computer Modern, which is
  close but not identical. Texts with `render_mode` "typst" need the `typst` program; without it simple
  formulas fall back to mathtext as well.
- **The first labels of a session appear after a moment.** LaTeX is started once per new label; the results
  are cached.
- **The Agent panel says "Agents cannot connect".** The editor could not open its connection for agents
  (the reason is shown); the editor works normally otherwise. See [docs_mcp.md](docs_mcp.md#troubleshooting).
- **A script in the code panel is refused with "invalid parameters".** Elements the script creates or changes
  must have valid parameters (for example a positive `scale_factor`), as in the property panel.
- **"the script ran longer than 30 s and was stopped".** The script (yours, or one an agent sent) did not end
  in time - usually an endless loop; nothing was changed. See [The code panel](#the-code-panel).
- **"Internal error: ..." in the status bar.** Something in the editor failed; it keeps running. Save your
  work (Save As to a new file if you are unsure about the open one). The details are in
  `logs\editor.log` in the data folder - please send them along when you report the problem.

## For developers

The editor lives in the subpackage `MechanicsSketches.gui`; `MechanicsSketches.editor` keeps the old import
names (`from MechanicsSketches.editor import SketchScene, MainWindow`). The window changes the sketch only
through a `SketchDocument` (`MechanicsSketches.document`) and redraws from its change events, so undo, the
code panel and agents behave like the user's own edits.

The drag handles are not part of the window: `MechanicsSketches.handles` describes them in plain Python, element by
element - where each one sits and which parameters a drag changes - and `registry.handles(obj)` /
`registry.drag_handle(obj, name, x, y)` give them to anybody. A new handle needs an entry there and nothing in the
editor; `tests/test_handles.py` and `tests/test_gui_handles.py` then drag it.

`MechanicsSketches.gui.headless.HeadlessHost(document=None)` offers the window's agent interface
(`agent_api.EditorHost`: state, selection, view, marks, notes, pictures, save, export) without a window, on an
offscreen scene - for tests and scripts:

```python
from MechanicsSketches.document import SketchDocument
from MechanicsSketches.gui.headless import HeadlessHost

host = HeadlessHost(SketchDocument.load("beam.msketch"))
host.set_selection(["e3"])
pic = host.picture(what="sketch", width=800, show_ids=True)   # {"png", "width", "height", "rect"}
open("beam.png", "wb").write(pic["png"])
```

Like every Qt object, a host must be used on the thread that created it; behind the agent bridge use
`gui.headless.MainThreadInvoker` as the bridge's `invoke`.
