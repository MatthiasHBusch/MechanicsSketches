"""Property panel: forms generated from the registry's ParamSpecs.

* nothing selected: the sketch (name, free parameters) and the defaults for
  new elements;
* one object: header (type, id), name, then one section per ParamSpec group
  (Geometry, Annotation, Style, Advanced) with the widget of each kind
  (:mod:`.widgets`), the ``doc`` sentence as tooltip, an "auto" box for
  optional parameters, and validation messages under the field;
* several objects: the parameters they have in common (same name and
  kind); differing values are shown as "(mixed)"; a change applies to all
  of them as ONE undo step.

Every finished edit is one document operation. The panel rebuilds its form
only when the selection (or the kind of the selected objects) changes; other
document changes only refresh the values - except in the field the user is
typing in.
"""

import html

from .. import registry
from ..document import DocumentError
from . import widgets
from .i18n import label_of, language, tr
from .qt import (QFormLayout, QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, Qt,
                 QToolButton, QVBoxLayout, QWidget, Signal)
from .settings import positive

GROUP_ORDER = ("Geometry", "Annotation", "Style", "Advanced")


def _clean_error(exc):
    text = str(exc)
    lines = [ln.strip(" -") for ln in text.splitlines() if ln.strip()]
    lines = [ln for ln in lines if "operation(s) failed" not in ln and "invalid parameter" not in ln]
    lines = [ln.split(": ", 1)[1] if ln.startswith("operation ") and ": " in ln else ln
             for ln in lines]
    return "\n".join(lines) or text


def param_label(p):
    """The row label of a parameter: its readable label in the interface language
    (``ParamSpec.label_for(lang)`` where the registry offers it), else the raw name."""
    label_for = getattr(p, "label_for", None)
    if callable(label_for):
        try:
            text = label_for(language())
        except Exception:  # noqa: BLE001 - a label must never break the panel
            text = None
        if isinstance(text, str) and text.strip():
            return text
    return p.name


class _Section(QWidget):
    """A titled, collapsible block with a form layout."""

    def __init__(self, title, collapsed=False, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(0)
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(not collapsed)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.ArrowType.DownArrow if not collapsed else Qt.ArrowType.RightArrow)
        self.button.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        self.button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay.addWidget(self.button)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(14, 2, 2, 4)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.body)
        self.body.setVisible(not collapsed)
        self.button.toggled.connect(self._toggle)

    def _toggle(self, on):
        self.body.setVisible(on)
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)


class PropertyPanel(QScrollArea):
    """The Properties dock widget; see the module docstring.

    Signals:
        sketchSettingsRequested(): the user wants the sketch parameters dialog.
    """

    sketchSettingsRequested = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.win = window
        self.core = window.core
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._key = None
        self._editors = {}          # param name -> editor
        self._errors = {}           # param name -> QLabel
        self._labels = {}           # param name -> row label
        self._ids = []
        self._collapsed = {"Advanced": True}
        self._build_empty()
        self.core.selectionChanged.connect(self.refresh)
        self.core.documentChanged.connect(self._on_document_changed)
        self.core.documentReplaced.connect(self.refresh)

    def _on_document_changed(self, _event):
        self.refresh()

    # ------------------------------------------------------------- building
    def _new_root(self):
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self._editors = {}
        self._errors = {}
        self._labels = {}
        return root, lay

    def _finish_root(self, root, lay):
        lay.addStretch(1)
        self.setWidget(root)

    def _header(self, lay, title, subtitle=""):
        esc = html.escape
        t = QLabel(f"<b>{esc(str(title))}</b>" + (
            f"<br><span style='color:#667'>{esc(str(subtitle))}</span>" if subtitle else ""))
        t.setTextFormat(Qt.TextFormat.RichText)
        t.setWordWrap(True)
        t.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(t)

    def _add_row(self, form, name, editor, label=None, doc=""):
        lbl = QLabel(label or name)
        lbl.setToolTip(doc)
        self._labels[name] = lbl
        editor.setToolTip(doc)
        editor.setProperty("doc", doc)
        err = QLabel()
        err.setTextFormat(Qt.TextFormat.PlainText)
        err.setStyleSheet("color: #c00000;")
        err.setWordWrap(True)
        err.setVisible(False)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(1)
        bl.addWidget(editor)
        bl.addWidget(err)
        form.addRow(lbl, box)
        self._editors[name] = editor
        self._errors[name] = err
        editor.committed.connect(lambda value, n=name: self._commit(n, value))

    def refresh(self):
        doc = self.core.document
        ids = [i for i in self.core.selection if doc.has(i)]
        kinds = tuple((registry.object_kind(doc.get(i)),
                       getattr(registry.spec_for(doc.get(i)), "name", None)) for i in ids)
        key = (id(doc), tuple(ids), kinds)
        if key != self._key:
            self._key = key
            self._ids = ids
            if not ids:
                self._build_empty()
            elif len(ids) == 1:
                self._build_single(ids[0])
            else:
                self._build_multi(ids)
        else:
            self._update_values()

    def _build_empty(self):
        root, lay = self._new_root()
        self._ids = []
        doc = self.core.document
        self._header(lay, tr("Nothing selected"), tr("Sketch"))
        sec = _Section(tr("Sketch"))
        name = widgets.TextEdit()
        self._add_row(sec.form, "__sketch_name", name, tr("Name"))
        btn = QPushButton(tr("Edit..."))
        btn.clicked.connect(self.sketchSettingsRequested.emit)
        n = len(doc.parameters)
        sec.form.addRow(QLabel(f"{tr('Parameters')} ({n})"), btn)
        lay.addWidget(sec)
        sec2 = _Section(tr("New elements"))
        st = self.win.settings
        for key, label, integer in (("new_scale_factor", tr("Scale factor"), False),
                                    ("new_fontsize", tr("Text height"), False),
                                    ("new_linewidth", tr("Line width"), False)):
            e = widgets.NumberEdit(integer=integer, step=0.5)
            self._add_row(sec2.form, "__" + key, e, label)
        lay.addWidget(sec2)
        self._finish_root(root, lay)
        self._update_values()

    def _build_single(self, oid):
        root, lay = self._new_root()
        doc = self.core.document
        obj = doc.get(oid)
        kind = registry.object_kind(obj)
        spec = registry.spec_for(obj)
        if spec is not None:
            title = f"{label_of(spec)}"
            sub = f"{spec.name} · {oid}"
            if spec.kind == "component":
                sub += f" · {spec.label_de if label_of(spec) == spec.label_en else spec.label_en}"
        elif kind == "unknown_component":
            title, sub = tr("Plain group"), oid
        else:
            title, sub = tr("Plain group"), oid
        self._header(lay, title, sub)
        top = _Section(tr("Name"))
        self._add_row(top.form, "__name", widgets.TextEdit(), tr("Name"))
        lay.addWidget(top)
        if spec is None:
            n = len(obj.get("objects", []))
            info = QLabel(tr("%d objects inside") % n)
            info.setTextFormat(Qt.TextFormat.PlainText)
            if kind == "unknown_component":
                info.setText(tr("Unknown element type '%s' (kept as a group).") % obj.get("c_type")
                             + "\n" + info.text())
            info.setWordWrap(True)
            lay.addWidget(info)
        else:
            if spec.summary:
                s = QLabel(spec.summary)
                s.setTextFormat(Qt.TextFormat.PlainText)
                s.setWordWrap(True)
                s.setStyleSheet("color: #556;")
                lay.addWidget(s)
            self._build_params(lay, spec.params, [obj])
        self._finish_root(root, lay)
        self._update_values()

    def _build_multi(self, ids):
        root, lay = self._new_root()
        doc = self.core.document
        objs = [doc.get(i) for i in ids]
        specs = [registry.spec_for(o) for o in objs]
        self._header(lay, tr("%d objects selected") % len(ids), ", ".join(ids[:12]) +
                     (" ..." if len(ids) > 12 else ""))
        if all(s is not None for s in specs):
            first = specs[0]
            common = []
            for p in first.params:
                if all(any(q.name == p.name and q.kind == p.kind for q in s.params)
                       for s in specs[1:]):
                    common.append(p)
            if common:
                lab = QLabel(tr("Common parameters"))
                lab.setStyleSheet("color: #556;")
                lay.addWidget(lab)
                self._build_params(lay, common, objs)
        self._finish_root(root, lay)
        self._update_values()

    def _build_params(self, lay, params, objs):
        groups = {}
        for p in params:
            groups.setdefault(p.group if p.group in GROUP_ORDER else "Advanced", []).append(p)
        for g in GROUP_ORDER:
            if g not in groups:
                continue
            sec = _Section(tr(g), collapsed=self._collapsed.get(g, False))
            sec.button.toggled.connect(lambda on, g=g: self._collapsed.__setitem__(g, not on))
            for p in groups[g]:
                ed = widgets.editor_for(p, guess=self._guess(p, objs))
                doc = p.doc
                if p.optional and p.none_means:
                    doc += f" (auto: {p.none_means})"
                label = param_label(p)
                if label != p.name:     # the code panel and agents use the raw name: keep it in sight
                    doc = f"{p.name}: {doc}"
                self._add_row(sec.form, p.name, ed, label, doc)
            lay.addWidget(sec)

    @staticmethod
    def _guess(p, objs):
        """Value offered when the user switches an optional parameter from "auto" to a value."""
        def g():
            if p.kind in ("float", "int"):
                params = registry.get_params(objs[0]) if objs else {}
                sf = params.get("scale_factor")
                if p.role == "count" or p.kind == "int":
                    v = 5
                elif isinstance(sf, (int, float)) and p.role in ("length", "fontsize", ""):
                    v = sf
                else:
                    v = 10.0
                if p.min is not None:
                    low = p.min + (1 if p.kind == "int" else 0.1) if p.min_exclusive else p.min
                    v = max(v, low)
                if p.max is not None:
                    v = min(v, p.max)
                return int(v) if p.kind == "int" else float(v)
            if p.kind == "expr":
                return "1"
            return p.default
        return g

    # ------------------------------------------------------------ values
    def _update_values(self):
        doc = self.core.document
        st = self.win.settings
        if not self._ids:
            vals = {"__sketch_name": doc.name,
                    "__new_scale_factor": positive(st, "new_scale_factor"),
                    "__new_fontsize": positive(st, "new_fontsize"),
                    "__new_linewidth": positive(st, "new_linewidth")}
            for n, v in vals.items():
                self._set(n, v, False)
            return
        objs = [doc.get(i) for i in self._ids if doc.has(i)]
        if not objs:
            return
        params = [registry.get_params(o) for o in objs]
        names = [o.get("name", "") for o in objs]
        if "__name" in self._editors:
            self._set("__name", names[0], False)
        for n in self._editors:
            if n.startswith("__"):
                continue
            vals = [p.get(n) for p in params]
            mixed = any(_norm(v) != _norm(vals[0]) for v in vals[1:])
            self._set(n, vals[0], mixed)

    def _set(self, name, value, mixed):
        ed = self._editors.get(name)
        if ed is None or ed.is_editing():
            return
        ed.set_value(value, mixed)
        err = self._errors.get(name)
        if err is not None:
            err.setVisible(False)

    def _commit(self, name, value):
        err = self._errors.get(name)
        try:
            if name == "__sketch_name":
                if value and value != self.core.document.name:
                    self.core.document.set_sketch(name=value, label="Rename sketch")
            elif name.startswith("__new_"):
                if isinstance(value, (int, float)) and value > 0:
                    self.win.settings.set(name[2:], float(value))
                else:
                    raise ValueError("must be > 0")
            elif name == "__name":
                if len(self._ids) == 1:
                    self.core.rename(self._ids[0], value)
            else:
                self.core.set_params(self._ids, {name: value})
        except (ValueError, KeyError, TypeError, DocumentError) as exc:
            msg = _clean_error(exc)
            if err is not None:
                err.setText(msg)
                err.setVisible(True)
            ed = self._editors.get(name)
            if ed is not None:
                ed.set_error(msg)
            self.win.show_status(msg.splitlines()[0] if msg else "", error=True)
            return
        if err is not None:
            err.setVisible(False)

    # ------------------------------------------------------------- focus
    def focus_param(self, name=None):
        """Put the keyboard focus into a field (default: the first one)."""
        ed = self._editors.get(name) if name else None
        if ed is None:
            for n, e in self._editors.items():
                if not n.startswith("__"):
                    ed = e
                    break
        if ed is None:
            return
        ed.setFocus(Qt.FocusReason.OtherFocusReason)
        if hasattr(ed, "selectAll"):
            ed.selectAll()

    def editor(self, name):
        """The editor widget of a parameter (for tests and focus)."""
        return self._editors.get(name)


def _norm(v):
    if isinstance(v, tuple):
        return [_norm(x) for x in v]
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v
