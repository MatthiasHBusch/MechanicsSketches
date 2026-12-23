"""Code panel: the sketch as a Python script - the "code route" for humans.

* Shows ``codegen.to_python(document)``, regenerated after every change as
  long as the user has not edited the text.
* Once edited, a banner offers Apply (Ctrl+Enter) and Revert. Apply runs the
  code with ``codegen.run_script`` against the document: the result replaces
  the sketch as ONE undo step ("Apply code"); objects the code did not
  change keep their ids (and stay selected).
* Errors are shown with their line number; the offending line is
  highlighted and the cursor jumps to it. Nothing changes on an error.

The code runs as ordinary Python (no sandbox), like a script started from a
terminal.
"""

import keyword
import re

from ..codegen import ScriptError, run_script, to_python
from ..document import DocumentError
from .i18n import tr
from .qt import (QColor, QFont, QFontDatabase, QHBoxLayout, QKeySequence, QLabel, QPlainTextEdit,
                 QPushButton, QRegularExpression, QShortcut, QSyntaxHighlighter, Qt,
                 QTextCharFormat, QTextCursor, QTextEdit, QTextFormat, QVBoxLayout, QWidget)


class PythonHighlighter(QSyntaxHighlighter):
    """Minimal Python highlighting: keywords, strings, numbers, comments, calls."""

    def __init__(self, document):
        super().__init__(document)

        def fmt(color, bold=False, italic=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            f.setFontItalic(italic)
            return f
        kw = r"\b(" + "|".join(keyword.kwlist) + r")\b"
        self.rules = [
            (QRegularExpression(kw), fmt("#0033b3", bold=True)),
            (QRegularExpression(r"\b[A-Za-z_][A-Za-z0-9_]*(?=\()"), fmt("#00627a")),
            (QRegularExpression(r"\b[0-9]+(\.[0-9]*)?([eE][-+]?[0-9]+)?\b"), fmt("#1750eb")),
            (QRegularExpression(r"\b[A-Za-z_][A-Za-z0-9_]*(?==)"), fmt("#871094")),
            (QRegularExpression(r"r?\"[^\"\\]*(\\.[^\"\\]*)*\"|r?'[^'\\]*(\\.[^'\\]*)*'"),
             fmt("#067d17")),
            (QRegularExpression(r"#[^\n]*"), fmt("#8c8c8c", italic=True)),
        ]

    def highlightBlock(self, text):
        for rx, f in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)


def script_timeout(settings):
    """Seconds a script of the code panel or a Python import may run (setting, default 30)."""
    try:
        value = float(settings.get("script_timeout_seconds") or 30)
    except (TypeError, ValueError):
        value = 30.0
    return value if value > 0 else 30.0


class CodePanel(QWidget):
    """The Code dock widget; see the module docstring."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.win = window
        self.core = window.core
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(3)
        self.banner = QWidget()
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(6, 3, 6, 3)
        self.banner_text = QLabel(tr("Code edited - Apply (Ctrl+Enter) to change the sketch, "
                                     "or Revert."))
        self.banner_text.setWordWrap(True)
        self.apply_btn = QPushButton(tr("Apply"))
        self.revert_btn = QPushButton(tr("Revert"))
        bl.addWidget(self.banner_text, 1)
        bl.addWidget(self.apply_btn)
        bl.addWidget(self.revert_btn)
        self.banner.setStyleSheet("background: #fff6d6;")
        self.banner.setVisible(False)
        lay.addWidget(self.banner)
        self.editor = QPlainTextEdit()
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setFamily("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(int(window.settings.get("code_font_size") or 10))
        self.editor.setFont(font)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setTabStopDistance(4 * self.editor.fontMetrics().horizontalAdvance(" "))
        self.highlighter = PythonHighlighter(self.editor.document())
        lay.addWidget(self.editor, 1)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)     # "<code panel>" must not vanish as a tag
        self.error.setWordWrap(True)
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error.setStyleSheet("color: #c00000; background: #fff0f0; padding: 3px;")
        self.error.setVisible(False)
        lay.addWidget(self.error)
        self._edited = False
        self._setting = False
        self._base_revision = None
        self._stale = True
        self.editor.textChanged.connect(self._text_changed)
        self.apply_btn.clicked.connect(self.apply)
        self.revert_btn.clicked.connect(self.revert)
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = QShortcut(QKeySequence(seq), self.editor)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(self.apply)
        self.core.documentChanged.connect(self._doc_changed)
        self.core.documentReplaced.connect(self._replaced)
        self.refresh(force=True)

    # --------------------------------------------------------------- state
    @property
    def edited(self):
        """True while the text differs from the generated script (not applied)."""
        return self._edited

    def _set_text(self, text):
        self._setting = True
        sb = self.editor.verticalScrollBar().value()
        self.editor.setPlainText(text)
        self.editor.verticalScrollBar().setValue(sb)
        self._setting = False

    def refresh(self, force=False):
        """Regenerate the script from the document (unless the user is editing it).

        While the panel is hidden the work is postponed until it is shown.
        """
        if self._edited:
            return
        if not force and not self.isVisible():
            self._stale = True
            return
        self._set_text(to_python(self.core.document))
        self._base_revision = self.core.document.revision
        self._stale = False
        self._clear_error()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._stale and not self._edited:
            self.refresh(force=True)

    def text(self):
        return self.editor.toPlainText()

    def set_code(self, code):
        """Replace the text as if the user had typed it (marks the panel as edited)."""
        self.editor.setPlainText(code)

    def _text_changed(self):
        if self._setting:
            return
        if not self._edited:
            self._edited = True
            self._base_revision = self.core.document.revision
            self.banner_text.setText(tr("Code edited - Apply (Ctrl+Enter) to change the sketch, "
                                        "or Revert."))
            self.banner.setVisible(True)

    def _doc_changed(self, event):
        if self._edited:
            if event.kind != "save":
                self.banner_text.setText(tr("The sketch changed while you edited the code; "
                                            "Apply replaces it with the code's result."))
            return
        if event.kind != "save":
            self.refresh()

    def _replaced(self):
        self._edited = False
        self.banner.setVisible(False)
        self.refresh()

    # ------------------------------------------------------------- actions
    def revert(self):
        """Throw the edits away and show the current script."""
        self._edited = False
        self.banner.setVisible(False)
        self.refresh(force=True)

    def apply(self):
        """Run the code against the document (one undo step). Returns True on success.

        The script runs on the window's thread; it is stopped after the
        setting ``script_timeout_seconds`` (default 30 s), so an endless loop
        cannot freeze the editor for good.
        """
        from .qt import QApplication
        code = self.text()
        self._clear_error()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = run_script(self.core.document, code, author="user", label="Apply code",
                                filename="<code panel>", timeout=script_timeout(self.win.settings))
        except ScriptError as exc:
            self._show_error(str(exc), exc.lineno)
            return False
        except (DocumentError, ValueError) as exc:
            self._show_error(str(exc), None)
            return False
        finally:
            QApplication.restoreOverrideCursor()
        self._edited = False
        self.banner.setVisible(False)
        self.refresh(force=True)
        self.win.show_status(tr("Applied.") if result.event else tr("No change."))
        return True

    def _clear_error(self):
        self.error.setVisible(False)
        self.editor.setExtraSelections([])

    def _show_error(self, message, lineno):
        self.error.setText(message)
        self.error.setVisible(True)
        if lineno:
            block = self.editor.document().findBlockByLineNumber(lineno - 1)
            if block.isValid():
                sel = QTextEdit.ExtraSelection()
                sel.format.setBackground(QColor(255, 210, 210))
                sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                cur = QTextCursor(block)
                sel.cursor = cur
                self.editor.setExtraSelections([sel])
                self.editor.setTextCursor(cur)
                self.editor.centerCursor()
        lines = [s.strip(" -") for s in message.splitlines() if s.strip()]
        short = lines[0] if lines else message
        if short.endswith(":") and len(lines) > 1:        # "...: invalid parameters:" + the problem
            short = f"{short} {lines[-1]}"
        self.win.show_status(short, error=True)

    def error_line(self):
        """Line number currently highlighted as erroneous, or None (for tests)."""
        sels = self.editor.extraSelections()
        if not sels:
            return None
        return sels[0].cursor.blockNumber() + 1


__all__ = ["CodePanel", "PythonHighlighter", "re"]
