"""Input widgets of the property panel, one per registry parameter kind.

Every editor has the same small interface:

* signal ``committed(value)`` - the user finished an edit (Enter, focus
  out, a click); emitted only if the value differs from the shown one;
* ``set_value(value, mixed=False)`` - show a value (``mixed``: the selected
  objects disagree) without emitting;
* ``is_editing()`` - True while the user has typed but not committed (the
  panel then leaves the widget alone when the document changes).

``editor_for(param_spec)`` picks the widget for a ParamSpec (optional
parameters get an "auto" check box for None).
"""

import ast
import json
import math
import operator

from ..expressions import validate_expr
from .i18n import tr
from .qt import (QAbstractItemView, QCheckBox, QColor, QColorDialog, QComboBox, QHBoxLayout,
                 QHeaderView, QIcon, QLineEdit, QPixmap, QPushButton, QSize, QSizePolicy, Qt,
                 QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, Signal)

ERROR_STYLE = "border: 1px solid #d00000; background: #fff4f4;"
COLOR_NAMES = ["black", "white", "gray", "dimgray", "darkgray", "lightgray", "red", "darkred",
               "blue", "navy", "royalblue", "green", "darkgreen", "orange", "gold", "purple",
               "brown", "#e8e8e8", "#cc0000"]
LINESTYLES = ["solid", "dashed", "dotted", "dashdot"]

def _pow(a, b):
    # in floats: "9**9**9" overflows at once instead of computing a huge integer for minutes
    return math.pow(float(a), float(b))


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: _pow}
_NAMES = {"pi": math.pi, "e": math.e, "tau": math.tau}


def format_number(v, integer=False):
    """Short text of a number: 13.5, 0.1, 1e-05, 3 (no trailing zeros)."""
    if v is None:
        return ""
    if integer:
        return str(int(v))
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    s = f"{float(v):.10g}"
    return "0" if s == "-0" else s


def parse_number(text, integer=False):
    """Parse a number or a small arithmetic expression ("6*30", "1,5", "pi/4").

    Raises:
        ValueError: With a short message.
    """
    t = text.strip()
    if not t:
        raise ValueError("enter a number")
    if "," in t and "." not in t:
        t = t.replace(",", ".")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            return _BIN[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.Name) and node.id in _NAMES:
            return _NAMES[node.id]
        raise ValueError(f"not a number: {text.strip()!r}")
    if len(t) > 200:
        raise ValueError("too long for a number")
    try:
        v = ev(ast.parse(t, mode="eval"))
    except (SyntaxError, ZeroDivisionError, OverflowError, TypeError, ValueError, RecursionError,
            MemoryError):
        raise ValueError(f"not a number: {text.strip()!r}") from None
    try:
        finite = math.isfinite(v)
    except OverflowError:                 # an integer too large for a float
        finite = False
    if not finite:
        raise ValueError("the number must be finite")
    if integer:
        if float(v) != int(v):
            raise ValueError(f"expected an integer, got {v:g}")
        return int(v)
    if isinstance(v, float) and v.is_integer() and "." not in t and "e" not in t.lower() \
            and "/" not in t:
        return int(v)
    return v


class _EditorMixin:
    def set_error(self, message):
        self.setStyleSheet(ERROR_STYLE if message else "")
        self.setToolTip(message or self.property("doc") or "")


class NumberEdit(_EditorMixin, QLineEdit):
    """A number field: arithmetic allowed, Up/Down and the wheel (when focused) step."""

    committed = Signal(object)

    def __init__(self, integer=False, step=None, parent=None):
        super().__init__(parent)
        self.integer = integer
        self.step = float(step) if step else 1.0
        self._value = None
        self._mixed = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.editingFinished.connect(self._finish)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value, mixed=False):
        self._value = value
        self._mixed = mixed
        self.setPlaceholderText(tr("(mixed)") if mixed else "")
        self.setText("" if mixed or value is None else format_number(value, self.integer))
        self.setModified(False)
        self.set_error(None)

    def value(self):
        return self._value

    def is_editing(self):
        return self.hasFocus() and self.isModified()

    def _finish(self):
        if not self.isModified():
            return
        self.setModified(False)
        text = self.text()
        if self._mixed and not text.strip():
            return
        if not self._mixed and text == format_number(self._value, self.integer):
            return
        try:
            v = parse_number(text, self.integer)
        except ValueError as exc:
            self.set_error(str(exc))
            return
        self.set_error(None)
        self.committed.emit(v)

    def _step_by(self, n, mods):
        try:
            base = parse_number(self.text(), self.integer) if self.text().strip() else (
                self._value or 0)
        except ValueError:
            base = self._value or 0
        step = self.step
        if mods & Qt.KeyboardModifier.ShiftModifier:
            step *= 10
        if mods & Qt.KeyboardModifier.ControlModifier and not self.integer:
            step /= 10
        v = base + n * step
        v = int(round(v)) if self.integer else round(v, 10)
        self.setText(format_number(v, self.integer))
        self.setModified(True)
        self._finish()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Up:
            self._step_by(1, ev.modifiers())
            return
        if ev.key() == Qt.Key.Key_Down:
            self._step_by(-1, ev.modifiers())
            return
        if ev.key() == Qt.Key.Key_Escape:
            self.set_value(self._value, self._mixed)
            return
        super().keyPressEvent(ev)

    def wheelEvent(self, ev):
        if not self.hasFocus():
            ev.ignore()             # let the panel scroll
            return
        n = 1 if ev.angleDelta().y() > 0 else -1
        self._step_by(n, ev.modifiers())
        ev.accept()


class TextEdit(_EditorMixin, QLineEdit):
    """Single-line text (labels may contain LaTeX)."""

    committed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = ""
        self._mixed = False
        self.editingFinished.connect(self._finish)

    def set_value(self, value, mixed=False):
        self._value = value
        self._mixed = mixed
        self.setPlaceholderText(tr("(mixed)") if mixed else "")
        self.setText("" if mixed or value is None else str(value))
        self.setModified(False)
        self.set_error(None)

    def is_editing(self):
        return self.hasFocus() and self.isModified()

    def _finish(self):
        if not self.isModified():
            return
        self.setModified(False)
        if self.text() == (self._value or "") and not self._mixed:
            return
        self.committed.emit(self.text())

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.set_value(self._value, self._mixed)
            return
        super().keyPressEvent(ev)


class ExprEdit(TextEdit):
    """Formula of t (or a number, or a JSON list) with live validation."""

    def __init__(self, name="distribution", optional=True, parent=None):
        super().__init__(parent)
        self.name = name
        self.optional = optional
        self.textEdited.connect(self._check_live)

    @staticmethod
    def to_text(value):
        if value is None:
            return ""
        if isinstance(value, (list, tuple)):
            return json.dumps(list(value))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return format_number(value)
        return str(value)

    def parse(self, text):
        t = text.strip()
        if not t:
            if self.optional:
                return None
            raise ValueError("enter a number, a list or a formula of t")
        if t.startswith("["):
            try:
                v = json.loads(t)
            except ValueError:
                raise ValueError("a list must look like [1, 0.5, 0]") from None
        else:
            try:
                v = parse_number(t)
            except ValueError:
                v = t
        validate_expr(v, self.name, allow_none=self.optional)
        return v

    def _check_live(self, text):
        try:
            self.parse(text)
            self.set_error(None)
        except ValueError as exc:
            self.set_error(str(exc))

    def set_value(self, value, mixed=False):
        super().set_value(None if mixed else self.to_text(value), mixed)
        self._value = value

    def _finish(self):
        if not self.isModified():
            return
        self.setModified(False)
        if not self._mixed and self.text() == self.to_text(self._value):
            return
        try:
            v = self.parse(self.text())
        except ValueError as exc:
            self.set_error(str(exc))
            return
        self.set_error(None)
        self.committed.emit(v)


class BoolEdit(_EditorMixin, QCheckBox):
    committed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clicked.connect(lambda checked: self.committed.emit(bool(checked)))

    def set_value(self, value, mixed=False):
        self.setTristate(mixed)
        self.setCheckState(Qt.CheckState.PartiallyChecked if mixed else
                           Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
        if not mixed:
            self.setTristate(False)

    def is_editing(self):
        return False


class ChoiceEdit(_EditorMixin, QComboBox):
    committed = Signal(object)

    def __init__(self, choices, parent=None):
        super().__init__(parent)
        self.choices = list(choices)
        for c in self.choices:
            self.addItem(str(c))
        self._mixed_index = None
        self.activated.connect(self._activated)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_value(self, value, mixed=False):
        if self._mixed_index is not None:
            self.removeItem(self._mixed_index)
            self._mixed_index = None
        if mixed or value not in self.choices:
            self.addItem(tr("(mixed)") if mixed else str(value))
            self._mixed_index = self.count() - 1
            self.setCurrentIndex(self._mixed_index)
        else:
            self.setCurrentIndex(self.choices.index(value))

    def _activated(self, index):
        if 0 <= index < len(self.choices):
            self.committed.emit(self.choices[index])

    def is_editing(self):
        return False

    def wheelEvent(self, ev):
        if not self.hasFocus():
            ev.ignore()
            return
        super().wheelEvent(ev)


def _swatch(color):
    pm = QPixmap(14, 14)
    if color == "none":
        pm.fill(QColor("white"))
        from .qt import QPainter
        p = QPainter(pm)
        p.setPen(QColor("red"))
        p.drawLine(0, 13, 13, 0)
        p.end()
    else:
        c = QColor(color)
        pm.fill(c if c.isValid() else QColor("white"))
    return QIcon(pm)


class ColorEdit(QWidget):
    """Colour: editable list of names with swatches, '#rrggbb', and a colour dialog."""

    committed = Signal(object)

    def __init__(self, allow_none=False, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        names = (["none"] if allow_none else []) + COLOR_NAMES
        for n in names:
            self.combo.addItem(_swatch(n), n)
        self.combo.setIconSize(QSize(14, 14))
        self.button = QToolButton()
        self.button.setText("…")
        self.button.setToolTip(tr("More colours..."))
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.button)
        self._value = None
        self.combo.activated.connect(lambda i: self._emit(self.combo.itemText(i)))
        self.combo.lineEdit().editingFinished.connect(self._finish_text)
        self.button.clicked.connect(self._pick)

    def set_value(self, value, mixed=False):
        self._value = value
        self.combo.lineEdit().setPlaceholderText(tr("(mixed)") if mixed else "")
        self.combo.setEditText("" if mixed or value is None else str(value))
        self.combo.lineEdit().setModified(False)
        self.set_error(None)

    def set_error(self, message):
        self.combo.setStyleSheet(ERROR_STYLE if message else "")
        self.combo.setToolTip(message or "")

    def is_editing(self):
        le = self.combo.lineEdit()
        return le.hasFocus() and le.isModified()

    def _emit(self, text):
        text = text.strip()
        if text and text != self._value:
            self.committed.emit(text)

    def _finish_text(self):
        le = self.combo.lineEdit()
        if le.isModified():
            le.setModified(False)
            self._emit(le.text())

    def _pick(self):
        initial = QColor(self._value) if self._value and self._value != "none" else QColor("black")
        c = QColorDialog.getColor(initial, self, tr("More colours..."))
        if c.isValid():
            self._emit(c.name())

    def wheelEvent(self, ev):
        ev.ignore()


class LinestyleEdit(QComboBox):
    """solid / dashed / dotted / dashdot, or a dash list typed as '6, 4'."""

    committed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.addItems(LINESTYLES)
        self._value = None
        self.activated.connect(lambda i: self._emit_text(self.itemText(i)))
        self.lineEdit().editingFinished.connect(self._finish)

    @staticmethod
    def to_text(value):
        if isinstance(value, (list, tuple)):
            return ", ".join(format_number(v) for v in value)
        return "" if value is None else str(value)

    @staticmethod
    def parse(text):
        t = text.strip()
        if t in LINESTYLES or t in ("--", ":", "-.", "-"):
            return t
        parts = [p for p in t.replace(";", ",").replace(" ", ",").split(",") if p]
        try:
            return [parse_number(p) for p in parts]
        except ValueError:
            return t                # the registry reports the problem

    def set_value(self, value, mixed=False):
        self._value = value
        self.lineEdit().setPlaceholderText(tr("(mixed)") if mixed else "")
        self.setEditText("" if mixed else self.to_text(value))
        self.lineEdit().setModified(False)
        self.set_error(None)

    def set_error(self, message):
        self.setStyleSheet(ERROR_STYLE if message else "")
        self.setToolTip(message or "")

    def is_editing(self):
        return self.lineEdit().hasFocus() and self.lineEdit().isModified()

    def _emit_text(self, text):
        if text.strip() and text.strip() != self.to_text(self._value):
            self.committed.emit(self.parse(text))

    def _finish(self):
        le = self.lineEdit()
        if le.isModified():
            le.setModified(False)
            self._emit_text(le.text())

    def wheelEvent(self, ev):
        ev.ignore()


class PointsEdit(QWidget):
    """Table of [x, y] points with add/remove buttons."""

    committed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["x", "y"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(90)
        self.table.setMaximumHeight(180)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        self.add_btn = QPushButton(tr("Add point"))
        self.del_btn = QPushButton(tr("Remove point"))
        row.addWidget(self.add_btn)
        row.addWidget(self.del_btn)
        lay.addLayout(row)
        self._value = []
        self._updating = False
        self.table.cellChanged.connect(self._cell_changed)
        self.add_btn.clicked.connect(self._add)
        self.del_btn.clicked.connect(self._remove)

    def set_value(self, value, mixed=False):
        self._updating = True
        self._value = [list(p) for p in (value or [])] if not mixed else []
        self.table.setRowCount(len(self._value))
        for r, (x, y) in enumerate(self._value):
            self.table.setItem(r, 0, QTableWidgetItem(format_number(x)))
            self.table.setItem(r, 1, QTableWidgetItem(format_number(y)))
        self.setEnabled(not mixed)
        self._updating = False
        self.set_error(None)

    def set_error(self, message):
        self.table.setStyleSheet(ERROR_STYLE if message else "")
        self.table.setToolTip(message or "")

    def is_editing(self):
        return self.table.state() == QAbstractItemView.State.EditingState

    def _read(self):
        pts = []
        for r in range(self.table.rowCount()):
            row = []
            for c in range(2):
                it = self.table.item(r, c)
                row.append(parse_number(it.text() if it else ""))
            pts.append(row)
        return pts

    def _cell_changed(self, _r, _c):
        if self._updating:
            return
        try:
            pts = self._read()
        except ValueError as exc:
            self.set_error(f"point {_r + 1}: {exc}")
            return
        self.set_error(None)
        if pts != self._value:
            self.committed.emit(pts)

    def _add(self):
        pts = [list(p) for p in self._value]
        if len(pts) >= 2:
            (x0, y0), (x1, y1) = pts[-2], pts[-1]
            pts.append([x1 + (x1 - x0), y1 + (y1 - y0)])
        elif pts:
            pts.append([pts[-1][0] + 10, pts[-1][1]])
        else:
            pts.append([0.0, 0.0])
        self.committed.emit(pts)

    def _remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}) or [self.table.rowCount() - 1]
        pts = [p for i, p in enumerate(self._value) if i not in rows]
        if pts and pts != self._value:
            self.committed.emit(pts)


class OptionalEdit(QWidget):
    """An editor with an "auto" check box: checked = None (``none_means``)."""

    committed = Signal(object)

    def __init__(self, inner, none_means, guess, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.inner = inner
        self.guess = guess
        self.auto = QCheckBox(tr("auto"))
        self.auto.setToolTip(f"None: {none_means}" if none_means else "None")
        lay.addWidget(self.auto)
        lay.addWidget(inner, 1)
        self._value = None
        inner.committed.connect(self.committed.emit)
        self.auto.clicked.connect(self._toggled)
        self.none_means = none_means

    def set_value(self, value, mixed=False):
        self._value = value
        is_none = value is None and not mixed
        self.auto.setChecked(is_none)
        self.inner.setEnabled(not is_none)
        if is_none:
            self.inner.set_value(None)
            if hasattr(self.inner, "setPlaceholderText"):
                self.inner.setPlaceholderText(self.none_means or "auto")
        else:
            self.inner.set_value(value, mixed)

    def set_error(self, message):
        self.inner.set_error(message)

    def is_editing(self):
        return self.inner.is_editing()

    def _toggled(self, checked):
        if checked:
            self.committed.emit(None)
        else:
            self.committed.emit(self.guess())


def editor_for(spec, guess=None):
    """The editor widget for a ParamSpec (see the module docstring)."""
    k = spec.kind
    if k in ("float", "int"):
        step = spec.step
        if step is None:
            step = {"angle": 15, "x": 1, "y": 1, "scale": 1, "fontsize": 1}.get(spec.role, 1)
        w = NumberEdit(integer=(k == "int"), step=step)
    elif k == "bool":
        w = BoolEdit()
    elif k == "choice":
        w = ChoiceEdit(spec.choices)
    elif k == "color":
        w = ColorEdit(allow_none=(spec.name == "facecolor"))
    elif k == "linestyle":
        w = LinestyleEdit()
    elif k == "points":
        w = PointsEdit()
    elif k == "expr":
        w = ExprEdit(spec.name, optional=spec.optional)
        if spec.optional:
            w.setPlaceholderText(spec.none_means or "auto")
        return w
    else:
        w = TextEdit()
    if spec.optional and k not in ("choice",):
        g = guess or (lambda: spec.default if spec.default is not None else 1.0)
        return OptionalEdit(w, spec.none_means, g)
    if spec.optional and k == "choice":
        w.choices = [None] + list(spec.choices)
        w.clear()
        w.addItems([f"({spec.none_means or 'auto'})"] + [str(c) for c in spec.choices])
    return w
