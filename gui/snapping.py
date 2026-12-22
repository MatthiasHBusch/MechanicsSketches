"""Snapping of the cursor while placing, dragging and editing handles.

Order of preference:

1. angle steps (Shift held and a reference point exists): the direction from
   the reference point is rounded to multiples of 15 degrees;
2. characteristic points of other objects (anchors, end points, centres,
   mid points of two-point elements) within 8 screen pixels;
3. the grid (if grid snapping is on). For an element stored with an angle
   (``along``) that means the same angle steps, and round lengths.

Grid snapping also covers numbers: angles (rotating, the angles of an arc)
snap to 15 degrees, sizes (a radius, a width) to the grid spacing or a round
part of it.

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

    def snap(self, x, y, scale, exclude=(), ref=None, angle=False, disabled=False, along=False):
        """Snap the point (x, y).

        Args:
            scale: Pixels per sketch unit (for the pixel tolerance).
            exclude: Ids whose points are ignored (the objects being moved).
            ref: Reference point (x, y) for angle steps, or None.
            angle: True if angle steps are requested (Shift).
            disabled: True to switch snapping off (Alt).
            along: True if grid snapping should keep the direction from ``ref``
                to angle steps (the end of an arrow) instead of taking the
                nearest grid point (the end of a beam).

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
        best = self.object_point(x, y, scale, exclude)
        if best is not None:
            return best[0], best[1], "object"
        if self.settings.get("snap_grid"):
            step = self.grid_step()
            if along and ref is not None and (x, y) != tuple(ref):
                return self._on_angle_step(x, y, ref, step) + ("angle",)
            if step > 0:
                return round(x / step) * step, round(y / step) * step, "grid"
        return x, y, None

    def on_grid(self, point):
        """True if ``point`` (x, y) is a grid point (or there is none to compare with)."""
        step = self.grid_step()
        return point is None or step <= 0 or all(
            abs(c / step - round(c / step)) < 1e-6 for c in point)

    def object_point(self, x, y, scale, exclude=()):
        """The nearest point (px, py) of another object within the tolerance, or None
        (also if snapping to objects is off)."""
        if not self.settings.get("snap_objects"):
            return None
        best, best_d = None, TOLERANCE_PX / max(scale, 1e-9)
        for px, py, _kind in self._points(exclude):
            d = math.hypot(px - x, py - y)
            if d <= best_d:
                best, best_d = (px, py), d
        return best

    @staticmethod
    def _on_angle_step(x, y, ref, step):
        """(x, y) moved onto the nearest ray of 15 degree steps from ``ref``.

        Along a grid direction it goes on to the nearest grid line, so an end
        lands on the grid even if ``ref`` does not lie on it; on other rays
        the distance becomes a multiple of ``step``.
        """
        dx, dy = x - ref[0], y - ref[1]
        k = round(math.degrees(math.atan2(dy, dx)) / ANGLE_STEP)
        a = math.radians(k * ANGLE_STEP)
        if k % 6 == 0:                                  # 0, 90, 180, -90 degrees
            i = 0 if k % 12 == 0 else 1
            p = [float(ref[0]), float(ref[1])]
            v, sign = (x, y)[i], math.copysign(1.0, (dx, dy)[i])
            if step > 0:
                n = round(v / step)
                while (n * step - p[i]) * sign <= 1e-9 * step:       # not onto the fixed end
                    n += int(sign)
                v = n * step
            p[i] = v
            return p[0], p[1]
        r = dx * math.cos(a) + dy * math.sin(a)
        if step > 0:
            r = max(step, round(r / step) * step)
        return ref[0] + r * math.cos(a), ref[1] + r * math.sin(a)

    def angle_steps(self, shift=False, alt=False):
        """True if angles snap now: grid snapping is on (Alt suspends it), or Shift asks for it."""
        return bool(shift or (self.settings.get("snap_grid") and not alt))

    @staticmethod
    def snap_angle(angle):
        """The nearest multiple of 15 degrees."""
        return round(angle / ANGLE_STEP) * ANGLE_STEP

    def snap_size(self, value, scale):
        """A size (radius, width ...) rounded to the grid spacing - or to a half, a fifth, a tenth ...
        of it, the finest that is still at least 8 pixels on the screen."""
        grid = self.grid_step()
        if grid <= 0 or not self.settings.get("snap_grid"):
            return value
        step = grid
        for part in (2, 5, 10, 20, 50, 100, 200, 500, 1000):
            if grid / part * scale >= 8.0:
                step = grid / part
        return round(value / step) * step

    def grid_step(self):
        try:
            step = float(self.settings.get("grid_step") or 0)
        except (TypeError, ValueError):
            step = 0.0
        return step if step > 0 and math.isfinite(step) else 0.0
