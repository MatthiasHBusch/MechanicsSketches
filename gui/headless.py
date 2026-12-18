"""HeadlessHost: an ``EditorHost`` without a window.

Offers the same behaviour as the editor window for an agent - document,
selection, marks, notes, a virtual viewport, pictures, save and export - on
an offscreen scene. Used by the MCP server when no editor window is open and
by integration tests. No Qt event loop is needed.

Example:
    >>> from MechanicsSketches.gui.headless import HeadlessHost
    >>> host = HeadlessHost()
    >>> fid = host.document.add("force", {"cx": 0, "cy": 0, "scale_factor": 13.5})
    >>> host.set_selection([fid]); host.state()["selection"]
    ['e1']
    >>> pic = host.picture("sketch", width=600, show_ids=True)
    >>> pic["width"], pic["png"][:4]
    (600, b'\\x89PNG')
"""

from .core import EditorCore
from .host import HostBase
from .qtutil import ensure_qapp


class HeadlessHost(HostBase):
    """EditorHost on an offscreen scene.

    Args:
        document: A SketchDocument to work on (default: a new empty sketch).
        viewport: Size ``(width, height)`` in pixels of the virtual viewport
            that ``state()["view"]``, ``set_view`` and ``picture("view")``
            refer to (default 1200 x 800).

    Attributes:
        core: The :class:`EditorCore` (document, scene, selection, marks, notes).
        notes: The notes shown with ``show_note`` (list of dicts).
    """

    def __init__(self, document=None, viewport=(1200, 800)):
        ensure_qapp()
        self.core = EditorCore(document)
        self._viewport = (max(50, int(viewport[0])), max(50, int(viewport[1])))
        self._center = (0.0, 0.0)
        self._ppu = 1.0
        self.core.documentReplaced.connect(self.fit)
        self.fit()

    @property
    def notes(self):
        return self.core.notes

    # ------------------------------------------------------- virtual viewport
    def fit(self):
        """Fit the whole sketch into the virtual viewport (as the window does on open)."""
        self._show_rect(self._target_rect(margin=0.1))

    def _visible_rect(self):
        w, h = self._viewport
        cx, cy = self._center
        hw, hh = 0.5 * w / self._ppu, 0.5 * h / self._ppu
        return (cx - hw, cy - hh, cx + hw, cy + hh)

    def _pixels_per_unit(self):
        return self._ppu

    def _show_rect(self, rect):
        x0, y0, x1, y1 = rect
        w, h = self._viewport
        self._ppu = max(1e-4, min(w / max(x1 - x0, 1e-9), h / max(y1 - y0, 1e-9), 1e4))
        self._center = (0.5 * (x0 + x1), 0.5 * (y0 + y1))

    def _tool_name(self):
        return "select"

    def _replace_document(self, doc):
        self.core.set_document(doc)

    def close(self):
        """Stop following the document."""
        self.core.close()
