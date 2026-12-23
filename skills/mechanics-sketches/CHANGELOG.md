# Changelog

## [1.5.0] - 2026-12-18

### Added
- Editor rebuilt (`python -m MechanicsSketches.app`, package `gui/`): every change
  goes through `SketchDocument`, so it is an undo step; element library and property
  forms generated from the registry (all elements, English/German); Save/Save As,
  recent files, autosave; snapping, handles, group, align; Code panel (the sketch as
  an editable Python script); History and Agent panels. Manual: `docs_editor.md`
- MCP server (`python -m MechanicsSketches.mcp_server`, 14 tools `ms_*`): an agent
  sees the sketch open in the editor (pictures included), selects, zooms and marks
  for the user, and edits as labelled undo steps, within the level the user sets
  (off/look/steer/edit); renders without a window. Manual: `docs_mcp.md`
- Windows Setup with its own Python (`installer/`), `.msketch` file type
- Labels `$...$` are typeset with matplotlib's math text when no LaTeX is installed
- 20 elements: `damper`, `mass`, `center_of_mass`, `point`, `rope`, `pulley`,
  `pendulum_support`, `shear_hinge` (Querkraftgelenk), `normal_force_hinge`
  (Normalkraftgelenk), `parallel_guide`, `spring_support`, `torsion_spring_support`,
  `rigid_corner`, `cut_forces` (N/Q/M at a cut), `stress_element`, `cross_section`
  (rectangle/circle/tube/box/I/T/U/L with centroid), `center_line`, `break_line`,
  `curved_beam`, `deflected_beam`
- `color` and `linewidth_scale` on every element; label parameters on supports,
  hinge, beam and truss; `hatching` on pinned/roller supports
- `beam`: `height`, `facecolor`, `linestyle`, `fibre`; `truss`: `linestyle`;
  `arrow`: `heads`, `head_scale`, `linestyle`; `moment`: `sense`
- `distributed_load` / `shear_distributed_load`: `n_arrows`; `distribution` also as
  number, list or formula string (`"-0.5*(1-t)"`) - stored editable in the file
- `registry` module: every element and parameter with kind, default, unit, choices
  and limits (`catalogue()` for agents), `create`, `validate_params`, `set_params`
- `SketchDocument`: ids, atomic operations (Python and JSON), undo/redo, revisions,
  change events, `.msketch` files (format 2) with repair of old files
- `to_python` / `from_python` / `run_script`: lossless sketch <-> script round trip
- `examples/gallery.py`: all elements on one sheet
- `internal_force_diagram` (Schnittgroessenverlauf): N/Q/M diagram over an axis A -> B
  from a value expression, positive below a left-to-right axis, hatched / solid /
  arrows (stress distribution) fill, circled signs per area, end and extremum value
  labels, axis with arrowhead; one field per call, fields side by side show jumps
- `examples/gallery_context.py`: second sheet, the 1.5 elements in twelve small scenes
- Form labels in English and German for every parameter (`ParamSpec.label`,
  `label_de`, `label_for(language)`), so the editor need not show raw names such as
  `cx` or `angle_deg`
- Direct manipulation in the editor: drag the dashed selection frame to resize one or
  several objects in proportion (a support or force stays on its point); two end handles on arrows, forces, moment vectors,
  loads, walls and dimensions (the other end stays), handles for the single sizes and
  angles of gears, pulleys, masses, cross-sections, arcs, springs, circles, ellipses,
  rectangles ...; angles and sizes snap with the grid (Alt: free)
- A recent file on a network server that does not answer no longer freezes the editor:
  after five seconds it says so and offers to remove the entry
- `registry.handles` / `drag_handle` (module `handles`): the same handles in plain Python
- Operation `scale` (`SketchDocument.scale`, `{"op": "scale"}`): scales elements as
  elements, line widths and labels included
- `fixed_support`: `side` ("left"/"right"); with `abs_length` and `angle_deg` it draws any
  ground or wall and is the one entry for all three in the editor's library.
  `ground_hatching` and `wall_hatching` stay for scripts and files
- New parameters with neutral defaults: `moment`: `radius`; `moment_arrow` /
  `moment_arrow_pull`: `arrow_length`; `distributed_load`: `label_start`,
  `label_end` (q0/q1 of a trapezoid); `damper`: `cylinder`; `break_line`: `size`,
  `double`, `gap`; `stress_element`: labels for the negative faces
  (`label_sigma_x_neg`, ...); `rigid_corner`: `joint`

### Changed
- `mpl_render`: `text.usetex` is set only inside its own `rc_context`; importing
  the package no longer switches LaTeX on for the user's own matplotlib figures.
  Without a `latex` executable (or if LaTeX fails) it falls back to mathtext
  (`usetex=None`, default); `usetex=True/False` forces one. Output with LaTeX is
  unchanged.
- Importing the package no longer imports Qt or matplotlib; the renderers load on
  first use
- Python 3.10 or newer; packaging with `pyproject.toml` extras `editor`, `mcp`, `all`
- Runs on Qt 6 (PySide6) as well as on Qt 5 (PyQt5), with the same figures; the Windows Setup ships PySide6 (LGPL v3)
  instead of PyQt5 (GPL v3). Where both are installed, PyQt5 is used unless `MECHANICSSKETCHES_QT=pyside6`
- Elements new in 1.5 reworked after review: labels beside the symbol, aligned away
  from it (no overlap at large absolute `fontsize`, no jump on rotation), also for
  the label parameters new in 1.5 of supports, hinge, beam and truss; `damper`
  cylinder in proportion to its length; `normal_force_hinge` slimmer sleeve;
  `break_line` kink relative to the length (was tiny at small and huge at large
  scale_factor), double break line; `center_line` thin with a longer dash;
  `rigid_corner` closes the joint of the two members; `cut_forces` heads as `moment`

### Fixed
- Windows Setup: the installed editor crashed seconds after a Save, Open or Export
  dialog appeared on machines with recent shell extensions (e.g. Nextcloud); the Setup
  now ships one current Visual C++ runtime instead of the 2020 copy inside PyQt5
- `cut_forces` with `face="negative"`: the moment was drawn with the wrong sense
  (mirroring reversed it twice); Q and M labels no longer overlap there
- `linestyle="--"`, `":"`, `"-."` were drawn solid (now normalised to the names)
- `force` / `force_pull`: `arrow_length` was not stored, so editing reset it
- `shear_distributed_load` crashed for an all-zero distribution
- `add_text` returns the object and stores a name; `render()` accepts the
  `figsize` argument written by old editor exports
- `translate()` / `rotate()` of a component now update its parameters (regenerating
  or editing it no longer undoes the move); elliptical arcs rotate correctly;
  `scale()` of a component returns a plain group (its parameters no longer fit)
- `moment` docs: the default sense is clockwise (the drawing was always clockwise)

## [1.4.0] - 2026-09-08

### Added
- `spring` element: linear tension/compression spring (Zug-/Druckfeder) A→B —
  straight lead, `coils` full oscillations, straight lead; `style="zigzag"`
  (default) or `"helix"`, `linewidth` override for sheets working in printed pt
- `polyline` and `ellipse` primitives; `linestyle` for circle/arc/polygon/rectangle
- `ground_hatching` / `wall_hatching`: free-standing hatching in support style
- `angle_arc`, `right_angle_marker`: angle annotations
- `torsion_spring` element: spiral torsion spring around a point (Drehfeder)
- `leader_line` element: pointer line, `"straight"` / `"squiggle"` / `"bezier"`
- `arrow_length` parameter for `force` / `force_pull`
- `abs_length_ax1` / `abs_length_ax2` for `coordinate_system`

## [1.3.0] - 2026-05-08

### Added
- `sleeve_support` element: sliding sleeve (Verschiebehülse) — moment-only support drawn as a π plus fixed wall behind it
- `moment_arrow_pull` element: pulling moment arrow (double arrowhead), anchored at structure (analog to `force_pull`)
- `gear_cut` element: gear cross-section (3 rectangles, hatched body, background behind shaft)
- `gear_side` element: gear side view (outer tooth polygon + inner bore circle)
- `pressure` element: n radial arrows around a central annotation (Drucksymbol)
- `abs_length` parameter for `fixed_support`: absolute wall length in scene units, scale-independent
- `tip_at_surface` parameter for `moment_arrow` (matches `force` convention)

### Fixed
- `coordinate_system`: label offsets (`offset_axN_x/y`) now act in the unrotated scene frame instead of being rotated with the system

## [1.2.0] - 2026-04-13

### Added
- `fontsize` parameter to all functions with `fontsize_scale` for absolute font size override
- `force_normal` element for forces perpendicular to the image plane (dot/cross symbols)

### Changed
- `fontsize` parameter is now truly absolute: specifies final rendered size in points, independent of `scale_factor`

## [1.1.0] - 2026-04-08

### Added
- `shear_distributed_load` element for tangential/shear loads with arrows parallel to surface
- Dynamic arrow placement algorithm with constant gap between arrows
- Distribution line and vertical end lines for shear load visualization
- `show_distribution_line` parameter for distributed_load and shear_distributed_load
- `tip_at_surface` parameter for force, distributed_load, and shear_distributed_load

### Changed
- Test scripts updated to use scale=30 and fontsize=20 for better visibility
- Shear load annotation positioned closer when distribution line is hidden

## [1.0.0] - 2026-02-23

### Added
- Initial release of the MechanicsSketches OpenClaw skill
- Support for beams, trusses, pinned/roller/fixed supports, hinges
- Force and moment arrows with LaTeX annotations
- Dimension arrows and thickness dimensions
- Coordinate system indicators
- Helper script `generate_sketch.py` for JSON-to-PDF rendering
- Condensed API reference in `references/api_reference.md`
