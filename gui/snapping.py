"""Snapping of the cursor while placing, dragging and editing handles.

Order of preference:

1. angle steps (Shift held and a reference point exists): the direction from
   the reference point is rounded to multiples of 15 degrees;
2. characteristic points of other objects (anchors, end points, centres,
   mid points of two-point elements) within 8 screen pixels;
3. the grid (if grid snapping is on).

Holding Alt switches snapping off for that moment.
"""

import math

ANGLE_STEP = 15.0
TOLERANCE_PX = 8.0


class Snapper:
    """Snaps sketch points; reads its switches from a settings object.

    Args:
        core: The EditorCore (for the object points).
        settings: An object with ``get(key)`` for "snap_grid", "snap_objects"
            and "grid_step".
    """

    def __init__(self, core, settings):
        self.core = core
        self.settings = settings
        self._cache_key = None
        self._cache = []

    def _points(self, exclude):
        key = (id(self.core.document), self.core.document.revision, frozenset(exclude))
        if key != self._cache_key:
            self._cache = self.core.snap_points(exclude)
            self._cache_key = key
        return self._cache

    def snap(self, x, y, scale, exclude=(), ref=None, angle=False, disabled=False):
        """Snap the point (x, y).

        Args:
            scale: Pixels per sketch unit (for the pixel tolerance).
            exclude: Ids whose points are ignored (the objects being moved).
            ref: Reference point (x, y) for angle steps, or None.
            angle: True if angle steps are requested (Shift).
            disabled: True to switch snapping off (Alt).

        Returns:
            ``(x, y, kind)`` with kind None, "angle", "object" or "grid".
        """
        if angle and ref is not None:
            dx, dy = x - ref[0], y - ref[1]
            r = math.hypot(dx, dy)
            if r > 0:
                a = round(math.degrees(math.atan2(dy, dx)) / ANGLE_STEP) * ANGLE_STEP
                step = self.grid_step() if (self.settings.get("snap_grid") and not disabled) else 0
                if step:
                    r = max(step, round(r / step) * step)
                return (ref[0] + r * math.cos(math.radians(a)),
                        ref[1] + r * math.sin(math.radians(a)), "angle")
        if disabled:
            return x, y, None
        if self.settings.get("snap_objects"):
            tol = TOLERANCE_PX / max(scale, 1e-9)
            best, best_d = None, tol
            for px, py, _kind in self._points(exclude):
                d = math.hypot(px - x, py - y)
                if d <= best_d:
                    best, best_d = (px, py), d
            if best is not None:
                return best[0], best[1], "object"
        if self.settings.get("snap_grid"):
            step = self.grid_step()
            if step > 0:
                return round(x / step) * step, round(y / step) * step, "grid"
        return x, y, None

    def grid_step(self):
        try:
            step = float(self.settings.get("grid_step") or 0)
        except (TypeError, ValueError):
            step = 0.0
        return step if step > 0 and math.isfinite(step) else 0.0
