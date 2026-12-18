"""HostBase: the ``EditorHost`` contract (agent_api) on top of an :class:`EditorCore`.

Shared by the main window and :class:`~MechanicsSketches.gui.headless.HeadlessHost`.
A subclass provides the view-dependent parts:

``_visible_rect()``          -> (x0, y0, x1, y1) visible in sketch units
``_pixels_per_unit()``       -> zoom (device pixels per sketch unit)
``_show_rect(rect)``         fit (x0, y0, x1, y1) into the viewport
``_tool_name()``             -> "select" or "place:<element>"
``_replace_document(doc)``   show another document (window: title, panels)
``_note_shown(note)``        react to an agent note (window: status bar)

Threading: every method must be called on the thread that owns the Qt
objects (the GUI thread; for a headless host the thread that created it).
The agent bridge takes care of that. Methods raise ``ValueError`` with an
actionable message for bad arguments.
"""

import os

from .. import agent_api
from ..document import DocumentError, SketchDocument
from . import picture as _picture

SKETCH_EXTENSIONS = (".msketch", ".json")


class HostBase(agent_api.EditorHost):
    """Implementation of :class:`agent_api.EditorHost`; see the module docstring."""

    core = None

    # ------------------------------------------------------------ document
    @property
    def document(self):
        return self.core.document

    def _view_dict(self):
        x0, y0, x1, y1 = self._visible_rect()
        return {"x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "pixels_per_unit": self._pixels_per_unit()}

    def state(self):
        doc = self.core.document
        undo = doc.undo_stack_labels()
        redo = doc.redo_stack_labels()
        return {
            "file": doc.path,
            "name": doc.name,
            "dirty": doc.dirty,
            "revision": doc.revision,
            "n_objects": len(doc.ids()),
            "selection": list(self.core.selection),
            "view": self._view_dict(),
            "tool": self._tool_name(),
            "marks": [dict(m) for m in self.core.marks],
            "undo": undo[-1]["label"] if undo else None,
            "redo": redo[0]["label"] if redo else None,
        }

    def _check_clean(self, action):
        if self.core.document.dirty:
            raise ValueError(f"cannot {action}: the open sketch {self.core.document.name!r} has "
                             f"unsaved changes. Ask the user to save or discard them, or call "
                             f"save() first.")

    def open_file(self, path):
        if not isinstance(path, str) or not path:
            raise ValueError("open_file: give the path of a .msketch or .json file")
        path = os.path.abspath(path)
        self._check_clean(f"open {path}")
        if not os.path.isfile(path):
            raise ValueError(f"open_file: no such file: {path}")
        try:
            doc = SketchDocument.load(path)
        except (OSError, DocumentError, ValueError) as exc:
            raise ValueError(f"cannot open {path}: {exc}") from None
        self._replace_document(doc)

    def new_sketch(self, name="Sketch"):
        if not isinstance(name, str):
            raise ValueError("new_sketch: name must be a string")
        self._check_clean("start a new sketch")
        self._replace_document(SketchDocument(name=name or "Sketch"))

    def save(self, path=None):
        doc = self.core.document
        if path is None:
            if not doc.path:
                raise ValueError("the sketch was never saved: call save(path) with a .msketch "
                                 "file name")
        else:
            if not isinstance(path, str) or not path:
                raise ValueError("save: path must be a file name")
            ext = os.path.splitext(path)[1].lower()
            if ext and ext not in SKETCH_EXTENSIONS:
                raise ValueError(f"save: {ext!r} is not a sketch file; use .msketch (or .json). "
                                 f"For PDF/SVG/PNG use export().")
            folder = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(folder):
                raise ValueError(f"save: the folder {folder} does not exist")
        try:
            written = doc.save(path)
        except OSError as exc:
            raise ValueError(f"save failed: {exc}") from None
        self._after_save(written)
        return written

    def _after_save(self, path):
        """Hook: the window adds the file to the recent files."""

    def export(self, path, dpi=300):
        if not isinstance(path, str) or not path:
            raise ValueError("export: path must be a file name ending in .pdf, .svg, .png or .jpg")
        return _picture.export_document(self.core.document, path, dpi=dpi)

    # ------------------------------------------------------------ steering
    def set_selection(self, ids):
        if isinstance(ids, str):
            ids = [ids]
        if not isinstance(ids, (list, tuple)):
            raise ValueError("set_selection: ids must be a list of object ids")
        self.core.set_selection(list(ids))

    def _target_rect(self, rect=None, ids=None, margin=0.15):
        if not isinstance(margin, (int, float)) or isinstance(margin, bool) or not 0 <= margin <= 5:
            raise ValueError("margin must be a number between 0 and 5 (fraction of the size)")
        if rect is not None:
            x0, y0, x1, y1 = _picture.check_rect(rect)
        elif ids:
            if isinstance(ids, str):
                ids = [ids]
            for i in ids:
                if not self.core.document.has(i):
                    raise ValueError(f"no object with id {i!r}; the ids are listed by "
                                     f"document.describe()")
            r = self.core.visual_rect(list(ids))
            if r is None:
                b = self.core.document.bounds(list(ids))
                if b is None:
                    raise ValueError("these objects draw nothing; give a rect instead")
                x0, y0, x1, y1 = _picture.check_rect(b)
            else:
                x0, y0, x1, y1 = _picture.check_rect((r.left(), r.top(), r.right(), r.bottom()))
        else:
            x0, y0, x1, y1 = _picture.sketch_rect(self.core, margin=0.0)
        mx, my = margin * (x1 - x0), margin * (y1 - y0)
        m = max(mx, my)
        return (x0 - m, y0 - m, x1 + m, y1 + m)

    def set_view(self, rect=None, ids=None, margin=0.15):
        self._show_rect(self._target_rect(rect, ids, margin))
        return self._view_dict()

    def set_marks(self, marks):
        return self.core.set_marks(marks)

    def show_note(self, text):
        note = self.core.add_note(text)
        self._note_shown(note)

    def _note_shown(self, note):
        pass

    # ------------------------------------------------------------ pictures
    def picture(self, what="view", rect=None, width=1200, show_ids=False, show_grid=False,
                show_selection=True, show_marks=True):
        if what == "view":
            r = self._visible_rect()
        elif what == "sketch":
            r = _picture.sketch_rect(self.core)
        elif what == "rect":
            if rect is None:
                raise ValueError('picture(what="rect") needs rect=(x0, y0, x1, y1) in sketch units')
            r = _picture.check_rect(rect)
        else:
            raise ValueError(f'picture: what must be "view", "sketch" or "rect", got {what!r}')
        return _picture.render_picture(self.core, r, width=width, show_ids=bool(show_ids),
                                       show_grid=bool(show_grid),
                                       show_selection=bool(show_selection),
                                       show_marks=bool(show_marks))
