"""All modal interaction of the main window in one replaceable object.

The window never calls QFileDialog/QMessageBox directly but goes through
:class:`Dialogs`; tests (and the agent, which must never see a dialog) use a
scripted replacement with the same methods.
"""

import json

from .i18n import tr
from .qt import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                 QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, Qt, QTableWidget,
                 QTableWidgetItem, QVBoxLayout)

SKETCH_FILTER = "Sketches (*.msketch *.json);;All files (*)"
SAVE_FILTER = "Sketch (*.msketch);;JSON sketch (*.json)"
EXPORT_FILTER = ("PDF document (*.pdf);;SVG vector graphic (*.svg);;PNG image (*.png);;"
                 "JPEG image (*.jpg)")
PY_FILTER = "Python script (*.py)"


class Dialogs:
    """Modal dialogs of the window (see the module docstring)."""

    def __init__(self, parent):
        self.parent = parent

    def ask_save(self, name):
        """'save', 'discard' or 'cancel'."""
        button = QMessageBox.StandardButton
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Unsaved changes"),
                          tr("Save the changes to '%s'?") % name,
                          button.Save | button.Discard | button.Cancel, self.parent)
        box.setDefaultButton(button.Save)
        box.exec()
        clicked = box.standardButton(box.clickedButton())
        return {button.Save: "save", button.Discard: "discard"}.get(clicked, "cancel")

    def open_path(self, title, start, filters=SKETCH_FILTER):
        path, _f = QFileDialog.getOpenFileName(self.parent, title, start, filters)
        return path

    def save_path(self, title, start, filters=SAVE_FILTER):
        path, selected = QFileDialog.getSaveFileName(self.parent, title, start, filters)
        return path, selected

    def info(self, title, text, details=None):
        box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok,
                          self.parent)
        if details:
            box.setDetailedText(details)
        box.exec()

    def error(self, title, text, details=None):
        box = QMessageBox(QMessageBox.Icon.Critical, title, text, QMessageBox.StandardButton.Ok,
                          self.parent)
        if details:
            box.setDetailedText(details)
        box.exec()

    def ask_yes_no(self, title, text):
        button = QMessageBox.StandardButton
        return QMessageBox.question(self.parent, title, text, button.Yes | button.No) == button.Yes

    def ask_float(self, title, label, value, minimum=-1e9, maximum=1e9, decimals=4):
        v, ok = QInputDialog.getDouble(self.parent, title, label, value, minimum, maximum,
                                       decimals)
        return v if ok else None

    def sketch_settings(self, name, parameters):
        """Edit name and free parameters; returns (name, parameters) or None."""
        dlg = SketchSettingsDialog(name, parameters, self.parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.result_values()
        return None


class SketchSettingsDialog(QDialog):
    """Name and free parameters (key -> JSON value) of the sketch."""

    def __init__(self, name, parameters, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Sketch settings"))
        self.resize(460, 360)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(name)
        form.addRow(tr("Name"), self.name)
        lay.addLayout(form)
        lay.addWidget(QLabel(tr("Free parameters of the sketch (name and value):")))
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Value")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for k, v in parameters.items():
            self._add_row(k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        add = QPushButton(tr("Add"))
        rem = QPushButton(tr("Remove"))
        add.clicked.connect(lambda: self._add_row("", ""))
        rem.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        lay.addLayout(row)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet("color: #c00000;")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._values = None

    def _add_row(self, k, v):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(k))
        self.table.setItem(r, 1, QTableWidgetItem(v))

    def _remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    @staticmethod
    def parse_value(text):
        """Numbers/lists/true/false as JSON, anything else as a string."""
        t = text.strip()
        try:
            return json.loads(t)
        except ValueError:
            return text

    def _accept(self):
        params = {}
        for r in range(self.table.rowCount()):
            k = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            v = self.table.item(r, 1).text() if self.table.item(r, 1) else ""
            if not k:
                continue
            if k in params:
                self.error.setText(f"'{k}' is used twice")
                return
            params[k] = self.parse_value(v)
        self._values = (self.name.text().strip() or "Sketch", params)
        self.accept()

    def result_values(self):
        return self._values


__all__ = ["Dialogs", "SketchSettingsDialog", "SKETCH_FILTER", "SAVE_FILTER", "EXPORT_FILTER",
           "PY_FILTER", "Qt"]
