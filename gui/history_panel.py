"""History panel: the document's undo stack as a list.

Done steps are listed oldest first (author in brackets when it was not the
user), undone steps follow in grey. Clicking a step undoes or redoes to the
state right after it; "(start)" goes back to the state when the file was
opened.
"""

from .i18n import tr
from .qt import (QBrush, QColor, QFont, QLabel, QListWidget, QListWidgetItem, Qt, QVBoxLayout,
                 QWidget)


class HistoryPanel(QWidget):
    """The History dock widget."""

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        hint = QLabel(tr("Undo history (click a step to go back to it)"))
        hint.setStyleSheet("color: #556;")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self._updating = False
        self.list.itemClicked.connect(self._clicked)
        core.documentChanged.connect(self._on_document_changed)
        core.documentReplaced.connect(self.rebuild)
        self.rebuild()

    def _on_document_changed(self, _event):
        self.rebuild()

    def rebuild(self):
        self._updating = True
        self.list.clear()
        doc = self.core.document
        start = QListWidgetItem(tr("(start)"))
        start.setData(Qt.ItemDataRole.UserRole, 0)
        self.list.addItem(start)
        done = doc.undo_stack_labels()
        for k, e in enumerate(done, 1):
            text = e["label"] if e["author"] == "user" else f"{e['label']}  [{e['author']}]"
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, k)
            self.list.addItem(it)
        current = self.list.item(self.list.count() - 1)
        f = QFont(current.font())
        f.setBold(True)
        current.setFont(f)
        for k, e in enumerate(doc.redo_stack_labels(), 1):
            text = e["label"] if e["author"] == "user" else f"{e['label']}  [{e['author']}]"
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, len(done) + k)
            it.setForeground(QBrush(QColor(150, 150, 150)))
            self.list.addItem(it)
        self.list.scrollToItem(current)
        self._updating = False

    def _clicked(self, item):
        if self._updating:
            return
        target = item.data(Qt.ItemDataRole.UserRole)
        doc = self.core.document
        done = len(doc.undo_stack_labels())
        while done > target and doc.can_undo:
            doc.undo()
            done -= 1
        while done < target and doc.can_redo:
            doc.redo()
            done += 1
