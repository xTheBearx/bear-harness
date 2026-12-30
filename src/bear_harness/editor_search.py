"""Search, replacement and code editing commands."""

from __future__ import annotations

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox,
    QInputDialog,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .editor_views import CodeView, FileEditor
from .theme import S, button, label, panel, row


class SearchMixin:
    """Operations on the current view, including its search controls."""

    def _setup_find_controls(self) -> None:
        self.find_box, self.replace_box = QLineEdit(), QLineEdit()
        self.find_box.setPlaceholderText("Find")
        self.find_box.setAccessibleName("Find")
        self.find_box.returnPressed.connect(self.find)
        self.find_box.textEdited.connect(lambda *_: self.found.setText(""))
        self.replace_box.setPlaceholderText("Replace with")
        self.replace_box.setAccessibleName("Replace with")
        self.replace_box.returnPressed.connect(self.replace)
        self.found = label(dim=True)
        self.found.setMinimumWidth(
            self.found.fontMetrics().horizontalAdvance("9999 of 9999+")
        )
        self.match_case, self.whole_words = (
            QCheckBox("Match case"),
            QCheckBox("Whole words"),
        )
        self.replace_row = QWidget()
        self.replace_row.setLayout(
            row(
                self.replace_box,
                button("Replace", self.replace),
                button("Replace all", self.replace_all),
            )
        )

    def _setup_find_bar(self) -> None:
        bars = QVBoxLayout()
        bars.setContentsMargins(*([S["gap"]] * 4))
        bars.setSpacing(S["gap"])
        bars.addLayout(
            row(
                self.find_box,
                self.found,
                button("Previous", self.find_back),
                button("Next", self.find),
                button("Close", self.hide_find),
            )
        )
        bars.addLayout(row(self.match_case, self.whole_words, None))
        bars.addWidget(self.replace_row)
        self.find_bar = panel("strip", bars)
        self.find_bar.hide()

    def on(self, name: str):
        """A function that does something with the file that is open."""

        def act() -> None:
            tab = self.view()
            if hasattr(tab, name):
                getattr(tab, name)()
                tab.setFocus()

        return act

    def _refresh(self) -> None:
        self.bar.refresh()
        self.replace_row.setEnabled(self.current() is not None)

    def _right_click(self, editor: FileEditor, at) -> None:
        menu = self.bar.right_click_menu()
        menu.exec(editor.viewport().mapToGlobal(at))
        menu.deleteLater()

    def _wrap(self, view: CodeView) -> None:
        modes = QPlainTextEdit.LineWrapMode
        view.setLineWrapMode(modes.WidgetWidth if self.wrap else modes.NoWrap)

    def toggle_wrap(self) -> None:
        self.wrap = not self.wrap
        self.bar.actions_["wrap"].setChecked(self.wrap)
        for page in self.pages():
            if isinstance(page, CodeView):
                self._wrap(page)

    def go_to_line(self) -> None:
        if tab := self.view():
            now, last = tab.textCursor().blockNumber() + 1, tab.blockCount()
            line, ok = QInputDialog.getInt(
                self, "Go to line", f"Line, 1 to {last}:", now, 1, last
            )
            if ok:
                tab.go_to(line)
                tab.setFocus()

    def ask_about(self) -> None:
        if editor := self.current():
            self.attach.emit(editor.part())

    # --- find and replace

    def show_find(self, replace: bool = False) -> None:
        self.find_bar.show()
        self.replace_row.setVisible(replace)
        self.found.setText("")
        tab = self.view()
        if (
            tab
            and "\u2029" not in (text := tab.textCursor().selectedText())
            and text
        ):
            self.find_box.setText(text)
        self.find_box.setFocus()
        self.find_box.selectAll()

    def show_replace(self) -> None:
        self.show_find(replace=True)

    def hide_find(self) -> None:
        self.find_bar.hide()
        if tab := self.view():
            tab.setFocus()

    def _sought(self) -> QRegularExpression:
        # Qt's own search for whole words finds clk in clk_en.
        text = QRegularExpression.escape(self.find_box.text())
        options = QRegularExpression.PatternOption
        flags = options.UseUnicodePropertiesOption
        if not self.match_case.isChecked():
            flags |= options.CaseInsensitiveOption
        if self.whole_words.isChecked():
            text = rf"(?<!\w){text}(?!\w)"
        return QRegularExpression(text, flags)

    def _flags(self) -> QTextDocument.FindFlag:
        """Qt goes by this, whatever the expression says."""
        case = self.match_case.isChecked()
        return (
            QTextDocument.FindFlag.FindCaseSensitively
            if case
            else QTextDocument.FindFlag(0)
        )

    def find(self, back: bool = False) -> None:
        tab = self.view()
        if not tab or not self.find_box.text():
            return
        sought, flags = self._sought(), self._flags()
        if back:
            flags |= QTextDocument.FindFlag.FindBackward
        if not tab.find(sought, flags):  # wrap around
            cursor = tab.textCursor()
            move = QTextCursor.MoveOperation
            tab.moveCursor(move.End if back else move.Start)
            if not tab.find(sought, flags):
                tab.setTextCursor(cursor)
                self.found.setText("Not found")
                return
        self._count(tab, sought)

    def find_back(self) -> None:
        self.find(back=True)

    def _count(self, tab: CodeView, sought: QRegularExpression) -> None:
        """Show which one of how many is selected."""
        here, total, number = tab.textCursor().selectionStart(), 0, 0
        matches = sought.globalMatch(tab.document().toRawText())
        while matches.hasNext() and total < 9999:
            total += 1
            if matches.next().capturedStart() == here:
                number = total
        more = "+" if matches.hasNext() else ""
        self.found.setText(f"{number or '?'} of {total}{more}")

    def replace(self) -> None:
        """Replace the match that is selected, and go to the next one."""
        editor = self.current()
        if not editor or not self.find_box.text():
            return
        cursor = editor.textCursor()
        match = editor.document().find(
            self._sought(), cursor.selectionStart(), self._flags()
        )
        places = (cursor.selectionStart(), cursor.selectionEnd())
        if cursor.hasSelection() and places == (
            match.selectionStart(),
            match.selectionEnd(),
        ):
            cursor.insertText(self.replace_box.text())
        self.find()

    def replace_all(self) -> None:
        editor = self.current()
        if not editor or not self.find_box.text():
            return
        sought, new, count = self._sought(), self.replace_box.text(), 0
        whole = QTextCursor(editor.document())
        whole.beginEditBlock()  # one Ctrl+Z takes all of it back
        flags = self._flags()
        match = editor.document().find(sought, 0, flags)
        while not match.isNull():
            match.insertText(new)
            count += 1
            match = editor.document().find(sought, match.position(), flags)
        whole.endEditBlock()
        self.found.setText(f"{count} replaced" if count else "Not found")
