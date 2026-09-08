# Changelog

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
